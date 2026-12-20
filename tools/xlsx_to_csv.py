# Excelのファイル（.xlsx）の1枚目のシートを、学習用のCSV（UTF-8）に直す（追加の道具は不要）
#
# 使い方：python tools/xlsx_to_csv.py 入力.xlsx 出力.csv
#
# Excelで「CSV」として保存すると、日本語（天気など）が「?」に化けることがあるため、
# .xlsx のまま渡してもらい、この道具でCSVにする。日付と時刻は「2026-11-03 14:00」の形にそろえる。
import csv
import re
import sys
import zipfile
from datetime import datetime, timedelta
from xml.etree import ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
EXCEL_EPOCH = datetime(1899, 12, 30)


def col_index(ref):
    letters = re.match(r"[A-Z]+", ref).group()
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_xlsx(src, date_cols=("datetime",), sec_cols=()):
    """1枚目のシートを読み、(見出し, 行の一覧) を返す。date_cols の列にあるExcelの日付は「2026-11-03 14:00」の形にする。
    sec_cols の列は秒まで残す（「2026-11-03 14:00:05」。Googleフォームのタイムスタンプなど）"""
    z = zipfile.ZipFile(src)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])))
    sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    rows = []
    for r in sheet.iter("{%s}row" % NS["m"]):
        vals = {}
        for c in r.findall("m:c", NS):
            v = c.find("m:v", NS)
            t = c.get("t")
            if t == "s" and v is not None:
                vals[col_index(c.get("r"))] = shared[int(v.text)]
            elif t == "inlineStr":
                vals[col_index(c.get("r"))] = "".join(x.text or "" for x in c.iter("{%s}t" % NS["m"]))
            elif v is not None:
                vals[col_index(c.get("r"))] = v.text
        if vals:
            rows.append([vals.get(i, "") for i in range(max(vals) + 1)])
    head = rows[0]
    width = len(head)
    dcols = [i for i, h in enumerate(head) if h in date_cols]
    scols = [i for i, h in enumerate(head) if h in sec_cols]
    out = []
    for r in rows[1:]:
        r = (r + [""] * width)[:width]
        for sc in scols:
            if re.fullmatch(r"\d+(\.\d+)?", r[sc] or ""):
                d = EXCEL_EPOCH + timedelta(days=float(r[sc]))
                d = (d + timedelta(microseconds=500000)).replace(microsecond=0)
                r[sc] = d.strftime("%Y-%m-%d %H:%M:%S")
        for dc in dcols:
            if re.fullmatch(r"\d+(\.\d+)?", r[dc] or ""):
                # Excelの日付は「1899年12月30日からの日数」で入っているので、日時の文字に直す
                d = EXCEL_EPOCH + timedelta(days=float(r[dc]))
                d = (d + timedelta(seconds=30)).replace(second=0, microsecond=0)
                r[dc] = d.strftime("%Y-%m-%d %H:%M")
        # 数字の「9.9000000000000004」のような誤差を整える（小数6けたで丸める）
        r = [("%.6f" % float(x)).rstrip("0").rstrip(".") if re.fullmatch(r"-?\d+\.\d+(E-?\d+)?", x or "") else x for x in r]
        out.append(r)
    return head, out


def main():
    src, dst = sys.argv[1], sys.argv[2]
    head, out = read_xlsx(src)
    with open(dst, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(out)
    print(f"CSVにしました：{dst}（{len(out)}行、列：{', '.join(head)}）")


if __name__ == "__main__":
    main()
