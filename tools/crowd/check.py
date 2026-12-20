# 5・6 確認（設計書第4版④）：まだ判断していない行に、重複・改訂・鮮度・大きな変化・利用条件などの印を付ける
#
# 使い方（作業フォルダで）：
#   python tools/crowd/check.py [--store <保存先>]
#
# 結果は staging/check_flags.csv（作り直す出力。人は書き込まない）と unmatched.csv に書く。行そのものは変えない。
# 印：
#   duplicate:<id>    同じ「情報源・対象・指標・期間」で、値も同じ行がある（重複）
#   revision:<id>     同じ「情報源・対象・指標・期間」で、値が違う行がある（改訂。確認の表に新旧を並べる）
#   no_fetch_log      取得の記録（fetch_log.csv の result=ok）がない取得の行。取得は1つの処理になったので、
#                     手で CSV を書き換えたときなどにだけ起きる。承認・結び直しはできない（review.py が止める）
#   per_fetch         写真の枚数・投稿者の人数など、その取得の中だけで数えた値（別の取得と足し合わせない）
#   old_reject        期間の終わりが stale_reject_years より前（却下の候補）
#   old               期間の終わりが stale_flag_years より前（重みを下げる候補）
#   big_change        前の期間から change_flag_ratio を超えて変わった
#   source_not_usable 情報源が今は取り込めない状態（paused・利用条件が未確認など）
#   unmatched         スポットに結べていない
#   reference_only    参考用の指標（混雑の判定・外部穴場スコアには使わない）
#   hold              値・単位・利用条件が読めないので保留になっている
# 写真の id は保存しないので（2026-12-20 の方針）、取得をまたいだ写真の重複は確かめられない。
# 承認の途中の印（.apply.lock）があれば何もしない（読み書きしない）。
import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import match as M  # noqa: E402


def target_of(name, r):
    return r.get("region_id") if name == "region_obs.csv" else r.get("spot_key")


def ref_date(r):
    for c in ("period_end", "published_at", "observed_at"):
        v = r.get(c, "")
        if v:
            try:
                return datetime.fromisoformat(v).date()
            except ValueError:
                pass
    return None


def run(store=C.STORE_DIR, crowd_dir=C.CROWD_DIR):
    C.assert_store_ready(store)
    p = C.load_params(crowd_dir)
    sources = C.load_sources(crowd_dir)
    today = C.now().date()
    open_rows = M.open_rows(store)
    # 比べる相手：staging と本体のすべて（同じ id は1つに）
    everything = {}
    for name in C.OBS_FILES:
        cols = C.STORE_COLUMNS[name]
        rows = {}
        for r in C.read_store_csv(C.staging_file(store, name), cols) + C.read_store_csv(C.store_file(store, name), cols):
            rows[r["obs_id"]] = r   # 本体の行（後に読む）で上書き：今の状態を使う
        everything[name] = list(rows.values())
    logged = {r["fetch_id"] for r in C.read_store_csv(C.store_file(store, "fetch_log.csv"),
                                                      C.STORE_COLUMNS["fetch_log.csv"]) if r["result"] == "ok"}

    def num(s):
        try:
            return float(s)
        except (TypeError, ValueError):
            return None

    def order(oid):
        return C.next_number([oid], oid[:2]) if oid[:2] in ("O-", "G-", "D-") else 0

    flags = []
    for name, rows in open_rows.items():
        for r in rows:
            oid = r["obs_id"]

            def flag(f, detail=""):
                flags.append({"obs_id": oid, "flag": f, "detail": detail})

            key = (r["source_id"], target_of(name, r), r["metric"], r["period_start"], r["period_end"])
            for o in everything[name]:
                if o["obs_id"] == oid or order(o["obs_id"]) > order(oid):
                    continue
                if (o["source_id"], target_of(name, o), o["metric"], o["period_start"], o["period_end"]) == key \
                        and key[1]:
                    if o["value"] == r["value"]:
                        flag(f"duplicate:{o['obs_id']}", "同じ値の行があります")
                    else:
                        flag(f"revision:{o['obs_id']}", f"前の値 {o['value']} → 新しい値 {r['value']}")
            # 前の期間との比較
            prev = [o for o in everything[name] if o["obs_id"] != oid and o["source_id"] == r["source_id"]
                    and target_of(name, o) == target_of(name, r) and o["metric"] == r["metric"]
                    and o["period_end"] and r["period_start"] and o["period_end"] < r["period_start"]]
            if prev:
                o = max(prev, key=lambda x: x["period_end"])
                a, b = num(o["value"]), num(r["value"])
                if a and b is not None and abs(b - a) / abs(a) > p["change_flag_ratio"]:
                    flag("big_change", f"前の期間（{o['period_start']}〜{o['period_end']}）{o['value']} → {r['value']}")
            d = ref_date(r)
            if d:
                age = (today - d).days / 365.25
                if age > p["stale_reject_years"]:
                    flag("old_reject", f"{d.isoformat()}（{int(p['stale_reject_years'])}年より前）")
                elif age > p["stale_flag_years"]:
                    flag("old", f"{d.isoformat()}（{int(p['stale_flag_years'])}年より前）")
            problem = C.fetch_problem(sources.get(r["source_id"]), store)
            if problem:
                flag("source_not_usable", problem)
            if r.get("match") == "unmatched":
                flag("unmatched", r.get("note", ""))
            if r["metric"] in C.REFERENCE_ONLY_METRICS:
                flag("reference_only", "混雑の判定・外部穴場スコアには使いません")
            if r["status"] == "hold":
                flag("hold", r.get("note", ""))
            if r["fetch_id"] not in logged:
                flag("no_fetch_log", f"取得 {r['fetch_id']} の記録（result=ok）がありません（手で書き足した行の可能性。"
                                     "承認・結び直しはできません）")
            if name == "discovery_obs.csv" and r["metric"] in ("photo_count", "contributor_count", "photo_recent_count"):
                flag("per_fetch", "その取得の中だけで数えた値です（別の取得と足し合わせない）")
    C.write_generated(C.staging_file(store, "check_flags.csv"), C.STAGING_EXTRA["check_flags.csv"], flags)
    M.write_unmatched(store)
    return flags


def load_flags(store):
    rows = C.read_store_csv(C.staging_file(store, "check_flags.csv"), C.STAGING_EXTRA["check_flags.csv"])
    out = {}
    for r in rows:
        out.setdefault(r["obs_id"], []).append(r)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="まだ判断していない行に、重複・鮮度などの印を付ける")
    ap.add_argument("--store", default=C.STORE_DIR)
    ap.add_argument("--crowd-dir", default=C.CROWD_DIR, help=argparse.SUPPRESS)   # テスト用
    a = ap.parse_args(argv)
    try:
        flags = run(a.store, a.crowd_dir)
    except C.StoreError as e:
        print(f"止めました：{e}")
        return 1
    kinds = {}
    for f in flags:
        k = f["flag"].split(":", 1)[0]
        kinds[k] = kinds.get(k, 0) + 1
    print("確認の印：" + ("、".join(f"{k} {v}件" for k, v in sorted(kinds.items())) or "なし"))
    print(f"  次に：python tools/crowd/review.py --make --store {a.store}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
