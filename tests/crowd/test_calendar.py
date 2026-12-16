# 日時の分類（曜日・祝日・年末年始・時間帯・季節）と祝日表のテスト
import os
import unittest
from datetime import date, datetime, timedelta

import helpers
import common as C
import validate as V

# 春分の日・秋分の日（前の年の2月に官報で公示される日）
EQUINOX = {2025: ((3, 20), (9, 23)), 2026: ((3, 20), (9, 23)), 2027: ((3, 21), (9, 23))}


def nth_monday(y, m, n):
    d = date(y, m, 1)
    d += timedelta(days=(0 - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def holidays_by_law(y):
    """祝日法の決まりから、その年の休日を作る（テストで祝日表と照らし合わせるため）"""
    (sm, sd), (am, ad) = EQUINOX[y]
    days = {date(y, 1, 1), date(y, 2, 11), date(y, 2, 23), date(y, sm, sd), date(y, 4, 29), date(y, 5, 3),
            date(y, 5, 4), date(y, 5, 5), date(y, 8, 11), date(y, am, ad), date(y, 11, 3), date(y, 11, 23),
            nth_monday(y, 1, 2), nth_monday(y, 7, 3), nth_monday(y, 9, 3), nth_monday(y, 10, 2)}
    out = set(days)
    for d in sorted(days):            # 振替休日：日曜の祝日の後の、祝日でない最初の日
        if d.weekday() == 6:
            n = d + timedelta(days=1)
            while n in out:
                n += timedelta(days=1)
            out.add(n)
    for d in sorted(days):            # 国民の休日：前の日と次の日が祝日の日
        n = d + timedelta(days=1)
        if n not in out and (n + timedelta(days=1)) in days:
            out.add(n)
    return out


class CalendarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cal = C.Calendar.load()

    # 6. 時間帯の境目
    def test_time_band_boundaries(self):
        cases = [(6.99, "out"), (7, "am"), (9.99, "am"), (10, "day"), (15.99, "day"),
                 (16, "pm"), (18.99, "pm"), (19, "out"), (0, "out"), (23.5, "out")]
        for h, band in cases:
            self.assertEqual(C.time_band(h), band, h)
        self.assertEqual(C.time_band(datetime(2027, 1, 5, 9, 59, 59)), "am")
        self.assertEqual(C.time_band(datetime(2027, 1, 5, 10, 0, 0)), "day")

    def test_season_boundaries(self):
        cases = [(2, "winter"), (3, "spring"), (5, "spring"), (6, "summer"), (8, "summer"),
                 (9, "autumn"), (11, "autumn"), (12, "winter"), (1, "winter")]
        for m, s in cases:
            self.assertEqual(C.season(date(2027, m, 15)), s, m)

    def test_slot(self):
        self.assertEqual(C.slot(self.cal, datetime(2027, 3, 23, 7, 0)), "wd-am")     # 火曜
        self.assertEqual(C.slot(self.cal, datetime(2027, 3, 22, 10, 30)), "off-day")  # 振替休日
        self.assertIsNone(C.slot(self.cal, datetime(2027, 3, 23, 19, 0)))

    # 7. 2027-03-22 は振替休日
    def test_substitute_holiday_2027_03_22(self):
        c = self.cal.classify(date(2027, 3, 22))
        self.assertEqual(date(2027, 3, 22).weekday(), 0)   # 月曜
        self.assertTrue(c["is_holiday"])
        self.assertEqual(c["holiday_name"], "休日（振替休日）")
        self.assertEqual(c["day_type"], "off")

    # 8. 12/30 は年末年始で、祝日ではない
    def test_year_end_is_not_a_holiday(self):
        c = self.cal.classify(date(2026, 12, 30))   # 水曜
        self.assertTrue(c["is_year_end"])
        self.assertFalse(c["is_holiday"])
        self.assertEqual(c["day_type"], "off")

    # 9. 1/1 は祝日と年末年始の両方
    def test_new_year_is_both(self):
        c = self.cal.classify(date(2027, 1, 1))
        self.assertTrue(c["is_year_end"])
        self.assertTrue(c["is_holiday"])

    def test_ordinary_weekday(self):
        c = self.cal.classify(date(2027, 1, 6))   # 水曜
        self.assertEqual(c["day_type"], "wd")
        self.assertFalse(c["holiday_unknown"])

    def test_december_of_last_year_is_known(self):
        c = self.cal.classify(date(2027, 12, 1))   # 祝日表の最後の祝日（11/23）より後でも、同じ年なら確かめ済み
        self.assertFalse(c["holiday_unknown"])

    # 10. 祝日表の範囲外は、土日と年末年始だけを休日にして「祝日未確認」
    def test_after_table_end(self):
        wed = self.cal.classify(date(2028, 1, 5))
        self.assertEqual(wed["day_type"], "wd")
        self.assertTrue(wed["holiday_unknown"])
        sat = self.cal.classify(date(2028, 1, 8))
        self.assertEqual(sat["day_type"], "off")
        self.assertTrue(self.cal.classify(date(2028, 1, 2))["is_year_end"])

    # 祝日表の対象期間（2025〜2027年）より前も「祝日未確認」
    def test_before_table_start(self):
        for d in (date(2024, 12, 31), date(2024, 11, 4), date(2020, 6, 1)):
            self.assertTrue(self.cal.classify(d)["holiday_unknown"], d)
        mon = self.cal.classify(date(2024, 11, 4))   # 実際は振替休日だが、表の外なので祝日としては扱わない
        self.assertFalse(mon["is_holiday"])
        self.assertEqual(mon["day_type"], "wd")
        sun = self.cal.classify(date(2024, 12, 29))   # 土日・年末年始は表の外でも休日
        self.assertEqual(sun["day_type"], "off")

    def test_table_period_is_known(self):
        for d in (date(2025, 1, 1), date(2025, 1, 2), date(2026, 7, 1), date(2027, 12, 31)):
            self.assertFalse(self.cal.classify(d)["holiday_unknown"], d)
        for d in (date(2024, 12, 31), date(2028, 1, 1)):
            self.assertTrue(self.cal.holiday_unknown(d), d)

    # 11. 期限の警告（残り3か月）
    def test_expiry_warning(self):
        self.assertIsNone(self.cal.expiry_warning(date(2027, 9, 30)))
        self.assertIsNotNone(self.cal.expiry_warning(date(2027, 10, 1)))
        self.assertIsNone(self.cal.expiry_warning(date(2026, 12, 16)))

    def test_add_months(self):
        self.assertEqual(C.add_months(date(2027, 11, 30), 3), date(2028, 2, 29))
        self.assertEqual(C.add_months(date(2027, 10, 1), 3), date(2028, 1, 1))


class HolidayTableTest(unittest.TestCase):
    def test_table_matches_holiday_law(self):
        """祝日表（2025〜2027年）が、祝日法の決まりから作った休日と一致すること"""
        cal = C.Calendar.load()
        for y in (2025, 2026, 2027):
            in_table = {d for d in cal.holidays if d.year == y}
            self.assertEqual(sorted(in_table), sorted(holidays_by_law(y)), y)

    def test_year_end_not_in_table(self):
        """年末年始（1/1 を除く）は祝日表に入れない"""
        cal = C.Calendar.load()
        for d in cal.holidays:
            if C.Calendar.is_year_end(d):
                self.assertEqual((d.month, d.day), (1, 1), d)

    def test_missing_year_is_an_error(self):
        ws = helpers.Workspace()
        try:
            path = ws.path("crowd", "holidays.csv")
            with open(path, encoding="utf-8") as f:
                lines = [ln for ln in f if not ln.startswith("2026-")]
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(lines)
            rep = V.validate(crowd_dir=ws.crowd, packs_dir=ws.packs)
            self.assertTrue(any("2026年の祝日が入っていません" in m for _, _, m in rep.errors))
        finally:
            ws.cleanup()

    def test_real_file_validates(self):
        rep = V.validate(today=date(2026, 12, 16))
        self.assertEqual([e for e in rep.errors if e[0] == "holidays.csv"], [])
        self.assertEqual([w for w in rep.warnings if w[0] == "holidays.csv"], [])


if __name__ == "__main__":
    unittest.main()
