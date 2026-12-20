# 混雑アンケートの回答（Googleフォームのスプレッドシート）を、学習用のCSVと統一形式のCSVに直す（開発者のPCで実行する）
#
# 使い方：
#   1. 回答のスプレッドシートを「ファイル → ダウンロード → Microsoft Excel（.xlsx）」で保存し、private-data/ に置く
#   2. 学習用のCSVにする（今までと同じ。地域ごと）：
#      python tools/survey_to_csv.py private-data/survey.xlsx kobe-sannomiya private-data/kobe/survey_observations.csv
#   3. 統一形式（private-data/crowd/survey_responses.csv）も出す：
#      python tools/survey_to_csv.py private-data/survey.xlsx kobe-sannomiya private-data/kobe/survey_observations.csv --unified
#      python tools/survey_to_csv.py private-data/survey.xlsx --unified        … 統一形式だけ（全地域）
#   4. 観測データと一緒に学習する：
#      python tools/train_crowd.py data/packs/kobe.json private-data/kobe/観測.csv private-data/kobe/survey_observations.csv
#
# - フォームの質問の名前は region・spot・datetime・level・weather・temp・pred・version・comfort・schema（js/survey.js と同じ）
#   comfort・schema は v0.18.0 で足した。前の形のフォーム（8問）の回答も、そのまま読める（schema 1・快適度は空欄）
# - 学習用のCSV：指定した地域の回答だけ。まったく同じ回答（二重送信）は1つにまとめる。出力の形は今までと同じ
# - 統一形式（設計書 第4版 ②の5）：全地域の回答を1行ずつ。外す回答も消さずに status=excluded・exclude_reason に理由を残す
#   外すのは次の5つだけ：混雑度が数字でない／1〜5の外／日時が読めない／スポットが地域パックにない／まったく同じ回答の二重送信
# - 不自然な回答は外さずに status=valid のまま、private-data/crowd/survey_flags.csv に理由を書く（管理者が確かめるまで、段階4の集計に使わない）
# - response_id（S-2027-000001 の形）は private-data/crowd/survey_ids.csv に記録して、何度変換しても同じ番号にする
#   （このファイルは GitHub に上げない。書き換える前に private-data/crowd/backup/ に写しを残す。戻し方は docs/crowd-data.md）
# - 回答と一緒に届く「その時のアプリの予測」と比べて、予測がどれくらい当たっていたかも表示する
import argparse
import csv
import hashlib
import os
import re
import shutil
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "crowd"))
from xlsx_to_csv import read_xlsx  # noqa: E402
import common as C  # noqa: E402

COLS = ["region", "spot", "datetime", "level", "weather", "temp", "pred", "version"]
NEW_COLS = ["comfort", "schema"]                    # v0.18.0 で足した質問
QUESTIONS = COLS + NEW_COLS
STAMP_COLS = ("タイムスタンプ", "Timestamp")          # Googleフォームが付ける「届いた日時」の列
# 混雑度（1〜5）を3段階に（tools/train_crowd.py・js/predict.js の境目 0.35／0.65 と同じ分け方）
LEVEL3 = {1: "low", 2: "low", 3: "mid", 4: "high", 5: "high"}
LABEL = {"low": "空いていそう", "mid": "普通", "high": "混んでいそう"}

UNIFIED_COLS = ["response_id", "received_at", "schema", "app_version", "pack_id", "spot_key", "visited_at",
                "day_type", "time_band", "season", "is_holiday", "is_event", "crowd", "comfort", "weather", "temp",
                "pred", "status", "exclude_reason"]
FLAG_COLS = ["response_id", "flag", "detail"]
IDS_COLS = ["response_id", "key", "received_at", "assigned_at"]
JST = "+09:00"

# 外す理由（exclude_reason）
EXCLUDE = {
    "crowd_not_number": "混雑度が数字でない",
    "crowd_out_of_range": "混雑度が1〜5の整数でない",
    "visited_at_unreadable": "日時が読めない",
    "spot_unknown": "スポットが地域パックにない",
    "duplicate": "まったく同じ回答の二重送信",
}
# 不自然な回答の印（survey_flags.csv の flag）。基準はどれも仮の値（設計書 ⑤の5）
FLAGS = {
    "burst": "同じスポットへ10分に5件以上",
    "even_interval": "同じスポットへの回答が、人の操作らしくない等間隔で届いた",
    "closed": "スポットの営業時間の外の回答",
    "outlier": "同じ日・同じ時間帯の他の回答と3段階以上違う",
    "missing_version": "アプリの版がない",
    "unknown_version": "存在しないアプリの版",
    "schema_mismatch": "回答の形（schema）とアプリの版・快適度が合わない",
    "schema_invalid": "schema が 1・2 以外",
    "comfort_invalid": "快適度が1〜5の整数でない（空欄として扱った）",
    "pred_invalid": "アプリの予測が low・mid・high 以外",
    "temp_invalid": "気温が数字でない",
    "weather_unknown": "天気がアプリの送らない言葉",
    "missing_received_at": "届いた日時（タイムスタンプ）がない",
    "visited_after_received": "回答の日時が、届いた日時より後",
}
BURST_N, BURST_MIN = 5, 10
EVEN_N, EVEN_TOL_SEC, EVEN_MAX_GAP_MIN = 4, 2, 30
OUTLIER_DIFF, OUTLIER_MIN_OTHERS = 3, 2
OUTDOOR = {"nature", "street"}   # 営業時間の外でも行ける種類（closed の印を付けない）
WEATHER_WORDS = {"", "雨"}       # アプリが送る天気（雨のときだけ「雨」）
PREDS = {"", "low", "mid", "high"}
SCHEMA2_FROM = (0, 18, 0)        # 快適度（schema 2）を送るようになった版


# ---------------- 読み取りの小道具 ----------------
def parse_dt(s):
    """「2027-01-12 10:24」などを datetime に。読めなければ None（tools/train_crowd.py と同じ書き方を受け付ける）"""
    s = (s or "").strip().replace("/", "-").replace("T", " ")
    s = re.sub(r"(Z|[+-]\d{2}:?\d{2})$", "", s)
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d %H"):
        try:
            return datetime.strptime(s, f)
        except ValueError:
            pass
    return None


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + JST if dt else ""


def parse_version(v):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (v or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def app_version(path=os.path.join(C.ROOT, "js", "app.js")):
    """js/app.js の APP_VERSION（今の版。これより新しい版の回答は「存在しない版」）"""
    with open(path, encoding="utf-8") as f:
        m = re.search(r'const APP_VERSION = "([^"]+)"', f.read())
    return parse_version(m.group(1)) if m else None


def int_1_5(s):
    """1〜5の整数なら int。数字でなければ "nan"、数字だが範囲外・小数なら "range" """
    try:
        x = float((s or "").strip())
    except ValueError:
        return "nan"
    if x != int(x) or not 1 <= x <= 5:
        return "range"
    return int(x)


# ---------------- 学習用のCSV（今までと同じ） ----------------
def to_training(head, rows, region, dst):
    idx = {c: head.index(c) for c in COLS if c in head}
    get = lambda r, c: (r[idx[c]] if c in idx else "").strip()

    seen, out, skipped = set(), [], Counter()
    pred_ok = Counter()
    for r in rows:
        if get(r, "region") != region:
            skipped["ほかの地域"] += 1
            continue
        try:
            level = int(float(get(r, "level")))
        except ValueError:
            skipped["混み具合が読めない"] += 1
            continue
        if not 1 <= level <= 5:
            skipped["混み具合が1〜5でない"] += 1
            continue
        key = tuple(get(r, c) for c in COLS)
        if key in seen:
            skipped["同じ回答の二重送信"] += 1
            continue
        seen.add(key)
        out.append([get(r, "spot"), get(r, "datetime"), level, "", get(r, "weather"), get(r, "temp"), ""])
        p = get(r, "pred")
        if p in LABEL:
            pred_ok[(p, LEVEL3[level])] += 1

    with open(dst, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["spot", "datetime", "level", "count", "weather", "temp", "event"])
        w.writerows(out)
    print(f"学習用のCSVにしました：{dst}（{region} の回答 {len(out)}件）")
    for k, v in skipped.items():
        print(f"  外した回答：{k} {v}件")
    n = sum(pred_ok.values())
    if n:
        hit = sum(v for (p, a), v in pred_ok.items() if p == a)
        print(f"アプリの予測の当たり具合（予測があった回答 {n}件）：3段階が一致 {hit / n * 100:.0f}%")
        for p in LABEL:
            row = [f"{LABEL[a]} {pred_ok[(p, a)]}" for a in LABEL]
            print(f"  予測「{LABEL[p]}」→ 実際：" + "／".join(row))
    else:
        print("（アプリの予測が付いた回答がないため、当たり具合は出していません）")


# ---------------- response_id の記録（survey_ids.csv） ----------------
class Ids:
    """回答の中身（届いた日時＋10問の答え）から作った鍵 → response_id。何度変換しても同じ番号を返す"""

    def __init__(self, path):
        self.path = path
        self.rows = []
        if os.path.exists(path):
            _, self.rows = C.read_csv(path)
        self.by_key = {r["key"]: r["response_id"] for r in self.rows}
        self.next = defaultdict(int)   # 年 → 次の番号
        for r in self.rows:
            m = re.fullmatch(r"S-(\d{4})-(\d{6})", r["response_id"])
            if m:
                self.next[m.group(1)] = max(self.next[m.group(1)], int(m.group(2)) + 1)
        self.added = []

    def get(self, key, year, received_at):
        if key in self.by_key:
            return self.by_key[key]
        n = max(1, self.next[year])
        rid = f"S-{year}-{n:06d}"
        self.next[year] = n + 1
        self.by_key[key] = rid
        row = {"response_id": rid, "key": key, "received_at": received_at,
               "assigned_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S") + JST}
        self.rows.append(row)
        self.added.append(row)
        return rid

    def save(self, backup_dir):
        """新しい番号があるときだけ書く。書く前に、今のファイルを backup_dir に写す"""
        if not self.added:
            return None
        backup = None
        if os.path.exists(self.path):
            os.makedirs(backup_dir, exist_ok=True)
            backup = os.path.join(backup_dir, f"survey_ids-{datetime.now().strftime('%Y%m%d-%H%M%S')}.csv")
            shutil.copy2(self.path, backup)
        write_csv(self.path, IDS_COLS, self.rows)
        return backup


def write_csv(path, cols, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow([r.get(c, "") for c in cols])


# ---------------- 統一形式 ----------------
def load_events(crowd_dir):
    p = os.path.join(crowd_dir, "events.csv")
    if not os.path.exists(p):
        return []
    _, rows = C.read_csv(p)
    out = []
    for r in rows:
        s, e = C.parse_date(r.get("start", "")), C.parse_date(r.get("end", "") or r.get("start", ""))
        if s and e:
            out.append({"start": s, "end": e, "spot_key": r.get("spot_key", ""), "region_id": r.get("region_id", "")})
    return out


def load_spot_regions(crowd_dir):
    p = os.path.join(crowd_dir, "spot_regions.csv")
    out = defaultdict(set)
    if os.path.exists(p):
        _, rows = C.read_csv(p)
        for r in rows:
            out[r["spot_key"]].add(r["region_id"])
    return out


def is_event(events, spot_regions, spot_key, d):
    regions = spot_regions.get(spot_key, set())
    return any(e["start"] <= d <= e["end"] and ((e["spot_key"] and e["spot_key"] == spot_key) or
                                                (e["region_id"] and e["region_id"] in regions)) for e in events)


def build_unified(head, rows, packs, cal, events, spot_regions, ids, current_version):
    """(統一形式の行, 印の行) を返す。行の順番は届いた順"""
    qi = {c: head.index(c) for c in QUESTIONS if c in head}
    si = next((head.index(c) for c in STAMP_COLS if c in head), None)
    get = lambda r, c: (r[qi[c]] if c in qi else "").strip()

    items = []
    for n, r in enumerate(rows):
        ans = {c: get(r, c) for c in QUESTIONS}
        stamp_raw = (r[si] if si is not None and si < len(r) else "").strip()
        items.append({"n": n, "ans": ans, "stamp_raw": stamp_raw, "received": parse_dt(stamp_raw),
                      "visited": parse_dt(ans["datetime"])})
    # 届いた順（タイムスタンプがない回答は最後に、元の順で）
    items.sort(key=lambda x: (x["received"] is None, x["received"] or datetime.min, x["n"]))

    out, flags, seen, occurrence = [], [], {}, Counter()
    for it in items:
        a, received, visited = it["ans"], it["received"], it["visited"]
        content = tuple(a[c] for c in QUESTIONS)
        base = "|".join((it["stamp_raw"],) + content)
        occurrence[base] += 1
        key = hashlib.sha256(f"{base}|{occurrence[base]}".encode("utf-8")).hexdigest()[:20]
        year = str((received or visited or datetime.now()).year)
        rid = ids.get(key, year, iso(received))
        flag = lambda f, detail="": flags.append({"response_id": rid, "flag": f, "detail": detail or FLAGS[f]})

        reasons = []
        crowd = int_1_5(a["level"])
        if crowd == "nan":
            reasons.append("crowd_not_number")
        elif crowd == "range":
            reasons.append("crowd_out_of_range")
        if visited is None:
            reasons.append("visited_at_unreadable")
        spot_key = f"{a['region']}/{a['spot']}"
        if packs.check_spot_key(spot_key):
            reasons.append("spot_unknown")
        if content in seen:
            reasons.append(f"duplicate:{seen[content]}")
        else:
            seen[content] = rid
        status = "excluded" if reasons else "valid"

        # 快適度・schema（外す理由にはしない）
        comfort = int_1_5(a["comfort"]) if a["comfort"] else ""
        if comfort in ("nan", "range"):
            comfort = ""
        schema = a["schema"] or "1"

        row = {"response_id": rid, "received_at": iso(received), "schema": schema, "app_version": a["version"],
               "pack_id": a["region"], "spot_key": spot_key, "visited_at": iso(visited),
               "crowd": crowd if isinstance(crowd, int) else a["level"], "comfort": comfort,
               "weather": a["weather"], "temp": a["temp"], "pred": a["pred"], "status": status,
               "exclude_reason": ";".join(reasons)}
        if visited:
            c = cal.classify(visited)
            row.update({"day_type": c["day_type"], "time_band": C.time_band(visited), "season": C.season(visited),
                        # 祝日表の期間の外は、祝日かどうか分からないので空欄（祝日未確認）
                        "is_holiday": "" if c["holiday_unknown"] else int(c["is_holiday"]),
                        "is_event": int(is_event(events, spot_regions, spot_key, visited.date()))})
        out.append(row)

        if status != "valid":
            continue
        # ---- 不自然な回答の印（外さない） ----
        if a["comfort"] and row["comfort"] == "":
            flag("comfort_invalid", f"{FLAGS['comfort_invalid']}：{a['comfort']}")
        if a["schema"] not in ("", "1", "2"):
            flag("schema_invalid", f"{FLAGS['schema_invalid']}：{a['schema']}")
        ver = parse_version(a["version"])
        if not a["version"]:
            flag("missing_version")
        elif ver is None or (current_version and ver > current_version):
            flag("unknown_version", f"{FLAGS['unknown_version']}：{a['version']}")
        if ver and schema in ("1", "2"):
            if (schema == "2") != (ver >= SCHEMA2_FROM) or (schema == "1" and row["comfort"] != ""):
                flag("schema_mismatch", f"{FLAGS['schema_mismatch']}：schema {schema}・版 {a['version']}・快適度 {row['comfort'] or 'なし'}")
        if a["pred"] not in PREDS:
            flag("pred_invalid", f"{FLAGS['pred_invalid']}：{a['pred']}")
        if a["temp"]:
            try:
                float(a["temp"])
            except ValueError:
                flag("temp_invalid", f"{FLAGS['temp_invalid']}：{a['temp']}")
        if a["weather"] not in WEATHER_WORDS:
            flag("weather_unknown", f"{FLAGS['weather_unknown']}：{a['weather']}")
        if received is None:
            flag("missing_received_at")
        elif visited > received + timedelta(minutes=5):
            flag("visited_after_received", f"{FLAGS['visited_after_received']}：{iso(visited)} ＞ {iso(received)}")
        spot = packs.spot(spot_key)
        op = spot.get("open")
        h = visited.hour + visited.minute / 60
        if op and op[1] < 24 and spot.get("type") not in OUTDOOR and not (op[0] <= h < op[1]):
            flag("closed", f"{FLAGS['closed']}：{visited.strftime('%H:%M')}（目安 {op[0]}〜{op[1]}時"
                           f"{'・営業時間は未確認' if spot.get('hoursGuess') else ''}）")

    flags += group_flags(out)
    return out, flags


def group_flags(out):
    """複数の回答を見比べて付ける印（短い時間の集中・等間隔・他の回答から外れる）"""
    flags = []
    valid = [r for r in out if r["status"] == "valid"]
    by_spot = defaultdict(list)
    for r in valid:
        if r["received_at"]:
            by_spot[r["spot_key"]].append((parse_dt(r["received_at"]), r["response_id"]))
    for sk, lst in by_spot.items():
        lst.sort()
        hit = set()
        j = 0
        for i in range(len(lst)):
            while lst[i][0] - lst[j][0] > timedelta(minutes=BURST_MIN):
                j += 1
            if i - j + 1 >= BURST_N:
                hit.update(rid for _, rid in lst[j:i + 1])
        flags += [{"response_id": rid, "flag": "burst", "detail": f"{FLAGS['burst']}（{sk}）"} for _, rid in lst if rid in hit]
        # 等間隔：続けて届いた EVEN_N 件の間隔が、どれも±2秒の中でそろっている
        even = set()
        for i in range(len(lst) - EVEN_N + 1):
            win = lst[i:i + EVEN_N]
            gaps = [(win[k + 1][0] - win[k][0]).total_seconds() for k in range(EVEN_N - 1)]
            if max(gaps) <= EVEN_MAX_GAP_MIN * 60 and max(gaps) - min(gaps) <= EVEN_TOL_SEC:
                even.update(rid for _, rid in win)
        flags += [{"response_id": rid, "flag": "even_interval", "detail": f"{FLAGS['even_interval']}（{sk}）"} for _, rid in lst if rid in even]
    # 他の回答から外れる：同じスポット・同じ日・同じ時間帯の、ほかの回答（2件以上）の中央値と3段階以上違う
    groups = defaultdict(list)
    for r in valid:
        if r["visited_at"] and r["time_band"] != "out":
            groups[(r["spot_key"], r["visited_at"][:10], r["time_band"])].append(r)
    for (sk, d, band), lst in groups.items():
        for r in lst:
            others = [o["crowd"] for o in lst if o is not r]
            if len(others) >= OUTLIER_MIN_OTHERS:
                med = statistics.median(others)
                if abs(r["crowd"] - med) >= OUTLIER_DIFF:
                    flags.append({"response_id": r["response_id"], "flag": "outlier",
                                  "detail": f"{FLAGS['outlier']}（{d} {band}：この回答 {r['crowd']}、ほかの中央値 {med:g}）"})
    return flags


def to_unified(head, rows, a):
    packs = C.Packs(a.packs)
    cal = C.Calendar.load(os.path.join(a.crowd_dir, "holidays.csv"))
    ids = Ids(os.path.join(a.out_dir, "survey_ids.csv"))
    out, flags = build_unified(head, rows, packs, cal, load_events(a.crowd_dir), load_spot_regions(a.crowd_dir),
                               ids, app_version(a.app))
    backup = ids.save(os.path.join(a.out_dir, "backup"))
    resp_path = os.path.join(a.out_dir, "survey_responses.csv")
    flag_path = os.path.join(a.out_dir, "survey_flags.csv")
    write_csv(resp_path, UNIFIED_COLS, out)
    write_csv(flag_path, FLAG_COLS, flags)

    valid = [r for r in out if r["status"] == "valid"]
    print(f"統一形式にしました：{resp_path}（{len(out)}件：有効 {len(valid)}・外した {len(out) - len(valid)}）")
    sch = Counter(r["schema"] for r in valid)
    print(f"  回答の形：schema 1（快適度なし）{sch.get('1', 0)}件・schema 2（快適度あり）{sch.get('2', 0)}件"
          f"・快適度の回答 {sum(1 for r in valid if r['comfort'] != '')}件")
    reasons = Counter(x.split(":")[0] for r in out for x in r["exclude_reason"].split(";") if x)
    for k, v in reasons.items():
        print(f"  外した理由：{EXCLUDE.get(k, k)} {v}件")
    unknown_holiday = sum(1 for r in valid if r["visited_at"] and r["is_holiday"] == "")
    if unknown_holiday:
        print(f"  ⚠ 祝日表の期間の外の回答 {unknown_holiday}件（is_holiday は空欄＝祝日未確認。crowd/holidays.csv を足して変換し直してください）")
    fc = Counter(f["flag"] for f in flags)
    print(f"要確認の印：{flag_path}（{len(flags)}件。status は valid のまま。管理者が確かめるまで集計に使わない）")
    for k, v in fc.items():
        print(f"  {FLAGS.get(k, k)} {v}件")
    print(f"response_id：新しく {len(ids.added)}件に番号を付けました（記録：{ids.path}）")
    if backup:
        print(f"  書き換える前の記録の写し：{backup}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="混雑アンケートの回答（.xlsx）を、学習用のCSV・統一形式のCSVに直す")
    ap.add_argument("src", help="回答のスプレッドシート（.xlsx）")
    ap.add_argument("region", nargs="?", help="学習用のCSVにする地域（地域パックの id）")
    ap.add_argument("dst", nargs="?", help="学習用のCSVの出力先")
    ap.add_argument("--unified", action="store_true", help="統一形式（survey_responses.csv・survey_flags.csv）も出す")
    ap.add_argument("--out-dir", default=os.path.join(C.ROOT, "private-data", "crowd"), help="統一形式の出力先のフォルダ")
    ap.add_argument("--packs", default=C.PACKS_DIR, help=argparse.SUPPRESS)
    ap.add_argument("--crowd-dir", default=C.CROWD_DIR, help=argparse.SUPPRESS)
    ap.add_argument("--app", default=os.path.join(C.ROOT, "js", "app.js"), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if bool(a.region) != bool(a.dst) or (not a.region and not a.unified):
        print("使い方：python tools/survey_to_csv.py 回答.xlsx 地域のid 出力.csv [--unified]")
        print("　　　　python tools/survey_to_csv.py 回答.xlsx --unified")
        return 1

    head, rows = read_xlsx(a.src, date_cols=("datetime",), sec_cols=STAMP_COLS)
    missing = [c for c in ("region", "spot", "datetime", "level") if c not in head]
    if missing:
        print(f"フォームの質問の名前が足りません：{', '.join(missing)}（js/survey.js の説明を見てください）")
        return 1
    if a.region:
        to_training(head, rows, a.region, a.dst)
    if a.unified:
        to_unified(head, rows, a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
