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
#   - 承認の途中の印（.apply.lock）があれば何もしない
#   - 書く順番：staging/ → fetch_log.csv。間で止まったときは、staging に記録のない取得の行が残る
#     （check.py が no_fetch_log の印を付ける。次の取得の id は重ならない）
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import adapters  # noqa: E402
import match as M  # noqa: E402
import normalize  # noqa: E402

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
    保存先の決まりに合わないときは StoreError（何も書かない）"""
    C.assert_store_ready(store)
    why = C.check_store_for_source(store, source_id)
    if why:
        raise C.StoreError(why)
    C.clean_tmp(store)
    sources = C.load_sources(crowd_dir)
    src = sources.get(source_id)
    log_path = C.store_file(store, LOG)
    log_rows = C.read_store_csv(log_path, C.STORE_COLUMNS[LOG])
    t = C.now()
    fid = next_fetch_id(used_fetch_ids(store, log_rows), t)
    row = {"fetch_id": fid, "source_id": source_id, "fetched_at": t.isoformat(),
           "method": "mock" if C.is_mock_source(source_id) else "manual",
           "url": (src or {}).get("url", ""), "raw_path": "", "by": by}

    def log(**kw):
        row.update(kw)
        C.append_rows(log_path, C.STORE_COLUMNS[LOG], [row])
        return row

    problem = C.fetch_problem(src, store)
    parser = adapters.parser_for(source_id)
    if not problem and parser is None:
        problem = "この情報源の読み方（adapter）がまだありません（段階3aは模擬の情報源だけです）"
    if not problem and not os.path.isfile(file):
        problem = "指定したファイルがありません"
    if problem:
        return log(result="refused", note=problem)

    sha = C.sha256_file(file)
    row.update(sha256=sha, bytes=str(os.path.getsize(file)), parser=parser)
    same = [r for r in log_rows if r["source_id"] == source_id and r["sha256"] == sha and r["result"] == "ok"]
    if same:
        return log(result="duplicate", note=f"前回（{same[-1]['fetch_id']}）と同じファイルです。その先の処理はしません")

    try:
        recs = adapters.get(parser).parse(file)   # 受け取ったファイルを直接読む（写さない）
    except adapters.AdapterError as e:
        return log(result="error", note=str(e))
    try:
        plan = normalize.build(fid, src, recs, store, crowd_dir, packs_dir)
    except C.StoreError:
        raise
    except Exception as e:   # 思わぬ誤り：staging には何も書いていない。元の値が入りうるので、誤りの種類だけを残す
        log(result="error", note=f"形をそろえる途中で止まりました（{e.__class__.__name__}）。staging には何も書いていません")
        raise
    finally:
        del recs   # 読んだ行（投稿者・位置などを含む）は、ここで手放す
    counts = normalize.write(store, plan)
    log(result="ok", rows_spot=str(counts["spot"] + counts["discovery"]), rows_region=str(counts["region"]),
        rows_unmatched=str(counts["unmatched"]))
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
        print(f"止めました（何も書いていません）：{e}")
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
