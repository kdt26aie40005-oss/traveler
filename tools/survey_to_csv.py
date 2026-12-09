# 混雑アンケートの回答（Googleフォームのスプレッドシート）を、学習用のCSVに直す（開発者のPCで実行する）
#
# 使い方：
#   1. 回答のスプレッドシートを「ファイル → ダウンロード → Microsoft Excel（.xlsx）」で保存し、private-data/ に置く
#   2. python tools/survey_to_csv.py private-data/survey.xlsx kobe-sannomiya private-data/kobe/survey_observations.csv
#   3. 観測データと一緒に学習する：
#      python tools/train_crowd.py data/packs/kobe.json private-data/kobe/観測.csv private-data/kobe/survey_observations.csv
#
# - フォームの質問の名前は region・spot・datetime・level・weather・temp・pred・version（js/survey.js と同じ）
# - 指定した地域（地域パックの id）の回答だけを取り出す
# - まったく同じ回答が続けて届いたもの（二重送信）は1つにまとめる
# - 回答と一緒に届く「その時のアプリの予測」と比べて、予測がどれくらい当たっていたかも表示する
import csv
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(__file__))
from xlsx_to_csv import read_xlsx  # noqa: E402

COLS = ["region", "spot", "datetime", "level", "weather", "temp", "pred", "version"]
# 混雑度（1〜5）を3段階に（tools/train_crowd.py・js/predict.js の境目 0.35／0.65 と同じ分け方）
LEVEL3 = {1: "low", 2: "low", 3: "mid", 4: "high", 5: "high"}
LABEL = {"low": "空いていそう", "mid": "普通", "high": "混んでいそう"}


def main():
    if len(sys.argv) < 4:
        print("使い方：python tools/survey_to_csv.py 回答.xlsx 地域のid 出力.csv")
        sys.exit(1)
    src, region, dst = sys.argv[1], sys.argv[2], sys.argv[3]
    head, rows = read_xlsx(src, date_cols=("datetime",))
    missing = [c for c in ("region", "spot", "datetime", "level") if c not in head]
    if missing:
        print(f"フォームの質問の名前が足りません：{', '.join(missing)}（js/survey.js の説明を見てください）")
        sys.exit(1)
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


if __name__ == "__main__":
    main()
