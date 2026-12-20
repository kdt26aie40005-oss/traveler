# 4 結び付け（設計書第4版③④）：取り込んだ行を、今あるスポット（spotKey）と結ぶ
#
# 結び方の順番：
#   混雑の統計・口コミ・公式：id（spotKey）→ 別名表（crowd/aliases.csv）→ 名前と位置（候補が1つで match_radius_m 以内）
#   写真：元のファイルに位置（lat・lng）があるときだけ、一番近いスポット（match_radius_m 以内）。
#         位置がない・位置で結べないときは、id → 別名表 → 名前（候補が1つのときだけ）
#   どれでも決まらなければ unmatched（保留）。新しいスポットは作らず、地域パックも別名表も書き換えない。
#   位置（緯度・経度）は、この照合の中で使うだけで、どのファイルにも書かない。
#
# 使い方（一覧を作り直すだけ）：
#   python tools/crowd/match.py --store <保存先>   … 結べていない行の一覧 unmatched.csv を作り直す
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402


class Context:
    def __init__(self, crowd_dir=C.CROWD_DIR, packs_dir=C.PACKS_DIR):
        self.packs = C.Packs(packs_dir)
        _, self.aliases = C.read_csv(os.path.join(crowd_dir, "aliases.csv"))
        _, regions = C.read_csv(os.path.join(crowd_dir, "regions.csv"))
        self.region_ids = {r["region_id"] for r in regions}
        self.params = C.load_params(crowd_dir)
        self.radius = self.params["match_radius_m"]
        self.spots = [(f"{pid}/{sid}", s) for pid, p in self.packs.packs.items() for sid, s in p["spots"].items()]


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def match_target(ctx, source_id, target_id="", name="", lat="", lng="", photo=False):
    """(spot_key, match, match_score) を返す。結べなければ ("", "unmatched", "")。別名表で ignore なら ("", "ignored", "")"""
    la, ln = _num(lat), _num(lng)
    has_pos = la is not None and ln is not None

    def by_position():
        best = None
        for key, s in ctx.spots:
            d = C.distance_m(la, ln, s["lat"], s["lng"])
            if best is None or d < best[0]:
                best = (d, key)
        if best and best[0] <= ctx.radius:
            return best[1], "geo", f"{max(0.5, 1 - best[0] / ctx.radius / 2):.2f}"
        return None

    if photo and has_pos:
        hit = by_position()
        if hit:
            return hit
    if target_id and C.looks_like_spot_key(target_id) and ctx.packs.check_spot_key(target_id) is None:
        return target_id, "id", "1.0"
    if name:
        for a in ctx.aliases:
            if a["source_id"] == source_id and a["raw_name"] == name:
                if a["spot_key"] == "ignore":
                    return "", "ignored", ""
                if ctx.packs.check_spot_key(a["spot_key"]) is None:
                    return a["spot_key"], "alias", "1.0"
        cands = [(key, s) for key, s in ctx.spots if s.get("name") == name]
        if len(cands) == 1:   # 同じ名前が2つ以上あるときは、自動では結ばない
            key, s = cands[0]
            if has_pos:
                if C.distance_m(la, ln, s["lat"], s["lng"]) <= ctx.radius:
                    return key, "name_geo", "0.9"
            elif photo:
                return key, "name", "0.7"
    return "", "unmatched", ""


def open_rows(store):
    """まだ判断が終わっていない行：staging にあって本体にない行と、本体で pending・hold の行。{file: [行]}"""
    out = {}
    for name in C.OBS_FILES:
        cols = C.STORE_COLUMNS[name]
        main = C.read_store_csv(C.store_file(store, name), cols)
        in_main = {r["obs_id"] for r in main}
        st = [r for r in C.read_store_csv(C.staging_file(store, name), cols) if r["obs_id"] not in in_main]
        out[name] = st + [r for r in main if r["status"] in ("pending", "hold")]
    return out


def write_unmatched(store):
    rows = []
    for name, rs in open_rows(store).items():
        for r in rs:
            if r.get("match") == "unmatched":
                note = r.get("note", "")
                raw = note.split("対象名：", 1)[1].split("；", 1)[0] if "対象名：" in note else ""
                rows.append({"obs_id": r["obs_id"], "file": name, "source_id": r["source_id"], "raw_name": raw,
                             "data_domain": r.get("data_domain", "crowd"), "metric": r["metric"], "value": r["value"],
                             "note": note})
    C.write_generated(C.store_file(store, "unmatched.csv"), C.UNMATCHED_COLUMNS, rows)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="結べていない行の一覧（unmatched.csv）を作り直す")
    ap.add_argument("--store", default=C.STORE_DIR)
    a = ap.parse_args(argv)
    try:
        C.assert_store_ready(a.store)
        rows = write_unmatched(a.store)
    except C.StoreError as e:
        print(f"止めました：{e}")
        return 1
    print(f"結べていない行：{len(rows)}件（{C.store_file(a.store, 'unmatched.csv')}）")
    print("対応が分かったら crowd/aliases.csv に書くか、確認の表で rematch:<spotKey> と書いてください")
    return 0


if __name__ == "__main__":
    sys.exit(main())
