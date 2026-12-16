# 地域の対応付け（crowd/regions.csv・spot_regions.csv）と spotKey の確かめ方のテスト
import contextlib
import io
import unittest

import helpers
import common as C
import validate as V


def run(ws, obs=False):
    return V.validate(crowd_dir=ws.crowd, packs_dir=ws.packs, obs_dir=ws.obs if obs else None)


def messages(rep):
    return [m for _, _, m in rep.errors]


class RegionMappingTest(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.Workspace()

    def tearDown(self):
        self.ws.cleanup()

    def add_mapping(self, *lines):
        self.ws.append("crowd/spot_regions.csv", *lines)

    # 1. 有効な地域IDを持つスポットを「対応済み」と判定する
    def test_valid_mapping_is_recognized(self):
        rep = run(self.ws)
        self.assertEqual(rep.errors, [])
        self.assertIn("test-town/bigtemple", rep.mapped)
        self.assertEqual(rep.mapped["test-town/bigtemple"], ["R99101"])
        self.assertIn("test-park/osm-n200", rep.mapped)

    # 2. 地域IDのないスポットを「未解決」として見つける
    def test_spot_without_region_is_unresolved(self):
        rep = run(self.ws)
        self.assertEqual(rep.unresolved, ["test-park/museum"])

    # 3. 未解決があってもプログラムは失敗にしない（終了コード0）
    def test_unresolved_is_not_a_failure(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = V.main(["--crowd-dir", self.ws.crowd, "--packs-dir", self.ws.packs])
        self.assertEqual(code, 0)
        self.assertIn("未解決 1", out.getvalue())

    def test_unresolved_list_is_written(self):
        path = self.ws.path("out", "unresolved.csv")
        with contextlib.redirect_stdout(io.StringIO()):
            V.main(["--crowd-dir", self.ws.crowd, "--packs-dir", self.ws.packs, "--unresolved-out", path])
        _, rows = C.read_csv(path)
        self.assertEqual([r["spot_key"] for r in rows], ["test-park/museum"])
        self.assertEqual(rows[0]["name"], "博物館")

    # 5. 1つのスポットに複数の自治体・エリア
    def test_multiple_regions(self):
        rep = run(self.ws)
        self.assertEqual(rep.errors, [])
        self.assertEqual(sorted(rep.mapped["test-town/riverside"]), ["A-riverside", "R99101", "R99102"])
        self.assertEqual(rep.multi, ["test-town/riverside"])

    # 4. 誤りにするもの
    def test_bad_region_id_format(self):
        self.add_mapping("test-park/museum,R123,manual,2026-12-16")
        self.assertTrue(any("形が違います" in m for m in messages(run(self.ws))))

    def test_region_id_not_in_regions(self):
        self.add_mapping("test-park/museum,R11111,manual,2026-12-16")
        self.assertTrue(any("regions.csv にありません" in m for m in messages(run(self.ws))))

    def test_duplicate_pair(self):
        self.add_mapping("test-town/bigtemple,R99101,manual,2026-12-17")
        self.assertTrue(any("重複" in m for m in messages(run(self.ws))))

    def test_pack_id_in_region_column(self):
        self.add_mapping("test-park/museum,test-park,manual,2026-12-16")
        rep = run(self.ws)
        self.assertTrue(any("地域パックの id" in m for m in messages(rep)))
        self.assertIn("test-park/museum", rep.unresolved)   # 誤った行では対応済みにしない

    def test_spot_key_in_region_column(self):
        self.add_mapping("test-park/museum,test-town/bigtemple,manual,2026-12-16")
        self.assertTrue(any("取り違え" in m for m in messages(run(self.ws))))

    def test_region_id_in_spot_column(self):
        self.add_mapping("R99101,R99101,manual,2026-12-16")
        self.assertTrue(any("spot_key の欄に地域ID" in m for m in messages(run(self.ws))))

    def test_unknown_pack_or_spot(self):
        self.add_mapping("no-such-pack/museum,R99201,manual,2026-12-16",
                         "test-park/no-such-spot,R99201,manual,2026-12-16")
        ms = messages(run(self.ws))
        self.assertTrue(any("パックの id「no-such-pack」がない" in m for m in ms))
        self.assertTrue(any("スポットの id「no-such-spot」がない" in m for m in ms))

    def test_how_and_checked_at(self):
        self.add_mapping("test-park/museum,R99201,guess,")
        ms = messages(run(self.ws))
        self.assertTrue(any("how「guess」" in m for m in ms))
        self.assertTrue(any("checked_at" in m for m in ms))

    def test_bad_how_is_not_counted_as_mapped(self):
        """how が不正な行は誤りになり、対応済みにも数えない（そのスポットは未解決のまま）"""
        before = len(run(self.ws).mapped)
        self.add_mapping("test-park/museum,R99201,guess,2026-12-16")
        rep = run(self.ws)
        self.assertTrue(any("how「guess」" in m for m in messages(rep)))
        self.assertNotIn("test-park/museum", rep.mapped)
        self.assertIn("test-park/museum", rep.unresolved)
        self.assertEqual(len(rep.mapped), before)

    def test_bad_checked_at_is_not_counted_as_mapped(self):
        """checked_at が空・形が違う行も同じ"""
        before = len(run(self.ws).mapped)
        self.add_mapping("test-park/museum,R99201,manual,", "test-park/museum,R99000,manual,2026/12/16")
        rep = run(self.ws)
        self.assertEqual(sum("checked_at" in m for m in messages(rep)), 2)
        self.assertNotIn("test-park/museum", rep.mapped)
        self.assertIn("test-park/museum", rep.unresolved)
        self.assertEqual(len(rep.mapped), before)

    def test_bad_row_does_not_add_to_mapped_spot(self):
        """すでに対応済みのスポットに不正な行を足しても、地域の数は増えない"""
        self.add_mapping("test-town/bigtemple,R99102,,2026-12-16")
        rep = run(self.ws)
        self.assertEqual(rep.mapped["test-town/bigtemple"], ["R99101"])
        self.assertNotIn("test-town/bigtemple", rep.multi)

    def test_regions_file_rules(self):
        self.ws.append("crowd/regions.csv",
                       "test-town,パックのid,city,",
                       "A-x,エリアなのに市,city,",
                       "R99300,親がない区,ward,R99999",
                       "R99101,重複,ward,R99100")
        ms = messages(run(self.ws))
        self.assertTrue(any("地域パックの id" in m for m in ms))
        self.assertTrue(any("level=city の地域IDは R" in m for m in ms))
        self.assertTrue(any("parent_id「R99999」" in m for m in ms))
        self.assertTrue(any("region_id「R99101」が重複" in m for m in ms))

    def test_events_have_only_one_key(self):
        self.ws.append("crowd/events.csv", "E-3,両方ある,2027-01-01,2027-01-01,test-town/bigtemple,R99101,low",
                       "E-4,どちらもない,2027-01-01,2027-01-01,,,low")
        ms = messages(run(self.ws))
        self.assertEqual(sum("どちらか片方だけ" in m for m in ms), 2)


class SpotKeyTest(unittest.TestCase):
    """spotKey は形ではなく、今あるパック・スポットと照らし合わせて確かめる"""

    def setUp(self):
        self.packs = C.Packs(helpers.FIXTURES + "/packs")

    def test_existing_ids_pass(self):
        for key in ("test-town/bigtemple", "test-town/osm-w100", "test-park/osm-n200"):
            self.assertIsNone(self.packs.check_spot_key(key), key)

    def test_wrong_keys_fail(self):
        for key in ("bigtemple", "test-town/", "/bigtemple", "town/bigtemple", "test-town/osm-w999", "R99101"):
            self.assertIsNotNone(self.packs.check_spot_key(key), key)


class RealPacksTest(unittest.TestCase):
    """実際の5つの地域パックの id の付け方で、spotKey の確かめ方がそのまま使えること"""

    def test_every_real_spot_key_passes(self):
        packs = C.Packs()
        keys = packs.all_spot_keys()
        self.assertEqual(len(keys), len(set(keys)))
        for k in keys:
            self.assertIsNone(packs.check_spot_key(k), k)
        for pid in packs.ids():
            self.assertEqual(packs.packs[pid]["pack_id_in_file"], pid)


if __name__ == "__main__":
    unittest.main()
