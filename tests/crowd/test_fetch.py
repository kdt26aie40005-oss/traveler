# 段階3a：取得（fetch.py。形をそろえる処理と一続き）・情報源の状態の一覧（sources_status.py）のテスト
# 原本は保存先に写さない（2026-12-20 の方針）
import os
import unittest

import helpers
import common as C
import fetch
import init_store
import sources_status


def file_state(path):
    with open(path, "rb") as f:
        return f.read(), os.path.getmtime(path)


class TestFetch(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.ImportWorkspace()

    def tearDown(self):
        self.ws.cleanup()

    def go(self, sid, name):
        return fetch.fetch(sid, self.ws.fixture(name), store=self.ws.store, crowd_dir=self.ws.crowd,
                           packs_dir=self.ws.packs, by="テスト")

    def test_ok_without_raw_copy(self):
        src = self.ws.fixture("museum.csv")
        before = file_state(src)
        row = self.go("mock-museum", "museum.csv")
        self.assertEqual(row["result"], "ok")
        self.assertEqual(row["fetch_id"], "F20270301-001")
        self.assertEqual(row["method"], "mock")
        self.assertEqual(row["parser"], "mock@1")
        self.assertEqual(row["raw_path"], "")                       # 原本の場所は空欄
        self.assertEqual(row["sha256"], C.sha256_file(src))         # 二重取り込みを防ぐための sha256 は残す
        self.assertEqual(row["rows_spot"], "5")
        self.assertEqual(row["rows_unmatched"], "1")
        self.assertFalse(os.path.exists(os.path.join(self.ws.store, "raw")))
        self.assertEqual(len(self.ws.rows(os.path.join("staging", "spot_obs.csv"))), 5)   # 一続きで staging まで
        self.assertEqual(file_state(src), before)                   # 元のファイルは変えない・消さない
        log = self.ws.rows("fetch_log.csv")
        self.assertEqual([(r["fetch_id"], r["raw_path"]) for r in log], [("F20270301-001", "")])
        self.ws.assert_no_private_data(self)

    def test_row_count_columns(self):
        # rows_spot＝spot_obs の行数、rows_discovery＝discovery_obs の行数。結べない行もそれぞれ別の列
        self.ws.activate("mock-museum", "mock-photos", "mock-places")
        rows = {}
        for sid, name in (("mock-museum", "museum.csv"), ("mock-photos", "photos.csv"), ("mock-places", "places.csv")):
            rows[sid] = self.go(sid, name)
        cols = ("rows_spot", "rows_region", "rows_unmatched", "rows_discovery", "rows_unmatched_discovery")
        got = {sid: tuple(r[c] for c in cols) for sid, r in rows.items()}
        self.assertEqual(got["mock-museum"], ("5", "0", "1", "0", "0"))
        self.assertEqual(got["mock-photos"], ("0", "0", "0", "10", "1"))
        self.assertEqual(got["mock-places"], ("0", "0", "0", "3", "1"))
        log = {r["source_id"]: r for r in self.ws.rows("fetch_log.csv")}
        self.assertEqual(tuple(log["mock-photos"][c] for c in cols), got["mock-photos"])
        self.assertEqual(C.STORE_COLUMNS["fetch_log.csv"][9:14], list(cols))   # rows_unmatched のすぐ後ろ

    def test_old_fetch_log_header_stops(self):
        old = ["fetch_id", "source_id", "fetched_at", "method", "url", "raw_path", "sha256", "bytes", "parser",
               "rows_spot", "rows_region", "rows_unmatched", "result", "by", "note"]
        self.ws.write(os.path.join("store-mock", "fetch_log.csv"), ",".join(old))
        before = helpers.snapshot(self.ws.store)
        with self.assertRaises(C.StoreError):
            self.go("mock-museum", "museum.csv")
        self.assertEqual(helpers.snapshot(self.ws.store), before)   # 印も残らない

    def test_same_file_is_duplicate_by_sha256(self):
        self.go("mock-museum", "museum.csv")
        staged = self.ws.rows(os.path.join("staging", "spot_obs.csv"))
        row = self.go("mock-museum", "museum.csv")
        self.assertEqual(row["result"], "duplicate")
        self.assertIn("F20270301-001", row["note"])
        self.assertEqual(self.ws.rows(os.path.join("staging", "spot_obs.csv")), staged)   # 2回は足さない
        self.assertTrue(os.path.exists(self.ws.fixture("museum.csv")))

    def test_refused_sources_are_logged(self):
        row = self.go("mock-city-stats", "city_stats.csv")      # paused・利用条件未確認
        self.assertEqual(row["result"], "refused")
        self.assertIn("status が paused", row["note"])
        row = self.go("mock-nothing", "museum.csv")             # sources.csv にない
        self.assertEqual(row["result"], "refused")
        self.assertEqual([r["result"] for r in self.ws.rows("fetch_log.csv")], ["refused", "refused"])
        self.assertEqual(self.ws.rows(os.path.join("staging", "region_obs.csv")), [])
        self.assertFalse(os.path.exists(os.path.join(self.ws.store, "raw")))

    def test_missing_file_note_has_no_path(self):
        row = fetch.fetch("mock-museum", self.ws.path("どこかの個人フォルダ", "x.csv"), store=self.ws.store,
                          crowd_dir=self.ws.crowd, packs_dir=self.ws.packs)
        self.assertEqual(row["result"], "refused")
        self.assertNotIn("どこかの個人フォルダ", self.ws.all_text())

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
        init_store.init_store(store)
        before = helpers.snapshot(store)
        with self.assertRaises(C.StoreError):
            fetch.fetch("mock-museum", self.ws.fixture("museum.csv"), store=store, crowd_dir=self.ws.crowd,
                        packs_dir=self.ws.packs)
        self.assertEqual(helpers.snapshot(store), before)   # 何も書かない（記録も残さない）

    def test_real_source_cannot_write_mock_store(self):
        before = helpers.snapshot(self.ws.store)
        with self.assertRaises(C.StoreError):
            fetch.fetch("city-stats", self.ws.fixture("museum.csv"), store=self.ws.store, crowd_dir=self.ws.crowd,
                        packs_dir=self.ws.packs)
        self.assertEqual(helpers.snapshot(self.ws.store), before)

    def test_real_source_without_adapter_is_refused(self):
        store = self.ws.path("crowd-real")
        init_store.init_store(store)
        self.ws.append("crowd/sources.csv", "city-real,本物の例,,,,https://example.invalid,web,spot,,,,2026-12-16,,,A,no,"
                       "active,,crowd,official,manual,unavailable,confirmed,no")
        row = fetch.fetch("city-real", self.ws.fixture("museum.csv"), store=store, crowd_dir=self.ws.crowd,
                          packs_dir=self.ws.packs)
        self.assertEqual(row["result"], "refused")
        self.assertIn("adapter", row["note"])
        self.assertEqual(row["method"], "manual")

    def test_broken_file_is_error_and_writes_no_rows(self):
        bad = self.ws.path("bad.csv")
        self.ws.write("bad.csv", "a,b", "fake-poster-a,35.0001")
        before = file_state(bad)
        row = fetch.fetch("mock-museum", bad, store=self.ws.store, crowd_dir=self.ws.crowd, packs_dir=self.ws.packs)
        self.assertEqual(row["result"], "error")
        self.assertIn("足りない列", row["note"])
        self.assertEqual(self.ws.rows(os.path.join("staging", "spot_obs.csv")), [])
        self.assertEqual(file_state(bad), before)
        self.ws.assert_no_private_data(self)

    def test_store_must_exist(self):
        with self.assertRaises(C.StoreError):
            fetch.fetch("mock-museum", self.ws.fixture("museum.csv"), store=self.ws.path("none-mock"),
                        crowd_dir=self.ws.crowd, packs_dir=self.ws.packs)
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
        self.assertEqual(self.ws.rows(os.path.join("staging", "spot_obs.csv")), [])

    def test_no_network(self):
        self.go("mock-museum", "museum.csv")
        self.assertEqual(helpers.NETWORK_CALLS, [])


class TestSourcesStatus(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.ImportWorkspace()

    def tearDown(self):
        self.ws.cleanup()

    def test_status_list(self):
        for sid, name in (("mock-museum", "museum.csv"), ("mock-city-stats", "city_stats.csv")):
            fetch.fetch(sid, self.ws.fixture(name), store=self.ws.store, crowd_dir=self.ws.crowd,
                        packs_dir=self.ws.packs)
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
