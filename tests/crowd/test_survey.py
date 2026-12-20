# 混雑アンケートの変換（tools/survey_to_csv.py）と、学習の統一形式の読み込み（tools/train_crowd.py）のテスト（段階2）
# - 古い形（8問）と新しい形（10問）の回答が混ざった .xlsx を、見本として一時フォルダに作って変換する
# - 学習用のCSVの出力が今までと同じ形であること、統一形式・印・response_id の記録を確かめる
import contextlib
import csv
import io
import json
import os
import sys
import unittest
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape

import helpers

sys.path.insert(0, os.path.join(helpers.ROOT, "tools"))
import survey_to_csv as S  # noqa: E402
import train_crowd as T  # noqa: E402

EXCEL_EPOCH = datetime(1899, 12, 30)


def serial(s):
    """「2027-01-12 10:31:05」→ Excel の日付の数（Googleフォームのタイムスタンプと同じ入り方）"""
    return (datetime.strptime(s, "%Y-%m-%d %H:%M:%S") - EXCEL_EPOCH).total_seconds() / 86400


def col(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def write_xlsx(path, rows):
    """いちばん簡単な .xlsx（1枚目のシートだけ）を作る。数（float）は数のセル、それ以外は文字のセル"""
    xml = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    for ri, row in enumerate(rows, start=1):
        cells = []
        for ci, v in enumerate(row):
            ref = f"{col(ci)}{ri}"
            if v is None or v == "":
                continue
            if isinstance(v, float):
                cells.append(f'<c r="{ref}"><v>{v!r}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(v))}</t></is></c>')
        xml.append(f'<row r="{ri}">{"".join(cells)}</row>')
    xml.append("</sheetData></worksheet>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", "".join(xml))


HEAD = ["タイムスタンプ", "region", "spot", "datetime", "level", "weather", "temp", "pred", "version", "comfort", "schema"]


def resp(stamp, region, spot, dt, level, comfort="", schema="", version="0.18.0", weather="", temp="", pred=""):
    return [serial(stamp), region, spot, dt, level, weather, temp, pred, version, comfort, schema]


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


class SurveyTest(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.Workspace()
        # 博物館に営業時間を入れる（営業時間の外の印を確かめるため）
        p = self.ws.path("packs", "park.json")
        with open(p, encoding="utf-8") as f:
            park = json.load(f)
        for s in park["spots"]:
            s["open"] = [9, 17] if s["id"] == "museum" else [0, 24]
        with open(p, "w", encoding="utf-8") as f:
            json.dump(park, f, ensure_ascii=False)
        self.app = self.ws.path("app.js")
        with open(self.app, "w", encoding="utf-8") as f:
            f.write('const APP_VERSION = "0.18.0";\n')
        self.out = self.ws.path("out")
        self.xlsx = self.ws.path("survey.xlsx")

    def tearDown(self):
        self.ws.cleanup()

    def run_tool(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = S.main([*args, "--out-dir", self.out, "--packs", self.ws.packs, "--crowd-dir", self.ws.crowd,
                           "--app", self.app])
        return code, out.getvalue()

    def mixed(self):
        """古い形（schema・comfort が空欄）と新しい形が混ざった回答"""
        return [HEAD,
                # 古い形（v0.17.1・快適度なし）
                resp("2027-01-12 10:31:05", "test-town", "bigtemple", "2027-01-12 10:24", "4", version="0.17.1", weather="雨", temp="6.5", pred="mid"),
                # 新しい形（快適度あり）
                resp("2027-01-12 11:02:00", "test-town", "osm-w100", "2027-01-12 10:58", "2", comfort="5", schema="2"),
                # 新しい形・快適度を飛ばした
                resp("2027-01-13 09:15:40", "test-park", "osm-n200", "2027-01-13 09:10", "1", schema="2"),
                ]

    # ---- 学習用のCSV（今までと同じ形） ----
    def test_training_csv_same_shape_and_values(self):
        write_xlsx(self.xlsx, self.mixed())
        dst = self.ws.path("train.csv")
        code, _ = self.run_tool(self.xlsx, "test-town", dst)
        self.assertEqual(code, 0)
        with open(dst, encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], ["spot", "datetime", "level", "count", "weather", "temp", "event"])
        self.assertEqual(rows[1:], [["bigtemple", "2027-01-12 10:24", "4", "", "雨", "6.5", ""],
                                    ["osm-w100", "2027-01-12 10:58", "2", "", "", "", ""]])
        self.assertFalse(os.path.exists(os.path.join(self.out, "survey_responses.csv")), "--unified なしでは統一形式を出さない")

    def test_usage_error(self):
        write_xlsx(self.xlsx, self.mixed())
        self.assertEqual(self.run_tool(self.xlsx)[0], 1)
        self.assertEqual(self.run_tool(self.xlsx, "test-town")[0], 1)

    # ---- 統一形式：古い形と新しい形の両方が正しく入る ----
    def test_unified_mixed_old_and_new(self):
        write_xlsx(self.xlsx, self.mixed())
        code, _ = self.run_tool(self.xlsx, "--unified")
        self.assertEqual(code, 0)
        rows = read(os.path.join(self.out, "survey_responses.csv"))
        self.assertEqual(list(rows[0].keys()), S.UNIFIED_COLS)
        self.assertEqual(len(rows), 3)
        old, new, skipped = rows
        self.assertEqual(old["response_id"], "S-2027-000001")
        self.assertEqual(old["received_at"], "2027-01-12T10:31:05+09:00")
        self.assertEqual(old["schema"], "1")
        self.assertEqual(old["comfort"], "")
        self.assertEqual(old["spot_key"], "test-town/bigtemple")
        self.assertEqual(old["visited_at"], "2027-01-12T10:24:00+09:00")
        self.assertEqual((old["day_type"], old["time_band"], old["season"]), ("wd", "day", "winter"))
        self.assertEqual((old["crowd"], old["weather"], old["temp"], old["pred"]), ("4", "雨", "6.5", "mid"))
        self.assertEqual(old["status"], "valid")
        self.assertEqual((new["schema"], new["comfort"], new["crowd"]), ("2", "5", "2"))
        self.assertEqual((skipped["schema"], skipped["comfort"]), ("2", ""))
        self.assertEqual(skipped["time_band"], "am")
        self.assertEqual(read(os.path.join(self.out, "survey_flags.csv")), [])

    def test_holiday_event_and_unknown_holiday(self):
        write_xlsx(self.xlsx, [HEAD,
                               resp("2027-01-11 12:00:00", "test-town", "osm-w100", "2027-01-11 11:00", "3", schema="2"),   # 成人の日
                               resp("2027-01-02 12:00:00", "test-town", "bigtemple", "2027-01-02 11:00", "5", schema="2"),  # お祭り（spot_key）
                               resp("2027-02-10 12:00:00", "test-town", "riverside", "2027-02-10 11:00", "3", schema="2"),  # マラソン（地域）
                               resp("2028-05-01 12:00:00", "test-town", "osm-w100", "2028-05-01 11:00", "3", schema="2"),   # 祝日表の外
                               ])
        self.run_tool(self.xlsx, "--unified")
        rows = {r["visited_at"][:10]: r for r in read(os.path.join(self.out, "survey_responses.csv"))}
        self.assertEqual((rows["2027-01-11"]["is_holiday"], rows["2027-01-11"]["day_type"]), ("1", "off"))
        self.assertEqual(rows["2027-01-02"]["is_event"], "1")
        self.assertEqual(rows["2027-02-10"]["is_event"], "0", "R99100 は riverside の地域ではない")
        self.assertEqual(rows["2028-05-01"]["is_holiday"], "", "祝日表の外は空欄（祝日未確認）")
        self.assertEqual(rows["2028-05-01"]["day_type"], "wd")
        self.assertTrue(all(r["status"] == "valid" for r in rows.values()), "行事の日も外さない")

    # ---- 外すのは5つだけ ----
    def test_exclusions_are_kept_with_reason(self):
        write_xlsx(self.xlsx, [HEAD,
                               resp("2027-01-12 10:00:00", "test-town", "bigtemple", "2027-01-12 09:55", "とても", schema="2"),
                               resp("2027-01-12 10:01:00", "test-town", "bigtemple", "2027-01-12 09:56", "6", schema="2"),
                               resp("2027-01-12 10:02:00", "test-town", "bigtemple", "2027-01-12 09:57", "2.5", schema="2"),
                               resp("2027-01-12 10:03:00", "test-town", "bigtemple", "きのう", "3", schema="2"),
                               resp("2027-01-12 10:04:00", "test-town", "nothere", "2027-01-12 09:59", "3", schema="2"),
                               resp("2027-01-12 10:05:00", "test-park", "bigtemple", "2027-01-12 10:00", "3", schema="2"),
                               resp("2027-01-12 10:06:00", "test-town", "osm-w100", "2027-01-12 10:01", "3", schema="2"),
                               resp("2027-01-12 10:06:30", "test-town", "osm-w100", "2027-01-12 10:01", "3", schema="2"),   # 二重送信
                               ])
        self.run_tool(self.xlsx, "--unified")
        rows = read(os.path.join(self.out, "survey_responses.csv"))
        self.assertEqual(len(rows), 8, "外した回答も消さない")
        got = [(r["status"], r["exclude_reason"]) for r in rows]
        self.assertEqual(got, [
            ("excluded", "crowd_not_number"),
            ("excluded", "crowd_out_of_range"),
            ("excluded", "crowd_out_of_range"),
            ("excluded", "visited_at_unreadable"),
            ("excluded", "spot_unknown"),
            ("excluded", "spot_unknown"),
            ("valid", ""),
            ("excluded", f"duplicate:{rows[6]['response_id']}"),
        ])
        self.assertEqual(rows[0]["crowd"], "とても", "外した回答は元の値のまま残す")

    # ---- 不自然な回答は外さず、印だけ ----
    def test_flags_do_not_exclude(self):
        base = [HEAD]
        # 同じスポットへ10分に5件（しかも等間隔）
        for i in range(5):
            base.append(resp(f"2027-01-14 10:0{i * 2}:00", "test-park", "osm-n200", f"2027-01-14 10:0{i * 2}", "3", schema="2"))
        base += [
            # 営業時間の外（博物館 9〜17時）と、池（自然）は印なし
            resp("2027-01-14 18:30:00", "test-park", "museum", "2027-01-14 18:25", "3", schema="2"),
            resp("2027-01-14 20:00:00", "test-park", "osm-n200", "2027-01-14 19:55", "3", schema="2"),
            # 版・形の印
            # （届いた時刻はばらばらにして、集中・等間隔の印が付かないようにする）
            resp("2027-01-14 12:00:00", "test-town", "bigtemple", "2027-01-14 11:00", "3", schema="2", version="0.17.1"),
            resp("2027-01-14 12:13:00", "test-town", "bigtemple", "2027-01-14 11:01", "3", schema="", version="0.18.0"),
            resp("2027-01-14 12:31:00", "test-town", "bigtemple", "2027-01-14 11:02", "3", schema="2", version="0.99.0"),
            resp("2027-01-14 12:47:30", "test-town", "bigtemple", "2027-01-14 11:03", "3", schema="2", version=""),
            resp("2027-01-14 13:05:00", "test-town", "bigtemple", "2027-01-14 11:04", "3", schema="3", comfort="9",
                 pred="busy", temp="あつい", weather="晴れ"),
            resp("2027-01-14 10:00:00", "test-town", "bigtemple", "2027-01-14 11:30", "3", schema="2"),
        ]
        # 同じ日・同じ時間帯で、ほかと3段階以上違う
        base += [resp(f"2027-01-15 {st}", "test-town", "osm-w100", f"2027-01-15 13:0{i}", lv, schema="2")
                 for i, (st, lv) in enumerate([("14:00:00", "1"), ("14:03:10", "1"), ("14:04:00", "2"), ("14:09:30", "5")])]
        write_xlsx(self.xlsx, base)
        self.run_tool(self.xlsx, "--unified")
        rows = read(os.path.join(self.out, "survey_responses.csv"))
        self.assertTrue(all(r["status"] == "valid" for r in rows), "印だけで外さない")
        flags = read(os.path.join(self.out, "survey_flags.csv"))
        by = {}
        for f in flags:
            by.setdefault(f["flag"], set()).add(f["response_id"])
        rid = {(r["spot_key"], r["visited_at"][:16]): r["response_id"] for r in rows}
        burst = {rid[("test-park/osm-n200", f"2027-01-14T10:0{i * 2}")] for i in range(5)}
        self.assertEqual(by["burst"], burst)
        self.assertEqual(by["even_interval"], burst)
        self.assertEqual(by["closed"], {rid[("test-park/museum", "2027-01-14T18:25")]})
        self.assertEqual(by["schema_mismatch"], {rid[("test-town/bigtemple", "2027-01-14T11:00")],
                                                 rid[("test-town/bigtemple", "2027-01-14T11:01")]})
        self.assertEqual(by["unknown_version"], {rid[("test-town/bigtemple", "2027-01-14T11:02")]})
        self.assertEqual(by["missing_version"], {rid[("test-town/bigtemple", "2027-01-14T11:03")]})
        odd = rid[("test-town/bigtemple", "2027-01-14T11:04")]
        for f in ("schema_invalid", "comfort_invalid", "pred_invalid", "temp_invalid", "weather_unknown"):
            self.assertEqual(by[f], {odd}, f)
        self.assertEqual(by["visited_after_received"], {rid[("test-town/bigtemple", "2027-01-14T11:30")]})
        self.assertEqual(by["outlier"], {rid[("test-town/osm-w100", "2027-01-15T13:03")]})
        odd_row = next(r for r in rows if r["response_id"] == odd)
        self.assertEqual(odd_row["comfort"], "", "1〜5でない快適度は空欄にする")

    # ---- response_id は何度変換しても同じ。新しい回答には続きの番号 ----
    def test_response_ids_are_stable(self):
        rows = self.mixed()
        write_xlsx(self.xlsx, rows)
        self.run_tool(self.xlsx, "--unified")
        first = [r["response_id"] for r in read(os.path.join(self.out, "survey_responses.csv"))]
        self.assertEqual(first, ["S-2027-000001", "S-2027-000002", "S-2027-000003"])
        self.assertFalse(os.path.exists(os.path.join(self.out, "backup")), "初めての記録では写しを作らない")
        # 同じファイルをもう一度：番号は同じ、記録も書き換えない
        _, out = self.run_tool(self.xlsx, "--unified")
        self.assertIn("新しく 0件", out)
        self.assertEqual([r["response_id"] for r in read(os.path.join(self.out, "survey_responses.csv"))], first)
        # 前に届いた回答を足す（並びが変わっても、前の番号は変わらない）
        rows.insert(1, resp("2027-01-11 08:00:00", "test-town", "riverside", "2027-01-11 07:55", "2", schema="2"))
        write_xlsx(self.xlsx, rows)
        self.run_tool(self.xlsx, "--unified")
        got = {r["visited_at"]: r["response_id"] for r in read(os.path.join(self.out, "survey_responses.csv"))}
        self.assertEqual(got["2027-01-12T10:24:00+09:00"], "S-2027-000001")
        self.assertEqual(got["2027-01-11T07:55:00+09:00"], "S-2027-000004")
        self.assertEqual(len(os.listdir(os.path.join(self.out, "backup"))), 1, "書き換える前に写しを残す")

    def test_identical_rows_get_different_ids(self):
        r = resp("2027-01-12 10:31:05", "test-town", "bigtemple", "2027-01-12 10:24", "4", schema="2")
        write_xlsx(self.xlsx, [HEAD, r, list(r)])
        self.run_tool(self.xlsx, "--unified")
        rows = read(os.path.join(self.out, "survey_responses.csv"))
        self.assertEqual([x["response_id"] for x in rows], ["S-2027-000001", "S-2027-000002"])
        self.assertEqual(rows[1]["exclude_reason"], "duplicate:S-2027-000001")


class TrainUnifiedTest(unittest.TestCase):
    """train_crowd.py が統一形式の列名（spot_key・visited_at・crowd）を読めること"""

    def test_load_unified(self):
        ws = helpers.Workspace()
        try:
            with open(ws.path("packs", "town.json"), encoding="utf-8") as f:
                pack = json.load(f)
            p = ws.path("u.csv")
            with open(p, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(S.UNIFIED_COLS)
                base = dict.fromkeys(S.UNIFIED_COLS, "")
                for spot_key, at, crowd, status in [
                    ("test-town/bigtemple", "2027-01-12T10:24:00+09:00", "4", "valid"),
                    ("test-town/osm-w100", "2027-01-12T14:00:00+09:00", "2", "valid"),
                    ("test-town/osm-w100", "2027-01-12T15:00:00+09:00", "abc", "excluded"),
                    ("test-park/osm-n200", "2027-01-12T10:00:00+09:00", "3", "valid"),
                ]:
                    w.writerow([{**base, "spot_key": spot_key, "visited_at": at, "crowd": crowd, "status": status}[c]
                                for c in S.UNIFIED_COLS])
            rows, skipped, unknown = T.load(pack, p, None)
            self.assertEqual([(r["s"], r["h"], r["level"]) for r in rows], [("bigtemple", 10, 4.0), ("osm-w100", 14, 2.0)])
            self.assertEqual(skipped["アンケートで外した回答（status=excluded）"], 1)
            self.assertEqual(skipped["ほかの地域パックの回答"], 1)
            self.assertFalse(unknown)
        finally:
            ws.cleanup()

    def test_parse_dt_with_timezone(self):
        self.assertEqual(T.parse_dt("2027-01-12T10:24:00+09:00"), datetime(2027, 1, 12, 10, 24))
        self.assertEqual(T.parse_dt("2026-11-03 14:00"), datetime(2026, 11, 3, 14, 0))


if __name__ == "__main__":
    unittest.main()
