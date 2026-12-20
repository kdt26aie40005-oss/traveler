# 混雑の評価の計算（段階4b。設計書第4版⑤）
#
# ここにあるのは計算だけの関数です。ファイルを読み書きせず、ネットにもつながりません。
# 集計（aggregate.py）が、アンケートの回答と承認済みの外部情報を渡して呼びます。
#
# 計算の流れ（設計書⑤のとおり。数値はどれも crowd/params.csv の「仮・未定」の値）：
#   1. アンケート：混み具合1〜5を0〜1に直す（1→0、3→0.5、5→1）。1日1票にまとめ、新しさの重み（1年で半分）を掛ける。
#      曜日×時間帯の6区分ごとに平均 m_k を出し、決まった割合 π_k で合わせて c_S。回答のない区分は埋めない
#   2. 外部情報：情報源ごとに n_E = min(4, K×R×F×M×V)。重みつきで平均して c_E（合計の重みは6日ぶんまで）
#   3. 評価値 c = (n_S'·c_S + n_E·c_E + n0×0.5) / (n_S' + n_E + n0)。混雑の少なさの点 = 35×(1−c)
#      両方ないときは計算しない（0.5 を「普通」と出さない）
#   4. 実測で確かめた点 = 35×(1 − (c_S + σ/√n_S'))。アンケートだけで計算する（外部情報だけでは認定しない）
#   5. 運用上の信頼度0〜4と、4つの状態（データなし／参考情報あり／暫定評価／評価条件を満たす）
#
# 段階4bの決定（2026-12-21）：
#   - 人数（visitors_*）は目安表 crowd/scales.csv が空なので、混み具合に換算せず計算に使わない
#   - 公式の混雑度（level5）は V=0.5 で、アンケートと同じ直し方（1→0、5→1）で使う
#   - 待ち時間（wait_min）は設計書に V がないので使わない
#   - 管理者の観察（admin_observations.csv）は今回は入れない（回答の origin で将来足せる形にしてある）
#   - 同じ種類のスポットからの推定はしない。回答のない区分は「情報不足」
import math

# ---- 区分（設計書⑤「分け方の約束」。common.time_band と同じ） ----
DAYS = ("wd", "off")
BANDS = ("am", "day", "pm")
BAND_HOURS = {"am": (7, 10), "day": (10, 16), "pm": (16, 19)}
DAY_SHARE = {"wd": 5 / 7, "off": 2 / 7}
SEGMENTS = tuple(f"{d}-{b}" for d in DAYS for b in BANDS)
SEASONS = ("spring", "summer", "autumn", "winter")

# ---- 外部情報の重み（設計書⑤の表の値。表を変えるときはここを直す） ----
R_VALUE = {"A": 1.0, "B": 0.6, "C": 0.0}          # 信頼性。C は記録だけ（点数に使わない）
V_VALUE = {"hourly": 1.0, "daily": 0.7, "monthly": 0.35, "yearly": 0.2, "official_level": 0.5}   # 細かさ
M_VALUE = {"id": 1.0, "alias": 1.0, "name_geo": 0.7}   # 結び付けの確かさ。ほかの結び付け方は設計書に値がないので使わない
# 外部情報の指標 → 種類と、0〜1への直し方。ここにない指標は計算に使わない（理由は NOT_USED）
METRIC_KIND = {"level5": "official_level"}
NOT_USED = {
    "visitors_year": "人数は混み具合に換算していない（目安表 crowd/scales.csv が空。段階4bの決定）",
    "visitors_month": "人数は混み具合に換算していない（目安表 crowd/scales.csv が空。段階4bの決定）",
    "visitors_day": "人数は混み具合に換算していない（目安表 crowd/scales.csv が空。段階4bの決定）",
    "wait_min": "待ち時間は設計書に重み V がないので使わない（段階4bの決定）",
}

# ---- 状態 ----
STATES = ("nodata", "reference", "provisional", "qualified")
LABELS = {"nodata": "データなし", "reference": "参考情報あり", "provisional": "暫定評価",
          "qualified": "評価条件を満たす"}
CONFLICT_LABEL = "暫定評価（食い違いの確認中）"
BASIS_NOTE = {"s": "アンケートだけで評価", "e": "外部情報だけで評価", "es": "アンケートと外部情報で評価"}

# ---- 回答を使わない理由 ----
REASONS = {
    "status": "status が valid でない（変換で外した回答）",
    "flagged": "不自然な回答の印がある（管理者が確かめる仕組みがないので、今は全部外す）",
    "duplicate": "同じ response_id の回答がもう1つある",
    "spot_unknown": "今の地域パックにないスポット",
    "crowd_invalid": "混み具合が1〜5の整数でない",
    "datetime_invalid": "訪れた日時が読めない",
    "segment_invalid": "曜日・時間帯・季節・行事の欄の値が決まりと違う",
    "future": "訪れた日時が集計した日より後",
    "too_old": "3年より古い（使わない）",
    "event": "行事の日（普段の評価から外す）",
    "out_band": "時間帯が7〜19時の外（普段の評価に使わない）",
    "closed_band": "スポットの開いている時間と重ならない時間帯",
}


def _r(x, n):
    return None if x is None else round(x, n)


# ---------------------------------------------------------------- 区分の割合 π_k
def pi_weights(spot):
    """スポットの開いている時間（open：[開く時, 閉まる時]）から π_k を作る（設計書⑤）。
    π_k = 平日5/7・休日2/7 × 開いている時間のうち、その時間帯が占める割合。
    戻り値：({区分: π_k}, 注記の一覧)。open がないときは7〜19時を全部開いているとして計算し、注記を付ける"""
    notes = []
    op = spot.get("open")
    if isinstance(op, (list, tuple)) and len(op) == 2 and all(isinstance(x, (int, float)) for x in op) and op[0] < op[1]:
        o, c = float(op[0]), float(op[1])
    else:
        o, c = 0.0, 24.0
        notes.append("hours_assumed")
    if spot.get("hoursGuess"):
        notes.append("hours_unconfirmed")
    hours = {b: max(0.0, min(c, e) - max(o, s)) for b, (s, e) in BAND_HOURS.items()}
    total = sum(hours.values())
    if total <= 0:
        return {k: 0.0 for k in SEGMENTS}, notes + ["no_open_band"]
    return {f"{d}-{b}": DAY_SHARE[d] * hours[b] / total for d in DAYS for b in BANDS}, notes


# ---------------------------------------------------------------- アンケートの1行
def read_answer(row, today, p, pi=None):
    """survey_responses.csv の1行を、計算に使う形にする。使えなければ (None, 理由の記号)。
    行の status と不自然な回答の印は、呼ぶ側（aggregate.py）で先に確かめる"""
    from datetime import datetime, timedelta, timezone
    try:
        crowd = int(row.get("crowd", ""))
    except ValueError:
        return None, "crowd_invalid"
    if not 1 <= crowd <= 5:
        return None, "crowd_invalid"
    try:
        dt = datetime.fromisoformat(row.get("visited_at", ""))
    except ValueError:
        return None, "datetime_invalid"
    if dt.tzinfo is None:
        return None, "datetime_invalid"
    d = dt.astimezone(timezone(timedelta(hours=9))).date()   # 日本時間の日付で1日1票にまとめる
    day, band, season, event = row.get("day_type"), row.get("time_band"), row.get("season"), row.get("is_event")
    if day not in DAYS or band not in BANDS + ("out",) or season not in SEASONS or event not in ("0", "1"):
        return None, "segment_invalid"
    age = (today - d).days
    if age < 0:
        return None, "future"
    if age > p["eval_max_age_days"]:
        return None, "too_old"
    if event == "1":
        return None, "event"
    if band == "out":
        return None, "out_band"
    if pi is not None and pi.get(f"{day}-{band}", 0) <= 0:
        return None, "closed_band"
    comfort = None
    try:
        q = int(row.get("comfort", ""))
        if 1 <= q <= 5:
            comfort = (q - 1) / 4
    except ValueError:
        pass
    return {"id": row.get("response_id", ""), "date": d, "age": age, "day": day, "band": band,
            "seg": f"{day}-{band}", "season": season, "c": (crowd - 1) / 4, "q": comfort,
            "origin": "survey"}, None   # origin：将来、管理者の観察（admin）を足すときに見分ける


# ---------------------------------------------------------------- アンケートの集計
def day_segments(answers, p):
    """1日1票の重み w_{d,k}：その日の重み w_d を、その日に回答のあった区分の数で分ける（設計書⑤）"""
    by_day = {}
    for a in answers:
        by_day.setdefault(a["date"], []).append(a)
    out = []
    for d in sorted(by_day):
        rows = by_day[d]
        w = 0.5 ** (rows[0]["age"] / p["eval_half_life_days"])
        segs = {}
        for a in rows:
            segs.setdefault(a["seg"], []).append(a)
        for k in sorted(segs):
            rs = segs[k]
            qs = [a["q"] for a in rs if a["q"] is not None]
            out.append({"date": d, "seg": k, "w": w / len(segs), "wd": w, "c": sum(a["c"] for a in rs) / len(rs),
                        "q": sum(qs) / len(qs) if qs else None, "n": len(rs), "season": rs[0]["season"],
                        "age": rows[0]["age"]})
    return out


def survey_part(answers, pi, p):
    """アンケートの部分（c_S・n_S'・幅・信頼度の材料）。answers は read_answer で使えた回答だけ"""
    if not answers:
        return None
    ds = day_segments(answers, p)
    seg_w, seg_c, seg_days = {}, {}, {}
    for e in ds:
        seg_w[e["seg"]] = seg_w.get(e["seg"], 0.0) + e["w"]
        seg_c[e["seg"]] = seg_c.get(e["seg"], 0.0) + e["w"] * e["c"]
        seg_days.setdefault(e["seg"], set()).add(e["date"])
    m = {k: seg_c[k] / seg_w[k] for k in seg_w}
    rho = sum(pi[k] for k in m)
    c_s = sum(pi[k] * m[k] for k in m) / rho
    days = {}
    for a in answers:
        days.setdefault(a["date"], []).append(a)
    n_s = sum(0.5 ** (rs[0]["age"] / p["eval_half_life_days"]) for rs in days.values())
    n_sp = rho * n_s
    D, N = len(days), len(answers)
    daily = [sum(a["c"] for a in rs) / len(rs) for rs in days.values()]
    sd = None
    if D >= 2:
        mean = sum(daily) / D
        sd = math.sqrt(sum((x - mean) ** 2 for x in daily) / (D - 1))   # 【解釈d】日ごとの値の標本標準偏差（n−1・重みなし）
    sigma = p["eval_sigma"]
    if D >= p["eval_sigma_min_days"] and sd is not None:
        sigma = max(sigma, sd)
    c_hi = c_s + sigma / math.sqrt(n_sp)
    dates = sorted(days)
    ages = [rs[0]["age"] for rs in days.values()]
    return {"c": c_s, "nS": n_s, "nSp": n_sp, "rho": rho, "responses": N, "days": D, "slots": len(m),
            "segments": {k: {"m": m[k], "w": seg_w[k], "days": len(seg_days[k]), "pi": pi[k]} for k in sorted(m)},
            "dayTypes": sorted({a["day"] for a in answers}), "seasons": sorted({a["season"] for a in answers}),
            "newestDays": min(ages), "oldestDays": max(ages), "newest": dates[-1].isoformat(),
            "oldest": dates[0].isoformat(), "spanDays": (dates[-1] - dates[0]).days,
            "maxDayShare": max(len(rs) for rs in days.values()) / N, "sd": sd, "sigma": sigma,
            "cHi": c_hi, "ptsS": 35 * (1 - c_hi)}


def survey_level(s, p):
    """アンケートでの信頼度（設計書⑤の表の「アンケートでの条件」の列）"""
    if s is None:
        return 0
    if s["days"] < p["eval_l2_days"] or s["newestDays"] > p["eval_l2_newest_days"]:
        return 1
    level = 2
    if (s["days"] >= p["eval_l3_days"] and s["responses"] >= p["eval_l3_responses"]
            and set(s["dayTypes"]) == set(DAYS) and s["rho"] >= p["eval_l3_rho"]
            and s["spanDays"] >= p["eval_l3_span_days"] and s["newestDays"] <= p["eval_l3_newest_days"]
            and s["maxDayShare"] <= p["eval_l3_max_day_share"]):
        level = 3
        if s["days"] >= p["eval_l4_days"] and len(s["seasons"]) >= p["eval_l4_seasons"]:
            level = 4
    return level


# ---------------------------------------------------------------- 外部情報
def freshness_factor(age_years, p):
    """F：2年以内は1、5年までは直線で0.3まで下げる、5年を超えたら None（使わない）"""
    if age_years is None or age_years < 0:
        return None
    full, top, low = p["eval_ext_full_years"], p["eval_ext_max_years"], p["eval_ext_min_factor"]
    if age_years <= full:
        return 1.0
    if age_years <= top:
        return 1 - (1 - low) * (age_years - full) / (top - full)
    return None


ROLES = ("used", "info", "excluded")   # 評価に使う／あることだけ数える（参考情報）／評価の根拠にも数えない


def _trustworthy(e):
    """信頼性A・B・5年以内・設計書に重みのある結び付け方か（「情報がある」と数えてよい最低限の条件）"""
    return e["R"] is not None and e["R"] > 0 and e["F"] is not None and e["M"] is not None


def _lineages(usable):
    """同じ数字の系統（設計書⑤「同じ数字の転載と、異なる年度の扱い」）にまとめる。
    つながりとみなすのは、sources.csv の origin_source_id（転載の元）と、同じ情報源（sourceId）だけ。
    名前・指標・値が似ていることから「同じ施設の数字」と推測してまとめることはしない。
    まとめるのは同じ指標（metric）で、期間の終わりの日（refDate）が分かっている物だけ。
    refDate が分からない物は、どの期間か確かめられないのでまとめない（aggregate.py からは、refDate のない
    外部情報は先に excluded になるので、ここまで来ない）。戻り値：系統ごとの一覧（2つ以上ある物だけ）"""
    parent = {}

    def root(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e in usable:
        if e.get("origin"):
            parent[root(e["sourceId"])] = root(e["origin"])   # 転載と元を同じ系統にする（元を使えなくても、同じ元の転載どうしはつながる）
    groups = {}
    for e in usable:
        if e.get("refDate"):
            groups.setdefault((root(e["sourceId"]), e.get("metric")), []).append(e)
    return [g for g in groups.values() if len(g) > 1]


def external_part(items, p):
    """外部情報の部分。items の各要素：
      sourceId・metric・kind（V の種類。使えなければ None）・c（0〜1。換算できなければ None）・
      reliability（A/B/C）・ageYears・match・family・origin（転載なら元の情報源の id）・
      reason（呼ぶ側で使わないと決めた理由）・countAsInfo（reason があっても「情報がある」とは数えてよいか）
    各要素に role を付ける：
      used     … 評価に使う（重み n＞0）
      info     … 点数には使わないが、信頼度1（参考情報あり）の根拠として「情報がある」ことだけ数える。
                 人数・待ち時間（countAsInfo）と、転載・同じ family で重みを譲った物。どれも _trustworthy を満たす物だけ
      excluded … 評価の根拠にも数えない（値が不正・結び付けが不適切・信頼性C・5年超・行事の日・曜日・時間帯別の値など）"""
    out, usable = [], []
    for it in items:
        e = dict(it)
        F = freshness_factor(it.get("ageYears"), p)
        R = R_VALUE.get(it.get("reliability"))
        e.update(R=R, F=F, M=M_VALUE.get(it.get("match")), V=V_VALUE.get(it.get("kind")), n=0.0, used=False,
                 role="excluded")
        e.pop("countAsInfo", None)
        if it.get("reason"):
            e["reason"] = it["reason"]
            if it.get("countAsInfo") and _trustworthy(e):
                e["role"] = "info"
        elif e["V"] is None:
            e["reason"] = "計算に使う種類の情報ではない"
        elif it.get("c") is None:
            e["reason"] = "混み具合（0〜1）に直せない"
        elif R is None:
            e["reason"] = "信頼性（A/B/C）が書かれていない"
        elif R == 0:
            e["reason"] = "信頼性C（点数に使わず、記録だけ）"
        elif F is None:
            e["reason"] = "5年より古い（使わない）"
        elif e["M"] is None:
            e["reason"] = f"結び付け方「{it.get('match')}」の重みが設計書にない（使わない）"
        else:
            e["n"] = min(p["eval_ext_cap_source"], p["eval_ext_k"] * R * F * e["M"] * e["V"])
            usable.append(e)
        out.append(e)
    for group in _lineages(usable):
        # 同じ数字の系統（転載と元）で同じ指標なら、元か転載かによらず一番新しい期間（refDate）の値だけを使う
        # （古い元と新しい転載を同時に入れない）。同じ期間なら元の情報源の値を使う（転載は外す）。
        # 使えない元（信頼性C・5年超など）はここに入らないので、そのときは転載を使える
        ids = {e["sourceId"] for e in group}
        newest = max(e["refDate"] for e in group)
        best = max((e for e in group if e["refDate"] == newest),
                   key=lambda e: (e.get("origin") not in ids, e["n"], e["sourceId"]))   # 同じ期間なら元を優先
        for e in group:
            if e is best:
                continue
            if e["refDate"] == newest:
                why = f"転載（元の情報源 {best['sourceId']} の同じ期間の値を使う）"
            else:
                why = f"同じ数字の系統の古い期間（新しい期間 {newest} の {best['sourceId']} の値だけを使う）"
            e.update(n=0.0, reason=why, role="info")
    fams = {}
    for e in usable:   # 同じ数え方の仲間（family）は、一番重い物だけ
        if e["n"] > 0 and e.get("family"):
            fams.setdefault(e["family"], []).append(e)
    for fam, es in fams.items():
        best = max(es, key=lambda x: (x["n"], x["sourceId"]))
        for e in es:
            if e is not best:
                e.update(n=0.0, reason=f"同じ数え方の仲間（family {fam}）で一番重い物だけを使う", role="info")
    used = [e for e in usable if e["n"] > 0]
    for e in used:
        e.update(used=True, role="used")
    total = sum(e["n"] for e in used)
    n_e = min(p["eval_ext_cap_total"], total)
    c_e = sum(e["n"] * e["c"] for e in used) / total if total else None
    # 信頼度1の根拠：評価に使う物と、あることだけ数える物（excluded は信頼度を上げない）
    ab = [e for e in out if e["role"] in ("used", "info")]
    full = p["eval_ext_full_years"]
    level = 0
    if ab:
        level = 1   # 承認済みの信頼性A・Bの外部情報がある（月別・年間の人数だけ、公式の段階など）
    # 【解釈b】段階2は日別以上の細かさ（hourly・daily）だけ。公式の混雑度（official_level）だけなら段階1のまま
    if any(e["kind"] in ("hourly", "daily") and e["F"] == 1.0 for e in used):
        level = 2   # 日別以上の細かさの A・B で2年以内（外部情報だけならここが上限）
    hourly_a = any(e["kind"] == "hourly" and e["reliability"] == "A" and e["ageYears"] <= full for e in used)
    return {"c": c_e, "n": n_e, "nTotal": total, "items": out, "level": level, "hourlyA": hourly_a,
            "hasInfo": bool(ab), "allOld": bool(ab) and all(e["ageYears"] > full for e in ab)}


# ---------------------------------------------------------------- まとめ
def combine(n_sp, c_s, n_e, c_e, p):
    """評価値 c と混雑の少なさの点。両方の重みが0なら (None, None)"""
    if n_sp + n_e <= 0:
        return None, None
    c = (n_sp * (c_s or 0) + n_e * (c_e or 0) + p["eval_n0"] * 0.5) / (n_sp + n_e + p["eval_n0"])
    return c, 35 * (1 - c)


def measured_points(c_s, n_sp, sigma):
    """実測で確かめた点 35×(1−(c_S + σ/√n_S'))"""
    return 35 * (1 - (c_s + sigma / math.sqrt(n_sp)))


def evaluate(answers, ext_items, pi, p, hours_notes=()):
    """1つのスポットの混雑の評価（設計書⑤）。地域の数字は受け取らない"""
    S = survey_part(answers, pi, p)
    E = external_part(ext_items, p)
    n_sp = S["nSp"] if S else 0.0
    c, pts = combine(n_sp, S["c"] if S else None, E["n"], E["c"], p)
    diff = abs(S["c"] - E["c"]) if (S and E["n"] > 0) else None
    conflict = bool(S and S["days"] >= p["eval_l2_days"] and diff is not None and diff >= p["eval_conflict_diff"])
    sl, el = survey_level(S, p), E["level"]
    level = max(sl, el)
    # 時間帯別の実測（信頼性A・2年以内）と、それと食い違わない回答 D≧3 → 段階3
    if E["hourlyA"] and S and S["days"] >= p["eval_l2_days"] and not conflict:
        level = max(level, 3)
        # 【解釈a】段階4の「外部情報を含む条件」：同じ列（時間帯別の実測A）で段階3になっていて、差が0.15未満。
        # 年間の人数など、ほかの外部情報との差では段階4にしない（設計書のケース4・5aの信頼度3と合わせた読み方）。
        # 実データが集まったら見直す（docs/crowd-evaluation.md の3章）
        if diff is not None and diff < p["eval_l4_diff"]:
            level = 4
    if conflict:
        level = min(level, 2)   # 食い違いがあるあいだは段階3以上にしない
    if level == 0:
        # データなし。このとき c・pts は combine が必ず None にしている（0.5 を「普通」と出さない）：
        # 信頼度0は「回答がない（n_S'＝0）」かつ「信頼性A・Bで5年以内の外部情報がない」ときだけで、
        # n_E が0より大きくなるのは信頼性A・Bで5年以内の外部情報だけなので、n_S'＋n_E＝0 になる
        state = "nodata"
    elif level == 1:
        state = "reference"
    else:
        ok = (pts is not None and pts >= p["eval_pass_points"] and S is not None
              and S["ptsS"] >= p["eval_pass_points"] and level >= 3 and not conflict)
        state = "qualified" if ok else "provisional"
    if state == "qualified":
        result = "pass"
    elif level >= 3 and not conflict and pts is not None and pts < p["eval_pass_points"]:
        result = "fail"   # 十分な証拠で「混んでいる」と分かった（混雑の軸は不合格）
    else:
        result = "pending"
    basis = ("es" if n_sp > 0 and E["n"] > 0 else "s" if n_sp > 0 else "e" if E["n"] > 0 else None)
    label = CONFLICT_LABEL if (state == "provisional" and conflict) else LABELS[state]
    flags = list(hours_notes)
    if S and S["newestDays"] > p["eval_l2_newest_days"]:
        flags.append("old_survey")
    if E["allOld"]:
        flags.append("old_external")
    if S and S["days"] < p["eval_l2_days"]:
        flags.append("few_answers")
    if S and len(S["seasons"]) == 1:
        # 季節の偏りあり（設計書⑤「季節の偏り」：回答が1つの季節だけなら記録して、段階4にしない）。
        # 段階4にしないのは survey_level の季節の数の条件。ここは記録だけで、評価値・状態は変えない
        flags.append("season_bias")
    if conflict:
        flags.append("conflict")
    return {"state": state, "label": label, "result": result, "level": level,
            "surveyLevel": sl, "externalLevel": el,
            "c": _r(c, 3), "score": _r(pts, 1),
            "cS_hi": _r(S["cHi"], 3) if S else None, "scoreS": _r(S["ptsS"], 1) if S else None,
            "basis": basis, "basisNote": BASIS_NOTE.get(basis),
            "conflict": {"diff": _r(diff, 3), "threshold": p["eval_conflict_diff"]} if conflict else None,
            "survey": _survey_out(S), "external": _external_out(E),
            "missing": missing_texts(state, S, E, pts, conflict, diff, p),
            "flags": flags}


def _survey_out(S):
    if S is None:
        return None
    return {"c": _r(S["c"], 3), "nS": _r(S["nS"], 2), "nSp": _r(S["nSp"], 2), "rho": _r(S["rho"], 3),
            "responses": S["responses"], "days": S["days"], "slots": S["slots"], "dayTypes": S["dayTypes"],
            "seasons": S["seasons"], "newest": S["newest"], "oldest": S["oldest"], "newestDays": S["newestDays"],
            "spanDays": S["spanDays"], "maxDayShare": _r(S["maxDayShare"], 3), "sigma": _r(S["sigma"], 3),
            "segments": {k: {"m": _r(v["m"], 3), "w": _r(v["w"], 3), "days": v["days"], "pi": _r(v["pi"], 4)}
                         for k, v in S["segments"].items()}}


def _external_out(E):
    keys = ("sourceId", "metric", "value", "unit", "kind", "c", "reliability", "refDate", "ageYears", "match",
            "family", "origin", "R", "F", "M", "V", "n", "used", "role", "reason")
    items = []
    for e in E["items"]:
        o = {k: e.get(k) for k in keys if k in e}
        for k in ("c", "F", "n"):
            if o.get(k) is not None:
                o[k] = _r(o[k], 3)
        items.append(o)
    return {"c": _r(E["c"], 3), "n": _r(E["n"], 2), "level": E["level"], "items": items}


def missing_texts(state, S, E, pts, conflict, diff, p):
    """足りない物の文（judge.missing・開発用の一覧に出す）。評価条件を満たすときは空"""
    if state == "qualified":
        return []
    if state == "nodata":
        return ["混雑：情報なし"]
    out = []
    g = lambda k: int(p[k]) if float(p[k]).is_integer() else p[k]
    if S is None:
        out.append("混雑：アンケートの回答がない（外部情報だけでは認定しない）")
    else:
        if S["days"] < p["eval_l2_days"]:
            out.append(f"混雑：回答が{g('eval_l2_days')}日分未満（{S['days']}日分）")
        elif S["days"] < p["eval_l3_days"]:
            out.append(f"混雑：回答が{g('eval_l3_days')}日分未満（{S['days']}日分）")
        if S["responses"] < p["eval_l3_responses"]:
            out.append(f"混雑：回答が{g('eval_l3_responses')}件未満（{S['responses']}件）")
        for d, name in (("wd", "平日"), ("off", "休日")):
            if d not in S["dayTypes"]:
                out.append(f"混雑：{name}の回答がない")
        if S["rho"] < p["eval_l3_rho"]:
            out.append(f"混雑：回答のある時間帯が少ない（覆っている割合 {S['rho']:.2f}）")
        if S["spanDays"] < p["eval_l3_span_days"]:
            out.append(f"混雑：最初と最後の回答が{g('eval_l3_span_days')}日未満しか離れていない")
        if S["newestDays"] > p["eval_l2_newest_days"]:
            out.append("混雑：2年以内の回答がない（古い回答だけ）")
        elif S["newestDays"] > p["eval_l3_newest_days"]:
            out.append("混雑：1年以内の回答がない")
        if S["maxDayShare"] > p["eval_l3_max_day_share"]:
            out.append("混雑：1日に回答が偏っている（1日の回答が全体の半分を超える）")
        if S["ptsS"] < p["eval_pass_points"]:
            out.append(f"混雑：実測で確かめた点が{g('eval_pass_points')}点未満（{S['ptsS']:.1f}点）")
    survey_old = S is None or S["newestDays"] > p["eval_l2_newest_days"]
    if survey_old and (E["allOld"] or not E["hasInfo"]) and (S is not None or E["hasInfo"]):
        out.append("混雑：古い情報だけ")   # 2年以内の回答も、2年以内の外部情報もない
    if pts is not None and pts < p["eval_pass_points"]:
        out.append(f"混雑：評価値の点が{g('eval_pass_points')}点未満（{pts:.1f}点）")
    if conflict:
        out.append(f"混雑：外部情報とアンケートが食い違っている（差 {diff:.2f}。管理者の確認待ち）")
    if not out:
        out.append("混雑：評価条件の確認中")
    return out


# ---------------------------------------------------------------- 訪問日時別の快適度（100点。穴場スコアとは別）
def slot_level(days, newest_days, p):
    """【解釈c】区分ごとの信頼度。設計書に式がないので、運用上の信頼度の日数の条件を区分ごとに当てはめる
    （0：回答なし、1：1〜2日分か2年より古い、2：3日分以上・2年以内、3：5日分以上・1年以内）"""
    if days == 0:
        return 0
    if days < p["eval_l2_days"] or newest_days > p["eval_l2_newest_days"]:
        return 1
    if days >= p["eval_l3_days"] and newest_days <= p["eval_l3_newest_days"]:
        return 3
    return 2


def _slot(entries, p):
    w = sum(e["w"] for e in entries)
    c_hat = (sum(e["w"] * e["c"] for e in entries) + p["eval_n0"] * 0.5) / (w + p["eval_n0"])
    qe = [e for e in entries if e["q"] is not None]
    q = sum(e["w"] * e["q"] for e in qe) / sum(e["w"] for e in qe) if qe else None
    alpha = p["eval_comfort_alpha"] if q is not None else 1.0
    score = 100 * (alpha * (1 - c_hat) + (1 - alpha) * (q or 0))
    days = len({e["date"] for e in entries})
    newest = min(e["age"] for e in entries)
    return {"c": _r(c_hat, 3), "comfort": _r(q, 3), "score": round(score), "n": _r(w, 2), "days": days,
            "conf": slot_level(days, newest, p), "from": "spot"}


def slot_ratings(answers, pi, p):
    """曜日×時間帯ごとの快適度。回答のない区分は推定で埋めず「情報不足」。
    季節は、その区分でその季節の回答が3日分以上あるときだけ分けて足す"""
    ds = day_segments(answers, p) if answers else []
    out = []
    for k in SEGMENTS:
        day, band = k.split("-")
        base = {"day": day, "band": band, "season": "all"}
        es = [e for e in ds if e["seg"] == k]
        if pi.get(k, 0) <= 0:
            out.append(dict(base, score=None, conf=0, n=0, days=0, **{"from": None}, note="開いていない時間帯"))
            continue
        if not es:
            out.append(dict(base, score=None, conf=0, n=0, days=0, **{"from": None}, note="情報不足"))
            continue
        out.append(dict(base, **_slot(es, p)))
        for s in SEASONS:
            ss = [e for e in es if e["season"] == s]
            if len({e["date"] for e in ss}) >= p["eval_season_min_days"]:
                out.append(dict(base, season=s, **_slot(ss, p)))
    return out


def pack_comfort(slots):
    """地域パックの comfort 欄（設計書⑥）：{"wd": {"am": [点数, 信頼度] か null, ...}, "off": {...}}。
    回答のある区分が1つもなければ None（欄を書かない）"""
    out = {d: {b: None for b in BANDS} for d in DAYS}
    any_data = False
    for s in slots:
        if s["season"] == "all" and s["score"] is not None:
            out[s["day"]][s["band"]] = [s["score"], s["conf"]]
            any_data = True
    return out if any_data else None


def pack_crowd(ev, as_of):
    """地域パックの crowd 欄（設計書⑥）。参考情報あり・データなしでは点数を書かない（画面に点数を出さない）"""
    o = {"state": ev["state"], "conf": ev["level"], "basis": ev["basis"], "asOf": as_of}
    if ev["state"] in ("provisional", "qualified"):
        o.update(c=ev["c"], pts=ev["score"], ptsS=ev["scoreS"])
    if ev["conflict"]:
        o["conflict"] = True
    return o
