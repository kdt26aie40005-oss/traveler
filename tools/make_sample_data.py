# 見本（作り物）の混雑データを作る（学習の仕組みを試すためだけに使う。本物のデータではない）
#
# 使い方：python tools/make_sample_data.py data/packs/kamakura.json private-data/kamakura/sample_observations.csv
#
# 手で作ったスポット（有名所と、もとからの穴場）について、1年分・1日数回の「混雑度（1〜5）」を作る。
# 決まったくせ（土日の昼は混む・雨だと外の場所は空く・紅葉の月は混む など）を入れてあるので、
# 学習した結果がそのくせを読み取れているかで、仕組みが正しく動いているかを確かめられる。
import csv
import json
import math
import os
import random
import sys
from datetime import date, timedelta

random.seed(1)
PEAK = {"shrine": 11.5, "temple": 12.5, "street": 14.0, "nature": 11.0, "museum": 13.5, "history": 12.0}
MONTH = [1.15, 0.75, 0.9, 1.15, 1.2, 1.1, 0.9, 0.9, 0.85, 1.0, 1.2, 1.15]
RAIN_EFF = {"nature": -0.25, "street": -0.15, "museum": 0.1}


def main():
    pack_path, out = sys.argv[1], sys.argv[2]
    with open(pack_path, encoding="utf-8") as f:
        pack = json.load(f)
    spots = [s for s in pack["spots"] if s.get("src") != "osm"]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    start = date(2025, 12, 1)
    n = 0
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["spot", "datetime", "level", "count", "weather", "temp", "event"])
        for i in range(365):
            d = start + timedelta(days=i)
            off = d.weekday() >= 5
            rainy = random.random() < 0.3
            weather = random.choice(["雨", "雨", "くもり"]) if rainy else random.choice(["晴れ", "晴れ", "くもり"])
            if weather == "くもり" and rainy:
                rainy = False
            base_t = 16 - 10 * math.cos((d.timetuple().tm_yday - 20) / 365 * 2 * math.pi)
            event = 1 if (d.month == 1 and d.day <= 3) else ""
            for s in spots:
                for h in random.sample(range(8, 18), 3):   # 1日3回くらい見に行った想定
                    if not (s["open"][0] <= h < s["open"][1]):
                        continue
                    curve = math.exp(-((h + 0.5 - PEAK[s["type"]]) ** 2) / (2 * 2.8 ** 2))
                    v = s["pop"] * (0.3 + 0.7 * curve) * (1.6 if off else 0.9) * MONTH[d.month - 1]
                    if s["id"] == "engakuji" and d.month == 11:
                        v *= 1.4
                    if rainy:
                        v *= 1 + RAIN_EFF.get(s["type"], -0.1)
                    v += random.gauss(0, 0.08)
                    level = min(5, max(1, round(1 + v * 4)))
                    w.writerow([s["id"], f"{d.isoformat()} {h:02d}:00", level, "", weather, round(base_t + random.gauss(0, 2), 1), event])
                    n += 1
    print(f"見本データを作りました：{out}（{n}行・{len(spots)}スポット・1年分）")


if __name__ == "__main__":
    main()
