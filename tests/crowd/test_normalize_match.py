# 段階3a：形をそろえる（normalize.py）・結び付け（match.py）のテスト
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

    def run_source(self, sid, name):
        row = fetch.fetch(sid, self.ws.fixture(name), store=self.ws.store, crowd_dir=self.ws.crowd)
        self.assertEqual(row["result"], "ok", row.get("note"))
        n = normalize.normalize(row["fetch_id"], store=self.ws.store, crowd_dir=self.ws.crowd, packs_dir=self.ws.packs)
        return row["fetch_id"], n

    def staging(self, name):
        return self.ws.rows(os.path.join("staging", name))


class TestCrowdRows(Base):
    def test_museum(self):
        fid, n = self.run_source("mock-museum", "museum.csv")
        rows = self.staging("spot_obs.csv")
        self.assertEqual(n["spot"], 5)
        by = {r["metric"] + "|" + r["note"][:6]: r for r in rows}
        r1, r2, r3, r4, r5 = rows
        self.assertEqual((r1["spot_key"], r1["match"], r1["status"]), ("test-park/museum", "id", "pending"))
        self.assertEqual((r2["spot_key"], r2["match"]), ("test-park/museum", "alias"))
        self.assertEqual((r3["spot_key"], r3["match"]), ("test-park/osm-n200", "name_geo"))
        self.assertEqual((r4["spot_key"], r4["match"], r4["status"]), ("", "unmatched", "pending"))
        self.assertIn("対象名：どこにもない館", r4["note"])
        self.assertEqual(r5["status"], "hold")          # 単位が違う → 捨てずに保留
        self.assertIn("単位", r5["note"])
        self.assertEqual([r["obs_id"] for r in rows], [f"O-00000{i}" for i in range(1, 6)])
        sk = self.staging("skipped.csv")
        self.assertEqual(len(sk), 1)
        self.assertIn("secret_metric", sk[0]["reason"])
        # 結べていない行の一覧
        um = self.ws.rows("unmatched.csv")
        self.assertEqual([(u["obs_id"], u["raw_name"]) for u in um], [("O-000004", "どこにもない館")])
        # 本体は変わらない（承認前）
        self.assertEqual(self.ws.rows("spot_obs.csv"), [])
        self.assertTrue(by)

    def test_no_text_and_no_position_saved(self):
        self.run_source("mock-museum", "museum.csv")
        self.run_source("mock-places", "places.csv")
        self.run_source("mock-photos", "photos.csv")
        text = self.ws.all_text()
        self.assertNotIn("本文", text)
        for pos in ("34.0005", "135.5005", "35.0001", "135.0001", "36.0"):
            self.assertNotIn(pos, text)

    def test_region(self):
        _, n = self.run_source("mock-city-stats", "city_stats.csv")
        rows = self.staging("region_obs.csv")
        self.assertEqual([(r["region_id"], r["value"], r["data_domain"]) for r in rows], [("R99100", "45000", "crowd")])
        self.assertIn("R99999", self.staging("skipped.csv")[0]["reason"])
        self.assertEqual(self.staging("spot_obs.csv"), [])

    def test_same_fetch_twice_refused(self):
        fid, _ = self.run_source("mock-museum", "museum.csv")
        before = helpers.snapshot(self.ws.store)
        with self.assertRaises(C.StoreError):
            normalize.normalize(fid, store=self.ws.store, crowd_dir=self.ws.crowd, packs_dir=self.ws.packs)
        self.assertEqual(helpers.snapshot(self.ws.store), before)

    def test_refused_fetch_not_normalized(self):
        self.ws2 = None
        row = fetch.fetch("mock-nothing", self.ws.fixture("museum.csv"), store=self.ws.store, crowd_dir=self.ws.crowd)
        with self.assertRaises(C.StoreError):
            normalize.normalize(row["fetch_id"], store=self.ws.store, crowd_dir=self.ws.crowd, packs_dir=self.ws.packs)

    def test_source_paused_after_fetch(self):
        row = fetch.fetch("mock-museum", self.ws.fixture("museum.csv"), store=self.ws.store, crowd_dir=self.ws.crowd)
        # 取得の後で情報源を止めたら、形をそろえる処理もしない
        header, rows = C.read_csv(os.path.join(self.ws.crowd, "sources.csv"))
        for r in rows:
            if r["source_id"] == "mock-museum":
                r["status"] = "paused"
        with open(os.path.join(self.ws.crowd, "sources.csv"), "w", encoding="utf-8", newline="") as f:
            f.write(C.csv_text(header, rows))
        with self.assertRaises(C.StoreError):
            normalize.normalize(row["fetch_id"], store=self.ws.store, crowd_dir=self.ws.crowd, packs_dir=self.ws.packs)

    def test_locked(self):
        row = fetch.fetch("mock-museum", self.ws.fixture("museum.csv"), store=self.ws.store, crowd_dir=self.ws.crowd)
        open(C.lock_path(self.ws.store), "w").close()
        with self.assertRaises(C.StoreLocked):
            normalize.normalize(row["fetch_id"], store=self.ws.store, crowd_dir=self.ws.crowd, packs_dir=self.ws.packs)
        self.assertEqual(self.staging("spot_obs.csv"), [])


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
    def test_photo_rules(self):
        _, n = self.run_source("mock-photos", "photos.csv")
        rows = self.staging("discovery_obs.csv")
        details = self.staging("discovery_source_details.csv")
        groups = {}
        for r in rows:
            groups.setdefault((r["spot_key"], r["match"], r["status"]), {})[r["metric"]] = r["value"]
        # 位置がある写真 → 一番近いスポット（大きなお寺）。P1 は重複なので 1 回だけ数える
        self.assertEqual(groups[("test-town/bigtemple", "geo", "pending")],
                         {"photo_count": "3", "contributor_count": "2", "photo_recent_count": "2"})
        # 位置がない写真 → 名前（候補が1つ）
        self.assertEqual(groups[("test-town/osm-w100", "name", "pending")]["photo_count"], "1")
        # 位置が遠い写真 → 結べない（保留の候補）
        self.assertEqual(groups[("", "unmatched", "pending")], {"photo_count": "1"})
        # ライセンスが空の写真 → 別の行で保留
        self.assertEqual(groups[("test-town/bigtemple", "geo", "hold")]["photo_count"], "1")
        self.assertTrue(any("重複" in s["reason"] for s in self.staging("skipped.csv")))
        # 参照：1枚ごと。投稿者はハッシュ、位置は書かない
        self.assertEqual(sorted(d["external_id"] for d in details), ["P1", "P2", "P3", "P4", "P5", "P6"])
        self.assertTrue(all(d["author_id"].startswith("h:") for d in details))
        self.assertNotIn("user-a", self.ws.all_text())
        self.assertTrue(all(d["raw_reference"].startswith("raw/mock-photos/") for d in details))
        ids = {r["obs_id"] for r in rows}
        self.assertTrue(all(d["obs_id"] in ids for d in details))

    def test_photo_dedup_across_fetches(self):
        self.run_source("mock-photos", "photos.csv")
        other = self.ws.path("photos2.csv")
        with open(self.ws.fixture("photos.csv"), encoding="utf-8") as f:
            text = f.read()
        with open(other, "w", encoding="utf-8") as f:
            f.write(text + "photo,,,35.0001,135.0001,,photo,,,,,,,,,2026-12-01,P9,user-z,https://example.invalid/p/9,CC BY,\n")
        row = fetch.fetch("mock-photos", other, store=self.ws.store, crowd_dir=self.ws.crowd)
        normalize.normalize(row["fetch_id"], store=self.ws.store, crowd_dir=self.ws.crowd, packs_dir=self.ws.packs)
        new = [d for d in self.staging("discovery_source_details.csv") if "F20270301-002" in d["raw_reference"]]
        self.assertEqual([d["external_id"] for d in new], ["P9"])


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
