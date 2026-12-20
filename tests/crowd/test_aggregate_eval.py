# 段階4b：集計（aggregate.py）でアンケートと外部情報を合わせた混雑の評価のテスト
#   どれも一時フォルダの模擬の保存先・模擬パックと、完全に架空のアンケートの回答だけを使う（本物の回答はない）。
#   依頼の確認項目：1 回答が十分／2 少ない／3 ない／4 古いだけ／5 曜日・時間帯で違う／6 外部情報がない／
#   7 外部情報とアンケートが食い違う／8 スポットと地域を混同しない（設計書のシナリオG）／9 不正なデータ／
#   10 既存の穴場判定・アンケート機能への影響がない
import contextlib
import io
import json
import os
import sys
import unittest
from argparse import Namespace
from datetime import datetime, timedelta, timezone

import helpers
import common as C
import aggregate as A
import crowd_eval as EV
import eval_report
import txn
import validate as V
from test_aggregate import Base, log_row, spot_row, region_row

sys.path.insert(0, os.path.join(helpers.ROOT, "tools"))
import survey_to_csv  # noqa: E402

JST = timezone(timedelta(hours=9))
MUSEUM, POND, TEMPLE, SMALL, RIVER = ("test-park/museum", "test-park/osm-n200", "test-town/bigtemple",
                                      "test-town/osm-w100", "test-town/riverside")
# 平日（祝日でない）と休日の日付（作り物の回答に使う。2027-03-01 が集計した日）
WD = ["2027-02-01", "2027-02-09", "2027-02-17", "2027-02-25"]
OFF = ["2027-01-24", "2027-02-06", "2027-02-14", "2027-02-21"]


class EvalBase(Base):
    def setUp(self):
        super().setUp()
        self.cal = C.Calendar.load(os.path.join(self.ws.crowd, "holidays.csv"))
        self.n = 0

    def answer(self, key, when, crowd, comfort="", status="valid", event="0", **over):
        """架空の回答1件（survey_to_csv.py --unified が作る形。曜日・時間帯・季節は日時から計算する）"""
        self.n += 1
        dt = datetime.fromisoformat(when).replace(tzinfo=JST)
        row = {c: "" for c in survey_to_csv.UNIFIED_COLS}
        row.update(response_id=f"S-2027-{self.n:06d}", received_at=dt.isoformat(), schema="2",
                   app_version="v0.18.1", pack_id=key.split("/")[0], spot_key=key, visited_at=dt.isoformat(),
                   day_type=self.cal.day_type(dt), time_band=C.time_band(dt), season=C.season(dt),
                   is_holiday="0", is_event=event, crowd=str(crowd), comfort=str(comfort), weather="晴れ",
                   temp="10.0", pred="", status=status)
        row.update(over)
        return row

    def put_survey(self, rows, flags=()):
        survey_to_csv.write_csv(os.path.join(self.store, A.SURVEY_FILE), survey_to_csv.UNIFIED_COLS, rows)
        survey_to_csv.write_csv(os.path.join(self.store, A.SURVEY_FLAGS), survey_to_csv.FLAG_COLS,
                                [{"response_id": r, "flag": "burst", "detail": "テスト"} for r in flags])

    def enough(self, key, crowds=(1, 2)):
        """信頼度3の条件を満たす回答：8日分・16件・平日と休日・朝と昼・28日以上の幅"""
        rows = []
        for d in WD + OFF:
            rows.append(self.answer(key, f"{d}T10:30:00", crowds[0], comfort=4))
            rows.append(self.answer(key, f"{d}T08:30:00", crowds[1], comfort=4))
        return rows

    def ev(self, res, key):
        return self.spot(res, key)["evaluation"]


class TestUserCases(EvalBase):
    def test_3_no_survey_file(self):
        res = self.run_agg()
        self.assertFalse(res["spots"]["survey"]["file"])
        for s in res["spots"]["spots"]:
            ev = s["evaluation"]
            self.assertEqual((ev["state"], ev["c"], ev["score"], ev["label"]), ("nodata", None, None, "データなし"))
            self.assertTrue(all(x["score"] is None for x in s["slots"]))
            self.assertEqual({x["note"] for x in s["slots"]}, {"情報不足"})
        self.assertEqual(res["spots"]["evaluationCounts"]["nodata"], 5)
        for f in ("slot_ratings.json", "crowd_eval_spots.csv", "crowd_eval_slots.csv", "crowd_eval_answers_excluded.csv"):
            self.assertTrue(os.path.exists(os.path.join(self.store, "build", f)), f)

    def test_1_enough_answers(self):
        self.put_survey(self.enough(MUSEUM))
        ev = self.ev(self.run_agg(), MUSEUM)
        self.assertEqual((ev["state"], ev["level"], ev["result"], ev["label"]),
                         ("qualified", 3, "pass", "評価条件を満たす"))
        self.assertEqual((ev["survey"]["days"], ev["survey"]["responses"]), (8, 16))
        self.assertGreaterEqual(ev["score"], 21)
        self.assertGreaterEqual(ev["scoreS"], 21)
        self.assertEqual(ev["missing"], [])
        self.assertIn("hours_assumed", ev["flags"])   # 見本のパックには営業時間がない（7〜19時として計算した印）

    def test_2_few_answers(self):
        self.put_survey([self.answer(MUSEUM, f"{WD[0]}T10:30:00", 1), self.answer(MUSEUM, f"{OFF[0]}T10:30:00", 1)])
        res = self.run_agg()
        ev = self.ev(res, MUSEUM)
        self.assertEqual((ev["state"], ev["level"], ev["label"]), ("reference", 1, "参考情報あり"))
        self.assertIn("混雑：回答が3日分未満（2日分）", ev["missing"])
        self.assertIn("few_answers", ev["flags"])
        self.assertEqual(res["spots"]["evaluationCounts"]["fewAnswers"], 1)

    def test_4_only_old_answers(self):
        rows = [self.answer(MUSEUM, f"2024-0{m}-1{m}T10:30:00", 2) for m in range(4, 9)]   # 約2年7か月〜2年11か月前
        rows.append(self.answer(MUSEUM, "2024-02-26T10:30:00", 2))                        # 3年を超える：使わない
        self.put_survey(rows)
        res = self.run_agg()
        ev = self.ev(res, MUSEUM)
        self.assertEqual((ev["state"], ev["level"]), ("reference", 1))
        self.assertIn("old_survey", ev["flags"])
        self.assertIn("混雑：古い情報だけ", ev["missing"])
        self.assertEqual(res["spots"]["survey"]["excludedBy"], {"too_old": 1})
        self.assertEqual(ev["survey"]["responses"], 5)

    def test_5_weekday_and_time_band(self):
        rows = [self.answer(MUSEUM, f"{d}T08:30:00", 1, comfort=5) for d in WD[:3]]      # 平日の朝：空いている
        rows += [self.answer(MUSEUM, f"{d}T12:00:00", 5, comfort=1) for d in OFF[:3]]    # 休日の昼：とても混む
        self.put_survey(rows)
        s = self.spot(self.run_agg(), MUSEUM)
        slots = {(x["day"], x["band"], x["season"]): x for x in s["slots"]}
        self.assertGreater(slots[("wd", "am", "all")]["score"], 80)
        self.assertLess(slots[("off", "day", "all")]["score"], 20)
        self.assertEqual(slots[("wd", "pm", "all")]["note"], "情報不足")   # 回答のない区分は推定で埋めない
        self.assertIn(("wd", "am", "winter"), slots)                        # 冬に3日分あるので季節でも分ける
        with open(os.path.join(self.store, "build", "slot_ratings.json"), encoding="utf-8") as f:
            self.assertIn("情報不足", f.read())

    def test_6_no_external(self):
        self.put_survey(self.enough(MUSEUM))
        ev = self.ev(self.run_agg(), MUSEUM)
        self.assertEqual((ev["basis"], ev["basisNote"]), ("s", "アンケートだけで評価"))
        self.assertEqual(ev["external"]["items"], [])

    def test_7_conflict_with_official_level(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-museum")])
        self.put("spot_obs.csv", [spot_row("O-1", "F-1", MUSEUM, metric="level5", value="5", unit="段階"),
                                  spot_row("O-2", "F-1", SMALL, metric="level5", value="2", unit="段階")])
        self.put_survey(self.enough(MUSEUM))
        res = self.run_agg()
        ev = self.ev(res, MUSEUM)
        item = ev["external"]["items"][0]
        self.assertEqual((item["used"], item["c"], item["V"], item["n"]), (True, 1.0, 0.5, 3.0))   # 6×A1.0×F1×M1×V0.5
        self.assertEqual(self.ev(res, SMALL)["external"]["c"], 0.25)   # アンケートと同じ直し方：2 → 0.25
        self.assertTrue(ev["conflict"])
        self.assertEqual((ev["state"], ev["level"], ev["label"]), ("provisional", 2, "暫定評価（食い違いの確認中）"))
        self.assertEqual(ev["basis"], "es")
        self.assertEqual(res["spots"]["evaluationCounts"]["conflict"], 1)
        # 外部情報だけでは実際の混雑を断定しない：アンケートがなければ参考情報（公式の段階は信頼度1）
        self.put_survey([])
        ev = self.ev(self.run_agg(), MUSEUM)
        self.assertEqual((ev["state"], ev["level"], ev["scoreS"]), ("reference", 1, None))

    def test_external_metrics_not_used(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-museum")])
        self.put("spot_obs.csv", [
            spot_row("O-1", "F-1", MUSEUM, metric="visitors_year", value="120000"),
            spot_row("O-2", "F-1", MUSEUM, metric="wait_min", value="30", unit="分"),
            spot_row("O-3", "F-1", MUSEUM, metric="level5", value="2", unit="段階", day="off", band="day"),
            dict(spot_row("O-4", "F-1", POND, metric="level5", value="2", unit="段階"), is_event="1"),
            spot_row("O-5", "F-1", RIVER, metric="level5", value="9", unit="段階"),
            spot_row("O-6", "F-1", SMALL, metric="level5", value="2", unit="段階", pe="2020-12-31"),
            spot_row("O-7", "F-1", TEMPLE, metric="level5", value="2", unit="段階", day="wd"),
            spot_row("O-8", "F-1", TEMPLE, metric="level5", value="3", unit="段階", band="am")])
        res = self.run_agg()
        for i in self.ev(res, TEMPLE)["external"]["items"]:   # 曜日だけ・時間帯だけ別の値も、普段の値には使わない
            self.assertIn("曜日・時間帯別", i["reason"])
        items = self.ev(res, MUSEUM)["external"]["items"]
        by_metric = {i["metric"]: i for i in items}
        self.assertEqual(len(items), 3)
        self.assertIn("scales.csv", by_metric["visitors_year"]["reason"])
        self.assertIn("重み V がない", by_metric["wait_min"]["reason"])
        self.assertIn("曜日・時間帯別", by_metric["level5"]["reason"])
        self.assertFalse(any(i["used"] for i in items))
        self.assertEqual({m: i["role"] for m, i in by_metric.items()},
                         {"visitors_year": "info", "wait_min": "info", "level5": "excluded"})
        self.assertEqual(self.ev(res, MUSEUM)["state"], "reference")   # 計算には使わないが、情報があることは分かる
        self.assertIsNone(self.ev(res, MUSEUM)["c"])
        # 行事の日・値が1〜5の外・5年超・曜日や時間帯別の公式の混雑度だけのスポットは、信頼度を上げない
        for key, word in ((POND, "行事の日"), (RIVER, "1〜5でない"), (SMALL, "5年より古い"), (TEMPLE, "曜日・時間帯別")):
            with self.subTest(key=key):
                ev = self.ev(res, key)
                self.assertIn(word, ev["external"]["items"][0]["reason"])
                self.assertEqual((ev["state"], ev["level"], ev["c"]), ("nodata", 0, None))
                self.assertEqual({i["role"] for i in ev["external"]["items"]}, {"excluded"})

    def test_bad_official_level_does_not_raise_confidence(self):
        # 公式の混雑度が1〜5の外：アンケートの有無にかかわらず、ないときと同じ評価になる
        few = [self.answer(MUSEUM, f"{WD[0]}T10:30:00", 1), self.answer(MUSEUM, f"{OFF[0]}T10:30:00", 1)]
        for answers in ([], few, self.enough(MUSEUM)):
            with self.subTest(answers=len(answers)):
                self.put_survey(answers)
                self.put("fetch_log.csv", [])
                self.put("spot_obs.csv", [])
                base = self.ev(self.run_agg(), MUSEUM)
                self.put("fetch_log.csv", [log_row("F-1", "mock-museum")])
                self.put("spot_obs.csv", [spot_row(f"O-{i}", "F-1", MUSEUM, metric="level5", value=v, unit="段階")
                                          for i, v in enumerate(("0", "6", "9", "-1"))])
                ev = self.ev(self.run_agg(), MUSEUM)
                for k in ("state", "level", "label", "c", "score", "scoreS", "basis", "conflict", "missing"):
                    self.assertEqual(ev[k], base[k], k)
                self.assertTrue(all(i["role"] == "excluded" and "1〜5でない" in i["reason"]
                                    for i in ev["external"]["items"]))

    def test_people_counts_on_event_days_or_badly_matched_are_not_info(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-museum")])
        self.put("spot_obs.csv", [
            dict(spot_row("O-1", "F-1", MUSEUM, metric="visitors_year", value="1000"), is_event="1"),   # 行事の日
            spot_row("O-2", "F-1", POND, metric="visitors_year", value="1000", match="manual"),        # 重みのない結び付け方
            spot_row("O-3", "F-1", RIVER, metric="visitors_month", value="100", pe="2020-12-31"),      # 5年超
            spot_row("O-4", "F-1", SMALL, metric="visitors_month", value="100", pe=""),                # 日付なし
            spot_row("O-5", "F-1", TEMPLE, metric="wait_min", value="20", unit="分")])                 # 待ち時間（数える）
        res = self.run_agg()
        for key in (MUSEUM, POND, RIVER, SMALL):
            with self.subTest(key=key):
                ev = self.ev(res, key)
                self.assertEqual((ev["state"], ev["level"]), ("nodata", 0))
                self.assertEqual(ev["external"]["items"][0]["role"], "excluded")
        self.assertIn("行事の日", self.ev(res, MUSEUM)["external"]["items"][0]["reason"])
        ev = self.ev(res, TEMPLE)
        self.assertEqual((ev["state"], ev["level"], ev["c"]), ("reference", 1, None))
        self.assertEqual(ev["external"]["items"][0]["role"], "info")

    def test_reliability_c_external_is_recorded_only(self):
        self.set_source("mock-museum", reliability="C")
        self.put("fetch_log.csv", [log_row("F-1", "mock-museum")])
        self.put("spot_obs.csv", [spot_row("O-1", "F-1", MUSEUM, metric="level5", value="1", unit="段階")])
        ev = self.ev(self.run_agg(), MUSEUM)
        self.assertEqual((ev["state"], ev["c"]), ("nodata", None))
        self.assertIn("信頼性C", ev["external"]["items"][0]["reason"])

    def test_8_region_numbers_never_change_spot_evaluation(self):
        self.ws.write("crowd/regions.csv", "region_id,name,level,parent_id", "R99100,テスト市,city,",
                      "R99200,テスト町,city,")
        self.ws.write("crowd/spot_regions.csv", "spot_key,region_id,how,checked_at",
                      f"{SMALL},R99100,manual,2026-12-20", f"{TEMPLE},R99100,manual,2026-12-20",
                      f"{MUSEUM},R99200,manual,2026-12-20")
        self.put_survey(self.enough(SMALL))
        self.put("fetch_log.csv", [log_row("F-1", "mock-city-stats")])
        self.ws.activate("mock-city-stats")
        before = self.run_agg()
        self.put("region_obs.csv", [region_row("G-1", "F-1", "R99100", value="99999999"),
                                    region_row("G-2", "F-1", "R99200", value="1")])
        after = self.run_agg()
        self.assertTrue(self.spot(after, SMALL) and after["regions"]["regions"][0]["regionData"])
        for key in (SMALL, TEMPLE, MUSEUM):
            with self.subTest(key=key):
                self.assertEqual(self.ev(after, key), self.ev(before, key))
                self.assertEqual(self.spot(after, key)["slots"], self.spot(before, key)["slots"])
        reg = {r["regionId"]: r for r in after["regions"]["regions"]}
        self.assertEqual(reg["R99100"]["crowdEval"]["direct"]["qualified"], 1)
        self.assertEqual(reg["R99100"]["crowdEval"]["direct"]["nodata"], 1)
        self.assertNotIn("score", json.dumps(reg["R99100"]["crowdEval"]))   # 地域にスポットの点数の平均を作らない
        # シナリオG：回答の多い地域（町）の回答や数字を、ほかの地域（公園）のスポットに回さない
        self.assertEqual(self.ev(after, MUSEUM)["state"], "nodata")
        self.assertEqual(self.ev(after, POND)["state"], "nodata")

    def test_9_invalid_answers(self):
        good = self.enough(MUSEUM)
        bad = [
            self.answer(MUSEUM, f"{WD[0]}T10:00:00", 6),                       # 混み具合が範囲外
            self.answer(MUSEUM, f"{WD[0]}T10:00:00", "たくさん"),               # 数でない
            self.answer(MUSEUM, f"{WD[0]}T10:00:00", 2, visited_at="きのう"),    # 日時が読めない
            self.answer(MUSEUM, f"{WD[0]}T10:00:00", 2, day_type="holiday"),   # 区分が決まりと違う
            self.answer(MUSEUM, f"{WD[0]}T10:00:00", 2, status="excluded"),    # 変換で外した回答
            self.answer("test-park/nowhere", f"{WD[0]}T10:00:00", 2),          # 今のパックにない
            self.answer(MUSEUM, "2027-03-05T10:00:00", 2),                     # 集計した日より後
            self.answer(MUSEUM, f"{WD[0]}T10:00:00", 2, event="1"),            # 行事の日
            self.answer(MUSEUM, f"{WD[0]}T21:00:00", 2),                       # 7〜19時の外
            self.answer(MUSEUM, f"{WD[1]}T10:00:00", 5),                       # 不自然な回答の印
        ]
        dup = dict(good[0])                                                    # 同じ response_id
        self.put_survey(good + bad + [dup], flags=[bad[-1]["response_id"]])
        res = self.run_agg()
        sv = res["spots"]["survey"]
        self.assertEqual(sv["excludedBy"], {"crowd_invalid": 2, "datetime_invalid": 1, "segment_invalid": 1,
                                            "status": 1, "spot_unknown": 1, "future": 1, "event": 1, "out_band": 1,
                                            "flagged": 1, "duplicate": 1})
        self.assertEqual((sv["rows"], sv["used"], sv["excluded"], sv["flaggedResponses"]), (27, 16, 11, 1))
        self.assertEqual(self.ev(res, MUSEUM)["survey"]["responses"], 16)   # 外した回答は評価に入らない
        with open(os.path.join(self.store, "build", "crowd_eval_answers_excluded.csv"), encoding="utf-8-sig") as f:
            text = f.read()
        self.assertTrue(text.startswith("response_id,spot_key,reason"))
        self.assertEqual(text.count("\n"), 12)
        self.assertIn("不自然な回答の印", text)
        self.assertNotIn("晴れ", text)   # 回答の中身（天気など）は写さない

    def test_9_missing_columns_stop_without_writing(self):
        with open(os.path.join(self.store, A.SURVEY_FILE), "w", encoding="utf-8") as f:
            f.write("response_id,spot_key,visited_at\nS-1,test-park/museum,2027-02-01T10:00:00+09:00\n")
        with self.assertRaises(C.StoreError) as cm:
            self.run_agg()
        self.assertIn("crowd", str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(self.store, "build", "spot_summary.json")))
        self.assertFalse(os.path.exists(C.lock_path(self.store)))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(A.main(["--store", self.store, "--crowd-dir", self.ws.crowd, "--packs-dir", self.ws.packs]), 1)
        self.assertIn("止めました", out.getvalue())

    def test_9_bad_flags_file(self):
        self.put_survey(self.enough(MUSEUM))
        with open(os.path.join(self.store, A.SURVEY_FLAGS), "w", encoding="utf-8") as f:
            f.write("id,what\nS-1,burst\n")
        with self.assertRaises(C.StoreError):
            self.run_agg()

    def test_cli_prints_counts(self):
        self.put_survey(self.enough(MUSEUM) + [self.answer(MUSEUM, f"{WD[0]}T21:00:00", 2)])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(A.main(["--store", self.store, "--crowd-dir", self.ws.crowd, "--packs-dir", self.ws.packs]), 0)
        text = out.getvalue()
        self.assertIn("アンケート：17件（評価に使った 16件・外した 1件：時間帯が7〜19時の外", text)
        self.assertIn("評価条件を満たす 1", text)


class TestPacksAndExisting(EvalBase):
    def write(self):
        return A.run(self.store, self.ws.crowd, self.ws.packs, write_packs_flag=True)

    def load(self, name):
        with open(os.path.join(self.ws.packs, name), encoding="utf-8") as f:
            return json.load(f)

    def test_write_crowd_and_comfort_to_mock_packs(self):
        olds = {n: self.load(n) for n in ("town.json", "park.json")}
        self.put_survey(self.enough(MUSEUM) + [self.answer(POND, f"{WD[0]}T10:30:00", 2)])
        self.write()
        park = {s["id"]: s for s in self.load("park.json")["spots"]}
        m = park["museum"]
        self.assertEqual(m["crowd"]["state"], "qualified")
        self.assertEqual(set(m["crowd"]), {"state", "conf", "basis", "asOf", "c", "pts", "ptsS"})
        self.assertEqual(m["judge"]["status"], "evaluating")            # 知名度・魅力が未評価なので認定しない
        self.assertEqual(m["judge"]["axes"]["crowd"], "qualified")
        self.assertEqual(m["judge"]["missing"], ["知名度：未評価", "魅力：未評価"])
        self.assertEqual(m["comfort"]["wd"]["pm"], None)                 # 回答のない区分は null（情報不足）
        self.assertIsInstance(m["comfort"]["wd"]["day"], list)
        pond = park["osm-n200"]
        self.assertEqual(pond["crowd"]["state"], "reference")
        self.assertFalse({"c", "pts", "ptsS"} & set(pond["crowd"]))      # 回答1日分：点数を書かない
        town = {s["id"]: s for s in self.load("town.json")["spots"]}
        self.assertEqual(town["bigtemple"]["crowd"], {"state": "nodata", "conf": 0, "basis": None, "asOf": "2027-03-01"})
        self.assertNotIn("comfort", town["bigtemple"])
        for n, old in olds.items():
            new = self.load(n)
            self.assertEqual(A._strip(new), A._strip(old))               # ほかの欄は変わらない
            self.assertEqual([s["famous"] for s in new["spots"]], [s["famous"] for s in old["spots"]])
            self.assertEqual((new["judgeMode"], new["crowdMeta"]["method"]), ("legacy", "crowd-v1"))
            per = [len(json.dumps({k: s[k] for k in ("crowd", "comfort") if k in s}, ensure_ascii=False,
                                  separators=(",", ":")).encode("utf-8")) for s in new["spots"]]
            # 設計書⑥の例（crowd・comfort）をそのまま数えると約180バイト。state の欄のぶんを足して220バイトまで
            self.assertLess(max(per), 220)
        self.assertEqual(V.validate(crowd_dir=self.ws.crowd, packs_dir=self.ws.packs).errors, [])
        # 回答がなくなれば comfort の欄は消える（crowd はデータなしになる）
        self.put_survey([])
        self.write()
        m = {s["id"]: s for s in self.load("park.json")["spots"]}["museum"]
        self.assertNotIn("comfort", m)
        self.assertEqual(m["crowd"]["state"], "nodata")

    def test_validate_rejects_bad_crowd_fields(self):
        self.put_survey(self.enough(MUSEUM))
        self.write()
        cases = {
            "参考情報に点数": lambda s: s["crowd"].update(state="reference"),
            "state": lambda s: s["crowd"].update(state="good"),
            "conf": lambda s: s["crowd"].update(conf=7),
            "basis": lambda s: s["crowd"].update(basis="x"),
            "pts": lambda s: s["crowd"].update(pts=99),
            "comfort": lambda s: s["comfort"].update(wd={"am": [120, 1], "day": None, "pm": None}),
            "comfort の形": lambda s: s.update(comfort={"wd": {}}),
            "judge と合わない": lambda s: s["judge"]["axes"].update(crowd="nodata"),
        }
        good = self.load("park.json")
        for name, change in cases.items():
            with self.subTest(name=name):
                p = json.loads(json.dumps(good))
                change(next(s for s in p["spots"] if s["id"] == "museum"))
                with open(os.path.join(self.ws.packs, "park.json"), "w", encoding="utf-8") as f:
                    json.dump(p, f, ensure_ascii=False)
                errs = V.validate(crowd_dir=self.ws.crowd, packs_dir=self.ws.packs).errors
                self.assertTrue(any("crowd" in str(e) or "comfort" in str(e) for e in errs), errs)

    def test_validate_reports_non_string_state_without_crashing(self):
        # state・asOf が文字列でなくても、点検は止まらず、誤りとして報告する（PR #6 のレビュー）
        self.put_survey(self.enough(MUSEUM))
        self.write()
        good = self.load("park.json")
        cases = {"配列": ("state", ["qualified"]), "辞書": ("state", {"v": "qualified"}), "数値": ("state", 3),
                 "null": ("state", None), "真偽値": ("state", True),
                 "asOf が配列": ("asOf", ["2027-03-01"]), "asOf が数値": ("asOf", 20270301)}
        for name, (key, value) in cases.items():
            with self.subTest(name=name):
                p = json.loads(json.dumps(good))
                next(s for s in p["spots"] if s["id"] == "museum")["crowd"][key] = value
                with open(os.path.join(self.ws.packs, "park.json"), "w", encoding="utf-8") as f:
                    json.dump(p, f, ensure_ascii=False)
                errs = [str(e) for e in V.validate(crowd_dir=self.ws.crowd, packs_dir=self.ws.packs).errors]
                want = "state は文字列" if key == "state" else "asOf は YYYY-MM-DD"
                self.assertEqual(sum(want in e for e in errs), 1, errs)
                # 状態が分からないときは、状態による確かめ（点数の有無・judge との一致）で余計な誤りを出さない
                self.assertFalse(any("のスポットには点数" in e or "judge.axes.crowd が合いません" in e for e in errs), errs)
        # 直した後の正しいパックは誤り0
        with open(os.path.join(self.ws.packs, "park.json"), "w", encoding="utf-8") as f:
            json.dump(good, f, ensure_ascii=False)
        self.assertEqual(V.validate(crowd_dir=self.ws.crowd, packs_dir=self.ws.packs).errors, [])

    def _crowd_errors(self, good, crowd=None, comfort=None):
        """模擬パックの museum の crowd・comfort を差し替えて validate し、crowd・comfort の誤りだけを返す"""
        p = json.loads(json.dumps(good))
        s = next(x for x in p["spots"] if x["id"] == "museum")
        if crowd is not None:
            s["crowd"] = crowd
            s["judge"]["axes"]["crowd"] = crowd["state"] if isinstance(crowd.get("state"), str) else "nodata"
        if comfort is not None:
            s["comfort"] = comfort
        with open(os.path.join(self.ws.packs, "park.json"), "w", encoding="utf-8") as f:
            json.dump(p, f, ensure_ascii=False)
        errs = V.validate(crowd_dir=self.ws.crowd, packs_dir=self.ws.packs).errors
        return [str(e) for e in errs if "の crowd" in str(e) or "の comfort" in str(e)]

    def test_validate_state_conf_basis_and_comfort_bool(self):
        # 状態と信頼度の組み合わせ・点数のある状態の basis・快適度の真偽値（PR #6 の最終レビュー）
        self.put_survey(self.enough(MUSEUM))
        self.write()
        good = self.load("park.json")
        base = {"conf": 3, "basis": "s", "asOf": "2027-03-01", "c": 0.3, "pts": 24.5, "ptsS": 22.0}
        nodata = {"state": "nodata", "conf": 0, "basis": None, "asOf": "2027-03-01"}
        ok_comfort = {"wd": {"am": [80, 2], "day": None, "pm": None}, "off": {"am": None, "day": [33, 1], "pm": None}}
        # 正しい組み合わせは誤りにしない
        for name, cr in (("データなし0", nodata), ("参考情報あり1", dict(nodata, state="reference", conf=1, basis="s")),
                         ("参考情報あり・basis なし", dict(nodata, state="reference", conf=1)),
                         ("暫定評価2", dict(base, state="provisional", conf=2, ptsS=None, basis="e")),
                         ("暫定評価3", dict(base, state="provisional")), ("暫定評価4", dict(base, state="provisional", conf=4)),
                         ("評価条件を満たす3", dict(base, state="qualified")),
                         ("評価条件を満たす4", dict(base, state="qualified", conf=4, basis="es"))):
            with self.subTest(ok=name):
                self.assertEqual(self._crowd_errors(good, cr, ok_comfort), [])
        # 不正な組み合わせ：それぞれ誤りがちょうど1件（そこから派生する誤りを重ねて出さない）
        bad = {
            "評価条件を満たすのに信頼度1": (dict(base, state="qualified", conf=1), "conf は 3・4"),
            "評価条件を満たすのに信頼度2": (dict(base, state="qualified", conf=2), "conf は 3・4"),
            "暫定評価なのに信頼度1": (dict(base, state="provisional", conf=1), "conf は 2・3・4"),
            "参考情報ありなのに信頼度3": (dict(nodata, state="reference", conf=3), "conf は 1"),
            "データなしなのに信頼度1": (dict(nodata, conf=1), "conf は 0"),
            "暫定評価なのに basis なし": (dict(base, state="provisional", basis=None), "basis（s・e・es）が要ります"),
            "評価条件を満たすのに basis なし": (dict(base, state="qualified", basis=None), "basis（s・e・es）が要ります"),
            "信頼度が真偽値": (dict(base, state="qualified", conf=True), "conf は0〜4の整数"),
            "信頼度が範囲の外": (dict(base, state="qualified", conf=7), "conf は0〜4の整数"),
        }
        for name, (cr, want) in bad.items():
            with self.subTest(bad=name):
                errs = self._crowd_errors(good, cr, ok_comfort)
                self.assertEqual(len(errs), 1, errs)
                self.assertIn(want, errs[0])
        # 快適度の点数・信頼度に true・false が入っていたら誤り（数として受け付けない）
        for name, x in (("点数 true", [True, 1]), ("点数 false", [False, 1]), ("信頼度 true", [80, True]),
                        ("信頼度 false", [80, False]), ("点数が小数", [80.5, 1])):
            with self.subTest(comfort=name):
                cf = json.loads(json.dumps(ok_comfort))
                cf["wd"]["am"] = x
                errs = self._crowd_errors(good, nodata, cf)
                self.assertEqual(len(errs), 1, errs)
                self.assertIn("comfort", errs[0])
        # 正しいパックに戻すと誤り0（集計が書いたそのままのパック）
        with open(os.path.join(self.ws.packs, "park.json"), "w", encoding="utf-8") as f:
            json.dump(good, f, ensure_ascii=False)
        self.assertEqual(V.validate(crowd_dir=self.ws.crowd, packs_dir=self.ws.packs).errors, [])

    def test_10_public_app_is_unchanged(self):
        root = helpers.ROOT

        def read(*p):
            with open(os.path.join(root, *p), encoding="utf-8") as f:
                return f.read()
        self.assertNotIn("score.js", read("index.html"))   # 公開版の画面は score.js を読み込まない
        self.assertNotIn("score.js", read("sw.js"))        # オフラインの保存にも入れない（利用者に更新が届かない）
        for f in os.listdir(os.path.join(root, "js")):
            if f != "score.js":
                self.assertNotIn("Score.", read("js", f), f)   # ほかの画面のコードから使っていない
        self.assertIn("!s.famous", read("js", "gacha.js") + read("js", "chara.js") + read("js", "app.js"))
        for name in os.listdir(C.PACKS_DIR):                   # 本物の地域パックには書いていない
            if name.endswith(".json") and name != "index.json":
                with open(os.path.join(C.PACKS_DIR, name), encoding="utf-8") as f:
                    p = json.load(f)
                self.assertFalse(any(k in s for s in p["spots"] for k in ("crowd", "comfort", "judge")), name)

    def test_10_refuses_real_packs_and_lock_kept_clean(self):
        with self.assertRaises(C.StoreError):
            A.run(self.store, self.ws.crowd, C.PACKS_DIR, write_packs_flag=True)
        self.assertFalse(os.path.exists(C.lock_path(self.store)))


class TestEvalReport(EvalBase):
    def report(self, **kw):
        lines = []
        args = Namespace(spot=None, region=None, slots=False, list=None)
        for k, v in kw.items():
            setattr(args, k, v)
        code = eval_report.run(os.path.join(self.store, "build"), args, out=lines.append)
        return code, "\n".join(lines)

    def test_views(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-museum")])
        self.put("spot_obs.csv", [spot_row("O-1", "F-1", SMALL, metric="level5", value="5", unit="段階")])
        self.ws.write("crowd/regions.csv", "region_id,name,level,parent_id", "R99100,テスト市,city,")
        self.ws.write("crowd/spot_regions.csv", "spot_key,region_id,how,checked_at", f"{SMALL},R99100,manual,2026-12-20")
        self.put_survey(self.enough(SMALL) + self.enough(MUSEUM) + [self.answer(POND, f"{WD[0]}T10:30:00", 1),
                        self.answer(RIVER, "2024-06-01T10:30:00", 1)])
        self.run_agg()
        code, text = self.report()
        self.assertEqual(code, 0)
        self.assertIn("評価条件を満たす 1", text)
        self.assertIn("食い違いの確認中 1", text)
        code, text = self.report(spot=SMALL)
        self.assertIn("暫定評価（食い違いの確認中）", text)
        self.assertIn("c_S", text)
        self.assertIn("mock-museum level5=5", text)
        code, text = self.report(region="R99100")
        self.assertIn("テスト市", text)
        self.assertIn(SMALL, text)
        self.assertNotIn(MUSEUM, text)
        self.assertIn("平均は作りません", text)
        code, text = self.report(slots=True, spot=POND)
        self.assertIn("情報不足", text)
        for name, key in (("conflict", SMALL), ("low", POND), ("old", RIVER), ("qualified", MUSEUM),
                          ("nodata", TEMPLE)):
            with self.subTest(name=name):
                code, text = self.report(list=name)
                self.assertIn(key, text)
        code, text = self.report(list="reference")
        self.assertIn(f"{POND}（池）：参考情報あり・信頼度1・点数なし", text)   # 参考情報あり：点数を出さない

    def test_old_build_is_refused(self):
        os.makedirs(os.path.join(self.store, "build"), exist_ok=True)
        with open(os.path.join(self.store, "build", "spot_summary.json"), "w", encoding="utf-8") as f:
            json.dump({"version": "agg-4a-1", "spots": []}, f)
        with self.assertRaises(C.StoreError):
            self.report()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(eval_report.main(["--build", os.path.join(self.store, "nowhere")]), 1)
        self.assertIn("aggregate.py", out.getvalue())


if __name__ == "__main__":
    unittest.main()
