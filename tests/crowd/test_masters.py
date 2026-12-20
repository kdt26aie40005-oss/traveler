# 段階3a：マスター（params・ratings）・管理者の観察・模擬の情報源の締め出し・保存先の用意のテスト
import os
import unittest

import helpers
import common as C
import init_store
import validate

REAL_CROWD = os.path.join(helpers.ROOT, "crowd")


def errors(rep, file=None):
    return [m for f, _, m in rep.errors if file is None or f == file]


class TestParams(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.Workspace()

    def tearDown(self):
        self.ws.cleanup()

    def test_real_params_values(self):
        p = C.load_params(REAL_CROWD)
        self.assertEqual({k: p[k] for k in C.PARAM_NAMES},
                         {"match_radius_m": 300, "stale_reject_years": 5, "stale_flag_years": 2,
                          "change_flag_ratio": 0.5, "review_min_text": 20})
        # 段階4b：混雑の評価の値（設計書第4版⑤の仮の初期値。どれも「仮・未定」）
        self.assertEqual({k: p[k] for k in C.EVAL_PARAM_NAMES}, {
            "eval_n0": 2, "eval_sigma": 0.25, "eval_sigma_min_days": 5, "eval_half_life_days": 365,
            "eval_max_age_days": 1095, "eval_ext_k": 6, "eval_ext_cap_source": 4, "eval_ext_cap_total": 6,
            "eval_ext_full_years": 2, "eval_ext_max_years": 5, "eval_ext_min_factor": 0.3, "eval_conflict_diff": 0.3,
            "eval_l4_diff": 0.15, "eval_pass_points": 21, "eval_l2_days": 3, "eval_l2_newest_days": 730,
            "eval_l3_days": 5, "eval_l3_responses": 10, "eval_l3_rho": 0.5, "eval_l3_span_days": 28,
            "eval_l3_newest_days": 365, "eval_l3_max_day_share": 0.5, "eval_l4_days": 15, "eval_l4_seasons": 2,
            "eval_comfort_alpha": 0.6, "eval_season_min_days": 3})
        self.assertEqual(set(p), C.PARAM_NAMES | C.EVAL_PARAM_NAMES)
        self.assertEqual(C.load_eval_params(REAL_CROWD), p)
        _, rows = C.read_csv(os.path.join(REAL_CROWD, "params.csv"))
        self.assertTrue(all(r["decided_by"] == "(未定)" for r in rows))
        self.assertTrue(all(r["reason"].startswith("仮・未定") for r in rows if r["name"] in C.EVAL_PARAM_NAMES))

    def test_missing_eval_param_is_error(self):
        _, rows = C.read_csv(os.path.join(self.ws.crowd, "params.csv"))
        self.ws.write("crowd/params.csv", "name,value,version,decided_by,decided_at,reason",
                      *[f"{r['name']},{r['value']},1,,," for r in rows if r["name"] != "eval_sigma"])
        C.load_params(self.ws.crowd)   # 取り込みの値はそろっているので、取り込みは止まらない
        with self.assertRaises(C.StoreError) as cm:
            C.load_eval_params(self.ws.crowd)
        self.assertIn("eval_sigma", str(cm.exception))
        rep = validate.validate(self.ws.crowd, self.ws.packs)
        self.assertTrue(any("eval_sigma" in m for m in errors(rep, "params.csv")))

    def test_newest_version_wins(self):
        self.ws.append("crowd/params.csv", "match_radius_m,200,2,開発者,2027-01-01,テスト")
        self.assertEqual(C.load_params(self.ws.crowd)["match_radius_m"], 200)

    def test_missing_param_is_error(self):
        self.ws.write("crowd/params.csv", "name,value,version,decided_by,decided_at,reason",
                      "match_radius_m,300,1,,,")
        rep = validate.validate(self.ws.crowd, self.ws.packs)
        self.assertTrue(any("取り込みに要る値" in m for m in errors(rep, "params.csv")))
        with self.assertRaises(C.StoreError):
            C.load_params(self.ws.crowd)


class TestRatings(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.Workspace()
        self.head = ",".join(C.COLUMNS["ratings.csv"])

    def tearDown(self):
        self.ws.cleanup()

    def test_real_ratings_is_header_only(self):
        header, rows = C.read_csv(os.path.join(REAL_CROWD, "ratings.csv"))
        self.assertEqual(header, C.COLUMNS["ratings.csv"])
        self.assertEqual(rows, [])

    def test_good_rows(self):
        self.ws.write("crowd/ratings.csv", self.head,
                      "test-park/museum,fame,guidebook,1,ガイドブックに小さく,本A,2027-01-01,管理者,confirmed,1,",
                      "test-park/museum,appeal,history,3,,,,,provisional,1,",
                      "test-park/museum,appeal,nature,,,,,,unrated,1,")
        self.assertEqual(errors(validate.validate(self.ws.crowd, self.ws.packs)), [])

    def test_bad_rows(self):
        self.ws.write("crowd/ratings.csv", self.head,
                      "test-park/museum,fame,guidebook,3,,,,,provisional,1,",      # 知名度は 0〜2
                      "test-park/museum,appeal,crowd,1,,,,,provisional,1,",        # 観点にない
                      "test-park/museum,charm,scenery,1,,,,,provisional,1,",       # 軸がない
                      "test-park/nowhere,appeal,scenery,1,,,,,provisional,1,",     # スポットがない
                      "test-park/museum,appeal,scenery,2,,,,,confirmed,1,",        # 確認済みに要る物がない
                      "test-park/museum,appeal,culture,1,,,,,done,1,")             # 状態がない
        e = errors(validate.validate(self.ws.crowd, self.ws.packs), "ratings.csv")
        for word in ("0〜2", "観点にありません", "axis", "スポットの id", "sources", "checked_at", "evaluator", "status"):
            self.assertTrue(any(word in m for m in e), word)


class TestAdminObservations(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.Workspace()

    def tearDown(self):
        self.ws.cleanup()

    def test_read_from_obs_dir(self):
        rep = validate.validate(self.ws.crowd, self.ws.packs, obs_dir=self.ws.obs)
        self.assertEqual(errors(rep), [])
        self.assertIn("管理者の観察：1件", rep.infos)

    def test_missing_file_is_only_info(self):
        os.remove(self.ws.path("obs", "admin_observations.csv"))
        rep = validate.validate(self.ws.crowd, self.ws.packs, obs_dir=self.ws.obs)
        self.assertEqual(errors(rep), [])
        self.assertTrue(any(m.startswith("管理者の観察：なし") for m in rep.infos))

    def test_bad_rows(self):
        self.ws.write("obs/admin_observations.csv", ",".join(C.STORE_COLUMNS["admin_observations.csv"]),
                      "test-park/nowhere,2027-01-12T10:24:00+09:00,2,,管理者,",
                      "test-park/museum,きのう,6,9,,")
        e = errors(validate.validate(self.ws.crowd, self.ws.packs, obs_dir=self.ws.obs), "admin_observations.csv")
        for word in ("スポットの id", "visited_at", "crowd「6」", "comfort", "observer"):
            self.assertTrue(any(word in m for m in e), word)

    def test_validate_does_not_write(self):
        before = helpers.snapshot(self.ws.obs)
        validate.validate(self.ws.crowd, self.ws.packs, obs_dir=self.ws.obs)
        self.assertEqual(helpers.snapshot(self.ws.obs), before)

    def test_test_crowd_dir_does_not_read_real_store(self):
        # 本番の crowd/ でなければ、決まった保存先（private-data/crowd）は読まない
        rep = validate.validate(self.ws.crowd, self.ws.packs)
        self.assertFalse(any("管理者の観察" in m for m in rep.infos))


class TestMockExclusion(unittest.TestCase):
    def test_mock_source_in_real_sources_is_error(self):
        rep = validate.Report()
        validate.check_sources([{"_line": 2, "source_id": "mock-x", "status": "paused", "terms_checked_at": "",
                                 "license_status": "terms_required", "acquisition_method": "manual",
                                 "api_status": "unavailable", "data_domain": "crowd", "source_kind": "official",
                                 "unit_level": "", "reliability": "", "auto_fetch": "no", "score_enabled": "no",
                                 "origin_source_id": "", "family": "", "kind": "web", "update_freq": "",
                                 "name": "x", "publisher": "", "url": "", "metric": "", "license": "",
                                 "license_url": "", "terms_note": "", "note": ""}], rep, real=True)
        self.assertTrue(any("模擬の情報源" in m for _, _, m in rep.errors))

    def test_fixture_mock_sources_allowed_in_tests(self):
        ws = helpers.Workspace()
        try:
            self.assertEqual(errors(validate.validate(ws.crowd, ws.packs)), [])
        finally:
            ws.cleanup()

    def test_store_rules(self):
        self.assertIsNone(C.check_store_for_source("x/store-mock", "mock-museum"))
        self.assertIsNotNone(C.check_store_for_source("x/crowd", "mock-museum"))
        self.assertIsNotNone(C.check_store_for_source("x/store-mock", "city-stats"))
        self.assertIsNone(C.check_store_for_source("x/crowd", "city-stats"))


class TestInitStore(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.Workspace()
        self.store = self.ws.path("s-mock")

    def tearDown(self):
        self.ws.cleanup()

    def test_creates_headers_and_dirs(self):
        made, kept = init_store.init_store(self.store)
        self.assertEqual(kept, [])
        for d in C.STORE_DIRS:
            self.assertTrue(os.path.isdir(os.path.join(self.store, d)))
        self.assertFalse(os.path.exists(os.path.join(self.store, "raw")))   # 原本の保存フォルダは作らない
        self.assertFalse(os.path.exists(os.path.join(self.store, "tmp")))
        for n in init_store.INIT_FILES:
            header, rows = C.read_csv(os.path.join(self.store, n))
            self.assertEqual((header, rows), (C.STORE_COLUMNS[n], []))

    def test_never_overwrites(self):
        init_store.init_store(self.store)
        p = os.path.join(self.store, "admin_observations.csv")
        with open(p, "a", encoding="utf-8") as f:
            f.write("test-park/museum,2027-01-12T10:24:00+09:00,2,,管理者,手で書いた\n")
        broken = os.path.join(self.store, "reviews.csv")
        with open(broken, "w", encoding="utf-8") as f:
            f.write("壊れた見出し\n")
        before = helpers.snapshot(self.store)
        made, kept = init_store.init_store(self.store)
        self.assertEqual(made, [])
        self.assertIn("admin_observations.csv", kept)
        self.assertEqual(helpers.snapshot(self.store), before)

    def test_refuses_while_locked(self):
        init_store.init_store(self.store)
        os.remove(os.path.join(self.store, "fetch_log.csv"))
        open(C.lock_path(self.store), "w").close()
        with self.assertRaises(C.StoreLocked):
            init_store.init_store(self.store)
        self.assertFalse(os.path.exists(os.path.join(self.store, "fetch_log.csv")))

    def test_validate_reports_lock(self):
        init_store.init_store(self.store)
        open(C.lock_path(self.store), "w").close()
        rep = validate.validate(self.ws.crowd, self.ws.packs, obs_dir=self.store)
        self.assertTrue(any(f == C.LOCK_NAME for f, _, _ in rep.errors))


class TestRealStoreUntouched(unittest.TestCase):
    def test_real_store_has_no_import_files(self):
        # 段階3aでは、本番の保存先に取り込みのファイルを作らない
        for n in list(C.STORE_COLUMNS) + [C.LOCK_NAME]:
            if n == "admin_observations.csv":
                continue
            self.assertFalse(os.path.exists(os.path.join(C.STORE_DIR, n)), n)


if __name__ == "__main__":
    unittest.main()
