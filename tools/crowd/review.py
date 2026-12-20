# 7・8 管理者の確認と承認（設計書第4版④）
#
# 使い方（作業フォルダで）：
#   python tools/crowd/review.py --make  [--store <保存先>]            … 確認用の表を新しく作る（Excel で開ける）
#   python tools/crowd/review.py --apply <表> [--store <保存先>] [--by <名前>]   … 表の decision を反映する
#   python tools/crowd/review.py --recover [--store <保存先>]           … 途中で止まった承認を元に戻す
#
# 確認用の表の decision 列に書く言葉：approve（承認）／reject（却下）／hold（保留）／rematch:<spotKey>（結び直し）
# 空欄の行は何もしない。
#
# 今あるデータの守り方（2026-12-20 承認の計画）：
#   - 本体（spot_obs・region_obs・discovery_obs・discovery_source_details）を書くのは --apply だけ
#   - 変えてよい列：承認・却下・保留は status だけ。結び直しは spot_key・match・match_score だけ
#   - ほかの行・列は1文字も変えない（書いた後に確かめ、違えば元に戻す）。行は消さない
#   - reviews.csv（承認の記録）も同じ処理の中で後ろに足す
#   - 変えるファイルはすべて、書き換える前に backup/<日時>/ に写し、作業の記録（manifest.json）を残す
#   - 全部の置き換えが成功しなければ、すべてのファイルを写しから戻す（一部だけ変わった状態を残さない）
#   - 処理のあいだ（表を読む前から）は .apply.lock を置き、ほかのスクリプト（fetch・check・match・sources_status・
#     init_store・review --make・validate の取り込みデータの点検）は止まる
#   - 電源が切れたなどで .apply.lock が残ったら、--recover が作業の記録にある対象ファイルだけを、
#     保存先の中だけで元に戻す（取得 fetch.py の途中で止まったときも同じ。仕組みは txn.py）
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import check as K  # noqa: E402
import match as M  # noqa: E402
import txn as T  # noqa: E402

SHEET_COLUMNS = ["target_type", "target_id", "source_id", "target", "data_domain", "metric", "value", "unit",
                 "period_start", "period_end", "match", "match_score", "status_now", "flags", "suggest", "reference",
                 "source_url", "note", "decision", "reason"]
REVIEWS = T.REVIEWS
DECISIONS = {"approve": "approved", "reject": "rejected", "hold": "hold"}


class ReviewError(Exception):
    pass


# ---------------------------------------------------------------- 確認用の表を作る
def make(store=C.STORE_DIR, crowd_dir=C.CROWD_DIR):
    C.assert_store_ready(store)
    K.run(store, crowd_dir)            # 印を今の状態に作り直してから並べる
    flags = K.load_flags(store)
    sources = C.load_sources(crowd_dir)
    rows = []
    for name, rs in M.open_rows(store).items():
        for r in rs:
            fl = flags.get(r["obs_id"], [])
            names = [f["flag"] for f in fl]
            suggest = ""
            if any(n.startswith(("no_fetch_log", "old_reject", "duplicate")) for n in names):
                suggest = "reject"
            elif any(n.startswith(("unmatched", "source_not_usable", "hold")) for n in names):
                suggest = "hold"
            rows.append({
                "target_type": name[:-4], "target_id": r["obs_id"], "source_id": r["source_id"],
                "target": K.target_of(name, r), "data_domain": r.get("data_domain", "crowd"),
                "metric": r["metric"], "value": r["value"], "unit": r["unit"],
                "period_start": r["period_start"], "period_end": r["period_end"],
                "match": r.get("match", ""), "match_score": r.get("match_score", ""), "status_now": r["status"],
                "flags": " ".join(f["flag"] + (f"（{f['detail']}）" if f["detail"] else "") for f in fl),
                "suggest": suggest, "reference": "参考（計算に使わない）" if r["metric"] in C.REFERENCE_ONLY_METRICS else "",
                "source_url": sources.get(r["source_id"], {}).get("url", ""), "note": r.get("note", ""),
                "decision": "", "reason": ""})
    os.makedirs(os.path.join(store, "review_sheets"), exist_ok=True)
    day = C.now().strftime("%Y%m%d")
    for n in range(1, 1000):
        path = os.path.join(store, "review_sheets", f"review_{day}-{n:02d}.csv")
        try:
            with open(path, "x", encoding="utf-8-sig", newline="") as f:   # 同じ名前があれば番号を進める（今ある表は開かない）
                f.write(C.csv_text(SHEET_COLUMNS, rows))
            return path, len(rows)
        except FileExistsError:
            continue
    raise C.StoreError("確認用の表の名前が作れません")


# ---------------------------------------------------------------- 表を反映する（準備）
def _plan(sheet, store, crowd_dir, packs_dir, by):
    """表を読み、新しい中身 {ファイル名: 行のリスト} と、変える行の情報を作る。誤りが1つでもあれば ReviewError"""
    try:
        header, srows = C.read_csv(sheet)
    except UnicodeDecodeError:
        raise ReviewError("確認用の表の文字コードが UTF-8 ではありません。Excel では「CSV UTF-8（コンマ区切り）」で保存してください")
    if header != SHEET_COLUMNS:
        raise ReviewError("確認用の表の列が違います（review.py --make で作った表を使ってください）")
    packs = C.Packs(packs_dir)
    sources = C.load_sources(crowd_dir)
    main = {n: C.read_store_csv(C.store_file(store, n), C.STORE_COLUMNS[n]) for n in C.BODY_FILES}
    staging = {n: C.read_store_csv(C.staging_file(store, n), C.STORE_COLUMNS[n]) for n in C.BODY_FILES}
    reviews = C.read_store_csv(C.store_file(store, REVIEWS), C.STORE_COLUMNS[REVIEWS])
    # 取得の記録（result=ok）がある取得。記録のない取得の行は、承認・結び直しをさせない（却下・保留だけ）
    logged = {r["fetch_id"] for r in C.read_store_csv(C.store_file(store, T.LOG), C.STORE_COLUMNS[T.LOG])
              if r["result"] == "ok"}
    for n in main:
        main[n] = [{k: v for k, v in r.items() if not k.startswith("_")} for r in main[n]]
    new = {n: [dict(r) for r in main[n]] for n in main}
    changes = {n: {} for n in C.BODY_FILES}   # obs_id → 変えてよい列
    added_reviews, errors, seen = [], [], set()
    now = C.now().isoformat()
    rid = C.next_number([r["review_id"] for r in reviews], "V-")

    for s in srows:
        dec = s["decision"].strip()
        if not dec:
            continue
        line, name, oid = s["_line"], s["target_type"] + ".csv", s["target_id"]
        if name not in C.OBS_FILES:
            errors.append(f"{line}行目：target_type「{s['target_type']}」は使えません")
            continue
        if (name, oid) in seen:
            errors.append(f"{line}行目：{oid} が表の中で2回出てきます")
            continue
        seen.add((name, oid))
        if dec not in DECISIONS and not dec.startswith("rematch:"):
            errors.append(f"{line}行目：decision「{dec}」は使えません（approve／reject／hold／rematch:<spotKey>）")
            continue
        in_main = next((r for r in new[name] if r["obs_id"] == oid), None)
        st_row = next((r for r in staging[name] if r["obs_id"] == oid), None)
        cur = in_main or (st_row and {k: v for k, v in st_row.items() if not k.startswith("_")})
        if not cur:
            errors.append(f"{line}行目：{oid} が見つかりません")
            continue
        sid = cur["source_id"]
        why = C.check_store_for_source(store, sid)
        if why:
            errors.append(f"{line}行目：{why}")
            continue
        if (dec == "approve" or dec.startswith("rematch:")) and cur.get("fetch_id") not in logged:
            errors.append(f"{line}行目：{oid} は取得の記録（fetch_log.csv）がない取得の行なので、"
                          "承認・結び直しはできません（reject か hold にしてください）")
            continue
        before = cur["status"]
        row = dict(cur)
        allowed = set()
        if dec.startswith("rematch:"):
            key = dec.split(":", 1)[1].strip()
            if name == "region_obs.csv":
                errors.append(f"{line}行目：地域の行は rematch できません")
                continue
            w = packs.check_spot_key(key)
            if w:
                errors.append(f"{line}行目：rematch の spotKey「{key}」：{w}")
                continue
            action, after = "rematch", key
            before = cur.get("spot_key", "")
            row.update(spot_key=key, match="manual", match_score="1.0")
            allowed = {"spot_key", "match", "match_score"}
            target_type = "match"
        else:
            st = DECISIONS[dec]
            if st == cur["status"]:
                errors.append(f"{line}行目：{oid} はもう {st} です")
                continue
            if st == "approved":
                if cur.get("match") in ("unmatched", "ignored") or (name != "region_obs.csv" and not cur.get("spot_key")):
                    errors.append(f"{line}行目：{oid} はスポットに結べていないので承認できません（先に rematch）")
                    continue
                problem = C.fetch_problem(sources.get(sid), store)
                if problem:
                    errors.append(f"{line}行目：情報源 {sid} は今使えないので承認できません（{problem}）")
                    continue
            action, after = dec, st
            row["status"] = st
            allowed = {"status"}
            target_type = name[:-4]
        if in_main:
            for i, r in enumerate(new[name]):
                if r["obs_id"] == oid:
                    new[name][i] = row
            changes[name][oid] = allowed
        else:
            new[name].append(row)   # staging の行を本体の後ろに足す（staging からは消さない）
            if name == "discovery_obs.csv":
                # 写真の参照（写真1枚ごとにライセンスと公開日）。写真の id は保存しないので、obs_id ごとにまとめて写す
                if not any(d["obs_id"] == oid for d in new["discovery_source_details.csv"]):
                    for d in staging["discovery_source_details.csv"]:
                        if d["obs_id"] == oid:
                            new["discovery_source_details.csv"].append(
                                {k: v for k, v in d.items() if not k.startswith("_")})
        added_reviews.append({"review_id": f"V-{rid:06d}", "target_type": target_type, "target_id": oid,
                              "action": action, "before": before, "after": after, "reason": s["reason"],
                              "by": by, "at": now})
        rid += 1
    if errors:
        raise ReviewError("表に誤りがあるので、何も変えていません：\n  " + "\n  ".join(errors))
    if not added_reviews:
        raise ReviewError("decision が書かれた行がありません。何も変えていません")
    new_reviews = [{k: v for k, v in r.items() if not k.startswith("_")} for r in reviews] + added_reviews
    return main, new, changes, reviews, new_reviews, added_reviews


def check_preserved(name, old_rows, new_rows, changes):
    """今ある行が、決めた行の決めた列以外は変わっておらず、並び順も同じで、新しい行は後ろに足されただけか"""
    cols = C.STORE_COLUMNS[name]
    if len(new_rows) < len(old_rows):
        return f"{name}：行が減っています"
    for i, (o, n) in enumerate(zip(old_rows, new_rows)):
        key = o.get("obs_id", o.get("review_id"))
        if n.get("obs_id", n.get("review_id")) != key or (name == "discovery_source_details.csv"
                                                            and n["external_id"] != o["external_id"]):
            return f"{name}：{i + 2}行目の並びが変わっています"
        ok_cols = changes.get(key, set()) if name in C.OBS_FILES else set()
        for c in cols:
            if c not in ok_cols and (o.get(c, "") != n.get(c, "")):
                return f"{name}：{key} の {c} が変わっています（変えてよい列ではありません）"
    return None


# ---------------------------------------------------------------- 1つの処理として書き換える（txn.py）
def _file_bytes(path, name, rows):
    """行のリストを、元のファイルと同じ書き方（BOM のありなし）でバイト列にする"""
    bom = True
    if os.path.exists(path):
        with open(path, "rb") as f:
            bom = f.read(3) == b"\xef\xbb\xbf"
    text = C.csv_text(C.STORE_COLUMNS[name], rows)
    return (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")


def commit(store, contents):
    """前の形の呼び方（テストなどから）。印を置いて1つの処理として書き換え、印を外す"""
    with T.Held(store, "apply") as t:
        return t.commit(contents)


recover = T.recover

def apply(sheet, store=C.STORE_DIR, crowd_dir=C.CROWD_DIR, packs_dir=C.PACKS_DIR, by=""):
    C.assert_store_ready(store)
    with T.Held(store, "apply") as t:   # 表を読む前に印を置く（読んでいるあいだに取得が割り込まないように）
        return _apply(t, sheet, store, crowd_dir, packs_dir, by)


def _apply(t, sheet, store, crowd_dir, packs_dir, by):
    main, new, changes, reviews, new_reviews, added = _plan(sheet, store, crowd_dir, packs_dir, by)
    # 保存しない列（2026-12-20 の方針）に値がある行は、本体にも写し（backup）にも入れない
    for name, cols in C.NEVER_STORE.items():
        for r in new.get(name, []):
            filled = [c for c in cols if r.get(c)]
            if filled:
                raise ReviewError(f"{name} に保存しない列（{'・'.join(filled)}）の値がある行があります。"
                                  "何も変えていません（validate.py --obs-dir で確かめてください）")
    for name in C.BODY_FILES:
        w = check_preserved(name, main[name], new[name], changes[name])
        if w:
            raise ReviewError(w)
    old_rev = [{k: v for k, v in r.items() if not k.startswith("_")} for r in reviews]
    w = check_preserved(REVIEWS, old_rev, new_reviews, {})
    if w:
        raise ReviewError(w)
    contents = {}
    for name in C.BODY_FILES:
        if new[name] != main[name]:
            contents[name] = _file_bytes(C.store_file(store, name), name, new[name])
    contents[REVIEWS] = _file_bytes(C.store_file(store, REVIEWS), REVIEWS, new_reviews)
    bdir = t.commit(contents)
    return added, bdir


def main(argv=None):
    ap = argparse.ArgumentParser(description="管理者の確認と承認")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--make", action="store_true", help="確認用の表を作る")
    g.add_argument("--apply", metavar="表", help="確認用の表の decision を反映する")
    g.add_argument("--recover", action="store_true", help="途中で止まった承認を元に戻す")
    ap.add_argument("--store", default=C.STORE_DIR)
    ap.add_argument("--by", default="", help="承認した人")
    ap.add_argument("--crowd-dir", default=C.CROWD_DIR, help=argparse.SUPPRESS)   # テスト用
    ap.add_argument("--packs-dir", default=C.PACKS_DIR, help=argparse.SUPPRESS)   # テスト用
    a = ap.parse_args(argv)
    try:
        if a.make:
            path, n = make(a.store, a.crowd_dir)
            print(f"確認用の表：{path}（{n}行）")
            print("Excel で開き、decision 列に approve／reject／hold／rematch:<spotKey> を書いて、CSV のまま保存してください")
        elif a.apply:
            added, bdir = apply(a.apply, a.store, a.crowd_dir, a.packs_dir, a.by)
            print(f"反映しました：{len(added)}件（写し：{bdir}）")
        else:
            print(recover(a.store))
    except (C.StoreError, ReviewError) as e:
        print(f"止めました：{e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
