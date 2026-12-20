# 段階4a：集計（tools/crowd/aggregate.py）のテスト
#   承認済みだけを使う・記録のない取得を使わない・取得単位の数を足さない・情報源ごとに一番新しい値・
#   新しさ・情報源の状態・地域とスポットを混ぜない・個人情報を残さない・地域の対応表が空でも動く
import json
import os
import unittest

import helpers
import common as C
import aggregate as A
import fetch
import review
import txn

ALL = ("mock-museum", "mock-photos", "mock-places", "mock-city-stats")


def log_row(fid, sid, result="ok", at="2027-02-01T10:00:00+09:00"):
    return {"fetch_id": fid, "source_id": sid, "fetched_at": at, "method": "mock", "result": result}


def spot_row(oid, fid, key, metric="visitors_year", value="1000", unit="人", ps="2026-01-01", pe="2026-12-31",
             status="approved", sid="mock-museum", match="id", day="all", band="all"):
    return {"obs_id": oid, "fetch_id": fid, "source_id": sid, "spot_key": key, "match": match, "match_score": "1.0",
            "metric": metric, "value": value, "unit": unit, "period_start": ps, "period_end": pe, "day_type": day,
            "time_band": band, "is_event": "0", "published_at": "", "status": status, "note": "対象名：消える名前"}


def disc_row(oid, fid, key, metric="photo_count", value="3", unit="枚", domain="photo", sid="mock-photos",
             ps="2026-01-01", pe="2026-06-30", status="approved", match="id"):
    return {"obs_id": oid, "fetch_id": fid, "source_id": sid, "spot_key": key, "data_domain": domain,
            "metric": metric, "value": value, "unit": unit, "period_start": ps, "period_end": pe, "published_at": "",
            "observed_at": "2027-02-01", "match": match, "match_score": "1.0", "status": status, "note": ""}


def region_row(oid, fid, rid, value="5000", ps="2026-01-01", pe="2026-01-31", status="approved", sid="mock-city-stats"):
    return {"obs_id": oid, "fetch_id": fid, "source_id": sid, "region_id": rid, "data_domain": "crowd",
            "metric": "visitors_month", "value": value, "unit": "人", "period_start": ps, "period_end": pe,
            "day_type": "all", "is_event": "0", "published_at": "", "status": status, "note": ""}


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.ImportWorkspace(activate=ALL)
        self.store = self.ws.store

    def tearDown(self):
        txn._replace = os.replace
        txn._ROLLBACK = True
        A._replace = os.replace
        self.ws.cleanup()

    def put(self, name, rows):
        with open(os.path.join(self.store, name), "w", encoding="utf-8-sig", newline="") as f:
            f.write(C.csv_text(C.STORE_COLUMNS[name], rows))

    def run_agg(self, **kw):
        return A.run(self.store, self.ws.crowd, self.ws.packs, **kw)

    def spot(self, res, key):
        return next(s for s in res["spots"]["spots"] if s["spotKey"] == key)

    def set_source(self, sid, **cols):
        header, rows = C.read_csv(os.path.join(self.ws.crowd, "sources.csv"))
        for r in rows:
            if r["source_id"] == sid:
                r.update(cols)
        with open(os.path.join(self.ws.crowd, "sources.csv"), "w", encoding="utf-8", newline="") as f:
            f.write(C.csv_text(header, rows))

    def reasons(self, res):
        return {e["obs_id"]: e["reason"] for e in res["excluded"]}


class TestSpotSummary(Base):
    def test_empty_store_all_nodata(self):
        res = self.run_agg()
        self.assertEqual(res["spots"]["counts"], {"spots": 5, "withInfo": 0, "nodata": 5, "orphanSpotKeys": 0})
        s = self.spot(res, "test-park/museum")
        self.assertEqual((s["status"], s["crowdAxis"], s["freshness"]), ("nodata", "nodata", "none"))
        self.assertEqual(s["missing"], ["混雑：情報なし", "知名度：未評価", "魅力：未評価"])
        for f in ("spot_summary.json", "region_summary.json", "aggregate_spots.csv", "aggregate_regions.csv",
                  "aggregate_excluded.csv"):
            self.assertTrue(os.path.exists(os.path.join(self.store, "build", f)), f)

    def test_only_approved_rows(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-museum")])
        self.put("spot_obs.csv", [spot_row("O-1", "F-1", "test-park/museum", status=st, value=str(i))
                                  for i, st in enumerate(("pending", "hold", "rejected"))])
        res = self.run_agg()
        self.assertEqual(self.spot(res, "test-park/museum")["status"], "nodata")
        self.assertEqual(res["excluded"], [])
        self.put("spot_obs.csv", [spot_row("O-1", "F-1", "test-park/museum", status="approved", value="777")])
        s = self.spot(self.run_agg(), "test-park/museum")
        self.assertEqual([e["value"] for e in s["crowd"]], [777])
        self.assertEqual(s["crowdAxis"], "reference")

    def test_no_fetch_log_rows_are_excluded(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-museum"), log_row("F-2", "mock-museum", result="error"),
                                   log_row("F-3", "mock-photos")])
        self.put("spot_obs.csv", [spot_row("O-1", "F-9", "test-park/museum"),       # 記録がない
                                  spot_row("O-2", "F-2", "test-park/museum"),       # 記録が error
                                  spot_row("O-3", "F-3", "test-park/museum")])      # 記録の情報源が違う
        res = self.run_agg()
        r = self.reasons(res)
        self.assertTrue(r["O-1"].startswith("no_fetch_log"))
        self.assertTrue(r["O-2"].startswith("no_fetch_log"))
        self.assertIn("情報源が合わない", r["O-3"])
        self.assertEqual(self.spot(res, "test-park/museum")["status"], "nodata")
        with open(os.path.join(self.store, "build", "aggregate_excluded.csv"), encoding="utf-8-sig") as f:
            self.assertIn("O-1", f.read())

    def test_per_fetch_counts_are_not_added_across_fetches(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-photos", at="2027-01-01T10:00:00+09:00"),
                                   log_row("F-2", "mock-photos", at="2027-02-01T10:00:00+09:00")])
        key = "test-town/bigtemple"
        self.put("discovery_obs.csv", [
            disc_row("D-1", "F-1", key, "photo_count", "5"), disc_row("D-2", "F-1", key, "contributor_count", "3", "人"),
            disc_row("D-3", "F-2", key, "photo_count", "4"), disc_row("D-4", "F-2", key, "contributor_count", "3", "人")])
        s = self.spot(self.run_agg(), key)
        got = {e["metric"]: e for e in s["photo"]}
        self.assertEqual(got["photo_count"]["value"], 4)           # 新しい取得の値だけ（5＋4＝9 にしない）
        self.assertEqual(got["contributor_count"]["value"], 3)     # 3＋3＝6 にしない
        self.assertEqual(got["photo_count"]["fetchId"], "F-2")
        self.assertEqual(got["photo_count"]["otherFetchesNotAdded"], 1)
        self.assertTrue(got["contributor_count"]["perFetch"])
        self.assertTrue(got["contributor_count"]["lowerBound"])     # 1行だけでも正確な人数としては扱わない
        self.assertEqual(got["contributor_count"]["parts"], [{"obsId": "D-4", "match": "id", "value": 3}])
        self.assertNotIn("lowerBound", got["photo_count"])

    def test_rows_in_the_same_fetch(self):
        # 同じ取得の中の2行（位置で結んだ写真と id で結んだ写真）：枚数は足す、人数は下限として扱う
        self.put("fetch_log.csv", [log_row("F-1", "mock-photos")])
        key = "test-town/bigtemple"
        self.put("discovery_obs.csv", [
            disc_row("D-1", "F-1", key, "photo_count", "2"), disc_row("D-2", "F-1", key, "contributor_count", "2", "人"),
            disc_row("D-3", "F-1", key, "photo_count", "3", match="geo"),
            disc_row("D-4", "F-1", key, "contributor_count", "3", "人", match="geo")])
        got = {e["metric"]: e for e in self.spot(self.run_agg(), key)["photo"]}
        self.assertEqual(got["photo_count"]["value"], 5)   # 写真の重複は取り込みで除いてあるので足す
        c = got["contributor_count"]
        self.assertTrue(c["lowerBound"])
        self.assertEqual((c["value"], c["upperBound"]), (3, 5))   # 本当の人数は 3〜5 人のどこか
        self.assertEqual(c["parts"], [{"obsId": "D-2", "match": "id", "value": 2},
                                      {"obsId": "D-4", "match": "geo", "value": 3}])
        self.assertIn("下限", c["combined"])

    def test_latest_period_per_source_and_no_sum_across_sources(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-museum"), log_row("F-2", "mock-places")])
        key = "test-park/museum"
        self.put("spot_obs.csv", [
            spot_row("O-1", "F-1", key, value="1000", ps="2024-01-01", pe="2024-12-31"),
            spot_row("O-2", "F-1", key, value="2000", ps="2025-01-01", pe="2025-12-31"),
            spot_row("O-3", "F-1", key, metric="visitors_month", value="90", ps="2025-12-01", pe="2025-12-31")])
        self.put("discovery_obs.csv", [disc_row("D-1", "F-2", key, "review_count", "10", "件", "review", "mock-places")])
        s = self.spot(self.run_agg(), key)
        crowd = {e["metric"]: e for e in s["crowd"]}
        self.assertEqual(crowd["visitors_year"]["value"], 2000)
        self.assertEqual(crowd["visitors_year"]["rowsNotUsed"], 1)
        self.assertEqual(crowd["visitors_month"]["value"], 90)
        self.assertEqual([e["value"] for e in s["review"]], [10])

    def test_freshness(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-museum")])
        rows = []
        for i, pe in enumerate(("2026-12-31", "2025-03-02", "2023-12-31", "2021-12-31", "")):
            rows.append(spot_row(f"O-{i + 1}", "F-1", "test-park/museum", metric="visitors_month", value="1",
                                 ps="", pe=pe, day=f"d{i}"))
        self.put("spot_obs.csv", rows)
        crowd = self.spot(self.run_agg(), "test-park/museum")["crowd"]
        self.assertEqual([e["freshness"] for e in crowd], ["new", "new", "old", "stale", "unknown"])
        self.assertEqual(self.spot(self.run_agg(), "test-park/museum")["freshness"], "new")
        # 古い情報だけのスポット
        self.put("spot_obs.csv", [spot_row("O-1", "F-1", "test-park/museum", pe="2023-12-31")])
        s = self.spot(self.run_agg(), "test-park/museum")
        self.assertEqual(s["freshness"], "old")
        self.assertIn("混雑：古い情報だけ", s["missing"])

    def test_source_rules(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-museum")])
        self.put("spot_obs.csv", [spot_row("O-1", "F-1", "test-park/museum")])
        # paused でも、利用条件が確認済みなら使う（2026-12-21 決定の6）
        self.set_source("mock-museum", status="paused")
        s = self.spot(self.run_agg(), "test-park/museum")
        self.assertEqual(s["crowd"][0]["sourceStatus"], "paused")
        # paused でも、今の利用条件を確認できなければ使わない（確かめた日がない・日付でない）
        for cols, word in (({"license_status": "terms_required"}, "利用条件"), ({"status": "rejected"}, "rejected"),
                           ({"status": "paused", "terms_checked_at": ""}, "terms_checked_at"),
                           ({"status": "paused", "terms_checked_at": "きのう"}, "terms_checked_at"),
                           ({"status": "paused", "license_status": "expired"}, "利用条件が確認済みでない")):
            with self.subTest(cols=cols):
                self.set_source("mock-museum", status="active", license_status="confirmed", terms_checked_at="2026-12-16")
                self.set_source("mock-museum", **cols)
                res = self.run_agg()
                self.assertIn(word, self.reasons(res)["O-1"])
                self.assertEqual(self.spot(res, "test-park/museum")["status"], "nodata")
        self.set_source("mock-museum", source_id="mock-other")
        self.assertIn("sources.csv", self.reasons(self.run_agg())["O-1"])

    def test_text_analysis_metrics_need_current_permission(self):
        # 本物の情報源：口コミ本文の分析の指標は、今の terms_note に「本文の分析：可」があるときだけ
        # （模擬の情報源は集計済みの値なので、取り込みと同じく受け付ける。common.text_analysis_allowed）
        src = {"source_id": "real-reviews", "status": "paused", "license_status": "confirmed",
               "terms_checked_at": "2026-12-16", "terms_note": "出典を書く。本文の分析：可"}
        self.assertIsNone(A.source_problem(src, "positive_rate"))
        src["terms_note"] = "出典を書く"   # 後から許可が外れた
        for metric in ("positive_rate", "crowd_mention_rate", "appeal_scenery"):
            self.assertIn("本文の分析", A.source_problem(src, metric))
        self.assertIsNone(A.source_problem(src, "review_count"))   # 本文を分析しない指標は使える
        self.assertIsNone(A.source_problem(src))
        src["terms_checked_at"] = ""
        self.assertIn("terms_checked_at", A.source_problem(src, "review_count"))

    def test_bad_rows_are_excluded(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-museum"), log_row("F-2", "real-source")])
        self.put("spot_obs.csv", [
            spot_row("O-1", "F-1", "test-park/nowhere"),                       # 今のパックにない
            spot_row("O-2", "F-1", "", match="unmatched"),                     # 結べていない
            spot_row("O-3", "F-1", "test-park/museum", value="たくさん"),       # 値が読めない
            spot_row("O-4", "F-1", "test-park/museum", unit="時間", metric="wait_min"),
            spot_row("O-5", "F-2", "test-park/museum", sid="real-source")])    # 模擬の保存先に本物の情報源
        res = self.run_agg()
        r = self.reasons(res)
        self.assertIn("今の地域パックにない", r["O-1"])
        self.assertIn("結べていない", r["O-2"])
        self.assertIn("値が読めない", r["O-3"])
        self.assertIn("単位", r["O-4"])
        self.assertIn("本物の情報源", r["O-5"])
        self.assertEqual(res["spots"]["orphans"], [{"spotKey": "test-park/nowhere", "rows": 1}])
        self.assertEqual(self.spot(res, "test-park/museum")["status"], "nodata")

    def test_reference_metric_is_marked(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-places")])
        self.put("discovery_obs.csv", [disc_row("D-1", "F-1", "test-town/riverside", "crowd_mention_rate", "0.2",
                                                "割合", "review", "mock-places")])
        s = self.spot(self.run_agg(), "test-town/riverside")
        self.assertTrue(s["review"][0]["reference"])
        self.assertEqual(s["crowdAxis"], "nodata")   # 口コミの「混雑への言及」は混雑の情報として数えない

    def test_discovery_does_not_change_crowd_axis(self):
        self.put("fetch_log.csv", [log_row("F-1", "mock-photos")])
        before = self.spot(self.run_agg(), "test-town/bigtemple")
        self.put("discovery_obs.csv", [disc_row("D-1", "F-1", "test-town/bigtemple")])
        after = self.spot(self.run_agg(), "test-town/bigtemple")
        self.assertEqual((before["status"], after["status"]), ("nodata", "info"))
        self.assertEqual((after["crowdAxis"], after["missing"]), (before["crowdAxis"], before["missing"]))

    def test_store_lock(self):
        with open(C.lock_path(self.store), "w", encoding="utf-8") as f:
            f.write("x")
        with self.assertRaises(C.StoreLocked):
            self.run_agg()
        os.remove(C.lock_path(self.store))
        seen = {}
        orig = A.spot_summary

        def spy(inp):
            seen["locked"] = os.path.exists(C.lock_path(self.store))
            with self.assertRaises(C.StoreLocked):
                fetch.fetch("mock-museum", self.ws.fixture("museum.csv"), store=self.store, crowd_dir=self.ws.crowd,
                            packs_dir=self.ws.packs)
            return orig(inp)
        A.spot_summary = spy
        try:
            self.run_agg()
        finally:
            A.spot_summary = orig
        self.assertTrue(seen["locked"])
        self.assertFalse(os.path.exists(C.lock_path(self.store)))


class TestRegionSummary(Base):
    def setUp(self):
        super().setUp()
        self.put("fetch_log.csv", [log_row("F-1", "mock-museum"), log_row("F-2", "mock-city-stats")])
        self.put("spot_obs.csv", [spot_row("O-1", "F-1", "test-town/bigtemple"),
                                  spot_row("O-2", "F-1", "test-town/riverside", pe="2022-12-31")])

    def test_regions_and_children(self):
        self.put("region_obs.csv", [region_row("G-1", "F-2", "R99100", "5000", "2025-12-01", "2025-12-31"),
                                    region_row("G-2", "F-2", "R99100", "6000", "2026-01-01", "2026-01-31"),
                                    region_row("G-3", "F-2", "R99999")])
        res = self.run_agg()
        reg = {g["regionId"]: g for g in res["regions"]["regions"]}
        self.assertEqual([e["value"] for e in reg["R99100"]["regionData"]], [6000])   # 一番新しい期間の値だけ
        self.assertEqual(reg["R99100"]["spots"]["total"], 0)               # 市に直接結ばれたスポットはない
        self.assertEqual(reg["R99100"]["spotsWithChildren"]["total"], 3)   # 東区・西区・川沿い周辺（重複は1つに）
        self.assertEqual(reg["R99100"]["spotsWithChildren"]["withInfo"], 2)
        self.assertEqual(reg["R99101"]["spots"]["total"], 3)
        self.assertEqual(reg["R99101"]["spots"]["freshness"], {"new": 1, "old": 1, "stale": 0, "unknown": 0})
        self.assertEqual(reg["R99201"]["spots"]["nodata"], 1)
        self.assertEqual(res["regions"]["counts"]["multiRegionSpots"], 1)
        self.assertEqual(res["regions"]["counts"]["unassignedSpots"], 1)   # 博物館は対応表にない
        self.assertEqual(res["regions"]["orphanRegions"], [{"regionId": "R99999", "rows": 1}])
        self.assertIn("個々のスポットの混み具合ではありません", reg["R99100"]["note"])

    def test_empty_spot_regions(self):
        self.ws.write("crowd/spot_regions.csv", "spot_key,region_id,how,checked_at")
        res = self.run_agg()
        self.assertEqual(res["regions"]["counts"]["assignedSpots"], 0)
        self.assertEqual(res["regions"]["counts"]["unassignedSpots"], 5)
        self.assertEqual(res["regions"]["unassigned"]["withInfo"], 2)
        self.assertTrue(all(g["spots"]["total"] == 0 for g in res["regions"]["regions"]))
        with open(os.path.join(self.store, "build", "aggregate_spots.csv"), encoding="utf-8-sig") as f:
            self.assertIn("（未対応付け）", f.read())

    def test_region_numbers_never_change_spot_summary(self):
        def spot_bytes():
            with open(os.path.join(self.store, "build", "spot_summary.json"), "rb") as f:
                return f.read()
        self.put("region_obs.csv", [])
        self.run_agg()
        base = spot_bytes()
        for value in ("1", "999999999"):
            self.put("region_obs.csv", [region_row("G-1", "F-2", "R99101", value),
                                        region_row("G-2", "F-2", "R99201", value)])
            self.run_agg()
            self.assertEqual(spot_bytes(), base)
        self.ws.write("crowd/spot_regions.csv", "spot_key,region_id,how,checked_at")
        self.run_agg()
        self.assertEqual(spot_bytes(), base)   # 地域の対応表を変えても、スポットの集計は変わらない


class TestWholeFlowPrivacy(Base):
    def test_fetch_approve_aggregate(self):
        for sid, f in (("mock-museum", "museum.csv"), ("mock-photos", "photos.csv"), ("mock-places", "places.csv"),
                       ("mock-city-stats", "city_stats.csv")):
            self.assertEqual(fetch.fetch(sid, self.ws.fixture(f), store=self.store, crowd_dir=self.ws.crowd,
                                         packs_dir=self.ws.packs)["result"], "ok")
        path, _ = review.make(self.store, self.ws.crowd)
        header, rows = C.read_csv(path)
        for r in rows:
            if r["status_now"] == "pending" and not r["suggest"]:
                r["decision"] = "approve"
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write(C.csv_text(header, rows))
        review.apply(path, self.store, self.ws.crowd, self.ws.packs)
        res = self.run_agg()
        self.assertGreater(res["spots"]["counts"]["withInfo"], 0)
        self.assertTrue(any(g["regionData"] for g in res["regions"]["regions"]))
        self.ws.assert_no_private_data(self)
        text = self.ws.all_text()
        self.assertNotIn(self.ws.dir, text)                    # パソコンの中の場所（利用者名を含む）を書かない
        self.assertNotIn(self.ws.dir.replace("\\", "\\\\"), text)
        with open(os.path.join(self.store, "build", "spot_summary.json"), encoding="utf-8") as f:
            summary = f.read()
        self.assertNotIn("対象名", summary)                     # 行の note は写さない
        for col in ("external_id", "author_id", "source_url", "raw_reference", "raw_path", "license"):
            self.assertNotIn(f'"{col}"', summary)

    def test_details_file_is_never_read(self):
        # 前の作りで残った値がある行（保存しない列に値）があっても、集計には出ない
        self.put("fetch_log.csv", [log_row("F-1", "mock-photos")])
        self.put("discovery_obs.csv", [disc_row("D-1", "F-1", "test-town/bigtemple")])
        self.put("discovery_source_details.csv", [{"obs_id": "D-1", "external_id": "ext-photo-999",
                                                   "author_id": "fake-poster-z", "source_url": "https://photos.example.invalid/x",
                                                   "license": "CC BY", "published_at": "2026-01-01", "raw_reference": "raw/x"}])
        self.run_agg()
        for name in ("spot_summary.json", "region_summary.json", "aggregate_spots.csv", "aggregate_excluded.csv"):
            with open(os.path.join(self.store, "build", name), encoding="utf-8-sig") as f:
                text = f.read()
            for word in ("ext-photo-999", "fake-poster-z", "photos.example.invalid", "raw/x", "CC BY"):
                self.assertNotIn(word, text, name)


class TestPerFetchCountsFromObs(Base):
    """取り込み（normalize.py）：取得単位の数は、集計済みの値の行（record=obs）からは受け付けない"""

    def rec(self, metric, value, unit, domain="photo"):
        return {"record": "obs", "data_domain": domain, "metric": metric, "value": value, "unit": unit,
                "period_start": "2026-01-01", "period_end": "2026-12-31", "published_at": "", "region_id": "",
                "target_id": "test-town/bigtemple", "target_name": "", "lat": "", "lng": "", "day_type": "",
                "time_band": "", "is_event": "", "analyzed_count": "", "_line": 2}

    def test_obs_rows_are_skipped(self):
        import normalize
        src = C.load_sources(self.ws.crowd)["mock-places"]
        recs = [self.rec("photo_count", "100", "枚"), self.rec("photo_recent_count", "10", "枚"),
                self.rec("contributor_count", "7", "人"), self.rec("review_count", "12", "件", "review")]
        plan = normalize.build("F-9", src, recs, self.store, self.ws.crowd, self.ws.packs)
        self.assertEqual([r["metric"] for r in plan["rows"]["discovery_obs.csv"]], ["review_count"])
        self.assertEqual(len(plan["skipped"]), 3)
        self.assertTrue(all("record=photo" in s["reason"] for s in plan["skipped"]))

    def test_photo_records_still_counted(self):
        self.assertEqual(fetch.fetch("mock-photos", self.ws.fixture("photos.csv"), store=self.store,
                                     crowd_dir=self.ws.crowd, packs_dir=self.ws.packs)["result"], "ok")
        rows = self.ws.rows("staging/discovery_obs.csv")
        self.assertTrue(any(r["metric"] == "photo_count" for r in rows))


class TestCli(Base):
    def test_main(self):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = A.main(["--store", self.store, "--crowd-dir", self.ws.crowd, "--packs-dir", self.ws.packs])
        self.assertEqual(code, 0)
        self.assertIn("情報不足 5", out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(A.main(["--store", os.path.join(self.ws.dir, "none-mock"), "--crowd-dir", self.ws.crowd,
                                     "--packs-dir", self.ws.packs]), 1)


if __name__ == "__main__":
    unittest.main()
