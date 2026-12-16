# 情報源（crowd/sources.csv）と、取り込んだ1行の状態・種類の確かめ方のテスト
import unittest

import helpers
import common as C
import validate as V

HEADER = ",".join(C.COLUMNS["sources.csv"])


def row(**kw):
    """sources.csv の1行を作る（指定しない列は、混雑の情報源として正しい値）"""
    base = dict(source_id="s1", name="情報源", publisher="", origin_source_id="", family="", url="", kind="xlsx",
                unit_level="region", metric="visitors_month", license="要確認", license_url="", terms_checked_at="",
                terms_note="", update_freq="", reliability="A", auto_fetch="no", status="paused", note="",
                data_domain="crowd", source_kind="official", acquisition_method="manual", api_status="unavailable",
                license_status="terms_required", score_enabled="no")
    base.update(kw)
    return ",".join(base[c] for c in C.COLUMNS["sources.csv"])


class SourcesTest(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.Workspace()

    def tearDown(self):
        self.ws.cleanup()

    def check(self, *rows):
        self.ws.write("crowd/sources.csv", HEADER, *rows)
        self.ws.write("crowd/aliases.csv", "source_id,raw_name,spot_key,note")
        return [m for f, _, m in V.validate(crowd_dir=self.ws.crowd, packs_dir=self.ws.packs).errors
                if f == "sources.csv"]

    def test_fixture_is_valid(self):
        rep = V.validate(crowd_dir=self.ws.crowd, packs_dir=self.ws.packs, obs_dir=self.ws.obs)
        self.assertEqual(rep.errors, [])

    def test_header_must_match(self):
        self.ws.write("crowd/sources.csv", "source_id,name,status")
        rep = V.validate(crowd_dir=self.ws.crowd, packs_dir=self.ws.packs)
        self.assertTrue(any(f == "sources.csv" and "列が設計と違います" in m for f, _, m in rep.errors))

    def test_good_rows(self):
        self.assertEqual(self.check(row()), [])
        # 確かめ済みで取得してよい、手で取る混雑の情報源
        self.assertEqual(self.check(row(status="active", terms_checked_at="2027-01-10", license_status="confirmed")), [])
        # API で取る混雑の情報源（API が使える状態）
        self.assertEqual(self.check(row(status="active", terms_checked_at="2027-01-10", license_status="confirmed",
                                        acquisition_method="api", api_status="available")), [])

    # 12. 情報源単位の status と、取得してよい条件
    def test_status_values(self):
        self.assertTrue(any("status「approved」" in m for m in self.check(row(status="approved"))))

    def test_active_needs_terms_checked_at(self):
        ms = self.check(row(status="active", license_status="confirmed"))
        self.assertTrue(any("terms_checked_at" in m for m in ms))

    def test_active_needs_license_confirmed(self):
        ms = self.check(row(status="active", terms_checked_at="2027-01-10"))
        self.assertTrue(any("license_status=confirmed" in m for m in ms))

    # 14. api_status の値と、API で取る情報源の条件
    def test_api_status_values(self):
        self.assertTrue(any("api_status「unknown」" in m for m in self.check(row(api_status="unknown"))))
        for v in ("available", "application_required", "contact_required", "review_required", "unavailable"):
            self.assertEqual(self.check(row(api_status=v)), [], v)

    def test_active_api_needs_available(self):
        for v in ("review_required", "application_required", "contact_required", "unavailable"):
            ms = self.check(row(status="active", terms_checked_at="2027-01-10", license_status="confirmed",
                                acquisition_method="api", api_status=v))
            self.assertTrue(any("api_status=available" in m for m in ms), v)

    # score_enabled は外部穴場スコアだけの物。no でも混雑の情報源は取り込みを止められない
    def test_score_enabled_no_does_not_block_crowd(self):
        ms = self.check(row(status="active", terms_checked_at="2027-01-10", license_status="confirmed",
                            score_enabled="no"))
        self.assertEqual(ms, [])

    def test_other_rules(self):
        ms = self.check(row(source_id="Bad_ID"), row(source_id="s2"), row(source_id="s2"),
                        row(source_id="s3", origin_source_id="nothing"),
                        row(source_id="s4", reliability=""),
                        row(source_id="s5", data_domain="photo", source_kind="ugc", reliability="A", unit_level="",
                            metric=""),
                        row(source_id="s6", score_enabled="maybe"),
                        row(source_id="s7", terms_checked_at="2027/01/10"))
        joined = "\n".join(ms)
        self.assertIn("英小文字", joined)
        self.assertIn("「s2」が重複", joined)
        self.assertIn("origin_source_id「nothing」", joined)
        self.assertIn("reliability が空", joined)
        self.assertIn("reliability は混雑の情報源", joined)
        self.assertIn("score_enabled「maybe」", joined)
        self.assertIn("YYYY-MM-DD", joined)

    def test_real_sources_file_is_header_only(self):
        header, rows = C.read_csv(C.CROWD_DIR + "/sources.csv")
        self.assertEqual(header, C.COLUMNS["sources.csv"])
        self.assertEqual(len(header), 24)
        self.assertEqual(rows, [])


class RowDomainTest(unittest.TestCase):
    # 15. 情報源の data_domain と、取り込んだ1行の data_domain
    def test_row_domain_ok(self):
        self.assertTrue(C.row_domain_ok("photo_review", "photo"))
        self.assertTrue(C.row_domain_ok("photo_review", "review"))
        self.assertFalse(C.row_domain_ok("photo_review", "photo_review"))   # 行には使わない
        self.assertFalse(C.row_domain_ok("photo_review", "official"))
        self.assertTrue(C.row_domain_ok("crowd", "crowd"))
        self.assertFalse(C.row_domain_ok("photo", "crowd"))
        self.assertFalse(C.row_domain_ok("crowd", "photo"))

    def setUp(self):
        self.ws = helpers.Workspace()

    def tearDown(self):
        self.ws.cleanup()

    def errors(self):
        return [m for _, _, m in V.validate(crowd_dir=self.ws.crowd, packs_dir=self.ws.packs,
                                            obs_dir=self.ws.obs).errors]

    def test_obs_files(self):
        self.assertEqual(self.errors(), [])
        self.ws.append("obs/discovery_obs.csv",
                       "D-4,F-3,mock-places,test-town/bigtemple,photo_review,photo_count,1,枚,,,,2027-02-01,id,1.0,pending,",
                       "D-5,F-4,mock-photos,test-town/osm-w100,official,official_listed,1,有無,,,,2027-02-01,id,1.0,pending,",
                       "D-6,F-4,mock-photos,test-town/osm-w100,photo,photo_count,1,枚,,,,2027-02-01,id,1.0,active,")
        self.ws.append("obs/spot_obs.csv",
                       "O-2,F-5,mock-photos,test-town/osm-w100,id,1.0,photo_count,3,枚,,,all,all,0,,pending,")
        ms = self.errors()
        self.assertTrue(any("「photo_review」が情報源の「photo_review」と合いません" in m for m in ms))
        self.assertTrue(any("「official」が情報源の「photo」と合いません" in m for m in ms))
        self.assertTrue(any("「crowd」が情報源の「photo」と合いません" in m for m in ms))
        self.assertTrue(any("status「active」" in m for m in ms))   # 1行の status は pending／approved／rejected／hold

    def test_obs_must_not_mix_keys(self):
        self.ws.write("obs/region_obs.csv",
                      "obs_id,fetch_id,source_id,region_id,spot_key,data_domain,metric,value,status",
                      "G-2,F-2,mock-city-stats,R99100,test-town/bigtemple,crowd,visitors_month,1,approved")
        self.assertTrue(any("spot_key の列は持たせません" in m for m in self.errors()))


class NetworkTest(unittest.TestCase):
    def test_no_network_during_tests(self):
        self.assertEqual(helpers.NETWORK_CALLS, [])


if __name__ == "__main__":
    unittest.main()
