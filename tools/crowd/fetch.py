# 1〜3 取得・記録・形をそろえる（設計書第4版④。2026-12-20 の方針で一続きの処理にした）
#
# 手元のファイルを読み、記憶の中のまま形をそろえて結び付け、staging/ に足し、fetch_log.csv に記録する。
# **原本（受け取ったファイル）は保存先に写さない。** raw/ フォルダも作らない。
#
# 使い方（作業フォルダで）：
#   python tools/crowd/fetch.py <情報源のid> --file <ファイル> [--store <保存先>] [--by <名前>]
#
# 決まり：
#   - ネットには接続しない（この処理にはネットにつなぐ部分がない）
#   - 取り込みを止める情報源：sources.csv にない／status が active でない／利用条件を確かめた日がない／
#     license_status が confirmed でない／API の情報源で api_status が available でない／読み方（adapter）がない
#     → fetch_log.csv に result=refused と理由を残す
#   - 模擬の情報源（mock-）は -mock の保存先だけ、本物の情報源は -mock 以外だけ。合わなければ何も書かずに止める
#   - 前と同じファイル（ファイル全体の sha256 が同じ）は result=duplicate（その先の処理はしない）。
#     sha256 は中身を戻せない値なので、二重取り込みを防ぐために記録に残す
#   - 受け取ったファイル（保存先の外）は、消さず、書き換えない。要らなくなったら利用者が消す
#   - 最初に、前に強制終了して残った一時ファイル（保存先の tmp/）を消す
#   - 処理の最初に印（.apply.lock）を置き、終わったら外す。印がすでにあれば何もしない（同時に2つ動かせない）
#   - staging の各ファイルと fetch_log.csv は、承認と同じ仕組み（txn.py）で1つの処理として書き換える。
#     途中で失敗したら全部元に戻る。強制終了で印が残ったら review.py --recover で戻す
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import adapters  # noqa: E402
import match as M  # noqa: E402
import normalize  # noqa: E402
import txn as T  # noqa: E402

LOG = "fetch_log.csv"


def used_fetch_ids(store, log_rows):
    """今までに使った取得の id（記録の行と、staging に残っている行の両方）"""
    ids = [r["fetch_id"] for r in log_rows]
    for name in C.OBS_FILES:
        ids += [r["fetch_id"] for r in C.read_store_csv(C.staging_file(store, name), C.STORE_COLUMNS[name])]
    ids += [r["fetch_id"] for r in C.read_store_csv(C.staging_file(store, "skipped.csv"), C.STAGING_EXTRA["skipped.csv"])]
    return ids


def next_fetch_id(ids, t):
    prefix = "F" + t.strftime("%Y%m%d") + "-"
    return f"{prefix}{C.next_number(ids, prefix):03d}"


def fetch(source_id, file, store=C.STORE_DIR, crowd_dir=C.CROWD_DIR, packs_dir=C.PACKS_DIR, by=""):
    """取得を1回行い、fetch_log.csv に足した行（辞書。ok のときは "counts" に足した行の数）を返す。
    保存先の決まりに合わないときは StoreError（何も書かない）。
    処理のあいだは印（.apply.lock）を置き、staging と fetch_log は1つの処理（txn.py）で書き換える"""
    C.assert_store_ready(store)
    why = C.check_store_for_source(store, source_id)
    if why:
        raise C.StoreError(why)
    with T.Held(store, "fetch") as t:
        return _fetch(t, source_id, file, store, crowd_dir, packs_dir, by)


def _fetch(t, source_id, file, store, crowd_dir, packs_dir, by):
    C.clean_tmp(store)
    sources = C.load_sources(crowd_dir)
    src = sources.get(source_id)
    log_path = C.store_file(store, LOG)
    log_rows = C.read_store_csv(log_path, C.STORE_COLUMNS[LOG])
    now = C.now()
    fid = next_fetch_id(used_fetch_ids(store, log_rows), now)
    row = {"fetch_id": fid, "source_id": source_id, "fetched_at": now.isoformat(),
           "method": "mock" if C.is_mock_source(source_id) else "manual",
           "url": (src or {}).get("url", ""), "raw_path": "", "by": by}

    def log_only(**kw):
        """記録の1行だけを書く（断った・重複・エラー）。ファイル1つだけなので写し（backup）は作らない"""
        row.update(kw)
        t.replace_one(LOG, C.appended_bytes(log_path, C.STORE_COLUMNS[LOG], [row]))
        return row

    problem = C.fetch_problem(src, store)
    parser = adapters.parser_for(source_id)
    if not problem and parser is None:
        problem = "この情報源の読み方（adapter）がまだありません（段階3aは模擬の情報源だけです）"
    if not problem and not os.path.isfile(file):
        problem = "指定したファイルがありません"
    if problem:
        return log_only(result="refused", note=problem)

    sha = C.sha256_file(file)
    row.update(sha256=sha, bytes=str(os.path.getsize(file)), parser=parser)
    same = [r for r in log_rows if r["source_id"] == source_id and r["sha256"] == sha and r["result"] == "ok"]
    if same:
        return log_only(result="duplicate", note=f"前回（{same[-1]['fetch_id']}）と同じファイルです。その先の処理はしません")

    try:
        recs = adapters.get(parser).parse(file)   # 受け取ったファイルを直接読む（写さない）
    except adapters.AdapterError as e:
        return log_only(result="error", note=str(e))
    try:
        plan = normalize.build(fid, src, recs, store, crowd_dir, packs_dir)
        contents, counts = normalize.prepare(store, plan)
    except C.StoreError:
        raise
    except Exception as e:   # 思わぬ誤り：staging には何も書いていない。元の値が入りうるので、誤りの種類だけを残す
        log_only(result="error", note=f"形をそろえる途中で止まりました（{e.__class__.__name__}）。staging には何も書いていません")
        raise
    finally:
        del recs   # 読んだ行（投稿者・位置などを含む）は、ここで手放す
    # 行数の列（docs/crowd-import.md）：スポットの統計と、写真・口コミ・公式を分けて数える
    row.update(result="ok", rows_spot=str(counts["spot"]), rows_region=str(counts["region"]),
               rows_unmatched=str(counts["unmatched_spot"]), rows_discovery=str(counts["discovery"]),
               rows_unmatched_discovery=str(counts["unmatched_discovery"]))
    contents[LOG] = C.appended_bytes(log_path, C.STORE_COLUMNS[LOG], [row])
    t.commit(contents)   # staging の各ファイルと fetch_log を、全部置き換えるか、全部元に戻す
    M.write_unmatched(store)
    row["counts"] = counts
    return row

def main(argv=None):
    ap = argparse.ArgumentParser(description="手元のファイルを読み、形をそろえて staging/ に足す（原本は保存しない。ネットには接続しない）")
    ap.add_argument("source_id")
    ap.add_argument("--file", required=True, help="取り込むファイル（保存先には写さない）")
    ap.add_argument("--store", default=C.STORE_DIR, help="保存先（指定しなければ private-data/crowd）")
    ap.add_argument("--by", default="", help="作業した人")
    ap.add_argument("--crowd-dir", default=C.CROWD_DIR, help=argparse.SUPPRESS)   # テスト用
    ap.add_argument("--packs-dir", default=C.PACKS_DIR, help=argparse.SUPPRESS)   # テスト用
    a = ap.parse_args(argv)
    try:
        row = fetch(a.source_id, a.file, store=a.store, crowd_dir=a.crowd_dir, packs_dir=a.packs_dir, by=a.by)
    except C.StoreError as e:
        print(f"止めました（ファイルは変わっていません）：{e}")
        return 1
    print(f"{row['fetch_id']}：{row['result']}{'（' + row['note'] + '）' if row.get('note') else ''}")
    if row["result"] == "ok":
        n = row["counts"]
        print(f"  スポット {n['spot']}行・地域 {n['region']}行・写真／口コミ／公式 {n['discovery']}行"
              f"・作らなかった行 {n['skipped']}・結べていない行 {n['unmatched']}")
        print(f"  次に：python tools/crowd/check.py --store {a.store}")
    if row["result"] in ("ok", "duplicate", "error"):
        print(f"  受け取ったファイル（{os.path.basename(a.file)}）は保存先に写していません。"
              "要らなくなったら、ご自分で消してください（スクリプトは消しません）")
    return 0 if row["result"] in ("ok", "duplicate") else 1


if __name__ == "__main__":
    sys.exit(main())
