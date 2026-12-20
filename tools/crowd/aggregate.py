# 9 集計（段階4a・4b。設計書第4版④の9・⑤・⑥。2026-12-21 決定の範囲）
#
# 使い方（作業フォルダで）：
#   python tools/crowd/aggregate.py [--store <保存先>]
#       … 承認済みの外部情報とアンケートの回答を集計し、開発用の集計結果を <保存先>/build/ に作り直す（地域パックは書かない）
#   python tools/crowd/aggregate.py --store <保存先> --packs-dir <模擬パックのフォルダ> --write-packs
#       … 上に加えて、地域パックに judgeMode・crowdMeta・judge・crowd・comfort を書く
#         （段階4bでも模擬パックだけ。本物の data/packs/ は断る）
#   python tools/crowd/aggregate.py --recover-packs --packs-dir <パックのフォルダ> [--store <保存先>]
#       … --write-packs が途中で止まったときに、地域パックを写しから元に戻す。
#         確かめられないとき（写し・初めの記録がない、フォルダが違う、中身が合わない）は、何もせず印を残して止まる
#
# 作る物（どれも作り直す開発用の出力。人は書き込まない。GitHub に上げない private-data の中）：
#   build/spot_summary.json      スポット単位の集計（地域の数字は読まない）
#   build/region_summary.json    地域単位の集計（スポット単位の値は、数としてだけ使う）
#   build/aggregate_spots.csv・aggregate_regions.csv・aggregate_excluded.csv   Excel で確かめるための一覧
#
# 決まり：
#   - 集計に使うのは、本体（承認済みの行がある所）の status=approved の行だけ。staging は読まない
#   - 次の行は集計に入れず、理由を aggregate_excluded.csv に残す：
#       取得の記録（fetch_log.csv の result=ok）がない行（no_fetch_log）／スポット・地域に結べていない行／
#       今のパックにないスポット／値・単位が読めない行／情報源が表にない・rejected・利用条件を確かめた日がない・
#       利用条件が確認済みでない行／本文の分析が今は認められていない情報源の、本文を分析した指標／
#       保存先の種類と合わない情報源（模擬と本物）
#     paused は新しい取得を止めた状態。過去の承認済みの行を使えるかは、今の sources.csv の利用条件で決める
#     （terms_checked_at があり、license_status=confirmed。本文を分析した指標は terms_note に「本文の分析：可」も要る）
#   - 投稿者の人数は正確な人数として扱わない（下限。lowerBound・upperBound・組ごとの値 parts を載せる）
#   - 情報源ごと・指標ごとに、一番新しい期間の値を1つだけ使う（情報源どうしも足さない）
#   - 取得単位の数（写真の枚数・投稿者の人数など）は、別々の取得の値を足さない。一番新しい取得の値だけを使う
#   - 写真・口コミ・公式の数は、情報の量として載せるだけ。混雑の評価・judge・地域パックには入れない
#     （外部穴場スコアは作らない。段階6）
#   - 個人情報・保存しない列は読まない・書かない（discovery_source_details.csv は読まない。行の note も写さない）
#
# 段階4b：混雑の評価（計算は crowd_eval.py。設計書⑤）
#   - アンケート：<保存先>/survey_responses.csv（tools/survey_to_csv.py --unified が作る）の status=valid の行。
#     <保存先>/survey_flags.csv に印がある回答は、管理者が確かめる仕組みがないので全部外す（外した数は残す）
#   - 外部情報：上の決まりを通った混雑の行のうち、公式の混雑度（level5）だけを計算に使う。
#     人数は目安表（crowd/scales.csv）が空なので換算しない。待ち時間は重みが決まっていないので使わない
#   - 地域の数字（region_obs.csv）は、スポットの評価に一切使わない。地域ごとには状態の数だけを数える
#   - 作る物：build/spot_summary.json の evaluation・slots、build/slot_ratings.json、
#     build/crowd_eval_spots.csv・crowd_eval_slots.csv・crowd_eval_answers_excluded.csv
#   - 開発用の確認：python tools/crowd/eval_report.py（build/ の結果を条件で絞って見る。読むだけ）
import argparse
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import check as K  # noqa: E402
import crowd_eval as EV  # noqa: E402
import txn as T  # noqa: E402

VERSION = "agg-4b-1"
METHOD = "crowd-v1"   # 混雑の評価の計算の版（設計書⑥の crowdMeta）
DOMAINS = ("photo", "review", "official")   # 外部の発見情報（情報の量だけ）
JUDGE_STATUS = {"evaluating", "certified", "recheck", "general"}   # 設計書⑤の2
CROWD_AXIS = {"nodata", "reference", "provisional", "qualified"}   # 混雑の4つの状態（データなし／参考情報あり／暫定評価／評価条件を満たす）
RATING_AXIS = {"unrated", "provisional", "confirmed"}
JUDGE_MODES = {"legacy"}       # 段階4で書くのは legacy だけ（new への切り替えは段階5）
PACK_KEYS = ("judgeMode", "crowdMeta")   # aggregate.py がパック全体に書く欄（これだけ）
SPOT_KEYS = ("judge", "crowd", "comfort")   # aggregate.py がスポットに書く欄（これだけ。crowd・comfort は段階4b）
# アンケートの統一形式（survey_responses.csv）で使う列。ほかの列（天気・版など）は読まない
SURVEY_FILE = "survey_responses.csv"
SURVEY_FLAGS = "survey_flags.csv"
SURVEY_NEED = ["response_id", "spot_key", "visited_at", "day_type", "time_band", "season", "is_event", "crowd",
               "comfort", "status"]
# 足すと意味が通る取得単位の数（取り込みで、写真1枚ずつの行の重複を取得の中で除いてから組に分けている。
# 取得単位の数は record=obs からは受け付けない（normalize.py）ので、同じ取得の行どうしは足してよい）
SUM_IN_FETCH = {"photo_count", "photo_recent_count", "geo_match_count"}
REGION_NOTE = "地域全体の情報です。個々のスポットの混み具合ではありません"
SPOT_NOTE = "開発用。承認済みの外部情報を数えた物で、穴場の判定・点数ではありません"

SPOT_CSV = ["spot_key", "name", "famous", "status", "crowd_sources", "photo_sources", "review_sources",
            "official_sources", "newest", "freshness", "regions", "missing"]
REGION_CSV = ["region_id", "name", "level", "parent_id", "status", "region_data", "spots", "spots_with_info",
              "spots_nodata", "spots_with_children", "with_info_with_children", "newest"]
EXCLUDED_CSV = ["obs_id", "file", "source_id", "reason"]
EVAL_CSV = ["spot_key", "name", "famous", "state", "label", "result", "level", "c", "score", "score_measured", "basis",
            "answers", "days", "rho", "newest_answer", "external_used", "conflict_diff", "flags", "missing"]
SLOT_CSV = ["spot_key", "name", "day", "band", "season", "score", "conf", "days", "c", "comfort", "note"]
ANSWER_EXCLUDED_CSV = ["response_id", "spot_key", "reason"]


class AggregateError(C.StoreError):
    pass


# ---------------------------------------------------------------- 小さな道具
def _num(v):
    f = float(v)
    return int(f) if f.is_integer() else f


def _id_no(oid):
    digits = "".join(ch for ch in oid if ch.isdigit())
    return int(digits) if digits else 0


def freshness(ref, today, p):
    """new（stale_flag_years 以内）／old（stale_reject_years 以内）／stale（それより前）／unknown（日付がない）"""
    if ref is None:
        return "unknown", None
    age = (today - ref).days / 365.25
    if age <= p["stale_flag_years"]:
        return "new", round(age, 2)
    if age <= p["stale_reject_years"]:
        return "old", round(age, 2)
    return "stale", round(age, 2)


FRESH_ORDER = {"new": 3, "old": 2, "stale": 1, "unknown": 0}


def source_problem(src, metric=None):
    """承認済みの行を、今も集計に使ってよい情報源か。だめなら理由（2026-12-21 決定の6・最終レビューの決定）。
    paused は「新しい取得を止めた」状態で、それだけでは外さない。過去の行を使えるかは、今の sources.csv の利用条件で決める"""
    if src is None:
        return "情報源の表（sources.csv）にない"
    if src["status"] == "rejected":
        return "情報源が rejected（使わない）"
    if not C.parse_date(src.get("terms_checked_at") or ""):
        return "利用条件を確かめた日（terms_checked_at）がない（今の利用条件を確認できない）"
    if src["license_status"] != "confirmed":
        return f"利用条件が確認済みでない（license_status={src['license_status'] or '空'}）"
    if metric in C.TEXT_ANALYSIS_METRICS and not C.text_analysis_allowed(src):
        return f"口コミ本文の分析の指標（{metric}）だが、今の sources.csv の terms_note に「{C.TEXT_OK_PHRASE}」がない"
    return None


# ---------------------------------------------------------------- 読み込みと、集計に入れない行の判定
class Inputs:
    def __init__(self, store, crowd_dir, packs_dir):
        self.store = store
        self.packs = C.Packs(packs_dir)
        self.sources = C.load_sources(crowd_dir)
        self.params = C.load_eval_params(crowd_dir)
        self.today = C.now().date()
        _, regions = C.read_csv(os.path.join(crowd_dir, "regions.csv"))
        self.regions = [{k: v for k, v in r.items() if not k.startswith("_")} for r in regions]
        self.region_ids = {r["region_id"] for r in self.regions}
        _, sr = C.read_csv(os.path.join(crowd_dir, "spot_regions.csv"))
        self.spot_regions = {}
        for r in sr:   # validate.py が形を確かめる。ここでは、今あるスポットと地域の組だけを使う
            if self.packs.check_spot_key(r["spot_key"]) is None and r["region_id"] in self.region_ids:
                self.spot_regions.setdefault(r["spot_key"], [])
                if r["region_id"] not in self.spot_regions[r["spot_key"]]:
                    self.spot_regions[r["spot_key"]].append(r["region_id"])
        log = C.read_store_csv(C.store_file(store, "fetch_log.csv"), C.STORE_COLUMNS["fetch_log.csv"])
        self.fetches = {r["fetch_id"]: r for r in log if r["result"] == "ok"}
        self.rows = {n: C.read_store_csv(C.store_file(store, n), C.STORE_COLUMNS[n]) for n in C.OBS_FILES}
        self.excluded = []
        self.not_approved = {}
        self.orphans = {}          # 今のパックにない spotKey → 行の数
        self.orphan_regions = {}   # regions.csv にない地域 → 行の数
        self.survey_rows, self.survey_flags, self.survey_file = self._load_survey(store)

    @staticmethod
    def _load_survey(store):
        """アンケートの統一形式と、不自然な回答の印。ファイルがなければ回答0件（止めない）。
        列が足りなければ止める（読み違えた回答で評価しないため）"""
        path = os.path.join(store, SURVEY_FILE)
        if not os.path.exists(path):
            return [], {}, False
        header, rows = C.read_csv(path)
        lack = [c for c in SURVEY_NEED if c not in header]
        if lack:
            raise AggregateError(f"{SURVEY_FILE} に要る列がありません：{'、'.join(lack)}。何も書かずに止めます")
        flags = {}
        fpath = os.path.join(store, SURVEY_FLAGS)
        if os.path.exists(fpath):
            fh, frows = C.read_csv(fpath)
            if "response_id" not in fh or "flag" not in fh:
                raise AggregateError(f"{SURVEY_FLAGS} の列（response_id・flag）がありません。何も書かずに止めます")
            for r in frows:
                if r["response_id"]:
                    flags.setdefault(r["response_id"], []).append(r["flag"])
        return [{c: r.get(c, "") for c in SURVEY_NEED} for r in rows], flags, True

    def usable(self, name):
        """承認済みで、集計に入れてよい行（それぞれに取得の記録を付ける）"""
        out = []
        for r in self.rows[name]:
            if r["status"] != "approved":
                self.not_approved[r["status"]] = self.not_approved.get(r["status"], 0) + 1
                continue
            why = self._why_not(name, r)
            if why:
                self.excluded.append({"obs_id": r["obs_id"], "file": name, "source_id": r["source_id"], "reason": why})
                continue
            out.append(dict(r, _fetch=self.fetches[r["fetch_id"]]))
        return out

    def _why_not(self, name, r):
        sid = r["source_id"]
        fl = self.fetches.get(r["fetch_id"])
        if fl is None:
            return "no_fetch_log：取得の記録（fetch_log.csv の result=ok）がない"
        if fl["source_id"] != sid:
            return "取得の記録と情報源が合わない"
        why = C.check_store_for_source(self.store, sid)
        if why:
            return why
        why = source_problem(self.sources.get(sid), r["metric"])
        if why:
            return why
        if name == "region_obs.csv":
            if r["region_id"] not in self.region_ids:
                self.orphan_regions[r["region_id"]] = self.orphan_regions.get(r["region_id"], 0) + 1
                return f"地域「{r['region_id']}」が regions.csv にない"
            domain = r["data_domain"]
        else:
            if r.get("match") in ("unmatched", "ignored") or not r.get("spot_key"):
                return "スポットに結べていない"
            if self.packs.check_spot_key(r["spot_key"]) is not None:
                self.orphans[r["spot_key"]] = self.orphans.get(r["spot_key"], 0) + 1
                return f"今の地域パックにないスポット（{r['spot_key']}）"
            domain = "crowd" if name == "spot_obs.csv" else r["data_domain"]
            if name == "discovery_obs.csv" and domain not in DOMAINS:
                return f"data_domain「{domain}」は発見情報ではない"
        if C.METRICS.get(domain, {}).get(r["metric"]) != r["unit"]:
            return f"指標と単位が決まりと合わない（{r['metric']}・{r['unit']}）"
        try:
            float(r["value"])
        except ValueError:
            return "値が読めない"
        return None


# ---------------------------------------------------------------- 1つにまとめる
def _entry(inp, r, rows_total, extra=None):
    ref = K.ref_date(r)
    fresh, age = freshness(ref, inp.today, inp.params)
    src = inp.sources[r["source_id"]]
    e = {"sourceId": r["source_id"], "reliability": src.get("reliability", ""), "sourceStatus": src["status"],
         "metric": r["metric"], "value": _num(r["value"]), "unit": r["unit"],
         "periodStart": r["period_start"], "periodEnd": r["period_end"], "publishedAt": r["published_at"],
         "fetchId": r["fetch_id"], "fetchedAt": r["_fetch"]["fetched_at"],
         "refDate": ref.isoformat() if ref else None, "freshness": fresh, "ageYears": age,
         "rowsUsed": 1, "rowsNotUsed": rows_total - 1, "reference": r["metric"] in C.REFERENCE_ONLY_METRICS}
    if extra:
        e.update(extra)
    return e


def _newest(rows):
    def key(r):
        ref = K.ref_date(r)
        return (ref.isoformat() if ref else "", r["_fetch"]["fetched_at"], _id_no(r["obs_id"]))
    return max(rows, key=key)


def pick_latest(inp, rows, group, extra):
    """group(行) が同じ行のうち、一番新しい期間の行を1つだけ使う（情報源・指標ごと。足さない）。
    extra(行) は、その行から載せる区分（曜日の種類など）"""
    groups = {}
    for r in rows:
        groups.setdefault(group(r), []).append(r)
    out = []
    for g in sorted(groups):
        rs = groups[g]
        best = _newest(rs)
        out.append(_entry(inp, best, len(rs), extra(best)))
    return out


def pick_discovery(inp, rows):
    """発見情報：情報源・種類・指標ごと。取得単位の数は、一番新しい取得の値だけ（別の取得とは足さない）"""
    groups = {}
    for r in rows:
        groups.setdefault((r["data_domain"], r["source_id"], r["metric"]), []).append(r)
    out = {d: [] for d in DOMAINS}
    for (domain, sid, metric) in sorted(groups):
        rs = groups[(domain, sid, metric)]
        per_fetch = metric in ("photo_count", "contributor_count", "photo_recent_count")
        if not per_fetch:
            out[domain].append(_entry(inp, _newest(rs), len(rs)))
            continue
        latest = max({(r["_fetch"]["fetched_at"], r["fetch_id"]) for r in rs})
        same = sorted([r for r in rs if r["fetch_id"] == latest[1]], key=lambda r: _id_no(r["obs_id"]))
        fetches = {r["fetch_id"] for r in rs}
        values = [_num(r["value"]) for r in same]
        base = _newest(same)
        e = _entry(inp, base, len(rs), {"perFetch": True, "otherFetchesNotAdded": len(fetches) - 1})
        e["rowsUsed"] = len(same)
        e["rowsNotUsed"] = len(rs) - len(same)
        if metric in SUM_IN_FETCH:
            # 写真の枚数：取り込みで、写真1枚ずつの行（record=photo）の id の重複を取得の中で除いてから組に分けている
            # （normalize.py。取得単位の数は record=obs からは受け付けない）。同じ取得の組どうしに同じ写真はないので足す
            e["value"] = sum(values)
            if len(same) > 1:
                e["combined"] = "同じ取得の中の組（結び付け方などで分けた物）を足した。写真の重複は取り込みで除いてある"
        else:
            # 投稿者の人数：正確な人数としては扱わない（段階4a）。組をまたいで同じ人がいるかもしれないので足さないが、
            # 一番大きい値だけでも代表させない。本当の人数は lowerBound〜upperBound の間のどこか
            e["value"] = max(values)
            e["lowerBound"] = True
            e["upperBound"] = sum(values)
            e["parts"] = [{"obsId": r["obs_id"], "match": r["match"], "value": v} for r, v in zip(same, values)]
            e["combined"] = ("下限の値（正確な人数ではない）。同じ取得の中の組ごとの人数は parts。"
                             "組をまたいで同じ人がいるかもしれないので、本当の人数は value〜upperBound の間")
        out[domain].append(e)
    return out


def _spot_freshness(entries):
    refs = [e["refDate"] for e in entries if e["refDate"]]
    if not entries:
        return None, "none"
    best = max(entries, key=lambda e: FRESH_ORDER[e["freshness"]])["freshness"]
    return (max(refs) if refs else None), best


RATING_MISSING = ["知名度：未評価", "魅力：未評価"]   # 知名度と魅力は、段階4bでもまだ評価しない


def survey_by_spot(inp):
    """アンケートの回答をスポットごとに分ける。使えない回答は理由を記録する（spotKey ごと・全体）。
    戻り値：({spotKey: [read_answer で使えた回答]}, 外した回答の一覧, 理由ごとの数)"""
    by_spot, excluded, counts, seen = {}, [], {}, set()

    def skip(r, code):
        excluded.append({"response_id": r["response_id"], "spot_key": r["spot_key"], "reason": EV.REASONS[code]})
        counts[code] = counts.get(code, 0) + 1

    pis = {}
    for r in inp.survey_rows:
        if r["status"] != "valid":
            skip(r, "status")
            continue
        if r["response_id"] and r["response_id"] in seen:
            skip(r, "duplicate")
            continue
        seen.add(r["response_id"])
        if r["response_id"] in inp.survey_flags:
            skip(r, "flagged")
            continue
        key = r["spot_key"]
        if inp.packs.check_spot_key(key) is not None:
            skip(r, "spot_unknown")
            continue
        if key not in pis:
            pis[key] = EV.pi_weights(inp.packs.spot(key))[0]
        a, why = EV.read_answer(r, inp.today, inp.params, pis[key])
        if why:
            skip(r, why)
            continue
        by_spot.setdefault(key, []).append(a)
    return by_spot, excluded, counts


def external_items(inp, crowd):
    """段階4a の混雑の外部情報（承認済み・利用条件を確かめた物）を、評価に渡す形にする。
    計算に使うのは全体の値の公式の混雑度（level5）だけ。ほかは理由を付けて記録だけ"""
    items = []
    for e in crowd:
        src = inp.sources.get(e["sourceId"], {})
        ref = C.parse_date(e["refDate"] or "")
        it = {"sourceId": e["sourceId"], "metric": e["metric"], "value": e["value"], "unit": e["unit"],
              "kind": EV.METRIC_KIND.get(e["metric"]), "c": None, "reliability": src.get("reliability", ""),
              "refDate": e["refDate"], "ageYears": round((inp.today - ref).days / 365.25, 3) if ref else None,
              "match": e.get("match"), "family": src.get("family", ""), "origin": src.get("origin_source_id", "")}
        # 理由を付けた物は評価に使わない。「情報がある」と数える（countAsInfo）のは人数・待ち時間だけで、
        # 行事の日・日付が分からない値は、指標によらず情報としても数えない（普段の評価に混ぜないため）
        if ref is None:
            it["reason"] = "期間の終わりの日が分からない（新しさを決められない）"
        elif e.get("isEvent") == "1":
            it["reason"] = "行事の日の値（普段の評価に使わない）"
        elif e["metric"] in EV.NOT_USED:
            # 人数・待ち時間：点数には使わないが、情報があることは数える（2026-12-21 決定）。
            # 信頼性A・B・5年以内・結び付け方の条件を満たすときだけ（crowd_eval.external_part の role="info"）
            it["reason"] = EV.NOT_USED[e["metric"]]
            it["countAsInfo"] = True
        elif it["kind"] is None:
            it["reason"] = "計算に使う種類の情報ではない"
        elif (e.get("dayType") or "all") != "all" or (e.get("timeBand") or "all") != "all":
            it["reason"] = "曜日・時間帯別の値は、普段の値には今回使わない（全体の値だけを使う）"
        elif not (isinstance(e["value"], (int, float)) and 1 <= e["value"] <= 5):
            it["reason"] = "公式の混雑度が1〜5でない"
        else:
            it["c"] = (e["value"] - 1) / 4   # アンケートと同じ直し方（1→0、5→1）
        items.append(it)
    return items


def spot_summary(inp):
    crowd_rows = inp.usable("spot_obs.csv")
    disc_rows = inp.usable("discovery_obs.csv")
    answers, ans_excluded, ans_counts = survey_by_spot(inp)
    by_spot_c, by_spot_d = {}, {}
    for r in crowd_rows:
        by_spot_c.setdefault(r["spot_key"], []).append(r)
    for r in disc_rows:
        by_spot_d.setdefault(r["spot_key"], []).append(r)
    spots = []
    for key in inp.packs.all_spot_keys():
        s = inp.packs.spot(key)
        crowd = pick_latest(inp, by_spot_c.get(key, []),
                            lambda r: (r["source_id"], r["metric"], r["day_type"], r["time_band"], r["is_event"]),
                            lambda r: {"dayType": r["day_type"], "timeBand": r["time_band"], "isEvent": r["is_event"],
                                       "match": r["match"]})
        disc = pick_discovery(inp, by_spot_d.get(key, []))
        entries = crowd + [e for d in DOMAINS for e in disc[d]]
        newest, fresh = _spot_freshness(entries)
        mine = answers.get(key, [])
        pi, notes = EV.pi_weights(s)
        ev = EV.evaluate(mine, external_items(inp, crowd), pi, inp.params, notes)
        item = {"spotKey": key, "name": s.get("name", ""), "type": s.get("type", ""), "famous": bool(s.get("famous")),
                # status は段階4aのまま（承認済みの外部情報があるか）。アンケートを含めた評価は evaluation
                "status": "info" if entries else "nodata", "crowd": crowd}
        item.update(disc)
        item.update(newest=newest, freshness=fresh)
        item["crowdAxis"] = ev["state"]
        item["missing"] = ev["missing"] + RATING_MISSING
        item["evaluation"] = ev
        item["slots"] = EV.slot_ratings(mine, pi, inp.params)
        spots.append(item)
    with_info = sum(1 for s in spots if s["status"] == "info")
    return {"kind": "spot-summary", "version": VERSION, "method": METHOD, "asOf": inp.today.isoformat(),
            "note": SPOT_NOTE,
            "counts": {"spots": len(spots), "withInfo": with_info, "nodata": len(spots) - with_info,
                       "orphanSpotKeys": len(inp.orphans)},
            "evaluationCounts": eval_counts(spots),
            "survey": {"file": inp.survey_file, "rows": len(inp.survey_rows),
                       "used": sum(len(v) for v in answers.values()),
                       "excluded": sum(ans_counts.values()), "excludedBy": dict(sorted(ans_counts.items())),
                       "flaggedResponses": len(inp.survey_flags)},
            "spots": spots,
            "answersExcluded": ans_excluded,
            "orphans": [{"spotKey": k, "rows": n} for k, n in sorted(inp.orphans.items())]}


def eval_counts(spots):
    """状態ごとのスポットの数（スポットの点数を平均したりはしない）"""
    c = {st: 0 for st in EV.STATES}
    c.update(conflict=0, oldSurvey=0, fewAnswers=0, total=len(spots))
    for s in spots:
        ev = s["evaluation"]
        c[ev["state"]] += 1
        c["conflict"] += "conflict" in ev["flags"]
        c["oldSurvey"] += "old_survey" in ev["flags"]
        c["fewAnswers"] += "few_answers" in ev["flags"]
    return c


def _spot_counts(spots):
    c = {"total": len(spots), "withInfo": 0, "nodata": 0, "withCrowd": 0, "withPhoto": 0, "withReview": 0,
         "withOfficial": 0, "freshness": {"new": 0, "old": 0, "stale": 0, "unknown": 0}, "newest": None}
    for s in spots:
        if s["status"] == "info":
            c["withInfo"] += 1
            c["freshness"][s["freshness"]] += 1
        else:
            c["nodata"] += 1
        for k, f in (("crowd", "withCrowd"), ("photo", "withPhoto"), ("review", "withReview"),
                     ("official", "withOfficial")):
            if s[k]:
                c[f] += 1
        if s["newest"] and (c["newest"] is None or s["newest"] > c["newest"]):
            c["newest"] = s["newest"]
    return c


def region_summary(inp, spots):
    """地域ごと。地域の数字（region_obs）と、その地域に入るスポットの「数」だけをまとめる。
    スポットの集計（spots）は読むだけで、書き換えない。スポットの集計の側は、地域の数字を読まない"""
    rows = inp.usable("region_obs.csv")
    by_region = {}
    for r in rows:
        by_region.setdefault(r["region_id"], []).append(r)
    by_key = {s["spotKey"]: s for s in spots["spots"]}
    children = {}
    for r in inp.regions:
        if r["parent_id"]:
            children.setdefault(r["parent_id"], []).append(r["region_id"])

    def descendants(rid, seen=None):
        seen = seen if seen is not None else set()
        for c in children.get(rid, []):
            if c not in seen:
                seen.add(c)
                descendants(c, seen)
        return seen

    members = {}
    for key, rids in inp.spot_regions.items():
        for rid in rids:
            members.setdefault(rid, set()).add(key)
    out = []
    for r in inp.regions:
        rid = r["region_id"]
        data = pick_latest(inp, by_region.get(rid, []),
                           lambda x: (x["source_id"], x["data_domain"], x["metric"], x["day_type"], x["is_event"]),
                           lambda x: {"dataDomain": x["data_domain"], "dayType": x["day_type"], "isEvent": x["is_event"]})
        direct = sorted(members.get(rid, set()))
        wide = set(direct)
        for d in descendants(rid):
            wide |= members.get(d, set())
        dc = _spot_counts([by_key[k] for k in direct])
        wc = _spot_counts([by_key[k] for k in sorted(wide)])
        newest = max([x for x in [dc["newest"], wc["newest"]] + [e["refDate"] for e in data] if x], default=None)
        out.append({"regionId": rid, "name": r["name"], "level": r["level"], "parentId": r["parent_id"],
                    "status": "info" if (data or wc["withInfo"]) else "nodata",
                    "regionData": data, "spots": dc, "spotsWithChildren": wc, "newest": newest,
                    # 段階4b：その地域のスポットの混雑の評価の「状態の数」だけ（点数の平均は作らない）
                    "crowdEval": {"direct": eval_counts([by_key[k] for k in direct]),
                                  "withChildren": eval_counts([by_key[k] for k in sorted(wide)])},
                    "note": REGION_NOTE})
    assigned = set(inp.spot_regions)
    unassigned = [s for s in spots["spots"] if s["spotKey"] not in assigned]
    return {"kind": "region-summary", "version": VERSION, "asOf": inp.today.isoformat(), "note": REGION_NOTE,
            "counts": {"regions": len(out), "withInfo": sum(1 for x in out if x["status"] == "info"),
                       "assignedSpots": len(assigned), "unassignedSpots": len(unassigned),
                       "multiRegionSpots": sum(1 for v in inp.spot_regions.values() if len(v) > 1)},
            "regions": out,
            "unassigned": _spot_counts(unassigned),
            "unassignedCrowdEval": eval_counts(unassigned),
            "orphanRegions": [{"regionId": k, "rows": n} for k, n in sorted(inp.orphan_regions.items())]}


# ---------------------------------------------------------------- 書き出し（開発用）
def _json_bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


def _write_bytes(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".new"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def write_outputs(store, inp, spots, regions):
    build = os.path.join(store, "build")
    _write_bytes(os.path.join(build, "spot_summary.json"), _json_bytes(spots))
    _write_bytes(os.path.join(build, "region_summary.json"), _json_bytes(regions))

    def names(entries):
        return " ".join(sorted({e["sourceId"] for e in entries}))
    C.write_generated(os.path.join(build, "aggregate_spots.csv"), SPOT_CSV, [{
        "spot_key": s["spotKey"], "name": s["name"], "famous": "yes" if s["famous"] else "", "status": s["status"],
        "crowd_sources": names(s["crowd"]), "photo_sources": names(s["photo"]),
        "review_sources": names(s["review"]), "official_sources": names(s["official"]),
        "newest": s["newest"] or "", "freshness": s["freshness"],
        "regions": " ".join(inp.spot_regions.get(s["spotKey"], [])) or "（未対応付け）",
        "missing": "／".join(s["missing"])} for s in spots["spots"]])
    C.write_generated(os.path.join(build, "aggregate_regions.csv"), REGION_CSV, [{
        "region_id": g["regionId"], "name": g["name"], "level": g["level"], "parent_id": g["parentId"],
        "status": g["status"], "region_data": names(g["regionData"]), "spots": g["spots"]["total"],
        "spots_with_info": g["spots"]["withInfo"], "spots_nodata": g["spots"]["nodata"],
        "spots_with_children": g["spotsWithChildren"]["total"],
        "with_info_with_children": g["spotsWithChildren"]["withInfo"], "newest": g["newest"] or ""}
        for g in regions["regions"]])
    C.write_generated(os.path.join(build, "aggregate_excluded.csv"), EXCLUDED_CSV, inp.excluded)
    # 段階4b：混雑の評価（開発用）
    _write_bytes(os.path.join(build, "slot_ratings.json"), _json_bytes({
        "kind": "slot-ratings", "version": VERSION, "method": METHOD, "asOf": spots["asOf"],
        "note": "訪問日時別の快適度（100点）。穴場スコアとは別の物。回答のない区分は推定で埋めず「情報不足」",
        "spots": [{"spotKey": s["spotKey"], "slots": s["slots"]} for s in spots["spots"]]}))

    def num(v):
        return "" if v is None else v
    rows = []
    for s in spots["spots"]:
        ev = s["evaluation"]
        sv = ev["survey"] or {}
        rows.append({
            "spot_key": s["spotKey"], "name": s["name"], "famous": "yes" if s["famous"] else "", "state": ev["state"],
            "label": ev["label"], "result": ev["result"], "level": ev["level"], "c": num(ev["c"]),
            "score": num(ev["score"]), "score_measured": num(ev["scoreS"]), "basis": ev["basis"] or "",
            "answers": sv.get("responses", 0), "days": sv.get("days", 0), "rho": num(sv.get("rho")),
            "newest_answer": sv.get("newest", ""),
            "external_used": " ".join(i["sourceId"] for i in ev["external"]["items"] if i["used"]),
            "conflict_diff": num(ev["conflict"]["diff"]) if ev["conflict"] else "",
            "flags": " ".join(ev["flags"]), "missing": "／".join(ev["missing"])})
    C.write_generated(os.path.join(build, "crowd_eval_spots.csv"), EVAL_CSV, rows)
    C.write_generated(os.path.join(build, "crowd_eval_slots.csv"), SLOT_CSV, [{
        "spot_key": s["spotKey"], "name": s["name"], "day": x["day"], "band": x["band"], "season": x["season"],
        "score": num(x["score"]), "conf": x["conf"], "days": x["days"], "c": num(x.get("c")),
        "comfort": num(x.get("comfort")), "note": x.get("note", "")}
        for s in spots["spots"] for x in s["slots"]])
    C.write_generated(os.path.join(build, "crowd_eval_answers_excluded.csv"), ANSWER_EXCLUDED_CSV,
                      spots["answersExcluded"])


# ---------------------------------------------------------------- 地域パック（模擬パックだけ。段階4a）
def judge_for(spot, prev, as_of):
    """設計書⑤の2 の judge。段階4a では全スポット evaluating（外部情報だけでは認定しない）"""
    status = "evaluating"
    since = prev.get("since") if isinstance(prev, dict) and prev.get("status") == status and prev.get("since") else as_of
    return {"status": status, "since": since,
            "axes": {"crowd": spot["crowdAxis"], "fame": "unrated", "appeal": "unrated"},
            "missing": list(spot["missing"])}


def _strip(pack):
    """aggregate.py が書く欄を除いた形（ほかの欄が変わっていないかを比べるため）"""
    p = {k: v for k, v in pack.items() if k not in PACK_KEYS and k != "spots"}
    p["spots"] = [{k: v for k, v in s.items() if k not in SPOT_KEYS} for s in pack.get("spots", [])]
    return p


# ---------------------------------------------------------------- 本物の data/packs/ を守る
def _stat_id(path):
    """ファイル・フォルダの実体の見分け（場所の書き方によらない。ハードリンク・ジャンクション・\\\\?\\・UNC でも同じ）"""
    st = os.stat(path)
    if not st.st_ino:
        raise AggregateError(f"{os.path.basename(path) or path} の実体を見分けられません")
    return st.st_dev, st.st_ino


def _pack_names(packs_dir):
    """index.json に書かれたパックのファイル名（フォルダの外を指す名前は断る）"""
    with open(os.path.join(packs_dir, "index.json"), encoding="utf-8") as f:
        index = json.load(f)
    names = []
    for e in index["packs"]:
        name = e["file"]
        if not isinstance(name, str) or not name or os.path.basename(name) != name or name in (".", ".."):
            raise AggregateError(f"index.json のファイル名「{name}」が正しくありません")
        names.append(name)
    return names


def real_packs_problem(packs_dir):
    """packs_dir が本物の data/packs/ か、その中のファイルと同じ実体を含むなら理由を返す。
    確かめられないときも理由を返す（書かない側に倒す）。どちらでもなければ None"""
    try:
        if os.path.samefile(packs_dir, C.PACKS_DIR):   # 実体で比べる（場所の書き方によらない）
            return "本物の地域パック（data/packs/）のフォルダです"
        real = {_stat_id(os.path.join(C.PACKS_DIR, n)) for n in os.listdir(C.PACKS_DIR)}
        for name in ["index.json"] + _pack_names(packs_dir):
            if _stat_id(os.path.join(packs_dir, name)) in real:
                return f"{name} が本物の地域パックのファイルと同じ実体です（ハードリンクなど）"
    except (OSError, ValueError, KeyError, TypeError, AggregateError) as e:
        return f"本物の地域パックと別の物か確かめられません（{type(e).__name__}）"
    return None


def _dir_id(packs_dir):
    """書き込んだパックのフォルダの見分け。フォルダの実体から作った sha256（場所そのものは書かない）"""
    dev, ino = _stat_id(packs_dir)
    return T._sha(f"{dev}:{ino}".encode("utf-8"))


# ---------------------------------------------------------------- 地域パック（模擬パックだけ。段階4a）
START = "start.json"   # 印を置いた直後に作る初めの記録：フォルダの見分けと、書き込み前の各パックの sha256


def _write_json(path, obj):
    T._fsync_write(path + ".new", json.dumps(obj, ensure_ascii=False, indent=1).encode("utf-8"))
    os.replace(path + ".new", path)


def write_start(t, packs_dir):
    """印を持った直後に呼ぶ。写しのフォルダと、初めの記録（start.json）を作る"""
    bdir = os.path.join(t.store, "backup", t.bname)
    os.makedirs(os.path.join(bdir, "packs"))
    start = {"kind": "packs", "packsDir": _dir_id(packs_dir),
             "files": [{"name": n, "before": C.sha256_file(os.path.join(packs_dir, n))} for n in _pack_names(packs_dir)]}
    _write_json(os.path.join(bdir, START), start)
    return bdir, start


def plan_packs(packs_dir, spots, as_of, start):
    """{ファイル名: (今のバイト列, 新しいバイト列)} を作る（書かない）"""
    by_key = {s["spotKey"]: s for s in spots["spots"]}
    with open(os.path.join(packs_dir, "index.json"), encoding="utf-8") as f:
        index = json.load(f)
    before = {f["name"]: f["before"] for f in start["files"]}
    if _pack_names(packs_dir) != list(before):
        raise AggregateError("集計のあいだに index.json が変わりました。何もしていません")
    out = {}
    for e in index["packs"]:
        name = e["file"]
        with open(os.path.join(packs_dir, name), "rb") as f:
            old = f.read()
        if T._sha(old) != before[name]:
            raise AggregateError(f"集計のあいだに {name} が変わりました。何もしていません")
        pack = json.loads(old.decode("utf-8"))
        mode = pack.get("judgeMode", "legacy")
        if mode not in JUDGE_MODES:
            raise AggregateError(f"{name} の judgeMode が「{mode}」です。段階4aでは legacy 以外は書き換えません")
        new = dict(pack)
        new["judgeMode"] = "legacy"
        new["crowdMeta"] = {"version": VERSION, "method": METHOD, "asOf": as_of,
                            "note": "開発用の集計（アンケートと外部情報）。穴場の判定・公開版の画面には使っていません"}
        new["spots"] = []
        for s in pack["spots"]:
            ns = dict(s)
            sp = by_key[f"{e['id']}/{s['id']}"]
            ns["judge"] = judge_for(sp, s.get("judge"), as_of)
            ns["crowd"] = EV.pack_crowd(sp["evaluation"], as_of)
            comfort = EV.pack_comfort(sp["slots"])
            if comfort is None:
                ns.pop("comfort", None)   # 回答のある区分がなければ欄を書かない
            else:
                ns["comfort"] = comfort
            new["spots"].append(ns)
        if _strip(new) != _strip(pack):
            raise AggregateError(f"{name}：書いてよい欄のほかが変わりそうなので止めます")
        out[name] = (old, json.dumps(new, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return out


# テストで差し替える所（失敗を作るため）
_replace = os.replace         # パックの置き換え
_copy = shutil.copyfile       # 写しからパックへ戻すときの写し


def _guide(packs_hint="<パックのフォルダ>"):
    return (f"python tools/crowd/aggregate.py --recover-packs --packs-dir {packs_hint} --store <保存先> "
            "を実行してください")


def write_packs(t, packs_dir, plan, bdir, start):
    """印を持ったまま呼ぶ。全部のパックを置き換えるか、全部元に戻す。写しは <保存先>/backup/<日時>-packsNN/packs/。
    元に戻す途中で失敗したら、印を残す（t.keep_lock）。次に --recover-packs でやり直せる"""
    files, manifest = [], None
    try:
        for name, (old, data) in plan.items():
            target = os.path.join(packs_dir, name)
            copy = os.path.join(bdir, "packs", name)
            shutil.copyfile(target, copy)
            if C.sha256_file(copy) != T._sha(old):
                raise AggregateError(f"{name} の写しが元と違います")
            T._fsync_write(target + ".new", data)
            files.append({"name": name, "before": T._sha(old), "after": T._sha(data)})
        manifest = {"state": "準備済み", "kind": "packs", "packsDir": start["packsDir"], "files": files}
        T._write_manifest(bdir, manifest)
        manifest["state"] = "置き換え中"
        T._write_manifest(bdir, manifest)
        for f in files:
            _replace(os.path.join(packs_dir, f["name"]) + ".new", os.path.join(packs_dir, f["name"]))
        for f in files:
            if C.sha256_file(os.path.join(packs_dir, f["name"])) != f["after"]:
                raise AggregateError(f"{f['name']} が予定の中身になっていません")
        manifest["state"] = "完了"
        T._write_manifest(bdir, manifest)
        return bdir
    except BaseException as e:
        if not T._ROLLBACK:
            raise
        try:
            if manifest is not None:
                _restore_packs(packs_dir, bdir, manifest)
            for name in plan:
                p = os.path.join(packs_dir, name) + ".new"
                if os.path.exists(p):
                    os.remove(p)
        except BaseException as re:
            t.keep_lock = True
            raise AggregateError(f"地域パックの書き込みに失敗し、元に戻す途中でも失敗しました（{type(re).__name__}）。"
                                 "途中の印（.apply.lock）を残しました。Excel などでパックを開いていないか確かめてから、"
                                 + _guide()) from re
        if isinstance(e, PermissionError):
            raise T._busy(e) from e
        raise


def _check_files(packs_dir, files):
    """記録のファイル名が、そのフォルダの index.json にある名前だけか"""
    allowed = set(_pack_names(packs_dir))
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("before"), str):
            raise AggregateError("作業の記録の形が正しくありません。何もしていません。手で確かめてください")
        name = f.get("name")
        if not isinstance(name, str) or os.path.basename(name) != name or name not in allowed:
            raise AggregateError(f"作業の記録に、戻してよくないファイル名があります：{name!r}。何もしていません")


def _now_sha(packs_dir, name):
    p = os.path.join(packs_dir, name)
    return C.sha256_file(p) if os.path.isfile(p) else None


def _restore_packs(packs_dir, bdir, manifest):
    """写しから全部のパックを書き込み前に戻す。全部を確かめてから初めて「戻した」と書く。
    だめなら AggregateError（記録は「戻した」にしない。次の --recover-packs でやり直せる）。戻したファイルの数を返す"""
    files = manifest["files"]
    _check_files(packs_dir, files)
    # 1. 今のパック：書き込みの前か後の中身のどちらか（違えば、別のフォルダか手で変えられた。何もしない）
    for f in files:
        if _now_sha(packs_dir, f["name"]) not in (f["before"], f.get("after")):
            raise AggregateError(f"{f['name']} が、書き込みの前とも後とも違います。パックのフォルダが違うか、"
                                 "手で変えられています。何もしていません。手で確かめてください")
    # 2. 写し：全部あって、中身が書き込み前と同じ（1つでも違えば、何もしない）
    for f in files:
        copy = os.path.join(bdir, "packs", f["name"])
        if not os.path.isfile(copy) or C.sha256_file(copy) != f["before"]:
            raise AggregateError(f"写し（backup の packs/{f['name']}）がないか、中身が書き込み前と違います。"
                                 "何もしていません。途中の印は残しています。手で確かめてください")
    # 3. 戻す（写しから作った一時ファイルの中身を確かめてから置き換える。合わない中身は置かない）
    restored = 0
    for f in files:
        p = os.path.join(packs_dir, f["name"])
        if _now_sha(packs_dir, f["name"]) != f["before"]:
            tmp = p + ".recover"
            _copy(os.path.join(bdir, "packs", f["name"]), tmp)
            if C.sha256_file(tmp) != f["before"]:
                os.remove(tmp)
                raise AggregateError(f"写しから作った {f['name']} の中身が合いません。このファイルは置き換えていません。"
                                     "作業の記録は「戻した」にしていません。途中の印は残しています。"
                                     "もう一度 --recover-packs を実行するか、手で確かめてください")
            _replace(tmp, p)
            restored += 1
        if os.path.exists(p + ".new"):
            os.remove(p + ".new")
    # 4. 全部を確かめてから「戻した」と書く
    bad = [f["name"] for f in files if _now_sha(packs_dir, f["name"]) != f["before"]]
    if bad:
        raise AggregateError("元に戻したのに中身が合いません：" + "、".join(bad) + "。作業の記録は「戻した」にしていません。"
                             "途中の印は残しています。もう一度 --recover-packs を実行するか、手で確かめてください")
    manifest["state"] = "戻した"
    T._write_manifest(bdir, manifest)
    return restored


def _load_json(path, what):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (ValueError, UnicodeDecodeError):
        raise AggregateError(f"{what}が読めません。何もしていません。途中の印は残しています。手で確かめてください")


def recover_packs(store, packs_dir):
    """--write-packs が途中で止まったときに使う。確かめられないときは、何もせず印を残して止まる"""
    lock = C.lock_path(store)
    if not os.path.exists(lock):
        return "復旧の必要はありません（途中の印はありません）"
    with open(lock, encoding="utf-8") as fh:
        bname = fh.read().strip()
    if "-packs" not in bname or os.path.basename(bname) != bname:
        raise AggregateError("地域パックの書き込みの印ではありません。python tools/crowd/review.py --recover を使ってください")
    bdir = os.path.join(store, "backup", bname)
    keep = "何もしていません。途中の印は残しています。"
    if not os.path.isdir(bdir):
        raise AggregateError(f"写しのフォルダ（backup/{bname}）がありません。{keep}地域パックが書き込み前のままかを"
                             "手で確かめてください（書き込みの準備の前に止まった可能性もあります）")
    spath = os.path.join(bdir, START)
    if not os.path.exists(spath):
        raise AggregateError(f"初めの記録（backup/{bname}/{START}）がありません。{keep}地域パックが書き込み前のままかを"
                             "手で確かめてください")
    start = _load_json(spath, "初めの記録（start.json）")
    if not isinstance(start, dict) or start.get("kind") != "packs" or not isinstance(start.get("files"), list):
        raise AggregateError(f"初めの記録（start.json）の形が正しくありません。{keep}手で確かめてください")
    if start.get("packsDir") != _dir_id(packs_dir):
        raise AggregateError(f"指定したフォルダは、書き込もうとした地域パックのフォルダと違います。{keep}"
                             "--packs-dir を確かめてください")
    _check_files(packs_dir, start["files"])
    mpath = os.path.join(bdir, "manifest.json")
    if not os.path.exists(mpath):
        # 作業の記録を書く前に止まった：全部のパックが書き込み前のままだと確かめられたときだけ片付ける
        changed = [f["name"] for f in start["files"] if _now_sha(packs_dir, f["name"]) != f["before"]]
        if changed:
            raise AggregateError("書き込みの準備の途中で止まっていますが、" + "、".join(changed) +
                                 f" が書き込み前と違います。{keep}手で確かめてください")
        for f in start["files"]:
            p = os.path.join(packs_dir, f["name"]) + ".new"
            if os.path.exists(p):
                os.remove(p)
        os.remove(lock)
        return "置き換えの前に止まっていました。地域パックは変わっていません（全部のパックを確かめました）"
    manifest = _load_json(mpath, "作業の記録（manifest.json）")
    if not isinstance(manifest, dict) or manifest.get("kind") != "packs" or manifest.get("state") not in T.STATES \
            or not isinstance(manifest.get("files"), list) or manifest.get("packsDir") != start["packsDir"] \
            or [(f.get("name"), f.get("before")) for f in manifest["files"] if isinstance(f, dict)] != \
            [(f.get("name"), f.get("before")) for f in start["files"]]:
        raise AggregateError(f"作業の記録（manifest.json）の形が正しくないか、初めの記録と合いません。{keep}手で確かめてください")
    _check_files(packs_dir, manifest["files"])
    if manifest["state"] == "完了":
        bad = [f["name"] for f in manifest["files"] if _now_sha(packs_dir, f["name"]) != f.get("after")]
        if bad:
            raise AggregateError("作業の記録は「完了」ですが、" + "、".join(bad) + f" が書き込み後の中身と違います。{keep}"
                                 "手で確かめてください")
        for f in manifest["files"]:
            p = os.path.join(packs_dir, f["name"]) + ".new"
            if os.path.exists(p):
                os.remove(p)
        os.remove(lock)
        return "最後まで終わっていました（全部のパックが書き込み後の中身なのを確かめました）。印だけを片付けました"
    was = manifest["state"]
    restored = _restore_packs(packs_dir, bdir, manifest)
    os.remove(lock)
    if was == "戻した" and not restored:
        return "すでに元に戻してありました（全部のパックが書き込み前の中身なのを確かめました）。印だけを片付けました"
    return f"地域パックを元に戻しました（全部のパックを確かめました。写し：{os.path.relpath(bdir, store)}）"


# ---------------------------------------------------------------- 全体
def run(store=C.STORE_DIR, crowd_dir=C.CROWD_DIR, packs_dir=C.PACKS_DIR, write_packs_flag=False):
    C.assert_store_ready(store)
    if write_packs_flag:
        why = real_packs_problem(packs_dir)
        if why:
            raise AggregateError(f"段階4aでは、本物の地域パック（data/packs/）には書きません（{why}）。"
                                 "--packs-dir で模擬パックのフォルダを指定してください（本物への書き込みは別の承認の後）")
    with T.Held(store, "packs" if write_packs_flag else "aggregate") as t:
        bdir, start = write_start(t, packs_dir) if write_packs_flag else (None, None)
        inp = Inputs(store, crowd_dir, packs_dir)
        spots = spot_summary(inp)
        regions = region_summary(inp, spots)
        plan = plan_packs(packs_dir, spots, inp.today.isoformat(), start) if write_packs_flag else None
        write_outputs(store, inp, spots, regions)
        if write_packs_flag:
            write_packs(t, packs_dir, plan, bdir, start)
    return {"spots": spots, "regions": regions, "excluded": inp.excluded, "packs_backup": bdir}


def main(argv=None):
    ap = argparse.ArgumentParser(description="承認済みの外部情報とアンケートの集計・混雑の評価（段階4a・4b。開発用）")
    ap.add_argument("--store", default=C.STORE_DIR)
    ap.add_argument("--packs-dir", default=C.PACKS_DIR)
    ap.add_argument("--crowd-dir", default=C.CROWD_DIR, help=argparse.SUPPRESS)   # テスト用
    ap.add_argument("--write-packs", action="store_true", help="地域パックに judge・crowd・comfort などを書く（模擬パックだけ）")
    ap.add_argument("--recover-packs", action="store_true", help="--write-packs が途中で止まったときに戻す")
    a = ap.parse_args(argv)
    try:
        if a.recover_packs:
            print(recover_packs(a.store, a.packs_dir))
            return 0
        res = run(a.store, a.crowd_dir, a.packs_dir, a.write_packs)
    except C.StoreError as e:
        print(f"止めました：{e}")
        return 1
    except OSError as e:
        print(f"止めました：ファイルを読み書きできませんでした（{type(e).__name__}：{os.path.basename(e.filename or '')}）。"
              "Excel などで開いていないか確かめてください。途中の印が残っていれば、"
              + ("もう一度 --recover-packs を実行してください" if a.recover_packs or a.write_packs
                 else "python tools/crowd/review.py --recover を実行してください"))
        return 1
    sc, rc = res["spots"]["counts"], res["regions"]["counts"]
    print(f"スポット：{sc['spots']}か所（情報あり {sc['withInfo']}・情報不足 {sc['nodata']}）")
    print(f"地域：{rc['regions']}件（情報あり {rc['withInfo']}）。地域に結ばれたスポット {rc['assignedSpots']}・"
          f"未対応付け {rc['unassignedSpots']}")
    print(f"集計に入れなかった承認済みの行：{len(res['excluded'])}件（{os.path.join('build', 'aggregate_excluded.csv')}）")
    sv, ec = res["spots"]["survey"], res["spots"]["evaluationCounts"]
    if sv["file"]:
        by = "・".join(f"{EV.REASONS[k]} {v}件" for k, v in sv["excludedBy"].items())
        print(f"アンケート：{sv['rows']}件（評価に使った {sv['used']}件・外した {sv['excluded']}件"
              + (f"：{by}" if by else "") + "）")
    else:
        print(f"アンケート：{SURVEY_FILE} がありません（0件として集計）")
    print(f"混雑の評価：" + "・".join(f"{EV.LABELS[k]} {ec[k]}" for k in EV.STATES)
          + f"（うち食い違いの確認中 {ec['conflict']}）。点数は開発用で、穴場の判定には使っていません")
    if res["spots"]["orphans"]:
        print(f"今の地域パックにないスポットの行：{len(res['spots']['orphans'])}か所ぶん（osm_import などで消えた可能性）")
    print(f"開発用の集計：{os.path.join(a.store, 'build')} の spot_summary.json・region_summary.json・slot_ratings.json")
    print("  絞って見るには：python tools/crowd/eval_report.py --help")
    if res["packs_backup"]:
        print(f"地域パックに judge・crowd・comfort を書きました（写し：{res['packs_backup']}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
