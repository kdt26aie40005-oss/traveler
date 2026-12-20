# 保存先のファイルを「1つの処理」として書き換える仕組み（承認 review.py --apply と取得 fetch.py が使う）
#
#   1. 処理の最初に印（.apply.lock）を置く（あれば止まる。ほかのスクリプトも、印があるあいだは止まる）
#   2. 新しい中身を全部作り、*.new に書く。変える前のファイルを backup/<日時>/ に写し、作業の記録（manifest.json）を残す
#   3. ファイルを置き換え、予定どおりの中身か確かめる
#   4. 途中で失敗したら、変えたファイルをすべて写しから元に戻す（一部だけ変わった状態を残さない）
#   5. 印を外す
# ファイル1つだけを書くとき（取得の記録1行だけ：断った・重複・エラー）は、replace_one() で写しを作らずに置き換える。
# 電源が切れたなどで印が残ったら、recover() が作業の記録にある対象ファイルだけを、保存先の中だけで元に戻す。
#
# 作業の記録の形は、review.py にあったとき（commit 94073d6 まで）と同じ。そのころの記録も recover() で戻せる。
import hashlib
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

REVIEWS = "reviews.csv"
LOG = "fetch_log.csv"
STAGING_NAMES = tuple("staging/" + n for n in C.BODY_FILES + ("skipped.csv",))
# 書いてよい・戻してよいファイル（これだけ。保存先の中の名前。区切りは /）
TXN_FILES = frozenset(C.BODY_FILES + (REVIEWS, LOG) + STAGING_NAMES)
STATES = ("準備済み", "置き換え中", "完了", "戻した")

# テストで差し替える所（失敗や強制終了を作るため）
_replace = os.replace
_ROLLBACK = True


class FileBusy(C.StoreError):
    """ほかのアプリ（Excel など）がファイルを開いているので書き換えられなかった（変更はすべて元に戻した）"""


def path_of(store, name):
    return os.path.join(store, *name.split("/"))


def _fsync_write(path, data):
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write_manifest(bdir, manifest):
    _fsync_write(os.path.join(bdir, "manifest.json"),
                 json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8"))


def _backup_name(store, kind):
    stamp = C.now().strftime("%Y%m%d-%H%M%S")
    for n in range(1, 1000):
        cand = f"{stamp}-{kind}{n:02d}"
        if not os.path.exists(os.path.join(store, "backup", cand)):
            return cand
    raise C.StoreError("写しのフォルダの名前が作れません")


class Held:
    """with txn.Held(store, "fetch") as t: … t.commit(中身) …
    入るときに印を置き、出るときに外す（テストで強制終了を作るときだけ、印を残す）"""

    def __init__(self, store, kind):
        self.store = store
        self.kind = kind
        self.bname = None
        self.bdir = None
        self.keep_lock = False   # 元に戻す途中で失敗したとき（aggregate.py --write-packs）：印を残して、復旧で続ける

    def __enter__(self):
        self.bname = _backup_name(self.store, self.kind)
        try:
            with open(C.lock_path(self.store), "x", encoding="utf-8") as f:   # あれば失敗する
                f.write(self.bname)
        except FileExistsError:
            C.assert_unlocked(self.store)   # StoreLocked（--recover を案内する）
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None and (self.keep_lock or not _ROLLBACK):
            return False   # 元に戻せなかったとき・テストで「強制終了」を作るとき：印と作業の記録を残したまま止める
        lock = C.lock_path(self.store)
        if os.path.exists(lock):
            os.remove(lock)
        return False

    def commit(self, contents):
        """contents：{名前: 新しい中身のバイト列}。すべて置き換えるか、すべて元に戻す。写しのフォルダを返す"""
        self.bdir = commit(self.store, contents, self.bname)
        return self.bdir

    def replace_one(self, name, data):
        """ファイル1つだけを置き換える（写しのフォルダ・作業の記録は作らない）。
        1つのファイルの置き換え（os.replace）は、それだけで「全部か何もなしか」になるので写しは要らない。
        置き換えた後の確かめで中身が違ったときは、記憶の中に持っている元の中身に戻す"""
        replace_one(self.store, name, data)


def replace_one(store, name, data):
    if name not in TXN_FILES:
        raise C.StoreError(f"{name} は書いてよいファイルではありません")
    target = path_of(store, name)
    old = None
    if os.path.exists(target):
        with open(target, "rb") as f:
            old = f.read()
    tmp = target + ".new"
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        _fsync_write(tmp, data)
        _replace(tmp, target)
        if C.sha256_file(target) != _sha(data):
            raise C.StoreError(f"{name} が予定の中身になっていません")
    except BaseException as e:
        if not _ROLLBACK:
            raise
        if os.path.exists(target) and C.sha256_file(target) != (_sha(old) if old is not None else None):
            if old is None:
                os.remove(target)
            else:
                _fsync_write(tmp, old)
                os.replace(tmp, target)
        if os.path.exists(tmp):
            os.remove(tmp)
        if isinstance(e, PermissionError):
            raise _busy(e) from e
        raise


def _busy(e):
    name = os.path.basename(getattr(e, "filename2", None) or getattr(e, "filename", "") or "")
    return FileBusy(f"{name} を書き換えられませんでした。Excel などのアプリでファイルを開いていないか確かめ、"
                    "閉じてからもう一度実行してください（変更はすべて元に戻しました）")


def commit(store, contents, bname):
    """印を持っている人だけが呼ぶ。失敗したら元に戻して、誤りをそのまま上げる（Excel などで開いていたら FileBusy）"""
    for name in contents:
        if name not in TXN_FILES:
            raise C.StoreError(f"{name} は書いてよいファイルではありません")
    bdir = os.path.join(store, "backup", bname)
    manifest = None
    try:
        os.makedirs(bdir)
        files = []
        for name, data in contents.items():
            target = path_of(store, name)
            existed = os.path.exists(target)
            before = C.sha256_file(target) if existed else ""
            os.makedirs(os.path.dirname(target), exist_ok=True)
            _fsync_write(target + ".new", data)
            if existed:
                copy = path_of(bdir, name)
                os.makedirs(os.path.dirname(copy), exist_ok=True)
                shutil.copyfile(target, copy)
                if C.sha256_file(copy) != before:
                    raise C.StoreError(f"{name} の写しが元と違います")
            files.append({"name": name, "existed": existed, "before": before, "after": _sha(data)})
        manifest = {"state": "準備済み", "files": files}
        _write_manifest(bdir, manifest)
        manifest["state"] = "置き換え中"
        _write_manifest(bdir, manifest)
        for f in files:
            _replace(path_of(store, f["name"]) + ".new", path_of(store, f["name"]))
        for f in files:
            if C.sha256_file(path_of(store, f["name"])) != f["after"]:
                raise C.StoreError(f"{f['name']} が予定の中身になっていません")
        manifest["state"] = "完了"
        _write_manifest(bdir, manifest)
        return bdir
    except BaseException as e:
        if not _ROLLBACK:
            raise
        if manifest and manifest["state"] == "置き換え中":
            _restore(store, bdir, manifest)
        for name in contents:
            p = path_of(store, name) + ".new"
            if os.path.exists(p):
                os.remove(p)
        if isinstance(e, PermissionError):
            raise _busy(e) from e
        raise


def _check_manifest(manifest):
    """作業の記録の形と中身を、1つも戻す前に確かめる。だめなら StoreError（何もしない）"""
    if not isinstance(manifest, dict) or manifest.get("state") not in STATES or \
            not isinstance(manifest.get("files"), list):
        raise C.StoreError("作業の記録（manifest.json）の形が正しくありません。何もしていません。手で確かめてください")
    for f in manifest["files"]:
        if not isinstance(f, dict) or not {"name", "existed", "before", "after"} <= set(f):
            raise C.StoreError("作業の記録（manifest.json）の形が正しくありません。何もしていません。手で確かめてください")
        name = f["name"]
        if not isinstance(name, str) or name not in TXN_FILES:
            raise C.StoreError(f"作業の記録に、戻してよくないファイル名があります：{name!r}。何もしていません")


def _restore(store, bdir, manifest):
    """作業の記録にある対象ファイルだけを、写しから元に戻す（保存先の中だけ）"""
    _check_manifest(manifest)
    problems = []
    for f in manifest["files"]:
        name = f["name"]
        target = path_of(store, name)
        if f["existed"]:
            if os.path.exists(target) and C.sha256_file(target) == f["before"]:
                pass   # 置き換える前のまま（置き換えに失敗したファイルなど）：触らない
            else:
                tmp = target + ".recover"
                shutil.copyfile(path_of(bdir, name), tmp)
                os.replace(tmp, target)
                if C.sha256_file(target) != f["before"]:
                    problems.append(name)
        elif os.path.exists(target):
            os.remove(target)   # 処理の前にはなかったファイル：作られた物を片付けて「ない」に戻す
        if os.path.exists(target + ".new"):
            os.remove(target + ".new")
    manifest["state"] = "戻した"
    _write_manifest(bdir, manifest)
    if problems:
        raise C.StoreError("元に戻したのに中身が合いません：" + "、".join(problems))


def recover(store=C.STORE_DIR):
    """印が残っているときに、作業の記録を見て元に戻す。何回動かしても同じ結果になる"""
    lock = C.lock_path(store)
    if not os.path.exists(lock):
        return "復旧の必要はありません（承認・取得の途中の印はありません）"
    with open(lock, encoding="utf-8") as fh:
        bname = fh.read().strip()
    backup_root = os.path.normcase(os.path.abspath(os.path.join(store, "backup")))
    bdir = os.path.abspath(os.path.join(store, "backup", bname))
    if not bname or os.path.basename(bname) != bname or not os.path.normcase(bdir).startswith(backup_root + os.sep):
        raise C.StoreError(f"途中の印の中身が正しくありません：{bname!r}。何もしていません。手で確かめてください")
    mpath = os.path.join(bdir, "manifest.json")
    if not os.path.exists(mpath):
        # 作業の記録を書く前に止まった：どのファイルもまだ置き換えていない
        for name in TXN_FILES:
            p = path_of(store, name) + ".new"
            if os.path.exists(p):
                os.remove(p)
        if "-packs" in bname:
            raise C.StoreError("地域パックの書き込み（aggregate.py --write-packs）の準備中に止まっています。何もしていません。"
                               "python tools/crowd/aggregate.py --recover-packs --packs-dir <パックのフォルダ> "
                               "--store <保存先> で片付けてください")
        os.remove(lock)
        if "-aggregate" in bname:
            # 集計（aggregate.py。地域パックは書かない）は保存先のデータを書き換えない。build/ だけを作り直す途中だった
            return ("集計（aggregate.py）の途中で止まっていました。保存先のデータは変わっていません。"
                    "build/ の集計結果は、古い物と新しい物が混ざっている可能性があるので、"
                    "python tools/crowd/aggregate.py をもう一度実行して作り直してください")
        if "-fetch" in bname:
            # 取得の記録1行だけを書く処理（写しを作らない）も、ここに来る。1つのファイルの置き換えは途中の形を残さない
            return ("置き換えの前（または取得の記録1行だけを足す途中）に止まっていました。"
                    "staging は変わっていません。fetch_log.csv は、足す前か足した後のどちらかの形で、壊れていません")
        return "置き換えの前に止まっていました。ファイルは変わっていません"
    try:
        with open(mpath, encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (ValueError, UnicodeDecodeError):
        raise C.StoreError("作業の記録（manifest.json）が読めません。何もしていません。手で確かめてください")
    if isinstance(manifest, dict) and manifest.get("kind") == "packs":
        # 地域パック（保存先の外）の書き込み（aggregate.py --write-packs）の途中：ここでは戻さない
        raise C.StoreError("地域パックの書き込み（aggregate.py --write-packs）の途中で止まっています。何もしていません。"
                           "python tools/crowd/aggregate.py --recover-packs --packs-dir <パックのフォルダ> "
                           "--store <保存先> で戻してください")
    _check_manifest(manifest)
    if manifest["state"] == "完了":
        os.remove(lock)
        return "最後まで終わっていました。印だけを片付けました"
    if manifest["state"] == "戻した":
        os.remove(lock)
        return "すでに元に戻してありました。印だけを片付けました"
    _restore(store, bdir, manifest)
    os.remove(lock)
    return f"元に戻しました（写し：{os.path.relpath(bdir, store)}）"
