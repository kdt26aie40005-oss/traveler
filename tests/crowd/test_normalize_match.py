# 段階3a：形をそろえる（normalize.py。fetch.py と一続き）・結び付け（match.py）のテスト
import os
import unittest

import helpers
import common as C
import fetch
import match as M
import normalize


class Base(unittest.TestCase):
    ACTIVATE = ("mock-museum", "mock-city-stats", "mock-photos", "mock-places")

    def setUp(self):
        self.ws = helpers.ImportWorkspace(activate=self.ACTIVATE)

    def tearDown(self):
        self.ws.cleanup()

    def run_source(self, sid, name, path=None):
        row = fetch.fetch(sid, path or self.ws.fixture(name), store=self.ws.store, crowd_dir=self.ws.crowd,
                          packs_dir=self.ws.packs)
        self.assertEqual(row["result"], "ok", row.get("note"))
        return row["fetch_id"], row["counts"]

    def staging(self, name):
        return self.ws.rows(os.path.join("staging", name))


class TestCrowdRows(Base):
    def test_museum(self):
        fid, n = self.run_source("mock-museum", "museum.csv")
        rows = self.staging("spot_obs.csv")
        self.assertEqual(n["spot"], 5)
        r1, r2, r3, r4, r5 = rows
        self.assertEqual((r1["spot_key"], r1["match"], r1["status"]), ("test-park/museum", "id", "pending"))
        self.assertEqual((r2["spot_key"], r2["match"]), ("test-park/museum", "alias"))
        self.assertEqual((r3["spot_key"], r3["match"]), ("test-park/osm-n200", "name_geo"))
        self.assertEqual((r4["spot_key"], r4["match"], r4["status"]), ("", "unmatched", "pending"))
        self.assertIn("対象名：どこにもない館", r4["note"])
        self.assertEqual(r5["status"], "hold")          # 単位が違う → 捨てずに保留
        self.assertIn("単位", r5["note"])
        self.assertEqual([r["obs_id"] for r in rows], [f"O-00000{i}" for i in range(1, 6)])
        self.assertTrue(all(r["fetch_id"] == fid for r in rows))
        sk = self.staging("skipped.csv")
        self.assertEqual(len(sk), 1)
        self.assertIn("secret_metric", sk[0]["reason"])
        um = self.ws.rows("unmatched.csv")
        self.assertEqual([(u["obs_id"], u["raw_name"]) for u in um], [("O-000004", "どこにもない館")])
        self.assertEqual(self.ws.rows("spot_obs.csv"), [])   # 本体は変わらない（承認前）

    def test_no_private_data_saved(self):
        self.run_source("mock-museum", "museum.csv")
        self.run_source("mock-places", "places.csv")
        self.run_source("mock-photos", "photos.csv")
        self.ws.assert_no_private_data(self)

    def test_region(self):
        _, n = self.run_source("mock-city-stats", "city_stats.csv")
        rows = self.staging("region_obs.csv")
        self.assertEqual([(r["region_id"], r["value"], r["data_domain"]) for r in rows], [("R99100", "45000", "crowd")])
        self.assertIn("R99999", self.staging("skipped.csv")[0]["reason"])
        self.assertEqual(self.staging("spot_obs.csv"), [])

    def test_refused_fetch_writes_no_rows(self):
        row = fetch.fetch("mock-nothing", self.ws.fixture("museum.csv"), store=self.ws.store, crowd_dir=self.ws.crowd,
                          packs_dir=self.ws.packs)
        self.assertEqual(row["result"], "refused")
        self.assertEqual(self.staging("spot_obs.csv"), [])

    def test_normalize_has_no_separate_step(self):
        # 原本を保存しないので、取得の id を指定して後から形をそろえる手順はない
        self.assertFalse(hasattr(normalize, "normalize"))
        self.assertFalse(hasattr(normalize, "main"))


class TestReviewMetrics(Base):
    def test_crowd_mention_rate_rules(self):
        self.run_source("mock-places", "places.csv")
        rows = self.staging("discovery_obs.csv")
        by = {r["metric"]: r for r in rows}
        self.assertEqual(set(by), {"review_count", "crowd_mention_rate"})
        cm = by["crowd_mention_rate"]
        self.assertIn("analyzed=25", cm["note"])
        self.assertIn("参考（計算に使わない）", cm["note"])
        self.assertEqual(cm["data_domain"], "review")
        self.assertIn("crowd_mention_rate", C.REFERENCE_ONLY_METRICS)
        # 分析した件数が 20 件より少ない positive_rate は作らない（0 にもしない）
        self.assertTrue(any("positive_rate" in s["reason"] and "10 件" in s["reason"]
                            for s in self.staging("skipped.csv")))

    def test_text_metrics_need_permission_for_real_sources(self):
        src = {"source_id": "places-real", "license_status": "confirmed", "terms_note": "出典の表示が要る"}
        self.assertFalse(C.text_analysis_allowed(src))
        self.assertTrue(C.text_analysis_allowed(dict(src, terms_note="本文の分析：可。出典の表示が要る")))
        self.assertFalse(C.text_analysis_allowed(dict(src, license_status="review_required",
                                                      terms_note="本文の分析：可")))
        self.assertTrue(C.text_analysis_allowed({"source_id": "mock-places", "license_status": "", "terms_note": ""}))


class TestPhotos(Base):
    def groups(self, fid=None):
        out = {}
        for r in self.staging("discovery_obs.csv"):
            if fid is None or r["fetch_id"] == fid:
                out.setdefault((r["spot_key"], r["match"], r["status"]), {})[r["metric"]] = r["value"]
        return out

    def test_photo_rules(self):
        self.run_source("mock-photos", "photos.csv")
        rows = self.staging("discovery_obs.csv")
        details = self.staging("discovery_source_details.csv")
        g = self.groups()
        # 位置がある写真 → 一番近いスポット（大きなお寺）。ext-photo-001 は同じ取得の中で重複なので 1 回だけ数える
        self.assertEqual(g[("test-town/bigtemple", "geo", "pending")],
                         {"photo_count": "3", "contributor_count": "2", "photo_recent_count": "2"})
        self.assertEqual(g[("test-town/osm-w100", "name", "pending")]["photo_count"], "1")   # 位置なし → 名前
        self.assertEqual(g[("", "unmatched", "pending")], {"photo_count": "1"})              # 位置が遠い
        self.assertEqual(g[("test-town/bigtemple", "geo", "hold")]["photo_count"], "1")      # ライセンスが空
        dup = [s for s in self.staging("skipped.csv") if "重複" in s["reason"]]
        self.assertEqual(len(dup), 1)
        # 取得単位の数であることを書いておく
        counts = [r for r in rows if r["metric"] in ("photo_count", "contributor_count")]
        self.assertTrue(all("取得単位の数" in r["note"] for r in counts))
        # 写真1枚ごとの参照：ライセンスと公開日だけ。保存しない列は空欄
        self.assertEqual(len(details), 6)
        for d in details:
            for col in C.NEVER_STORE["discovery_source_details.csv"]:
                self.assertEqual(d[col], "", col)
        self.assertEqual(sorted(d["license"] for d in details), ["", "CC BY", "CC BY", "CC BY", "CC BY", "CC BY-SA"])
        self.assertIn("2026-10-01", [d["published_at"] for d in details])
        ids = {r["obs_id"] for r in rows}
        self.assertTrue(all(d["obs_id"] in ids for d in details))
        self.ws.assert_no_private_data(self)

    def test_counts_are_per_fetch(self):
        # 写真の id・投稿者を保存しないので、別の取得の同じ写真は除けない（取得単位の数になる）
        fid1, _ = self.run_source("mock-photos", "photos.csv")
        other = self.ws.path("photos2.csv")
        with open(self.ws.fixture("photos.csv"), encoding="utf-8") as f:
            text = f.read()
        with open(other, "w", encoding="utf-8") as f:
            f.write(text + "photo,,,35.0001,135.0001,,photo,,,,,,,,,2026-12-01,ext-photo-009,fake-poster-a,"
                           "https://photos.example.invalid/fake-poster-a/ext-photo-009,CC BY,\n")
        fid2, _ = self.run_source("mock-photos", "", path=other)
        self.assertEqual(self.groups(fid1)[("test-town/bigtemple", "geo", "pending")]["photo_count"], "3")
        g2 = self.groups(fid2)[("test-town/bigtemple", "geo", "pending")]
        self.assertEqual((g2["photo_count"], g2["contributor_count"]), ("4", "2"))
        self.ws.assert_no_private_data(self)

class TestMatch(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.Workspace()
        self.ctx = M.Context(self.ws.crowd, self.ws.packs)

    def tearDown(self):
        self.ws.cleanup()

    def test_order(self):
        m = M.match_target
        self.assertEqual(m(self.ctx, "mock-museum", "test-park/museum"), ("test-park/museum", "id", "1.0"))
        self.assertEqual(m(self.ctx, "mock-museum", "", "テスト博物館")[:2], ("test-park/museum", "alias"))
        self.assertEqual(m(self.ctx, "mock-city-stats", "", "存在しない名前")[1], "ignored")
        # 名前だけ（位置なし）の統計は結ばない
        self.assertEqual(m(self.ctx, "mock-museum", "", "池")[1], "unmatched")
        # 名前＋位置が 300m より遠い
        self.assertEqual(m(self.ctx, "mock-museum", "", "池", "34.01", "135.5")[1], "unmatched")
        # spotKey の形でも実在しなければ id では結ばない
        self.assertEqual(m(self.ctx, "mock-museum", "test-park/nowhere")[1], "unmatched")

    def test_photo_position_first(self):
        # 写真は位置を先に使う（名前が別のスポットでも、位置で近い方）
        key, how, _ = M.match_target(self.ctx, "mock-photos", "", "池", "35.0", "135.0", photo=True)
        self.assertEqual((key, how), ("test-town/bigtemple", "geo"))
        # 位置がない写真は名前で（候補が1つのとき）
        key, how, _ = M.match_target(self.ctx, "mock-photos", "", "池", photo=True)
        self.assertEqual((key, how), ("test-park/osm-n200", "name"))
        # 位置があるのに、名前のスポットから遠い写真は、推測で結ばない
        key, how, _ = M.match_target(self.ctx, "mock-photos", "", "池", "10.0", "10.0", photo=True)
        self.assertEqual((key, how), ("", "unmatched"))

    def test_radius_from_params(self):
        self.ws.append("crowd/params.csv", "match_radius_m,10,2,テスト,,")
        ctx = M.Context(self.ws.crowd, self.ws.packs)
        self.assertEqual(M.match_target(ctx, "mock-photos", "", "", "35.0005", "135.0", photo=True)[1], "unmatched")

    def test_packs_and_aliases_not_written(self):
        before = helpers.snapshot(self.ws.dir)
        M.match_target(self.ctx, "mock-museum", "", "テスト博物館")
        self.assertEqual(helpers.snapshot(self.ws.dir), before)


if __name__ == "__main__":
    unittest.main()
