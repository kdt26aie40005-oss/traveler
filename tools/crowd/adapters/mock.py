# 模擬の情報源の読み方（段階3a。テストと手順書の練習だけに使う。本物のデータは読まない）
#
# 元のファイルは CSV（UTF-8）で、1行が「集計済みの値（record=obs）」か「写真1枚（record=photo）」。
#   record=obs   ：混雑の統計・口コミの集計値・公式情報の値。target_id（spotKey）か target_name（＋lat・lng）、
#                  地域単位なら region_id を持つ。crowd_mention_rate などの本文の分析の指標は analyzed_count（分析した件数）も持つ
#   record=photo ：写真1枚。external_id・author・license・published_at。位置（lat・lng）はある物だけ
# ここに挙げた列だけを読む。ほかの列（例：口コミの本文 text）は読まず、どこにも渡さない（保存しない）。
# 読んだ値は記憶の中だけで使う。投稿者（author）・写真の id（external_id）・位置（lat・lng）・写真ごとの URL（source_url）は、
# 結び付けと数えることにだけ使い、どのファイルにも書かない（2026-12-20 の方針）。受け取ったファイルは写さず、変えず、消さない。
import csv

PARSER = "mock@1"
COLUMNS = ["record", "target_id", "target_name", "lat", "lng", "region_id", "data_domain", "metric", "value", "unit",
           "period_start", "period_end", "day_type", "time_band", "is_event", "published_at", "external_id", "author",
           "source_url", "license", "analyzed_count"]
REQUIRED = {"record", "target_id", "target_name", "data_domain", "metric", "value", "unit"}


def parse(path):
    """元のファイルを読み、行の辞書のリストを返す（_line に元の行番号）。読めなければ AdapterError"""
    from . import AdapterError
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
    except (UnicodeDecodeError, OSError) as e:
        raise AdapterError(f"ファイルが読めません（{e.__class__.__name__}）")
    if not rows:
        raise AdapterError("ファイルが空です")
    header = [h.strip() for h in rows[0]]
    missing = REQUIRED - set(header)
    if missing:
        raise AdapterError("模擬の形ではありません（足りない列：" + "、".join(sorted(missing)) + "）")
    out = []
    for i, r in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in r):
            continue
        full = {h: (r[j].strip() if j < len(r) else "") for j, h in enumerate(header)}
        rec = {c: full.get(c, "") for c in COLUMNS}   # 決まった列だけを残す（本文などは捨てる）
        rec["_line"] = i
        out.append(rec)
    return out
