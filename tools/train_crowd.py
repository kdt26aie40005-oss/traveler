# 混雑の予測モデルを学習して、地域パックに書き込む（開発者のPCで実行する）
#
# 使い方（作業フォルダで）：
#   python tools/train_crowd.py data/packs/kamakura.json private-data/kamakura/observations.csv
#   python tools/train_crowd.py data/packs/kamakura.json 観測.csv --weather 天気.csv
#   python tools/train_crowd.py data/packs/kamakura.json 見本.csv --sample   … 見本（作り物）のデータで試すとき
#   python tools/train_crowd.py data/packs/kobe.json 観測.csv アンケート.csv   … 複数のデータをまとめて学習するとき
#
"""データの形は docs/crowd-data.md を見てください。"""
#
# しくみ（足し算のモデル）：
#   混み具合(0〜1) = スポットのふだんの混み具合
#                  ＋ 時間帯の山（平日／土日祝で別。スポットごと、データが少なければ同じ種類の平均に寄せる）
#                  ＋ 月の影響 ＋ 雨の影響（スポットの種類ごと） ＋ 気温の影響
#   データが少ないところほど、平均に寄せて（縮めて）極端な値にならないようにする。
#   LLMなどのAIは使わない。学習結果は数字の表なので、スマホでは足し算だけで予測できる。
import csv
import json
import re
import sys
from collections import defaultdict
from datetime import date, datetime

HOURS = range(6, 22)          # 予測する時間帯（6時〜21時台）
TEMP_BINS = [5, 15, 25, 30]   # 気温の区切り（5℃未満／5〜15／15〜25／25〜30／30以上）
K_BASE, K_HOUR, K_TYPE, K_GLOBAL = 5, 3, 5, 15   # 縮める強さ（大きいほど平均に寄せる）
ITER = 30
LEVELS = [0.35, 0.65]         # 空いていそう／普通／混んでいそう の境目（js/predict.js と同じ）
RAIN_WORDS = {"雨", "雪", "rain", "snow", "大雨", "小雨", "みぞれ"}

# 祝日表：この行は自動で作っています。手で直さず、crowd/holidays.csv を直してから
# python tools/crowd/gen_holidays.py --write を実行してください
HOLIDAYS = {
    "2025-01-01", "2025-01-13", "2025-02-11", "2025-02-23", "2025-02-24", "2025-03-20", "2025-04-29",
    "2025-05-03", "2025-05-04", "2025-05-05", "2025-05-06", "2025-07-21", "2025-08-11", "2025-09-15",
    "2025-09-23", "2025-10-13", "2025-11-03", "2025-11-23", "2025-11-24",
    "2026-01-01", "2026-01-12", "2026-02-11", "2026-02-23", "2026-03-20", "2026-04-29", "2026-05-03",
    "2026-05-04", "2026-05-05", "2026-05-06", "2026-07-20", "2026-08-11", "2026-09-21", "2026-09-22",
    "2026-09-23", "2026-10-12", "2026-11-03", "2026-11-23",
    "2027-01-01", "2027-01-11", "2027-02-11", "2027-02-23", "2027-03-21", "2027-03-22", "2027-04-29",
    "2027-05-03", "2027-05-04", "2027-05-05", "2027-07-19", "2027-08-11", "2027-09-20", "2027-09-23",
    "2027-10-11", "2027-11-03", "2027-11-23",
}


def day_type(d):
    """平日なら "wd"、土日・祝日・年末年始なら "off" """
    if d.weekday() >= 5 or d.isoformat() in HOLIDAYS:
        return "off"
    if (d.month == 12 and d.day >= 29) or (d.month == 1 and d.day <= 3):
        return "off"
    return "wd"


def temp_bin(t):
    if t is None:
        return None
    return sum(t >= b for b in TEMP_BINS)


def num(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_dt(s):
    s = s.strip().replace("/", "-").replace("T", " ")
    s = re.sub(r"(Z|[+-]\d{2}:?\d{2})$", "", s)   # 統一形式の「+09:00」などは外す（日本時間のまま使う）
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d %H"):
        try:
            return datetime.strptime(s, f)
        except ValueError:
            pass
    raise ValueError(f"日時の形が読めません：{s}（例：2026-11-03 14:00）")


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def load(pack, obs_path, weather_path):
    by_id = {s["id"]: s for s in pack["spots"]}
    by_name = {s["name"]: s for s in pack["spots"]}
    wx = {}
    if weather_path:
        for r in read_csv(weather_path):
            dt = parse_dt(f'{r["date"]} {r.get("hour") or 12}')
            wx[(dt.date(), dt.hour)] = (r.get("weather", ""), num(r.get("temp")))

    rows, skipped, unknown = [], defaultdict(int), defaultdict(int)
    for i, r in enumerate(read_csv(obs_path), start=2):
        # アンケートの統一形式（private-data/crowd/survey_responses.csv）も読める：
        #   spot_key（<パックのid>/<spotId>）・visited_at・crowd の列を、spot・datetime・level として使う
        if "spot_key" in r:
            if (r.get("status") or "").strip() == "excluded":
                skipped["アンケートで外した回答（status=excluded）"] += 1
                continue
            pid, _, sid = (r.get("spot_key") or "").strip().partition("/")
            if pid != pack.get("id"):
                skipped["ほかの地域パックの回答"] += 1
                continue
            r = {**r, "spot": sid, "datetime": r.get("visited_at", ""), "level": r.get("crowd", "")}
        key = (r.get("spot") or r.get("spot_id") or "").strip()
        s = by_id.get(key) or by_name.get(key)
        if not s:
            unknown[key] += 1
            continue
        if (r.get("event") or "").strip() in ("1", "yes", "true", "あり"):
            skipped["お祭り・イベントの日（学習から外す）"] += 1
            continue
        try:
            dt = parse_dt(r["datetime"])
        except (ValueError, KeyError) as e:
            skipped[f"日時が読めない（{i}行目など）"] += 1
            continue
        if dt.hour not in HOURS:
            skipped["6〜21時台以外"] += 1
            continue
        level, count = num(r.get("level")), num(r.get("count"))
        if level is None and count is None:
            skipped["混雑度も人数もない"] += 1
            continue
        w, t = (r.get("weather") or "").strip(), num(r.get("temp"))
        if (not w or t is None) and (dt.date(), dt.hour) in wx:
            w2, t2 = wx[(dt.date(), dt.hour)]
            w, t = w or w2, t if t is not None else t2
        rows.append({"s": s["id"], "type": s["type"], "d": dt.date(), "h": dt.hour, "level": level, "count": count,
                     "rain": (w in RAIN_WORDS) if w else None, "tb": temp_bin(t)})
    return rows, skipped, unknown


def normalize(rows):
    """混雑度（1〜5）はそのまま0〜1に、人数はスポットごとに多い日（上位5%）を1として0〜1にする"""
    p95 = {}
    counts = defaultdict(list)
    for r in rows:
        if r["level"] is None:
            counts[r["s"]].append(r["count"])
    for s, cs in counts.items():
        cs.sort()
        p95[s] = max(1.0, cs[min(len(cs) - 1, int(len(cs) * 0.95))])
    for r in rows:
        r["y"] = (min(5, max(1, r["level"])) - 1) / 4 if r["level"] is not None else min(1.0, r["count"] / p95[r["s"]])
    return p95


def shrink_mean(vals, k, prior=0.0):
    return (sum(vals) + k * prior) / (len(vals) + k)


def fit(rows):
    mean_all = sum(r["y"] for r in rows) / len(rows)
    spot_type = {r["s"]: r["type"] for r in rows}
    base, hour, typ_hour, month, rain, temp = {}, {}, {}, {}, {}, {}

    def pred(r, skip=None):
        v = 0.0
        if skip != "base": v += base.get(r["s"], mean_all)
        if skip != "hour": v += hour.get((r["s"], day_type(r["d"]), r["h"]), typ_hour.get((r["type"], day_type(r["d"]), r["h"]), 0.0))
        if skip != "month": v += month.get(r["d"].month, 0.0)
        if skip != "rain" and r["rain"]: v += rain.get(r["type"], 0.0)
        if skip != "temp" and r["tb"] is not None: v += temp.get(r["tb"], 0.0)
        return v

    for _ in range(ITER):
        g = defaultdict(list)
        for r in rows: g[r["s"]].append(r["y"] - pred(r, "base"))
        base = {s: shrink_mean(v, K_BASE, mean_all) for s, v in g.items()}

        g = defaultdict(list)
        for r in rows: g[(r["type"], day_type(r["d"]), r["h"])].append(r["y"] - pred(r, "hour"))
        typ_hour = {k: shrink_mean(v, K_TYPE) for k, v in g.items()}
        g = defaultdict(list)
        for r in rows: g[(r["s"], day_type(r["d"]), r["h"])].append(r["y"] - pred(r, "hour"))
        hour = {k: shrink_mean(v, K_HOUR, typ_hour.get((spot_type[k[0]], k[1], k[2]), 0.0)) for k, v in g.items()}

        g = defaultdict(list)
        for r in rows: g[r["d"].month].append(r["y"] - pred(r, "month"))
        month = {m: shrink_mean(v, K_GLOBAL) for m, v in g.items()}

        g = defaultdict(list)
        for r in rows:
            if r["rain"]: g[r["type"]].append(r["y"] - pred(r, "rain"))
        rain = {t: shrink_mean(v, K_GLOBAL) for t, v in g.items()}

        g = defaultdict(list)
        for r in rows:
            if r["tb"] is not None: g[r["tb"]].append(r["y"] - pred(r, "temp"))
        temp = {b: shrink_mean(v, K_GLOBAL) for b, v in g.items()}
        # 気温・月の平均を0にそろえる（その分はスポットのふだんの値に入る）
        for eff in (month, temp):
            if eff:
                c = sum(eff.values()) / len(eff)
                for k in eff: eff[k] -= c
    return {"mean": mean_all, "base": base, "hour": hour, "typ_hour": typ_hour, "month": month, "rain": rain, "temp": temp}, pred


def level(y):
    return 0 if y < LEVELS[0] else 1 if y < LEVELS[1] else 2


def evaluate(rows):
    """日付の新しい2割をテスト用に取っておき、古い8割で学習して当たり具合を測る"""
    days = sorted({r["d"] for r in rows})
    if len(days) < 10:
        return None
    cut = days[int(len(days) * 0.8)]
    train = [r for r in rows if r["d"] < cut]
    test = [r for r in rows if r["d"] >= cut and r["s"] in {x["s"] for x in train}]
    if not train or not test:
        return None
    _, pred = fit(train)
    sm = defaultdict(list)
    for r in train: sm[r["s"]].append(r["y"])
    sm = {s: sum(v) / len(v) for s, v in sm.items()}
    clip = lambda v: min(1.0, max(0.0, v))
    mae = sum(abs(clip(pred(r)) - r["y"]) for r in test) / len(test)
    acc = sum(level(clip(pred(r))) == level(r["y"]) for r in test) / len(test)
    mae0 = sum(abs(sm[r["s"]] - r["y"]) for r in test) / len(test)
    acc0 = sum(level(sm[r["s"]]) == level(r["y"]) for r in test) / len(test)
    return {"test_rows": len(test), "from": cut.isoformat(), "mae": mae, "acc": acc, "mae0": mae0, "acc0": acc0}


def export(m, rows, p95, pack, sample, ev):
    r3 = lambda v: round(v, 3)
    hv = lambda v: None if v is None else r3(v)
    n_spot = defaultdict(int)
    n_cell = defaultdict(int)
    for r in rows:
        n_spot[r["s"]] += 1
        n_cell[(r["s"], day_type(r["d"]), r["h"])] += 1
    hrs = list(HOURS)
    spot_type = {r["s"]: r["type"] for r in rows}
    spots = {}
    for s in sorted(n_spot):
        spots[s] = {
            "base": r3(m["base"][s]),
            # データのない時間帯は、同じ種類のスポットの平均の山を使う。それもなければ予測しない（null）
            "wd": [hv(m["hour"].get((s, "wd", h), m["typ_hour"].get((spot_type[s], "wd", h)))) for h in hrs],
            "off": [hv(m["hour"].get((s, "off", h), m["typ_hour"].get((spot_type[s], "off", h)))) for h in hrs],
            "n": n_spot[s],
            "nWd": [n_cell[(s, "wd", h)] for h in hrs],
            "nOff": [n_cell[(s, "off", h)] for h in hrs],
        }
    types = {}
    for t in sorted({r["type"] for r in rows}):
        bases = [m["base"][s] for s in n_spot if spot_type[s] == t]
        types[t] = {
            "base": r3(sum(bases) / len(bases)),
            "wd": [hv(m["typ_hour"].get((t, "wd", h))) for h in hrs],
            "off": [hv(m["typ_hour"].get((t, "off", h))) for h in hrs],
        }
    return {
        "kind": "additive-v1",
        "trained": date.today().isoformat(),
        "dataFrom": min(r["d"] for r in rows).isoformat(),
        "dataTo": max(r["d"] for r in rows).isoformat(),
        "rows": len(rows),
        "sample": sample,
        "hours": [hrs[0], hrs[-1]],
        "levels": LEVELS,
        "mean": r3(m["mean"]),
        "month": [r3(m["month"].get(i, 0.0)) for i in range(1, 13)],
        "rain": {t: r3(v) for t, v in m["rain"].items()},
        "temp": {"bins": TEMP_BINS, "eff": [r3(m["temp"].get(i, 0.0)) for i in range(len(TEMP_BINS) + 1)]},
        "types": types,
        "spots": spots,
        "eval": {k: (r3(v) if isinstance(v, float) else v) for k, v in ev.items()} if ev else None,
    }


def main():
    weather_path = sys.argv[sys.argv.index("--weather") + 1] if "--weather" in sys.argv else None
    sample = "--sample" in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith("--") and a != weather_path]
    if len(args) < 2:
        print("使い方：python tools/train_crowd.py 地域パック.json 観測データ.csv [観測データ2.csv …] [--weather 天気.csv] [--sample]")
        sys.exit(1)
    # 観測データは複数渡せる（例：観測データ＋混雑アンケートの回答 tools/survey_to_csv.py の出力）
    pack_path, obs_paths = args[0], args[1:]
    with open(pack_path, encoding="utf-8") as f:
        pack = json.load(f)

    rows, skipped, unknown = [], defaultdict(int), defaultdict(int)
    for obs_path in obs_paths:
        r, sk, un = load(pack, obs_path, weather_path)
        print(f"  {obs_path}：{len(r)}行")
        rows += r
        for k, v in sk.items(): skipped[k] += v
        for k, v in un.items(): unknown[k] += v
    print(f"読み込んだ行：{len(rows)}行")
    for k, v in skipped.items():
        print(f"  外した行：{k} {v}行")
    for k, v in list(unknown.items())[:10]:
        print(f"  ⚠ 地域パックにないスポット：「{k}」{v}行（id か名前を地域パックと合わせてください）")
    if len(rows) < 30:
        print("データが少なすぎます（30行以上必要）。地域パックは変更しませんでした。")
        sys.exit(1)

    p95 = normalize(rows)
    ev = evaluate(rows)
    if ev:
        print(f"当たり具合のテスト（{ev['from']}以降の{ev['test_rows']}行で確認）")
        print(f"  3段階が当たった割合：{ev['acc'] * 100:.0f}%（スポットの平均だけで当てた場合：{ev['acc0'] * 100:.0f}%）")
        print(f"  ずれの平均：{ev['mae']:.3f}（同：{ev['mae0']:.3f}）※0〜1の目盛りで、小さいほどよい")
        if ev["acc"] <= ev["acc0"]:
            print("  ⚠ 平均だけで当てるのと変わりません。データを増やすか、データの中身を確かめてください。")
    else:
        print("（データの日数が少ないため、当たり具合のテストは省きました）")

    m, _ = fit(rows)
    pack["model"] = export(m, rows, p95, pack, sample, ev)
    with open(pack_path, "w", encoding="utf-8") as f:
        json.dump(pack, f, ensure_ascii=False, separators=(",", ":"))
    print(f"地域パックに書き込みました：スポット{len(pack['model']['spots'])}か所分（学習結果 約{len(json.dumps(pack['model'])) // 1024}KB）")
    print("地域パックの一覧（data/packs/index.json）の version を変えると、スマホに「新しい版があります」と出ます。")


if __name__ == "__main__":
    main()
