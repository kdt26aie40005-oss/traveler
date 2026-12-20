# 情報源ごとの状態の一覧（段階3a）：sources.csv と fetch_log.csv から作る。sources.csv には何も書き足さない
#
# 使い方（作業フォルダで）：
#   python tools/crowd/sources_status.py [--store <保存先>]
#
# 出力：build/sources_status.csv（作り直す出力）と画面の表。
#   can_fetch：今取り込めるか（yes／no）。no のときは why_not に理由
#   last_fetched_at・last_result・last_note：最後に取り込もうとした日時・結果（ok／duplicate／refused／error）・理由やエラー
# 承認の途中の印（.apply.lock）があれば何もしない。
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import adapters  # noqa: E402


def status_rows(store=C.STORE_DIR, crowd_dir=C.CROWD_DIR):
    C.assert_store_ready(store)
    sources = C.load_sources(crowd_dir)
    log = C.read_store_csv(C.store_file(store, "fetch_log.csv"), C.STORE_COLUMNS["fetch_log.csv"])
    rows = []
    for sid, s in sources.items():
        why = C.fetch_problem(s, store) or C.check_store_for_source(store, sid)
        if not why and adapters.parser_for(sid) is None:
            why = "読み方（adapter）がまだありません"
        mine = [r for r in log if r["source_id"] == sid]
        last = mine[-1] if mine else {}
        rows.append({"source_id": sid, "name": s["name"], "data_domain": s["data_domain"], "status": s["status"],
                     "license_status": s["license_status"], "api_status": s["api_status"],
                     "terms_checked_at": s["terms_checked_at"], "can_fetch": "no" if why else "yes",
                     "why_not": why or "", "last_fetched_at": last.get("fetched_at", ""),
                     "last_result": last.get("result", ""), "last_note": last.get("note", ""),
                     "fetch_count": str(len(mine))})
    C.write_generated(C.store_file(store, os.path.join("build", "sources_status.csv")), C.STATUS_COLUMNS, rows)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="情報源ごとの状態の一覧を作る")
    ap.add_argument("--store", default=C.STORE_DIR)
    ap.add_argument("--crowd-dir", default=C.CROWD_DIR, help=argparse.SUPPRESS)   # テスト用
    a = ap.parse_args(argv)
    try:
        rows = status_rows(a.store, a.crowd_dir)
    except C.StoreError as e:
        print(f"止めました：{e}")
        return 1
    for r in rows:
        print(f"{r['source_id']}（{r['data_domain']}）：取り込み {'できる' if r['can_fetch'] == 'yes' else 'できない'}"
              f"{'（' + r['why_not'] + '）' if r['why_not'] else ''}／最後：{r['last_result'] or 'なし'} {r['last_fetched_at']}")
    print(f"一覧：{C.store_file(a.store, os.path.join('build', 'sources_status.csv'))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
