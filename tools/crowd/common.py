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
                                   "spots": {s["id"]: s for s in p.get("spots", [])}}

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
