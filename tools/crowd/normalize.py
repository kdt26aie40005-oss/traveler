# 3 形をそろえる（設計書第4版④・⑤の6）：取得したファイルを情報源ごとの読み方で読み、
# 決まった形の行にして、結び付け（match.py）をしてから staging/ に足す（承認前。status は pending か hold）
#
# 使い方（作業フォルダで）：
#   python tools/crowd/normalize.py <取得のid> [--store <保存先>]
#
# 決まり：
#   - staging/ は後ろに足すだけ。同じ取得を2回処理しようとしたら止める
#   - 値・単位が読めない行は捨てずに hold。取れなかった項目は行を作らない（0 にしない）
#   - 行を作らなかった理由は staging/skipped.csv に残す
#   - 口コミの本文は、どこにも保存しない（読み方の段階で捨てている）
#   - 本文を分析した指標（crowd_mention_rate など）は、本文の分析が認められた情報源だけ
#     （sources.csv の license_status=confirmed で、terms_note に「本文の分析：可」）。模擬の情報源は集計済みの値を受け取るだけ。
#     分析した件数が review_min_text（params.csv）より少なければ行を作らない
#   - 写真は外部の id で重複を除き、スポットごとに枚数・投稿者の人数を数える。投稿者の id はハッシュ（h:）にする
#   - 位置（緯度・経度）は結び付けにだけ使い、どのファイルにも書かない
import argparse
import hashlib
import os
import sys
from collections import OrderedDict
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import adapters  # noqa: E402
import match as M  # noqa: E402

TEST_SALT = "mock-salt-for-tests"   # 模擬の情報源だけに使う固定の値（本物の秘密の文字列ではない）


def hash_salt(store, source_id):
    """投稿者の id をハッシュにするときに混ぜる文字列。
    段階3aは模擬の情報源だけなので、テスト用の固定の値だけを使う。
    本物の情報源の文字列の置き場所は、段階3bで開発者が決める（それまでは止める）"""
    if C.is_mock_source(source_id):
        return TEST_SALT
    raise C.StoreError("本物の情報源の写真は、段階3aでは取り込めません（投稿者の id を隠す文字列の置き場所が未定）")


def author_hash(salt, author):
    return "h:" + hashlib.sha256((salt + "|" + author).encode("utf-8")).hexdigest()[:16]


def _date(s):
    try:
        return datetime.fromisoformat(s).date() if s else None
    except ValueError:
        return None


def normalize(fetch_id, store=C.STORE_DIR, crowd_dir=C.CROWD_DIR, packs_dir=C.PACKS_DIR):
    """1回の取得を処理する。{"spot": n, "region": n, "discovery": n, "details": n, "skipped": n, "unmatched": n} を返す"""
    C.assert_store_ready(store)
    log = C.read_store_csv(C.store_file(store, "fetch_log.csv"), C.STORE_COLUMNS["fetch_log.csv"])
    frow = next((r for r in log if r["fetch_id"] == fetch_id), None)
    if not frow:
        raise C.StoreError(f"取得の記録に {fetch_id} がありません")
    if frow["result"] != "ok":
        raise C.StoreError(f"{fetch_id} は result={frow['result']} なので処理しません")
    sid = frow["source_id"]
    why = C.check_store_for_source(store, sid)
    if why:
        raise C.StoreError(why)
    src = C.load_sources(crowd_dir).get(sid)
    problem = C.fetch_problem(src, store)
    if problem:
        raise C.StoreError(f"情報源 {sid} は今取り込めません：{problem}")

    # すでに処理した取得なら止める（staging は後ろに足すだけなので、2回足すと重複になる）
    existing = {}
    for name in C.BODY_FILES:
        cols = C.STORE_COLUMNS[name]
        existing[name] = C.read_store_csv(C.staging_file(store, name), cols) + \
            C.read_store_csv(C.store_file(store, name), cols)
    skipped_old = C.read_store_csv(C.staging_file(store, "skipped.csv"), C.STAGING_EXTRA["skipped.csv"])
    obs_names = C.OBS_FILES
    if any(r.get("fetch_id") == fetch_id for n in obs_names for r in existing[n]) or \
            any(r["fetch_id"] == fetch_id for r in skipped_old):
        raise C.StoreError(f"{fetch_id} はもう処理しています")

    adapter = adapters.get(frow["parser"])
    if adapter is None:
        raise C.StoreError(f"読み方 {frow['parser']} がありません")
    raw = os.path.join(store, frow["raw_path"])
    recs = adapter.parse(raw)
    ctx = M.Context(crowd_dir, packs_dir)
    p = ctx.params
    now = C.now()

    all_ids = [r["obs_id"] for n in obs_names for r in existing[n]]
    counters = {"O-": C.next_number(all_ids, "O-"), "G-": C.next_number(all_ids, "G-"),
                "D-": C.next_number(all_ids, "D-")}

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
            skip(rec, f"record「{kind}」は読み方にありません")
            continue
        dom = rec["data_domain"]
        if not C.row_domain_ok(src["data_domain"], dom):
            skip(rec, f"data_domain「{dom}」が情報源の「{src['data_domain']}」と合いません")
            continue
        metric = rec["metric"]
        if metric not in C.METRICS.get(dom, {}):
            skip(rec, f"metric「{metric}」は {dom} の指標にありません")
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

    # ---- 写真：重複を除いて、スポットごとに数える ----
    if photos:
        if not C.row_domain_ok(src["data_domain"], "photo"):
            for rec in photos:
                skip(rec, f"写真は情報源の data_domain「{src['data_domain']}」と合いません")
            photos = []
    if photos:
        salt = hash_salt(store, sid)
        sources = C.load_sources(crowd_dir)
        fam = src.get("family") or sid
        same_family = {s for s, r in sources.items() if (r.get("family") or s) == fam}
        seen_ext = set()
        obs_source = {r["obs_id"]: r["source_id"] for n in obs_names for r in existing[n]}
        for d in existing["discovery_source_details.csv"]:
            if obs_source.get(d["obs_id"]) in same_family:
                seen_ext.add(d["external_id"])
        groups = OrderedDict()
        for rec in photos:
            ext = rec["external_id"]
            if not ext:
                skip(rec, "写真の external_id がありません")
                continue
            if ext in seen_ext:
                skip(rec, f"写真 {ext} はもう取り込んでいます（重複）")
                continue
            seen_ext.add(ext)
            key, how, score = M.match_target(ctx, sid, rec["target_id"], rec["target_name"], rec["lat"], rec["lng"],
                                             photo=True)
            lic_ok = bool(rec["license"])
            label = "" if key else (rec["target_name"] or rec["target_id"] or ("位置が遠い" if rec["lat"] else "位置なし"))
            gk = (key, how, lic_ok, label)
            groups.setdefault(gk, []).append((rec, score))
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
            authors = {author_hash(salt, r["author"]) for r in items if r["author"]}
            values = [("photo_count", len(items), "枚")]
            if key:
                values += [("contributor_count", len(authors), "人"),
                           ("photo_recent_count", sum(1 for d in dates if d >= recent_from), "枚")]
            first_id = None
            for metric, v, unit in values:
                oid = new_id("D-")
                first_id = first_id or oid
                out["discovery_obs.csv"].append(dict(base, obs_id=oid, metric=metric, value=str(v), unit=unit,
                                                     status=status, note="；".join(note)))
            for r in items:
                out["discovery_source_details.csv"].append({
                    "obs_id": first_id, "external_id": r["external_id"],
                    "author_id": author_hash(salt, r["author"]) if r["author"] else "",
                    "source_url": r["source_url"], "license": r["license"], "published_at": r["published_at"],
                    "raw_reference": f"{frow['raw_path']}#{r['_line']}"})

    for name in C.BODY_FILES:
        C.append_rows(C.staging_file(store, name), C.STORE_COLUMNS[name], out[name])
    C.append_rows(C.staging_file(store, "skipped.csv"), C.STAGING_EXTRA["skipped.csv"], skipped)
    unmatched = M.write_unmatched(store)
    return {"spot": len(out["spot_obs.csv"]), "region": len(out["region_obs.csv"]),
            "discovery": len(out["discovery_obs.csv"]), "details": len(out["discovery_source_details.csv"]),
            "skipped": len(skipped), "unmatched": len(unmatched)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="取得したファイルを決まった形にし、結び付けて staging/ に足す")
    ap.add_argument("fetch_id")
    ap.add_argument("--store", default=C.STORE_DIR)
    ap.add_argument("--crowd-dir", default=C.CROWD_DIR, help=argparse.SUPPRESS)   # テスト用
    ap.add_argument("--packs-dir", default=C.PACKS_DIR, help=argparse.SUPPRESS)   # テスト用
    a = ap.parse_args(argv)
    try:
        n = normalize(a.fetch_id, store=a.store, crowd_dir=a.crowd_dir, packs_dir=a.packs_dir)
    except (C.StoreError, adapters.AdapterError) as e:
        print(f"止めました（何も書いていません）：{e}")
        return 1
    print(f"{a.fetch_id}：スポット {n['spot']}行・地域 {n['region']}行・写真／口コミ／公式 {n['discovery']}行"
          f"（写真の参照 {n['details']}件）・作らなかった行 {n['skipped']}・結べていない行（全体）{n['unmatched']}")
    print(f"  次に：python tools/crowd/check.py --store {a.store}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
