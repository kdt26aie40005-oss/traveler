# 段階4b：混雑の評価の計算（tools/crowd/crowd_eval.py）のテスト
#   正解は設計書第4版⑤の「計算の検証例」（ケース1〜6・参考①②）と、⑤の3の「シナリオごとの動き」（A〜F）の表の値。
#   表には元の回答が書かれていないので、表の数（件数・日数・n_S'・c_S・評価値・点数・信頼度）にちょうど合う
#   架空の回答をここで作っている。回答も日付もすべて作り物（本物のアンケートはない）。
#   共通の前提（表と同じ）：スポットは9〜17時に開いている。n0＝2、σ＝0.25
import os
import unittest
from datetime import date, timedelta

import helpers
import common as C
import crowd_eval as E

P = C.load_eval_params(os.path.join(helpers.FIXTURES, "crowd"))
TODAY = date(2027, 3, 1)
PI, _ = E.pi_weights({"open": [9, 17]})
REF = "2026-03-31"   # 外部情報の期間の終わりの日（転載のテストで、元と転載が同じ期間であることを表す）


def ans(age, seg, crowds, season="winter", comfort=None):
    d, b = seg.split("-")
    return [{"id": f"S-{age}-{seg}-{i}", "date": TODAY - timedelta(days=age), "age": age, "day": d, "band": b,
             "seg": seg, "season": season, "c": (x - 1) / 4,
             "q": None if comfort is None else (comfort - 1) / 4, "origin": "survey"}
            for i, x in enumerate(crowds)]


def many(rows):
    out = []
    for r in rows:
        out += ans(*r)
    return out


def older(answers, days):
    """回答をそれぞれ days 日古くする（3年を超えた回答は使わないので外す）"""
    out = []
    for a in answers:
        age = a["age"] + days
        if age <= P["eval_max_age_days"]:
            out.append(dict(a, age=age, date=TODAY - timedelta(days=age)))
    return out


def ext(kind, c=0.25, rel="A", age=1.0, match="id", sid="x", **kw):
    return dict({"sourceId": sid, "metric": "m", "kind": kind, "c": c, "reliability": rel, "ageYears": age,
                 "match": match}, **kw)


def ev(answers=(), items=(), pi=PI):
    return E.evaluate(list(answers), list(items), pi, P)


# ケース1：5日前の土曜の昼に3件（混雑度2・2・1）
CASE1 = ans(5, "off-day", [2, 2, 1])
# ケース2：10〜291日前の14件・10日分・4区分（覆っている割合 ρ＝0.875）
CASE2 = many([(10, "wd-am", [2]), (30, "wd-day", [3]), (40, "off-am", [2, 2]), (63, "wd-day", [2]),
              (78, "off-day", [1, 1]), (109, "off-day", [3]), (114, "off-day", [1, 3]), (122, "wd-day", [3]),
              (157, "wd-day", [2]), (291, "off-am", [1, 2])])
# ケース6：回答6日（ほぼ「空いている」）＋信頼性Bの日別の人数（「混んでいる」側）
CASE6 = many([(5, "off-day", [2]), (11, "wd-day", [2]), (38, "wd-am", [1]), (94, "off-am", [1]),
              (158, "wd-day", [1]), (178, "wd-am", [1])])
DAILY_B = ext("daily", c=0.70, rel="B")
YEARLY_A = ext("yearly")              # 信頼性A・1年前・年間の人数（c_E＝0.25 は目安表で直した値の例）
HOURLY_A = ext("hourly")              # 信頼性A・1年前・時間帯別の実測
# シナリオB：回答2日・2区分
SCEN_B = many([(5, "wd-day", [4, 2]), (3, "off-day", [2])])
# シナリオC：回答2日（平日の昼）＋信頼性A・時間帯別の実測
SCEN_C = many([(10, "wd-day", [2]), (20, "wd-day", [2])])
# シナリオD：40件・15日・すべて休日の昼
SCEN_D = many([(6, "off-day", [2, 3, 3]), (15, "off-day", [2, 3, 2]), (48, "off-day", [2, 2, 2]),
               (71, "off-day", [3, 2, 3]), (73, "off-day", [3, 2]), (75, "off-day", [2, 2, 2]),
               (77, "off-day", [3, 2]), (84, "off-day", [2, 3, 3]), (112, "off-day", [2, 3, 2]),
               (117, "off-day", [2, 2]), (128, "off-day", [3, 2, 2]), (141, "off-day", [2, 3]),
               (148, "off-day", [3, 2, 2]), (150, "off-day", [2, 2, 3]), (164, "off-day", [3, 2])])


class TestDesignCases(unittest.TestCase):
    """設計書⑤の「計算の検証例」の表と、小数の桁まで同じになること"""

    def check(self, e, c, score, score_s, level, state, N=None, D=None, nsp=None, cs=None, ne=None, ce=None):
        self.assertEqual((e["c"], e["score"], e["scoreS"]), (c, score, score_s))
        self.assertEqual((e["level"], e["state"]), (level, state))
        if N is not None:
            self.assertEqual((e["survey"]["responses"], e["survey"]["days"]), (N, D))
        if nsp is not None:
            self.assertEqual(e["survey"]["nSp"], nsp)
            self.assertEqual(round(e["survey"]["c"], 2), cs)
        if ne is not None:
            self.assertEqual((e["external"]["n"], e["external"]["c"]), (ne, ce))

    def test_case1_one_day(self):
        e = ev(CASE1)
        self.check(e, 0.468, 18.6, 10.2, 1, "reference", N=3, D=1, nsp=0.21, cs=0.17)
        self.assertEqual(e["result"], "pending")

    def test_case2_ten_days(self):
        e = ev(CASE2)
        self.check(e, 0.363, 22.3, 20.4, 3, "provisional", N=14, D=10, nsp=7.29, cs=0.33)
        self.assertEqual(e["survey"]["rho"], 0.875)
        self.assertIn("混雑：実測で確かめた点が21点未満（20.4点）", e["missing"])   # 「実測の点が少し足りない」

    def test_case3a_external_yearly_only(self):
        e = ev(items=[YEARLY_A])
        self.check(e, 0.406, 20.8, None, 1, "reference", ne=1.2, ce=0.25)
        self.assertEqual(e["basis"], "e")

    def test_case3b_external_hourly_only(self):
        e = ev(items=[HOURLY_A])
        self.check(e, 0.333, 23.3, None, 2, "provisional", ne=4.0, ce=0.25)
        self.assertIn("混雑：アンケートの回答がない（外部情報だけでは認定しない）", e["missing"])

    def test_case4_both(self):
        e = ev(CASE2, [YEARLY_A])
        self.check(e, 0.350, 22.7, 20.4, 3, "provisional", ne=1.2, ce=0.25)
        self.assertEqual((e["basis"], e["basisNote"]), ("es", "アンケートと外部情報で評価"))

    def test_case5a_old_external(self):
        it = ext("yearly", age=4.5)
        self.assertEqual(round(E.freshness_factor(4.5, P), 2), 0.42)
        e = ev(CASE2, [it])
        self.check(e, 0.358, 22.5, 20.4, 3, "provisional", ne=0.5, ce=0.25)

    def test_case5b_old_survey(self):
        e = ev(older(CASE2, 800), [YEARLY_A])
        self.check(e, 0.379, 21.7, 16.7, 1, "reference", N=14, D=10, nsp=1.60, cs=0.33)
        self.assertIn("old_survey", e["flags"])

    def test_case6_conflict(self):
        e = ev(CASE6, [DAILY_B])
        self.check(e, 0.379, 21.7, 25.7, 2, "provisional", N=6, D=6, nsp=4.54, cs=0.15, ne=2.52, ce=0.70)
        self.assertEqual(e["label"], "暫定評価（食い違いの確認中）")
        self.assertEqual(e["conflict"]["diff"], 0.552)   # 表の「差0.55」
        self.assertIn("混雑：回答が10件未満（6件）", e["missing"])   # 「N＜10」

    def test_reference_rows(self):
        for (nsp, cs, ne, ce), (c, pts, ps) in (((7.0, 0.30, 0, None), (0.344, 22.9, 21.2)),
                                                 ((20.0, 0.30, 1.2, 0.25), (0.315, 24.0, 22.5))):
            got_c, got_pts = E.combine(nsp, cs, ne, ce, P)
            self.assertEqual((round(got_c, 3), round(got_pts, 1)), (c, pts))
            self.assertEqual(round(E.measured_points(cs, nsp, 0.25), 1), ps)
        self.assertEqual(E.combine(0, None, 0, None, P), (None, None))   # 両方ないときは計算しない

    def test_reference1_qualifies_at_level3(self):
        # 参考①（有効回答日数7日ぶん・c_S＝0.30）は、信頼度3なら評価条件を満たす：
        # 7日ぶんになる、平日と休日の両方・28日以上の幅のある回答で確かめる
        rows = []
        for i, age in enumerate((2, 9, 16, 23, 30, 37, 44, 51, 58)):
            seg = ("wd-day", "off-day", "wd-am", "off-am")[i % 4]
            rows += ans(age, seg, [2, 2] if i % 2 else [2])
        e = ev(rows)
        self.assertGreaterEqual(e["survey"]["nSp"], 7.0)
        self.assertGreaterEqual(e["scoreS"], 21)
        self.assertEqual((e["level"], e["state"], e["result"]), (3, "qualified", "pass"))
        self.assertEqual(e["missing"], [])


class TestScenarios(unittest.TestCase):
    """設計書⑤の3「シナリオごとの動き」A〜F（Gは地域を2つ使うので test_aggregate_eval.py）"""

    def test_A_nothing(self):
        e = ev()
        self.assertEqual((e["state"], e["level"], e["c"], e["score"], e["scoreS"], e["basis"]),
                         ("nodata", 0, None, None, None, None))
        self.assertEqual(e["missing"], ["混雑：情報なし"])

    def test_A_reliability_c_only_is_nodata(self):
        e = ev(items=[ext("hourly", rel="C")])   # 信頼性Cは記録だけ。0.5 を「普通」と出さない
        self.assertEqual((e["state"], e["c"]), ("nodata", None))
        self.assertEqual(e["external"]["items"][0]["reason"], "信頼性C（点数に使わず、記録だけ）")

    def test_B_two_days(self):
        e = ev(SCEN_B)
        self.assertEqual((e["c"], e["score"], e["scoreS"], e["level"], e["state"]), (0.470, 18.6, 12.8, 1, "reference"))
        self.assertEqual((e["survey"]["days"], e["survey"]["slots"], round(e["survey"]["c"], 2)), (2, 2, 0.43))
        self.assertIsNone(E.pack_crowd(e, "2027-03-01").get("pts"))   # 点数なし

    def test_C_few_answers_good_external(self):
        e = ev(SCEN_C, [HOURLY_A])
        self.assertEqual((e["c"], e["score"], e["scoreS"], e["level"], e["state"]), (0.321, 23.8, 17.7, 2, "provisional"))
        self.assertIn("混雑：回答が3日分未満（2日分）", e["missing"])   # 「利用者の回答が少ない」
        self.assertIsNone(e["conflict"])   # 回答が3日分未満なので食い違いは確かめない

    def test_D_only_holiday_daytime(self):
        e = ev(SCEN_D)
        s = e["survey"]
        # 表の c_S＝0.35 は 0.345 を四捨五入した値（評価値0.411・実測の点17.6 から逆算しても 0.345）
        self.assertEqual((s["responses"], s["days"], s["c"], s["nSp"]), (40, 15, 0.345, 2.70))
        self.assertEqual((e["c"], e["score"], e["scoreS"], e["level"], e["state"]), (0.411, 20.6, 17.6, 2, "provisional"))
        self.assertEqual(round(s["rho"], 2), 0.21)
        self.assertIn("混雑：平日の回答がない", e["missing"])
        self.assertIn("混雑：回答のある時間帯が少ない（覆っている割合 0.21）", e["missing"])
        # 休日の昼の快適度は出せる。ほかの区分は「情報不足」
        slots = {(x["day"], x["band"]): x for x in E.slot_ratings(SCEN_D, PI, P) if x["season"] == "all"}
        self.assertIsNotNone(slots[("off", "day")]["score"])
        self.assertEqual(slots[("wd", "am")]["note"], "情報不足")

    def test_E_conflict_is_case6(self):
        e = ev(CASE6, [DAILY_B])
        self.assertEqual((e["c"], e["score"], e["scoreS"], e["level"]), (0.379, 21.7, 25.7, 2))
        self.assertTrue(E.pack_crowd(e, "2027-03-01")["conflict"])

    def test_F_became_old(self):
        e = ev(older(CASE2, 880))
        s = e["survey"]
        self.assertEqual((s["responses"], s["days"], s["nSp"]), (12, 9, 1.28))   # 3年を超えた2件は使わない
        self.assertEqual((e["c"], e["score"], e["scoreS"], e["level"], e["state"]), (0.433, 19.8, 15.8, 1, "reference"))
        self.assertIn("old_survey", e["flags"])
        self.assertIn("混雑：古い情報だけ", e["missing"])


class TestSegmentsAndWeights(unittest.TestCase):
    def test_pi_for_9_to_17(self):
        self.assertEqual({k: round(v * 56, 6) for k, v in PI.items()},
                         {"wd-am": 5, "wd-day": 30, "wd-pm": 5, "off-am": 2, "off-day": 12, "off-pm": 2})

    def test_pi_without_hours_and_closed_bands(self):
        pi, notes = E.pi_weights({})
        self.assertEqual(notes, ["hours_assumed"])
        self.assertAlmostEqual(pi["wd-am"], 5 / 7 * 3 / 12)
        pi, notes = E.pi_weights({"open": [9, 16], "hoursGuess": True})
        self.assertEqual((pi["wd-pm"], pi["off-pm"]), (0, 0))
        self.assertIn("hours_unconfirmed", notes)
        pi, notes = E.pi_weights({"open": [20, 23]})
        self.assertIn("no_open_band", notes)
        self.assertEqual(sum(pi.values()), 0)

    def test_one_day_counts_once_even_across_segments(self):
        rows = ans(0, "wd-am", [1]) + ans(0, "wd-day", [5, 5])
        e = ev(rows)
        s = e["survey"]
        self.assertEqual((s["days"], s["responses"], s["nS"]), (1, 3, 1.0))   # 何件・何区分でも1日ぶん
        self.assertEqual((s["segments"]["wd-am"]["w"], s["segments"]["wd-day"]["w"]), (0.5, 0.5))

    def test_unanswered_segments_are_not_filled(self):
        e = ev(ans(0, "wd-day", [1]))
        self.assertEqual(list(e["survey"]["segments"]), ["wd-day"])   # 0.5 で埋めない
        self.assertEqual(e["survey"]["c"], 0.0)
        self.assertEqual(e["survey"]["rho"], round(30 / 56, 3))

    def test_freshness_weight_halves_per_year(self):
        e = ev(ans(365, "wd-day", [3]))
        self.assertEqual(e["survey"]["nS"], 0.5)

    def test_sigma_uses_observed_spread_from_5_days(self):
        rows = many([(1, "wd-day", [1]), (2, "wd-day", [5]), (3, "wd-day", [1]), (4, "wd-day", [5])])
        self.assertEqual(ev(rows)["survey"]["sigma"], 0.25)   # 4日分までは仮の値
        rows += ans(5, "wd-day", [1])
        self.assertGreater(ev(rows)["survey"]["sigma"], 0.5)   # 5日分からは、日ごとの値の標準偏差の方が大きい


class TestReadAnswer(unittest.TestCase):
    def row(self, **kw):
        r = {"response_id": "S-1", "spot_key": "p/s", "visited_at": "2027-02-20T10:30:00+09:00", "day_type": "off",
             "time_band": "day", "season": "winter", "is_event": "0", "crowd": "2", "comfort": "4", "status": "valid"}
        r.update(kw)
        return r

    def test_valid(self):
        a, why = E.read_answer(self.row(), TODAY, P, PI)
        self.assertIsNone(why)
        self.assertEqual((a["c"], a["q"], a["age"], a["seg"], a["origin"]), (0.25, 0.75, 9, "off-day", "survey"))

    def test_invalid_rows(self):
        cases = {
            "crowd_invalid": [{"crowd": "6"}, {"crowd": "0"}, {"crowd": "たくさん"}, {"crowd": ""}, {"crowd": "2.5"}],
            "datetime_invalid": [{"visited_at": "きのう"}, {"visited_at": "2027-02-20T10:30:00"}],
            "segment_invalid": [{"day_type": "holiday"}, {"time_band": "night"}, {"season": "rainy"},
                                {"is_event": "yes"}],
            "future": [{"visited_at": "2027-03-02T10:00:00+09:00"}],
            "too_old": [{"visited_at": "2024-02-29T10:00:00+09:00"}],
            "event": [{"is_event": "1"}],
            "out_band": [{"time_band": "out"}],
            "closed_band": [{"time_band": "pm", "visited_at": "2027-02-20T17:00:00+09:00"}],
        }
        pi, _ = E.pi_weights({"open": [9, 16]})
        for why, rows in cases.items():
            for kw in rows:
                with self.subTest(kw=kw):
                    self.assertEqual(E.read_answer(self.row(**kw), TODAY, P, pi), (None, why))

    def test_japan_date_is_used(self):
        a, _ = E.read_answer(self.row(visited_at="2027-02-19T16:30:00+00:00"), TODAY, P, PI)   # 日本時間で20日1:30
        self.assertEqual(a["date"], date(2027, 2, 20))

    def test_bad_comfort_is_ignored(self):
        a, _ = E.read_answer(self.row(comfort="9"), TODAY, P, PI)
        self.assertIsNone(a["q"])


class TestConfidence(unittest.TestCase):
    def good(self):
        """信頼度3の条件をちょうど満たす回答（10件・5日・平日と休日・28日の幅・1年以内）"""
        return many([(1, "wd-day", [1, 2]), (8, "off-day", [1, 2]), (15, "wd-am", [1, 2]), (22, "off-am", [1, 2]),
                     (29, "wd-day", [1, 2])])

    def test_level3_and_each_condition(self):
        self.assertEqual(ev(self.good())["level"], 3)
        variants = {
            "4日分": [a for a in self.good() if a["age"] != 29] + ans(1, "wd-day", [1, 2]),
            "9件": self.good()[:-1],
            "平日だけ": [dict(a, day="wd", seg="wd-" + a["band"]) for a in self.good()],
            "28日未満": [dict(a, age=a["age"] - 2, date=a["date"] + timedelta(days=2)) if a["age"] == 29 else a
                       for a in self.good()],
            "1年以内がない": older(self.good(), 400),
            "1日に偏る": self.good() + ans(1, "wd-day", [1] * 11),
        }
        for name, rows in variants.items():
            with self.subTest(name=name):
                self.assertLess(ev(rows)["level"], 3)

    def test_rho_below_half(self):
        rows = many([(1, "wd-am", [1, 1]), (8, "off-am", [1, 1]), (15, "wd-am", [1, 1]), (22, "off-am", [1, 1]),
                     (29, "wd-am", [1, 1])])
        e = ev(rows)
        self.assertLess(e["survey"]["rho"], 0.5)
        self.assertEqual(e["level"], 2)

    def test_level4_by_survey(self):
        rows = []
        for i in range(16):
            seg = ("wd-day", "off-day")[i % 2]
            rows += ans(1 + i * 7, seg, [1], season="winter" if i < 8 else "autumn")
        e = ev(rows)
        self.assertEqual(e["level"], 4)
        self.assertNotIn("season_bias", e["flags"])   # 季節が2つなら印を付けない
        one = ev([dict(a, season="winter") for a in rows])
        self.assertEqual(one["level"], 3)   # 季節が1つだけなら段階4にしない
        self.assertIn("season_bias", one["flags"])   # 季節の偏りありを記録する（設計書⑤）
        # 印は記録だけ：季節のほかが同じなら、評価値・点数・状態・足りない物は変わらない
        for k in ("c", "score", "scoreS", "state", "result", "missing", "basis"):
            self.assertEqual(one[k], e[k], k)

    def test_season_bias_flag(self):
        self.assertNotIn("season_bias", ev()["flags"])                                # 回答なし
        self.assertNotIn("season_bias", ev(items=[ext("daily")])["flags"])           # 外部情報だけ
        self.assertIn("season_bias", ev(CASE1)["flags"])                              # 回答1日分（季節1つ）
        two = ans(5, "off-day", [2]) + ans(100, "wd-day", [2], season="autumn")
        self.assertNotIn("season_bias", ev(two)["flags"])                             # 季節2つ
        # 設計書の見本（季節は表にないので、テストの回答はすべて冬）：印のほかは今までと同じ値
        for answers in (CASE1, CASE2, CASE6, SCEN_B, SCEN_C, SCEN_D):
            with self.subTest(n=len(answers)):
                e = ev(answers)
                self.assertEqual([x for x in e["flags"] if x == "season_bias"], ["season_bias"])

    def test_external_only_is_at_most_2_and_never_qualified(self):
        e = ev(items=[ext("hourly", sid="a"), ext("hourly", sid="b"), ext("daily", sid="c")])
        self.assertEqual((e["level"], e["state"]), (2, "provisional"))
        self.assertIsNone(e["scoreS"])

    def test_external_monthly_or_official_level_is_reference(self):
        for kind in ("monthly", "yearly", "official_level"):
            with self.subTest(kind=kind):
                self.assertEqual(ev(items=[ext(kind)])["level"], 1)

    def test_hourly_a_and_3_days_reach_level3_and_4(self):
        rows = many([(1, "wd-day", [2]), (5, "wd-day", [2]), (9, "wd-day", [2])])
        e = ev(rows, [HOURLY_A])
        self.assertEqual(e["level"], 4)   # 差0（0.25と0.25）＜0.15
        e = ev(rows, [ext("hourly", c=0.45)])
        self.assertEqual(e["level"], 3)   # 差0.2：段階3まで
        e = ev(rows, [ext("hourly", rel="B")])
        self.assertEqual(e["level"], 2)   # 信頼性Bは段階3の条件にならない

    def test_conflict_needs_3_days_and_caps_level(self):
        rows = self.good()
        e = ev(rows, [ext("official_level", c=1.0)])
        self.assertTrue(e["conflict"])
        self.assertEqual((e["level"], e["state"]), (2, "provisional"))
        self.assertEqual(ev(rows[:4], [ext("official_level", c=1.0)])["conflict"], None)   # 2日分では確かめない

    def test_crowded_with_enough_evidence_is_fail(self):
        rows = many([(1, "wd-day", [5, 4]), (8, "off-day", [5, 4]), (15, "wd-am", [5, 4]), (22, "off-am", [5, 4]),
                     (29, "wd-day", [5, 4])])
        e = ev(rows)
        self.assertEqual((e["level"], e["state"], e["result"]), (3, "provisional", "fail"))


class TestExternal(unittest.TestCase):
    def test_weights_and_caps(self):
        part = E.external_part([ext("hourly", sid="a"), ext("hourly", sid="b"), ext("hourly", sid="c")], P)
        self.assertEqual([i["n"] for i in part["items"]], [4.0, 4.0, 4.0])   # 1つは4日ぶんまで
        self.assertEqual(part["n"], 6.0)                                      # 全体は6日ぶんまで

    def test_match_and_age(self):
        part = E.external_part([ext("yearly", match="name_geo"), ext("yearly", match="manual", sid="m"),
                                ext("yearly", age=5.5, sid="o"), ext("yearly", age=None, sid="u")], P)
        n = {i["sourceId"]: i["n"] for i in part["items"]}
        self.assertEqual(round(n["x"], 2), 0.84)    # 6×0.2×0.7
        self.assertEqual((n["m"], n["o"], n["u"]), (0.0, 0.0, 0.0))
        self.assertIn("manual", part["items"][1]["reason"])
        self.assertEqual(part["items"][2]["reason"], "5年より古い（使わない）")

    def test_family_and_origin(self):
        part = E.external_part([ext("daily", sid="city", family="f1"), ext("yearly", sid="museum", family="f1"),
                                ext("hourly", sid="copy", origin="orig", refDate=REF),
                                ext("daily", sid="orig", refDate=REF)], P)
        used = {i["sourceId"] for i in part["items"] if i["used"]}
        self.assertEqual(used, {"city", "orig"})
        self.assertIn("family", [i for i in part["items"] if i["sourceId"] == "museum"][0]["reason"])
        self.assertIn("転載", [i for i in part["items"] if i["sourceId"] == "copy"][0]["reason"])

    def _roles(self, items):
        part = E.external_part(items, P)
        return {i["sourceId"]: (i["role"], round(i["n"], 2)) for i in part["items"]}, part

    def test_origin_same_period_uses_origin_only(self):
        # ① 同じ指標・同じ期間の転載：元の情報源の値だけを使う（設計書⑤）
        r, part = self._roles([ext("daily", sid="orig", refDate=REF),
                               ext("daily", sid="copy", origin="orig", refDate=REF)])
        self.assertEqual(r, {"orig": ("used", 4.0), "copy": ("info", 0.0)})
        self.assertIn("同じ期間", part["items"][1]["reason"])
        # 名前の並びや重みによらず元を使う（転載の方が名前が後ろ・重みが重いときも）
        r, _ = self._roles([ext("daily", sid="a-orig", refDate=REF, rel="B"),
                            ext("daily", sid="z-copy", origin="a-orig", refDate=REF)])
        self.assertEqual({k: v[0] for k, v in r.items()}, {"a-orig": "used", "z-copy": "info"})
        # 元の情報源がない・元の値が使えない（信頼性C・5年超）ときは、転載を使える
        r, _ = self._roles([ext("daily", sid="copy", origin="nowhere", refDate=REF)])
        self.assertEqual(r["copy"][0], "used")
        for name, kw in (("信頼性C", {"rel": "C"}), ("5年超", {"age": 5.5})):
            with self.subTest(name=name):
                r, _ = self._roles([ext("daily", sid="orig", refDate=REF, **kw),
                                    ext("daily", sid="copy", origin="orig", refDate=REF)])
                self.assertEqual((r["orig"][0], r["copy"][0]), ("excluded", "used"))

    def test_lineage_uses_newest_period_only(self):
        # ② 同じ数字の系統（元と転載）・同じ指標で期間が違う：元か転載かによらず、一番新しい期間の値だけ
        old, new = "2022-09-01", "2026-09-01"
        # 元が古く（4.5年前）、転載が新しい（半年前）：古い元は外し、新しい転載だけを使う
        r, part = self._roles([ext("daily", sid="orig", age=4.5, refDate=old),
                               ext("daily", sid="copy", origin="orig", age=0.5, refDate=new)])
        self.assertEqual(r, {"orig": ("info", 0.0), "copy": ("used", 4.0)})
        self.assertIn("古い期間", part["items"][0]["reason"])
        self.assertEqual((round(part["n"], 2), part["level"]), (4.0, 2))   # 新しい日別の情報（F＝1）だけ
        # 元が新しく、転載が古い：新しい元だけ
        r, _ = self._roles([ext("daily", sid="orig", age=0.5, refDate=new),
                            ext("daily", sid="copy", origin="orig", age=4.5, refDate=old)])
        self.assertEqual(r, {"orig": ("used", 4.0), "copy": ("info", 0.0)})
        # 同じ情報源の異なる年度：一番新しい年度だけ
        r, part = self._roles([ext("daily", sid="museum", age=3.0, refDate="2024-03-31"),
                               ext("daily", sid="museum", age=1.0, refDate="2026-03-31")])
        self.assertEqual([(i["refDate"], i["role"]) for i in part["items"]],
                         [("2024-03-31", "info"), ("2026-03-31", "used")])
        # 転載の転載（元→転載→その転載）もつながる。同じ元を写した転載どうしも1つとして数える
        r, _ = self._roles([ext("daily", sid="orig", age=3.0, refDate="2024-03-31"),
                            ext("daily", sid="copy1", origin="orig", age=2.0, refDate="2025-03-31"),
                            ext("daily", sid="copy2", origin="copy1", age=1.0, refDate="2026-03-31")])
        self.assertEqual({k: v[0] for k, v in r.items()}, {"orig": "info", "copy1": "info", "copy2": "used"})
        r, _ = self._roles([ext("daily", sid="copyA", origin="gone", refDate=REF),
                            ext("daily", sid="copyB", origin="gone", refDate=REF)])
        self.assertEqual(sorted(v[0] for v in r.values()), ["info", "used"])

    def test_lineage_never_merges_unrelated_items(self):
        # ③ 施設・指標・期間の対応が確かめられないときは、推測で同じ施設の数字にしない
        both = lambda r: (r["a"][0], r["b"][0])
        # 別の情報源（転載の関係がない）：同じ指標・別の期間でも、同じ期間でも、どちらも使う
        for name, ra, rb in (("別の期間", "2024-03-31", REF), ("同じ期間", REF, REF)):
            with self.subTest(name=name):
                r, _ = self._roles([ext("daily", sid="a", age=3.0, refDate=ra), ext("daily", sid="b", refDate=rb)])
                self.assertEqual(both(r), ("used", "used"))
        # 転載の元ではない別の情報源（転載の元は別の所）
        r, _ = self._roles([ext("daily", sid="a", refDate=REF), ext("daily", sid="b", origin="nowhere", refDate=REF)])
        self.assertEqual(both(r), ("used", "used"))
        # 指標が違う（元と転載でも、別の数字として扱う）
        for name, ra, rb in (("同じ期間", REF, REF), ("別の期間", "2024-03-31", REF)):
            with self.subTest(metric=name):
                r, _ = self._roles([dict(ext("daily", sid="a", refDate=ra, age=3.0), metric="visitors"),
                                    dict(ext("daily", sid="b", origin="a", refDate=rb), metric="other")])
                self.assertEqual(both(r), ("used", "used"))
        # 期間の終わりの日（refDate）が分からない：どの期間か確かめられないので、系統にまとめない
        for name, ra, rb in (("転載に refDate なし", REF, None), ("元に refDate なし", None, REF), ("両方なし", None, None)):
            with self.subTest(refDate=name):
                r, _ = self._roles([ext("daily", sid="a", refDate=ra), ext("daily", sid="b", origin="a", refDate=rb)])
                self.assertEqual(both(r), ("used", "used"))

    def test_not_convertible_counts_as_info_only(self):
        e = ev(items=[ext(None, c=None, reason="人数は換算していない", countAsInfo=True)])
        self.assertEqual((e["level"], e["state"], e["c"]), (1, "reference", None))   # 年間入場者数だけ：点数なし
        self.assertEqual(e["external"]["items"][0]["role"], "info")
        self.assertNotIn("countAsInfo", e["external"]["items"][0])

    def test_info_needs_reliable_fresh_and_matched(self):
        # 「情報がある」と数えるのも、信頼性A・B・5年以内・設計書に重みのある結び付け方の物だけ
        for name, kw in (("信頼性C", {"rel": "C"}), ("信頼性なし", {"rel": ""}), ("5年超", {"age": 5.5}),
                         ("日付なし", {"age": None}), ("結び付け manual", {"match": "manual"}),
                         ("結び付け geo", {"match": "geo"}), ("結び付けなし", {"match": None})):
            with self.subTest(name=name):
                e = ev(items=[ext(None, c=None, reason="人数は換算していない", countAsInfo=True, **kw)])
                self.assertEqual((e["level"], e["state"], e["c"]), (0, "nodata", None))
                self.assertEqual(e["external"]["items"][0]["role"], "excluded")

    def test_excluded_items_never_raise_confidence(self):
        # 理由があって countAsInfo がない物（公式の混雑度が1〜5の外・行事の日・曜日・時間帯別など）は数えない
        bad = [ext("official_level", c=None, reason="公式の混雑度が1〜5でない", sid="a"),
               ext("official_level", c=None, reason="行事の日の値（普段の評価に使わない）", sid="b"),
               ext("official_level", c=None, reason="曜日・時間帯別の値は、普段の値には今回使わない", sid="c"),
               ext("official_level", c=None, sid="d"),            # 理由なしでも、値がなければ使わない
               ext(None, c=0.5, sid="e")]                       # 種類が決まっていない
        e = ev(items=bad)
        self.assertEqual((e["level"], e["state"], e["c"], e["external"]["level"]), (0, "nodata", None, 0))
        self.assertEqual({i["role"] for i in e["external"]["items"]}, {"excluded"})
        self.assertFalse("old_external" in e["flags"])
        # アンケートがあっても、アンケートだけの評価と同じ（評価値・信頼度・状態が変わらない）
        for answers in (CASE1, CASE2, SCEN_B):
            with self.subTest(n=len(answers)):
                a, b = ev(answers), ev(answers, bad)
                for k in ("state", "level", "c", "score", "scoreS", "basis", "conflict", "missing"):
                    self.assertEqual(a[k], b[k], k)

    def test_roles(self):
        part = E.external_part([ext("daily", sid="city", family="f1"), ext("yearly", sid="museum", family="f1"),
                                ext("hourly", sid="copy", origin="orig", refDate=REF), ext("daily", sid="orig", refDate=REF),
                                ext("yearly", rel="C", sid="c")], P)
        roles = {i["sourceId"]: i["role"] for i in part["items"]}
        self.assertEqual(roles, {"city": "used", "museum": "info", "copy": "info", "orig": "used", "c": "excluded"})


class TestSlots(unittest.TestCase):
    def test_score_alpha_and_missing(self):
        rows = ans(1, "wd-am", [1], comfort=5) + ans(2, "wd-am", [1], comfort=5) + ans(3, "off-day", [5])
        slots = {(x["day"], x["band"], x["season"]): x for x in E.slot_ratings(rows, PI, P)}
        wd_am = slots[("wd", "am", "all")]
        # ĉ＝(2×0＋2×0.5)/(2＋2)＝0.25、q̄＝1 → 100×(0.6×0.75＋0.4×1)＝85
        self.assertEqual((wd_am["c"], wd_am["comfort"], wd_am["score"], wd_am["days"]), (0.25, 1.0, 85, 2))
        off_day = slots[("off", "day", "all")]
        # 快適度の回答がない：α＝1。ĉ＝(1＋1)/3＝0.667 → 33
        self.assertEqual((off_day["score"], off_day["comfort"], off_day["conf"]), (33, None, 1))
        self.assertEqual(slots[("wd", "pm", "all")]["note"], "情報不足")
        self.assertIsNone(slots[("wd", "pm", "all")]["score"])
        self.assertNotIn("type", [x["from"] for x in slots.values()])   # 同じ種類からの推定はしない

    def test_season_split_needs_3_days(self):
        rows = many([(1, "wd-day", [1], "winter"), (2, "wd-day", [1], "winter"), (3, "wd-day", [1], "winter"),
                     (200, "wd-day", [5], "summer")])
        seasons = [x["season"] for x in E.slot_ratings(rows, PI, P) if x["day"] == "wd" and x["band"] == "day"]
        self.assertEqual(seasons, ["all", "winter"])

    def test_closed_band(self):
        pi, _ = E.pi_weights({"open": [10, 16]})
        slots = {(x["day"], x["band"]): x for x in E.slot_ratings([], pi, P)}
        self.assertEqual(slots[("wd", "am")]["note"], "開いていない時間帯")
        self.assertEqual(slots[("wd", "day")]["note"], "情報不足")

    def test_pack_fields(self):
        rows = many([(1, "wd-am", [1]), (2, "wd-am", [1]), (3, "wd-am", [1])])
        cf = E.pack_comfort(E.slot_ratings(rows, PI, P))
        self.assertEqual(cf["wd"]["am"], [80, 2])   # ĉ＝(0＋2×0.5)/(3＋2)＝0.2 → 80点。3日分で信頼度2
        self.assertEqual((cf["wd"]["day"], cf["off"]["pm"]), (None, None))
        self.assertIsNone(E.pack_comfort(E.slot_ratings([], PI, P)))
        for e in (ev(), ev(CASE1)):
            self.assertFalse({"c", "pts", "ptsS"} & set(E.pack_crowd(e, "2027-03-01")))
        o = E.pack_crowd(ev(CASE2), "2027-03-01")
        self.assertEqual(o, {"state": "provisional", "conf": 3, "basis": "s", "asOf": "2027-03-01",
                             "c": 0.363, "pts": 22.3, "ptsS": 20.4})


if __name__ == "__main__":
    unittest.main()
