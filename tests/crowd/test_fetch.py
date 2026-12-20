# 段階3a：取得と記録（fetch.py）・情報源の状態の一覧（sources_status.py）のテスト
import os
import unittest

import helpers
import common as C
import fetch
import sources_status


class TestFetch(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.ImportWorkspace()

    def tearDown(self):
        self.ws.cleanup()

    def go(self, sid, name):
        return fetch.fetch(sid, self.ws.fixture(name), store=self.ws.store, crowd_dir=self.ws.crowd, by="テスト")

    def test_ok_copies_raw_unchanged(self):
        row = self.go("mock-museum", "museum.csv")
        self.assertEqual(row["result"], "ok")
        self.assertEqual(row["fetch_id"], "F20270301-001")
        self.assertEqual(row["method"], "mock")
        self.assertEqual(row["parser"], "mock@1")
        self.assertEqual(row["rows_spot"], "6")
        raw = os.path.join(self.ws.store, row["raw_path"])
        self.assertTrue(row["raw_path"].startswith("raw/mock-museum/F20270301-001/"))
        with open(raw, "rb") as a, open(self.ws.fixture("museum.csv"), "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertEqual(C.sha256_file(raw), row["sha256"])
        self.assertEqual([r["fetch_id"] for r in self.ws.rows("fetch_log.csv")], ["F20270301-001"])

    def test_same_file_is_duplicate(self):
        self.go("mock-museum", "museum.csv")
        row = self.go("mock-museum", "museum.csv")
        self.assertEqual(row["result"], "duplicate")
        self.assertEqual(row["raw_path"] if "raw_path" in row else "", "")
        self.assertEqual(len(os.listdir(os.path.join(self.ws.store, "raw", "mock-museum"))), 1)

    def test_refused_sources_are_logged(self):
        # paused・利用条件未確認の情報源
        row = self.go("mock-city-stats", "city_stats.csv")
        self.assertEqual(row["result"], "refused")
        self.assertIn("status が paused", row["note"])
        # sources.csv にない情報源
        row = self.go("mock-nothing", "museum.csv")
        self.assertEqual(row["result"], "refused")
        self.assertFalse(os.path.exists(os.path.join(self.ws.store, "raw", "mock-city-stats")))
        self.assertEqual([r["result"] for r in self.ws.rows("fetch_log.csv")], ["refused", "refused"])

    def test_refusal_reasons(self):
        base = {"source_id": "x", "status": "active", "terms_checked_at": "2026-12-16", "license_status": "confirmed",
                "acquisition_method": "api", "api_status": "available"}
        self.assertIsNone(C.fetch_problem(base, ""))
        for change, word in (({"terms_checked_at": ""}, "terms_checked_at"),
                             ({"license_status": "terms_required"}, "license_status"),
                             ({"api_status": "review_required"}, "api_status"),
                             ({"status": "rejected"}, "rejected")):
            self.assertIn(word, C.fetch_problem(dict(base, **change), ""))

    def test_mock_source_cannot_write_real_like_store(self):
        store = self.ws.path("crowd-store")
        import init_store
        init_store.init_store(store)
        before = helpers.snapshot(store)
        with self.assertRaises(C.StoreError):
            fetch.fetch("mock-museum", self.ws.fixture("museum.csv"), store=store, crowd_dir=self.ws.crowd)
        self.assertEqual(helpers.snapshot(store), before)   # 何も書かない（記録も残さない）

    def test_real_source_cannot_write_mock_store(self):
        before = helpers.snapshot(self.ws.store)
        with self.assertRaises(C.StoreError):
            fetch.fetch("city-stats", self.ws.fixture("museum.csv"), store=self.ws.store, crowd_dir=self.ws.crowd)
        self.assertEqual(helpers.snapshot(self.ws.store), before)

    def test_real_source_without_adapter_is_refused(self):
        store = self.ws.path("crowd-real")
        import init_store
        init_store.init_store(store)
        self.ws.append("crowd/sources.csv", "city-real,本物の例,,,,https://example.invalid,web,spot,,,,2026-12-16,,,A,no,"
                       "active,,crowd,official,manual,unavailable,confirmed,no")
        row = fetch.fetch("city-real", self.ws.fixture("museum.csv"), store=store, crowd_dir=self.ws.crowd)
        self.assertEqual(row["result"], "refused")
        self.assertIn("adapter", row["note"])
        self.assertEqual(row["method"], "manual")

    def test_broken_file_is_error(self):
        bad = self.ws.path("bad.csv")
        self.ws.write("bad.csv", "a,b", "1,2")
        row = fetch.fetch("mock-museum", bad, store=self.ws.store, crowd_dir=self.ws.crowd)
        self.assertEqual(row["result"], "error")
        self.assertIn("足りない列", row["note"])

    def test_store_must_exist(self):
        with self.assertRaises(C.StoreError):
            fetch.fetch("mock-museum", self.ws.fixture("museum.csv"), store=self.ws.path("none-mock"),
                        crowd_dir=self.ws.crowd)
        self.assertFalse(os.path.exists(self.ws.path("none-mock")))

    def test_locked_store_refuses(self):
        open(C.lock_path(self.ws.store), "w").close()
        before = helpers.snapshot(self.ws.store)
        with self.assertRaises(C.StoreLocked):
            self.go("mock-museum", "museum.csv")
        self.assertEqual(helpers.snapshot(self.ws.store), before)

    def test_bad_log_header_stops(self):
        self.ws.write(os.path.join("store-mock", "fetch_log.csv"), "fetch_id,source_id")
        with self.assertRaises(C.StoreError):
            self.go("mock-museum", "museum.csv")
        self.assertFalse(os.path.exists(os.path.join(self.ws.store, "raw", "mock-museum")))

    def test_no_network(self):
        self.go("mock-museum", "museum.csv")
        self.assertEqual(helpers.NETWORK_CALLS, [])


class TestSourcesStatus(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.ImportWorkspace()

    def tearDown(self):
        self.ws.cleanup()

    def test_status_list(self):
        fetch.fetch("mock-museum", self.ws.fixture("museum.csv"), store=self.ws.store, crowd_dir=self.ws.crowd)
        fetch.fetch("mock-city-stats", self.ws.fixture("city_stats.csv"), store=self.ws.store, crowd_dir=self.ws.crowd)
        before = helpers.snapshot(self.ws.crowd)
        rows = {r["source_id"]: r for r in sources_status.status_rows(self.ws.store, self.ws.crowd)}
        self.assertEqual(rows["mock-museum"]["can_fetch"], "yes")
        self.assertEqual(rows["mock-museum"]["last_result"], "ok")
        self.assertEqual(rows["mock-city-stats"]["can_fetch"], "no")
        self.assertEqual(rows["mock-city-stats"]["last_result"], "refused")
        self.assertIn("paused", rows["mock-city-stats"]["why_not"])
        self.assertEqual(rows["mock-photos"]["fetch_count"], "0")
        self.assertEqual(helpers.snapshot(self.ws.crowd), before)   # sources.csv は書き換えない
        self.assertEqual(len(self.ws.rows(os.path.join("build", "sources_status.csv"))), 4)

    def test_locked(self):
        open(C.lock_path(self.ws.store), "w").close()
        with self.assertRaises(C.StoreLocked):
            sources_status.status_rows(self.ws.store, self.ws.crowd)
        self.assertFalse(os.path.exists(os.path.join(self.ws.store, "build", "sources_status.csv")))


if __name__ == "__main__":
    unittest.main()
