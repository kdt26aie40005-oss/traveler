# 混雑情報の集計で共通に使う処理（読み書き・鍵の確認・日時の分類）
#
# 設計：「さんぽ道 混雑情報収集・穴場判定 設計案 第4版」の②③⑤⑥
# - Python の標準ライブラリだけで書く（インストールが要らない）
# - 開発者のPCで動かす。アプリ（js/）からは使わない
import csv
import json
import os
import re
from datetime import date, datetime, timedelta

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
CROWD_DIR = os.path.join(ROOT, "crowd")
PACKS_DIR = os.path.join(ROOT, "data", "packs")

# ---- 各ファイルの列（第4版の②・⑤の6のとおり。並び順も同じにする） ----
COLUMNS = {
    "sources.csv": [
        # 第3版までの18列
        "source_id", "name", "publisher", "origin_source_id", "family", "url", "kind", "unit_level", "metric",
        "license", "license_url", "terms_checked_at", "terms_note", "update_freq", "reliability", "auto_fetch",
        "status", "note",
        # 第4版で足した6列
        "data_domain", "source_kind", "acquisition_method", "api_status", "license_status", "score_enabled",
    ],
    "regions.csv": ["region_id", "name", "level", "parent_id"],
    "spot_regions.csv": ["spot_key", "region_id", "how", "checked_at"],
    "aliases.csv": ["source_id", "raw_name", "spot_key", "note"],
    "events.csv": ["event_id", "name", "start", "end", "spot_key", "region_id", "impact"],
    "scales.csv": ["scale_id", "type", "metric", "l1_max", "l2_max", "l3_max", "l4_max", "version",
                   "decided_by", "decided_at", "reason"],
    "holidays.csv": ["date", "name", "note"],
    # 段階3aで足した（第4版の④・⑤の4・⑤の3）
    "ratings.csv": ["spot_key", "axis", "item", "value", "basis", "sources", "checked_at", "evaluator", "status",
                    "version", "note"],
    "params.csv": ["name", "value", "version", "decided_by", "decided_at", "reason"],
}

# ---- 情報源（sources.csv）の許す値 ----
SOURCE_STATUS = {"active", "paused", "rejected"}            # 情報源単位：取得・取り込みをしてよいか
ROW_STATUS = {"pending", "approved", "rejected", "hold"}     # 取り込んだ1行単位：集計に使ってよいか
SOURCE_DOMAINS = {"crowd", "photo", "review", "official", "photo_review"}   # 情報源が何を提供するか
ROW_DOMAINS = {"crowd", "photo", "review", "official"}      # 1行が何の数字か（photo_review は使わない）
SOURCE_KINDS = {"official", "guidebook", "ugc"}
ACQUISITION = {"api", "manual", "manual_or_license"}
API_STATUS = {"available", "application_required", "contact_required", "review_required", "unavailable"}
LICENSE_STATUS = {"confirmed", "terms_required", "review_required", "contract_required", "unavailable"}
YES_NO = {"yes", "no"}
UNIT_LEVELS = {"spot", "region", "both"}
RELIABILITY = {"A", "B", "C"}

# ---- 地域（regions.csv）の許す値 ----
REGION_LEVELS = {"pref", "city", "ward", "area"}
SPOT_REGION_HOW = {"manual", "coords"}   # manual＝人が確かめて入力、coords＝座標から（段階1では使わない）

# ---- 鍵の形（③） ----
SOURCE_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MUNI_ID_RE = re.compile(r"^R\d{5}$")                      # R＋全国地方公共団体コードの5桁
AREA_ID_RE = re.compile(r"^A-[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*$")   # A-＋名前（例：A-kitano）
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_region_id(s):
    """地域ID（R＋5桁の自治体コード、または A- のエリア）の形か"""
    return bool(MUNI_ID_RE.match(s) or AREA_ID_RE.match(s))


def looks_like_spot_key(s):
    """spotKey（<パックのid>/<spotId>）の形か。形だけを見る。実在するかは Packs.check_spot_key で確かめる"""
    return "/" in s and all(s.split("/", 1))


def row_domain_ok(source_domain, row_domain):
    """取り込んだ1行の data_domain が、その情報源の data_domain と合っているか。
    photo_review（写真と口コミの両方を出す情報源）の行は、photo か review のどちらかに分けて記録する"""
    if row_domain not in ROW_DOMAINS:
        return False
    if source_domain == "photo_review":
        return row_domain in ("photo", "review")
    return row_domain == source_domain


def parse_date(s):
    """YYYY-MM-DD を date に。形が違えば None"""
    if not DATE_RE.match(s or ""):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


# ---- CSV の読み書き ----
def read_csv(path):
    """CSV（UTF-8。Excel で保存した BOM 付きも可）を読み、(見出し, 行のリスト) を返す。
    行は {列名: 値} の辞書。前後の空白は取り除く"""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return [], []
    header = [h.strip() for h in rows[0]]
    out = []
    for i, r in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in r):
            continue   # 空の行は飛ばす
        d = {h: (r[j].strip() if j < len(r) else "") for j, h in enumerate(header)}
        d["_line"] = i
        if len(r) > len(header):
            d["_extra"] = True
        out.append(d)
    return header, out


# ---- 地域パック（data/packs） ----
class Packs:
    """地域パックの一覧とスポットの id。spotKey の確かめに使う（パックの中身は書き換えない）"""

    def __init__(self, packs_dir=PACKS_DIR):
        with open(os.path.join(packs_dir, "index.json"), encoding="utf-8") as f:
            index = json.load(f)
        self.packs = {}   # パックの id → {"name", "file", "spots": {spotId: スポット}}
        for e in index["packs"]:
            with open(os.path.join(packs_dir, e["file"]), encoding="utf-8") as f:
                p = json.load(f)
            self.packs[e["id"]] = {"name": e.get("name", ""), "file": e["file"], "pack_id_in_file": p.get("id"),
                                   "spots": {s["id"]: s for s in p.get("spots", [])},
                                   "judgeMode": p.get("judgeMode")}

    def ids(self):
        return list(self.packs)

    def all_spot_keys(self):
        return [f"{pid}/{sid}" for pid, p in self.packs.items() for sid in p["spots"]]

    def check_spot_key(self, key):
        """spotKey を今あるパック・スポットと照らし合わせる。問題があれば理由の文、なければ None"""
        if not looks_like_spot_key(key):
            return "spotKey の形ではない（<パックのid>/<spotId>）"
        pid, sid = key.split("/", 1)
        if pid not in self.packs:
            return f"パックの id「{pid}」がない"
        if sid not in self.packs[pid]["spots"]:
            return f"パック「{pid}」にスポットの id「{sid}」がない"
        return None

    def spot(self, key):
        pid, sid = key.split("/", 1)
        return self.packs[pid]["spots"][sid]


# ---- 日時の分類（⑤「分け方の約束」） ----
class Calendar:
    """祝日表（crowd/holidays.csv）を使って、日付を平日／休日に分ける。
    年末年始（12/29〜1/3）は祝日表に入れず、ここで別に判定する"""

    def __init__(self, holidays):
        # holidays：{date: 名前}。祝日表は1年ずつまとめて入れるので、
        # 入っている最初の年の1月1日から、最後の年の12月31日までを「確かめ済み」とする
        self.holidays = dict(holidays)
        self.first = date(min(self.holidays).year, 1, 1) if self.holidays else None
        self.last = date(max(self.holidays).year, 12, 31) if self.holidays else None

    @classmethod
    def load(cls, path=os.path.join(CROWD_DIR, "holidays.csv")):
        _, rows = read_csv(path)
        return cls({date.fromisoformat(r["date"]): r["name"] for r in rows})

    def is_holiday(self, d):
        return d in self.holidays

    @staticmethod
    def is_year_end(d):
        return (d.month == 12 and d.day >= 29) or (d.month == 1 and d.day <= 3)

    def holiday_unknown(self, d):
        """祝日表の対象期間（最初の年〜最後の年）の外か（その日は祝日かどうか分からないので「祝日未確認」の印を付ける）"""
        return self.last is None or d < self.first or d > self.last

    def classify(self, d):
        """日付の分類。day_type：wd（平日）／off（土日・祝日・年末年始）。
        祝日表の範囲外の日は、土日と年末年始だけを休日にして holiday_unknown を True にする"""
        if isinstance(d, datetime):
            d = d.date()
        unknown = self.holiday_unknown(d)
        holiday = (not unknown) and self.is_holiday(d)
        year_end = self.is_year_end(d)
        weekend = d.weekday() >= 5
        return {
            "day_type": "off" if (weekend or holiday or year_end) else "wd",
            "is_holiday": holiday,
            "holiday_name": self.holidays.get(d, "") if holiday else "",
            "is_year_end": year_end,
            "is_weekend": weekend,
            "holiday_unknown": unknown,
        }

    def day_type(self, d):
        return self.classify(d)["day_type"]

    def expiry_warning(self, today=None, months=3):
        """祝日表の最後の日まで、残り months か月を切っていれば警告の文を返す"""
        today = today or date.today()
        if self.last is None:
            return "祝日表が空です"
        if self.last < add_months(today, months):
            return f"祝日表は {self.last.isoformat()} までです。残り{months}か月を切りました。翌年の祝日を crowd/holidays.csv に足してください"
        return None


def add_months(d, n):
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    last_day = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m, min(d.day, last_day))


def time_band(t):
    """時間帯：am（7〜10時）／day（10〜16時）／pm（16〜19時）／out（それ以外。普段の評価には使わない）。
    t は datetime か、時（小数可。例 9.5＝9時30分）"""
    h = t.hour + t.minute / 60 + t.second / 3600 if isinstance(t, datetime) else float(t)
    if 7 <= h < 10:
        return "am"
    if 10 <= h < 16:
        return "day"
    if 16 <= h < 19:
        return "pm"
    return "out"


def season(d):
    """季節：spring（3〜5月）／summer（6〜8月）／autumn（9〜11月）／winter（12〜2月）"""
    m = d.month
    if 3 <= m <= 5:
        return "spring"
    if 6 <= m <= 8:
        return "summer"
    if 9 <= m <= 11:
        return "autumn"
    return "winter"


def slot(cal, dt):
    """区分 k（曜日×時間帯。例 wd-am）。時間帯が out のときは None（普段の評価に使わない）"""
    band = time_band(dt)
    if band == "out":
        return None
    return f"{cal.day_type(dt)}-{band}"


# =====================================================================
# 段階3a：外部情報の取り込み（第4版の②④⑤の6）
# 取り込んだデータの保存先（private-data/crowd。GitHub に上げない）の決まりは、ここ1か所だけに書く。
# どのスクリプトも、保存先のファイルの場所を自分で組み立てず、store_file()・staging_file() を使う
# =====================================================================
import hashlib   # noqa: E402

STORE_DIR = os.path.join(ROOT, "private-data", "crowd")
LOCK_NAME = ".apply.lock"   # 承認・取得・集計（review.py --apply・fetch.py・aggregate.py）の途中の印（あるあいだ、ほかは止まる）

# 保存先のファイルの列（設計書のとおり。ただし fetch_log.csv の rows_discovery・rows_unmatched_discovery は
# 2026-12-21 に足した列。ほかの列は足さない。変えた点は docs/crowd-import.md の「設計書第4版からの変更点」）
STORE_COLUMNS = {
    # A. 記録（後ろに行を足すだけ）
    "fetch_log.csv": ["fetch_id", "source_id", "fetched_at", "method", "url", "raw_path", "sha256", "bytes", "parser",
                      "rows_spot", "rows_region", "rows_unmatched", "rows_discovery", "rows_unmatched_discovery",
                      "result", "by", "note"],
    "reviews.csv": ["review_id", "target_type", "target_id", "action", "before", "after", "reason", "by", "at"],
    # B. 本体（review.py --apply だけが書く。staging/ にも同じ列のファイルを置く）
    "spot_obs.csv": ["obs_id", "fetch_id", "source_id", "spot_key", "match", "match_score", "metric", "value", "unit",
                     "period_start", "period_end", "day_type", "time_band", "is_event", "published_at", "status", "note"],
    "region_obs.csv": ["obs_id", "fetch_id", "source_id", "region_id", "data_domain", "metric", "value", "unit",
                       "period_start", "period_end", "day_type", "is_event", "published_at", "status", "note"],
    "discovery_obs.csv": ["obs_id", "fetch_id", "source_id", "spot_key", "data_domain", "metric", "value", "unit",
                          "period_start", "period_end", "published_at", "observed_at", "match", "match_score",
                          "status", "note"],
    "discovery_source_details.csv": ["obs_id", "external_id", "author_id", "source_url", "license", "published_at",
                                     "raw_reference"],
    # D. 人が書く物（スクリプトは、ないときに見出しだけを作るだけ）
    "admin_observations.csv": ["spot_key", "visited_at", "crowd", "comfort", "observer", "note"],
}
OBS_FILES = ("spot_obs.csv", "region_obs.csv", "discovery_obs.csv")          # 1行ごとに status を持つ本体
BODY_FILES = OBS_FILES + ("discovery_source_details.csv",)                   # review.py --apply が書く本体
# staging/ の中だけで使う作業用のファイル（設計書の staging/ の中。人は書き込まない）
STAGING_EXTRA = {
    "skipped.csv": ["fetch_id", "line", "reason"],           # A. 形をそろえるときに行を作らなかった理由
    "check_flags.csv": ["obs_id", "flag", "detail"],         # C. check.py が作り直す確認の印
}
UNMATCHED_COLUMNS = ["obs_id", "file", "source_id", "raw_name", "data_domain", "metric", "value", "note"]   # C
STATUS_COLUMNS = ["source_id", "name", "data_domain", "status", "license_status", "api_status", "terms_checked_at",
                  "can_fetch", "why_not", "last_fetched_at", "last_result", "last_note", "fetch_count"]     # C
# 設計書第4版の raw/（原本の保存）は、2026-12-20 の方針で使わない（原本を保存しない）
STORE_DIRS = ("staging", "review_sheets", "build", "backup")
RAW_DIR = "raw"     # 作らない。あれば validate.py が誤りとして知らせる

# 保存しない列（2026-12-20 の方針）。列は設計の形のまま残し、いつも空欄にする
#   原本の場所（raw_path・raw_reference）、写真の id（external_id）、投稿者の id（author_id。ハッシュも含む）、
#   写真ごとの URL（source_url）
NEVER_STORE = {
    "fetch_log.csv": ("raw_path",),
    "discovery_source_details.csv": ("external_id", "author_id", "source_url", "raw_reference"),
}

# 一時フォルダ：処理の途中だけファイルが要るときに使い、終わったら必ず消す。
# 強制終了で残った物は、次に fetch.py を動かしたときの最初に消す（clean_tmp）
TMP_DIR = "tmp"


def clean_tmp(store):
    """保存先の tmp/ に残っている一時ファイルを消す。消したファイルの数を返す"""
    p = os.path.join(store, TMP_DIR)
    if not os.path.exists(p):
        return 0
    n = sum(len(files) for _, _, files in os.walk(p))
    import shutil
    shutil.rmtree(p)
    return n


class temp_dir:
    """with temp_dir(store) as d: … の中だけ使える一時フォルダ。成功しても失敗しても最後に消す"""

    def __init__(self, store):
        import uuid
        self.root = os.path.join(store, TMP_DIR)
        self.path = os.path.join(self.root, uuid.uuid4().hex)

    def __enter__(self):
        os.makedirs(self.path)
        return self.path

    def __exit__(self, *exc):
        import shutil
        shutil.rmtree(self.path, ignore_errors=True)
        try:
            os.rmdir(self.root)   # 空なら tmp/ も消す
        except OSError:
            pass
        return False

MATCH_KINDS = {"id", "alias", "geo", "name", "name_geo", "manual", "unmatched", "ignored"}

# 指標（metric）と単位。値の意味が違う物を混ぜないため、決まった物だけを受け付ける
METRICS = {
    "crowd": {"visitors_year": "人", "visitors_month": "人", "visitors_day": "人", "wait_min": "分", "level5": "段階"},
    "photo": {"photo_count": "枚", "contributor_count": "人", "photo_recent_count": "枚", "geo_match_count": "枚"},
    "review": {"review_count": "件", "rating_avg": "点", "positive_rate": "割合", "negative_rate": "割合",
               "appeal_scenery": "割合", "appeal_history": "割合", "appeal_nature": "割合",
               "appeal_atmosphere": "割合", "appeal_locality": "割合", "crowd_mention_rate": "割合"},
    "official": {"official_listed": "有無", "official_feature_level": "段階", "guidebook_level": "段階",
                 "model_course_count": "件", "official_event_count": "件"},
}
# 参考用の指標：保存・承認はできるが、混雑の判定・外部穴場スコアの計算には使わない（段階4・6の計算でも読まない）
REFERENCE_ONLY_METRICS = {"crowd_mention_rate", "official_event_count"}
# 口コミの本文を分析して作る指標：本文の分析が利用条件で認められた情報源だけ（模擬の情報源は集計済みの値を受け取るだけ）
TEXT_ANALYSIS_METRICS = {"positive_rate", "negative_rate", "appeal_scenery", "appeal_history", "appeal_nature",
                         "appeal_atmosphere", "appeal_locality", "crowd_mention_rate"}
TEXT_OK_PHRASE = "本文の分析：可"   # sources.csv の terms_note にこの言葉があり、license_status=confirmed のときだけ認める

# 知名度と魅力の観点（⑤の4。観点の英語の名前は 2026-12-20 に開発者が決定）
RATING_ITEMS = {
    "fame": {"official_site", "guidebook", "model_course", "search_trend", "general_recognition"},
    "appeal": {"scenery", "history", "culture", "nature", "art", "architecture", "experience", "atmosphere",
               "locality", "learning"},
}
RATING_MAX = {"fame": 2, "appeal": 3}
RATING_STATUS = {"unrated", "provisional", "confirmed"}

# crowd/params.csv に入れる取り込み用の値（どれも設計書の仮の値）
PARAM_NAMES = {"match_radius_m", "stale_reject_years", "stale_flag_years", "change_flag_ratio", "review_min_text"}
# 段階4b：混雑の評価（crowd_eval.py）に使う値。どれも設計書第4版⑤の仮の初期値（params.csv に「仮・未定」と書いてある）
EVAL_PARAM_NAMES = {
    "eval_n0", "eval_sigma", "eval_sigma_min_days", "eval_half_life_days", "eval_max_age_days",
    "eval_ext_k", "eval_ext_cap_source", "eval_ext_cap_total", "eval_ext_full_years", "eval_ext_max_years",
    "eval_ext_min_factor", "eval_conflict_diff", "eval_l4_diff", "eval_pass_points", "eval_l2_days",
    "eval_l2_newest_days", "eval_l3_days", "eval_l3_responses", "eval_l3_rho", "eval_l3_span_days",
    "eval_l3_newest_days", "eval_l3_max_day_share", "eval_l4_days", "eval_l4_seasons", "eval_comfort_alpha",
    "eval_season_min_days",
}


class StoreError(Exception):
    """保存先の決まりに合わないので、何も書かずに止める"""


class StoreLocked(StoreError):
    pass


def is_mock_source(source_id):
    return source_id.startswith("mock-")


def is_mock_store(store):
    """模擬データ用の保存先か（フォルダの名前が -mock で終わる）"""
    return os.path.basename(os.path.normpath(store)).endswith("-mock")


def store_file(store, name):
    return os.path.join(store, name)


def staging_file(store, name):
    return os.path.join(store, "staging", name)


def lock_path(store):
    return os.path.join(store, LOCK_NAME)


def assert_unlocked(store):
    """承認・取得・集計の途中（.apply.lock がある）なら止める。不整合なデータを読み書きしないため"""
    if os.path.exists(lock_path(store)):
        raise StoreLocked("承認・取得・集計の処理（review.py --apply・fetch.py・aggregate.py）が動いているか、"
                          "途中で止まっている可能性があります。動いていなければ、先に python tools/crowd/review.py --recover "
                          "を実行してください")


def assert_store_ready(store):
    if not os.path.isdir(store) or not os.path.isdir(os.path.join(store, "staging")):
        raise StoreError(f"保存先がありません（{store}）。先に init_store.py で用意してください")
    assert_unlocked(store)


def check_store_for_source(store, source_id):
    """模擬の情報源は -mock の保存先だけ、本物の情報源は -mock 以外の保存先だけ。合わなければ理由"""
    if is_mock_source(source_id) and not is_mock_store(store):
        return "模擬の情報源（mock-）は、名前が -mock で終わる保存先にしか書けません"
    if not is_mock_source(source_id) and is_mock_store(store):
        return "本物の情報源は、模擬データ用の保存先（-mock）には書けません"
    return None


def read_store_csv(path, columns):
    """保存先の CSV を読む。ないときは []。見出しが設計と違えば StoreError（書き込みもしない）"""
    if not os.path.exists(path):
        return []
    header, rows = read_csv(path)
    if header != columns:
        raise StoreError(f"{os.path.basename(path)} の列が設計と違います。何も書かずに止めます")
    return rows


def csv_text(columns, rows, header=True):
    import io
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    if header:
        w.writerow(columns)
    for r in rows:
        w.writerow([r.get(c, "") for c in columns])
    return buf.getvalue()


def append_rows(path, columns, rows):
    """A（記録）のファイルに、後ろから行を足すだけ。今ある行は変えない。
    ないときは見出しを付けて作る。見出しが違えば止める"""
    if not rows:
        return
    if os.path.exists(path):
        read_store_csv(path, columns)   # 見出しの確かめ
        with open(path, "rb") as f:
            f.seek(0, 2)
            ends_newline = f.tell() == 0
            if f.tell():
                f.seek(-1, 2)
                ends_newline = f.read(1) == b"\n"
        with open(path, "a", encoding="utf-8", newline="") as f:
            if not ends_newline:
                f.write("\n")
            f.write(csv_text(columns, rows, header=False))
    else:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8-sig", newline="") as f:   # BOM 付き：Excel で文字化けしない
            f.write(csv_text(columns, rows))


def appended_bytes(path, columns, rows):
    """A（記録）のファイルの後ろに行を足した「新しい中身」を作る（ファイルには書かない）。
    今の中身はそのまま先頭に残す。ないときは見出しを付けた中身。足す行がなく、ファイルもなければ None"""
    if os.path.exists(path):
        read_store_csv(path, columns)   # 見出しの確かめ
        with open(path, "rb") as f:
            old = f.read()
        if not rows:
            return old
        if old and not old.endswith(b"\n"):
            old += b"\n"
        return old + csv_text(columns, rows, header=False).encode("utf-8")
    if not rows:
        return None
    return b"\xef\xbb\xbf" + csv_text(columns, rows).encode("utf-8")   # BOM 付き：Excel で文字化けしない


def write_generated(path, columns, rows):
    """C（作り直す出力）のファイルを書く。人が書き込まない物だけに使う"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        f.write(csv_text(columns, rows))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def now():
    """今の日時（日本時間）。テストでは環境変数 CROWD_TEST_NOW で固定できる"""
    from datetime import timezone
    s = os.environ.get("CROWD_TEST_NOW")
    if s:
        return datetime.fromisoformat(s)
    return datetime.now(timezone(timedelta(hours=9))).replace(microsecond=0)


def load_sources(crowd_dir=CROWD_DIR):
    _, rows = read_csv(os.path.join(crowd_dir, "sources.csv"))
    return {r["source_id"]: r for r in rows}


def load_params(crowd_dir=CROWD_DIR):
    """crowd/params.csv を読み、名前ごとに一番新しい版の値を返す。取り込みに要る値がなければ StoreError"""
    path = os.path.join(crowd_dir, "params.csv")
    if not os.path.exists(path):
        raise StoreError("crowd/params.csv がありません")
    _, rows = read_csv(path)
    best = {}
    for r in rows:
        try:
            v, ver = float(r["value"]), int(r["version"] or 0)
        except ValueError:
            continue
        if r["name"] not in best or ver >= best[r["name"]][1]:
            best[r["name"]] = (v, ver)
    missing = PARAM_NAMES - set(best)
    if missing:
        raise StoreError("crowd/params.csv に値がありません：" + "、".join(sorted(missing)))
    return {k: v for k, (v, _) in best.items()}


def load_eval_params(crowd_dir=CROWD_DIR):
    """load_params に加えて、混雑の評価に要る値（EVAL_PARAM_NAMES）がそろっているかを確かめる（段階4b）"""
    p = load_params(crowd_dir)
    missing = EVAL_PARAM_NAMES - set(p)
    if missing:
        raise StoreError("crowd/params.csv に混雑の評価の値がありません：" + "、".join(sorted(missing)))
    return p


def fetch_problem(src, store):
    """その情報源を今取り込んでよいか。だめなら理由の文、よければ None（設計書④の1）"""
    if src is None:
        return "sources.csv にない情報源です"
    if src["status"] != "active":
        return f"status が {src['status'] or '空'} です（active の情報源だけ取り込めます）"
    if not src["terms_checked_at"]:
        return "利用条件を確かめた日（terms_checked_at）がありません"
    if src["license_status"] != "confirmed":
        return f"利用条件が確認済みではありません（license_status={src['license_status'] or '空'}）"
    if src["acquisition_method"] == "api" and src["api_status"] != "available":
        return f"API を使える状態ではありません（api_status={src['api_status'] or '空'}）"
    return None


def text_analysis_allowed(src):
    """口コミの本文を分析した指標を受け付けてよい情報源か（模擬の情報源は集計済みの値なので受け付ける）"""
    if is_mock_source(src["source_id"]):
        return True
    return src["license_status"] == "confirmed" and TEXT_OK_PHRASE in (src["terms_note"] or "")


def distance_m(lat1, lng1, lat2, lng2):
    import math
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def next_number(ids, prefix):
    """「O-000012」のような ID の、次の番号"""
    n = 0
    for i in ids:
        if i.startswith(prefix):
            try:
                n = max(n, int(i[len(prefix):]))
            except ValueError:
                pass
    return n + 1
