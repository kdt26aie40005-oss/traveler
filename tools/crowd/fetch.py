# 1・2 取得と記録（設計書第4版④）：手元のファイルを受け取り、手を加えずに raw/ に保存して fetch_log.csv に記録する
#
# 使い方（作業フォルダで）：
#   python tools/crowd/fetch.py <情報源のid> --file <ファイル> [--store <保存先>] [--by <名前>]
#
# 段階3aの決まり：
#   - ネットには接続しない（この処理にはネットにつなぐ部分がない）。API の情報源でも、保存したファイルを渡す
#   - 取り込みを止める情報源：sources.csv にない／status が active でない／利用条件を確かめた日がない／
#     license_status が confirmed でない／API の情報源で api_status が available でない／読み方（adapter）がない
#     → fetch_log.csv に result=refused と理由を残す（元のファイルは保存しない）
#   - 模擬の情報源（mock-）は -mock の保存先だけ、本物の情報源は -mock 以外だけ。合わなければ何も書かずに止める
#   - 前と同じファイル（sha256 が同じ）は result=duplicate（保存もその先の処理もしない）
#   - 承認の途中の印（.apply.lock）があれば何もしない
import argparse
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import adapters  # noqa: E402

LOG = "fetch_log.csv"


def next_fetch_id(log_rows, t):
    prefix = "F" + t.strftime("%Y%m%d") + "-"
    n = C.next_number([r["fetch_id"] for r in log_rows], prefix)
    return f"{prefix}{n:03d}"


def fetch(source_id, file, store=C.STORE_DIR, crowd_dir=C.CROWD_DIR, by=""):
    """取得を1回行い、fetch_log.csv に足した行（辞書）を返す。保存先の決まりに合わないときは StoreError"""
    C.assert_store_ready(store)
    why = C.check_store_for_source(store, source_id)
    if why:
        raise C.StoreError(why)
    sources = C.load_sources(crowd_dir)
    src = sources.get(source_id)
    log_path = C.store_file(store, LOG)
    log_rows = C.read_store_csv(log_path, C.STORE_COLUMNS[LOG])
    t = C.now()
    fid = next_fetch_id(log_rows, t)
    row = {"fetch_id": fid, "source_id": source_id, "fetched_at": t.isoformat(),
           "method": "mock" if C.is_mock_source(source_id) else "manual",
           "url": (src or {}).get("url", ""), "by": by}

    problem = C.fetch_problem(src, store)
    parser = adapters.parser_for(source_id)
    if not problem and parser is None:
        problem = "この情報源の読み方（adapter）がまだありません（段階3aは模擬の情報源だけです）"
    if not problem and not os.path.isfile(file):
        problem = f"ファイルがありません：{file}"
    if problem:
        row.update(result="refused", note=problem)
        C.append_rows(log_path, C.STORE_COLUMNS[LOG], [row])
        return row

    sha = C.sha256_file(file)
    row.update(sha256=sha, bytes=str(os.path.getsize(file)), parser=parser)
    same = [r for r in log_rows if r["source_id"] == source_id and r["sha256"] == sha and r["result"] == "ok"]
    if same:
        row.update(result="duplicate", note=f"前回（{same[-1]['fetch_id']}）と同じファイルです。その先の処理はしません")
        C.append_rows(log_path, C.STORE_COLUMNS[LOG], [row])
        return row

    rel_dir = os.path.join("raw", source_id, fid)
    raw_dir = os.path.join(store, rel_dir)
    if os.path.exists(raw_dir):
        raise C.StoreError(f"{rel_dir} がすでにあります。上書きしないために止めます")
    os.makedirs(raw_dir)
    dst = os.path.join(raw_dir, os.path.basename(file))
    shutil.copyfile(file, dst)   # 手を加えずにそのまま
    row["raw_path"] = os.path.join(rel_dir, os.path.basename(file)).replace("\\", "/")
    try:
        recs = adapters.get(parser).parse(dst)
        row["rows_region"] = str(sum(1 for r in recs if r["record"] == "obs" and r["region_id"]))
        row["rows_spot"] = str(len(recs) - int(row["rows_region"]))
        row["result"] = "ok"
    except adapters.AdapterError as e:
        row.update(result="error", note=str(e))
    C.append_rows(log_path, C.STORE_COLUMNS[LOG], [row])
    return row


def main(argv=None):
    ap = argparse.ArgumentParser(description="手元のファイルを取り込み、raw/ に保存して記録する（ネットには接続しない）")
    ap.add_argument("source_id")
    ap.add_argument("--file", required=True, help="取り込むファイル")
    ap.add_argument("--store", default=C.STORE_DIR, help="保存先（指定しなければ private-data/crowd）")
    ap.add_argument("--by", default="", help="作業した人")
    ap.add_argument("--crowd-dir", default=C.CROWD_DIR, help=argparse.SUPPRESS)   # テスト用
    a = ap.parse_args(argv)
    try:
        row = fetch(a.source_id, a.file, store=a.store, crowd_dir=a.crowd_dir, by=a.by)
    except C.StoreError as e:
        print(f"止めました（何も書いていません）：{e}")
        return 1
    print(f"{row['fetch_id']}：{row['result']}{'（' + row['note'] + '）' if row.get('note') else ''}")
    if row["result"] == "ok":
        print(f"  次に：python tools/crowd/normalize.py {row['fetch_id']} --store {a.store}")
    return 0 if row["result"] in ("ok", "duplicate") else 1


if __name__ == "__main__":
    sys.exit(main())
