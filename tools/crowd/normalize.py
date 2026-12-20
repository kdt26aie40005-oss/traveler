# 3 形をそろえる（設計書第4版④・⑤の6）：読み方（adapter）で読んだ行を決まった形の行にして、
# 結び付け（match.py）をしてから staging/ に足す（承認前。status は pending か hold）
#
# 2026-12-20 の方針で、取得（fetch.py）と一続きの処理にした。fetch.py が読んだ行を、記憶の中のまま build() に渡す。
# 原本を保存しないので、このスクリプトを後から単独で動かす手順はない。
#
# 決まり：
#   - staging/ は後ろに足すだけ
#   - 値・単位が読めない行は捨てずに hold。取れなかった項目は行を作らない（0 にしない）
#   - 行を作らなかった理由は staging/skipped.csv に残す（元の行番号と理由だけ。元の中身は書かない）
#   - 口コミの本文は読まない（読み方の段階で捨てている）
#   - 本文を分析した指標（crowd_mention_rate など）は、本文の分析が認められた情報源だけ
#     （sources.csv の license_status=confirmed で、terms_note に「本文の分析：可」）。模擬の情報源は集計済みの値を受け取るだけ。
#     分析した件数が review_min_text（params.csv）より少なければ行を作らない
#   - 写真は、この取得の中だけで写真の id による重複を除き、スポットごとに枚数・投稿者の人数を数える。
#     写真の id・投稿者・位置・写真ごとの URL は、記憶の中で数えるのに使うだけで、どのファイルにも書かない
#     （discovery_source_details.csv には、写真1枚ごとにライセンスと公開日だけを書く）
#   - contributor_count（投稿者の人数）と photo_count は「その取得の中での数」。別の取得の数と足し合わせると、
#     同じ人・同じ写真を2回数えることがある
#   - 取得単位の数（PER_FETCH_METRICS）は、集計済みの値の行（record=obs）からは受け付けない（skipped.csv に理由）
import os
import sys
from collections import OrderedDict
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import match as M  # noqa: E402

# その取得の中だけで重複を除いた数（取得をまたいだ重複は除けない。写真の id・投稿者を保存しないため）
PER_FETCH_METRICS = ("photo_count", "contributor_count", "photo_recent_count")


def _date(s):
    try:
        return datetime.fromisoformat(s).date() if s else None
    except ValueError:
        return None


def existing_obs_ids(store):
    ids = []
    for name in C.OBS_FILES:
        cols = C.STORE_COLUMNS[name]
        ids += [r["obs_id"] for r in C.read_store_csv(C.staging_file(store, name), cols)]
        ids += [r["obs_id"] for r in C.read_store_csv(C.store_file(store, name), cols)]
    return ids


def build(fetch_id, src, recs, store=C.STORE_DIR, crowd_dir=C.CROWD_DIR, packs_dir=C.PACKS_DIR):
    """読んだ行（記憶の中）から、staging に足す行を作る。ファイルには何も書かない。
    {"rows": {ファイル名: [行]}, "skipped": [行]} を返す"""
    sid = src["source_id"]
    ctx = M.Context(crowd_dir, packs_dir)
    p = ctx.params
    now = C.now()
    all_ids = existing_obs_ids(store)
    counters = {pre: C.next_number(all_ids, pre) for pre in ("O-", "G-", "D-")}

    def new_id(prefix):
        i = counters[prefix]
        counters[prefix] += 1
        return f"{prefix}{i:06d}"

    out = {n: [] for n in C.BODY_FILES}
    skipped = []

    def skip(rec, reason):
        skipped.append({"fetch_id": fetch_id, "line": str(rec["_line"]), "reason": reason})

    photos = []
    for rec in recs:
        kind = rec["record"]
        if kind == "photo":
            photos.append(rec)
            continue
        if kind != "obs":
            skip(rec, "record の種類が読み方にありません")
            continue
        dom = rec["data_domain"]
        if not C.row_domain_ok(src["data_domain"], dom):
            skip(rec, f"data_domain「{dom}」が情報源の「{src['data_domain']}」と合いません")
            continue
        metric = rec["metric"]
        if metric not in C.METRICS.get(dom, {}):
            skip(rec, f"metric「{metric}」は {dom} の指標にありません")
            continue
        if metric in PER_FETCH_METRICS:
            # 取得単位の数は、写真1枚ずつの行（record=photo）から重複を除いて数える物だけ。
            # 集計済みの数を受け付けると、同じ取得の写真の組と足したときに同じ写真を2回数えることがある
            skip(rec, f"{metric} は取得単位の数です。写真1枚ずつの行（record=photo）からだけ数えます"
                      "（集計済みの数 record=obs は受け付けません）")
            continue
        note = []
        if metric in C.TEXT_ANALYSIS_METRICS:
            if not C.text_analysis_allowed(src):
                skip(rec, f"{metric} は本文の分析の指標です。この情報源は本文の分析が認められていません"
                          f"（sources.csv の license_status=confirmed と terms_note の「{C.TEXT_OK_PHRASE}」が要ります）")
                continue
            try:
                n_an = int(rec["analyzed_count"])
            except ValueError:
                n_an = 0
            if n_an < p["review_min_text"]:
                skip(rec, f"{metric}：分析した口コミが {n_an} 件で、{int(p['review_min_text'])} 件より少ないので作りません（欠損）")
                continue
            note.append(f"analyzed={n_an}")
        status = "pending"
        try:
            float(rec["value"])
        except ValueError:
            status = "hold"
            note.append("値が読めない")
        if rec["unit"] != C.METRICS[dom][metric]:
            status = "hold"
            note.append(f"単位が読めない（{rec['unit'] or '空'}）")
        if metric in C.REFERENCE_ONLY_METRICS:
            note.append("参考（計算に使わない）")
        common_cols = {"fetch_id": fetch_id, "source_id": sid, "metric": metric, "value": rec["value"],
                       "unit": rec["unit"], "period_start": rec["period_start"], "period_end": rec["period_end"],
                       "published_at": rec["published_at"]}
        if rec["region_id"]:
            if rec["region_id"] not in ctx.region_ids:
                skip(rec, f"region_id「{rec['region_id']}」が regions.csv にありません")
                continue
            out["region_obs.csv"].append(dict(common_cols, obs_id=new_id("G-"), region_id=rec["region_id"],
                                              data_domain=dom, day_type=rec["day_type"] or "all",
                                              is_event=rec["is_event"] or "0", status=status, note="；".join(note)))
            continue
        key, how, score = M.match_target(ctx, sid, rec["target_id"], rec["target_name"], rec["lat"], rec["lng"])
        if how == "unmatched":
            note.insert(0, f"対象名：{rec['target_name'] or rec['target_id'] or '（なし）'}")
        if how == "ignored":
            status = "rejected"
            note.append("別名表で ignore（使わない）")
        if dom == "crowd":
            out["spot_obs.csv"].append(dict(common_cols, obs_id=new_id("O-"), spot_key=key, match=how,
                                            match_score=score, day_type=rec["day_type"] or "all",
                                            time_band=rec["time_band"] or "all", is_event=rec["is_event"] or "0",
                                            status=status, note="；".join(note)))
        else:
            out["discovery_obs.csv"].append(dict(common_cols, obs_id=new_id("D-"), spot_key=key, data_domain=dom,
                                                 observed_at=now.date().isoformat(), match=how, match_score=score,
                                                 status=status, note="；".join(note)))

    # ---- 写真：この取得の中で重複を除いて、スポットごとに数える（写真の id・投稿者・位置は書かない）----
    if photos and not C.row_domain_ok(src["data_domain"], "photo"):
        for rec in photos:
            skip(rec, f"写真は情報源の data_domain「{src['data_domain']}」と合いません")
        photos = []
    if photos:
        seen_ext = set()
        groups = OrderedDict()
        for rec in photos:
            ext = rec["external_id"]
            if not ext:
                skip(rec, "写真の id がないので、重複を確かめられません")
                continue
            if ext in seen_ext:
                skip(rec, "この取得の中で同じ写真が重複しています")
                continue
            seen_ext.add(ext)
            key, how, score = M.match_target(ctx, sid, rec["target_id"], rec["target_name"], rec["lat"], rec["lng"],
                                             photo=True)
            lic_ok = bool(rec["license"])
            label = "" if key else (rec["target_name"] or rec["target_id"] or ("位置が遠い" if rec["lat"] else "位置なし"))
            groups.setdefault((key, how, lic_ok, label), []).append((rec, score))
        recent_from = C.add_months(now.date(), -12 * int(p["stale_reject_years"]))
        for (key, how, lic_ok, label), pairs in groups.items():
            items = [r for r, _ in pairs]
            scores = [float(s) for _, s in pairs if s]
            score = f"{min(scores):.2f}" if scores else ""   # まとめた写真のうち、一番確かさが低い値
            dates = [d for d in (_date(r["published_at"]) for r in items) if d]
            base = {"fetch_id": fetch_id, "source_id": sid, "spot_key": key, "data_domain": "photo",
                    "period_start": min(dates).isoformat() if dates else "",
                    "period_end": max(dates).isoformat() if dates else "",
                    "published_at": "", "observed_at": now.date().isoformat(), "match": how, "match_score": score}
            status, note = "pending", []
            if how == "unmatched":
                note.append(f"対象名：{label}")
            if how == "ignored":
                status = "rejected"
                note.append("別名表で ignore（使わない）")
            if not lic_ok:
                status = "hold" if status == "pending" else status
                note.append("利用条件（ライセンス）が不明な写真")
            # 投稿者の人数：記憶の中の集合で数えるだけ（名前も id もハッシュも残さない）
            contributors = len({r["author"] for r in items if r["author"]})
            values = [("photo_count", len(items), "枚")]
            if key:
                values += [("contributor_count", contributors, "人"),
                           ("photo_recent_count", sum(1 for d in dates if d >= recent_from), "枚")]
            first_id = None
            for metric, v, unit in values:
                oid = new_id("D-")
                first_id = first_id or oid
                row_note = note + (["取得単位の数（別の取得と足し合わせない）"] if metric in PER_FETCH_METRICS else [])
                out["discovery_obs.csv"].append(dict(base, obs_id=oid, metric=metric, value=str(v), unit=unit,
                                                     status=status, note="；".join(row_note)))
            for r in items:
                # 利用条件の確認に要るライセンスと公開日だけ。保存しない列（C.NEVER_STORE）は空欄
                out["discovery_source_details.csv"].append({
                    "obs_id": first_id, "external_id": "", "author_id": "", "source_url": "",
                    "license": r["license"], "published_at": r["published_at"], "raw_reference": ""})
    return {"rows": out, "skipped": skipped}


def prepare(store, plan):
    """build() の結果を staging/ の各ファイルの後ろに足した「新しい中身」を作る（ファイルには書かない）。
    書き込みは fetch.py が、fetch_log と合わせて1つの処理（txn.py）で行う。
    ({名前: 新しい中身のバイト列}, 足した数) を返す"""
    out = plan["rows"]
    # 先にすべてのファイルを確かめる（保存しない列に値があれば、何も作らずに止める）
    for name in C.BODY_FILES:
        for col in C.NEVER_STORE.get(name, ()):
            if any(r.get(col) for r in out[name]):
                raise C.StoreError(f"{name} の {col} は保存しない列です。何も書かずに止めます")
    contents = {}
    for name in C.BODY_FILES:
        if out[name]:
            contents["staging/" + name] = C.appended_bytes(C.staging_file(store, name), C.STORE_COLUMNS[name], out[name])
    if plan["skipped"]:
        contents["staging/skipped.csv"] = C.appended_bytes(C.staging_file(store, "skipped.csv"),
                                                           C.STAGING_EXTRA["skipped.csv"], plan["skipped"])
    counts = {"spot": len(out["spot_obs.csv"]), "region": len(out["region_obs.csv"]),
              "discovery": len(out["discovery_obs.csv"]), "details": len(out["discovery_source_details.csv"]),
              "skipped": len(plan["skipped"]),
              "unmatched_spot": sum(1 for r in out["spot_obs.csv"] if r.get("match") == "unmatched"),
              "unmatched_discovery": sum(1 for r in out["discovery_obs.csv"] if r.get("match") == "unmatched")}
    counts["unmatched"] = counts["unmatched_spot"] + counts["unmatched_discovery"]
    return contents, counts

if __name__ == "__main__":
    print("形をそろえる処理は、取得（fetch.py）と一続きになりました（原本を保存しないため）。")
    print("  python tools/crowd/fetch.py <情報源のid> --file <ファイル> --store <保存先>")
    sys.exit(1)
