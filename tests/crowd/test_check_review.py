# 段階3a：確認（check.py）・管理者の確認と承認（review.py）のテスト
# 承認の処理は、複数のファイルを1つの処理として書き換え、失敗したらすべて元に戻すことを確かめる
import json
import os
import unittest

import helpers
import common as C
import check
import fetch
import sources_status
import review
import txn


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Base(unittest.TestCase):
    ACTIVATE = ("mock-museum", "mock-city-stats", "mock-photos", "mock-places")

    def setUp(self):
        self.ws = helpers.ImportWorkspace(activate=self.ACTIVATE)
        self.store = self.ws.store

    def tearDown(self):
        txn._replace = os.replace
        txn._ROLLBACK = True
        self.ws.cleanup()

    def load(self, sid, name, path=None):
        row = fetch.fetch(sid, path or self.ws.fixture(name), store=self.store, crowd_dir=self.ws.crowd,
                          packs_dir=self.ws.packs)
        self.assertEqual(row["result"], "ok", row.get("note"))
        return row["fetch_id"]

    def make_sheet(self, decisions):
        """確認用の表を作り、decision を書き込む（Excel で書いて保存したのと同じ形）"""
        path, _ = review.make(self.store, self.ws.crowd)
        header, rows = C.read_csv(path)
        for r in rows:
            if r["target_id"] in decisions:
                r["decision"] = decisions[r["target_id"]]
                r["reason"] = "テスト"
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write(C.csv_text(header, rows))
        return path

    def apply(self, sheet):
        return review.apply(sheet, self.store, self.ws.crowd, self.ws.packs, by="管理者")

    def photo_obs(self, metric="photo_count", key="test-town/bigtemple", status="pending"):
        return next(r["obs_id"] for r in self.ws.rows(os.path.join("staging", "discovery_obs.csv"))
                    if r["metric"] == metric and r["spot_key"] == key and r["status"] == status)


class TestCheck(Base):
    def flags(self):
        out = {}
        for r in self.ws.rows(os.path.join("staging", "check_flags.csv")):
            out.setdefault(r["obs_id"], []).append(r["flag"].split(":", 1)[0])
        return out

    def test_flags(self):
        self.load("mock-museum", "museum.csv")
        self.load("mock-places", "places.csv")
        check.run(self.store, self.ws.crowd)
        f = self.flags()
        self.assertIn("unmatched", f["O-000004"])
        self.assertIn("hold", f["O-000005"])
        self.assertNotIn("old", f.get("O-000001", []))   # 期間の終わり 2025-12-31 は、まだ2年たっていない
        cm = next(r["obs_id"] for r in self.ws.rows(os.path.join("staging", "discovery_obs.csv"))
                  if r["metric"] == "crowd_mention_rate")
        self.assertIn("reference_only", f[cm])
        os.environ["CROWD_TEST_NOW"] = "2028-06-01T10:00:00+09:00"   # 2年より後に確かめると「古い」
        check.run(self.store, self.ws.crowd)
        self.assertIn("old", self.flags()["O-000001"])

    def test_revision_duplicate_and_change(self):
        self.load("mock-museum", "museum.csv")
        p = self.ws.path("museum2.csv")
        with open(self.ws.fixture("museum.csv"), encoding="utf-8") as fi, open(p, "w", encoding="utf-8") as fo:
            lines = fi.read().splitlines()
            fo.write("\n".join([lines[0],
                                lines[1].replace("12000", "12500"),                 # 改訂
                                lines[2],                                           # 重複
                                "obs,test-park/museum,,,,,crowd,visitors_month,3000,人,2026-02-01,2026-02-28,,,,"
                                "2026-03-10,,,,,,"]) + "\n")                        # 前の月の 900 から大きく変化
        self.load("mock-museum", "", path=p)
        check.run(self.store, self.ws.crowd)
        f = self.flags()
        self.assertIn("revision", f["O-000006"])
        self.assertIn("duplicate", f["O-000007"])
        self.assertIn("big_change", f["O-000008"])

    def test_old_reject_and_source_paused(self):
        self.load("mock-museum", "museum.csv")
        header, rows = C.read_csv(os.path.join(self.ws.crowd, "sources.csv"))
        for r in rows:
            if r["source_id"] == "mock-museum":
                r["status"] = "paused"
        with open(os.path.join(self.ws.crowd, "sources.csv"), "w", encoding="utf-8", newline="") as fo:
            fo.write(C.csv_text(header, rows))
        os.environ["CROWD_TEST_NOW"] = "2032-03-01T10:00:00+09:00"
        check.run(self.store, self.ws.crowd)
        f = self.flags()
        self.assertIn("old_reject", f["O-000001"])
        self.assertIn("source_not_usable", f["O-000001"])

    def test_check_does_not_change_rows(self):
        self.load("mock-museum", "museum.csv")
        before = {k: v for k, v in helpers.snapshot(self.store).items()
                  if not k.endswith(("check_flags.csv", "unmatched.csv"))}
        check.run(self.store, self.ws.crowd)
        after = {k: v for k, v in helpers.snapshot(self.store).items()
                 if not k.endswith(("check_flags.csv", "unmatched.csv"))}
        self.assertEqual(after, before)

    def test_locked(self):
        self.load("mock-museum", "museum.csv")
        open(C.lock_path(self.store), "w").close()
        before = helpers.snapshot(self.store)
        with self.assertRaises(C.StoreLocked):
            check.run(self.store, self.ws.crowd)
        self.assertEqual(helpers.snapshot(self.store), before)


class TestMake(Base):
    def test_make_new_files_only(self):
        self.load("mock-museum", "museum.csv")
        p1, n = review.make(self.store, self.ws.crowd)
        self.assertEqual(n, 5)
        self.assertTrue(p1.endswith("review_20270301-01.csv"))
        with open(p1, "a", encoding="utf-8") as f:
            f.write("人が書き足した\n")
        before = read_bytes(p1)
        p2, _ = review.make(self.store, self.ws.crowd)
        self.assertTrue(p2.endswith("review_20270301-02.csv"))
        self.assertEqual(read_bytes(p1), before)   # 今ある表は開かない
        rows = {r["target_id"]: r for r in C.read_csv(p2)[1]}
        self.assertEqual(rows["O-000004"]["suggest"], "hold")
        self.assertEqual(rows["O-000001"]["decision"], "")

    def test_make_locked(self):
        self.load("mock-museum", "museum.csv")
        open(C.lock_path(self.store), "w").close()
        with self.assertRaises(C.StoreLocked):
            review.make(self.store, self.ws.crowd)
        self.assertEqual(os.listdir(os.path.join(self.store, "review_sheets")), [])


class TestApply(Base):
    def test_approve_reject_hold_rematch(self):
        self.load("mock-museum", "museum.csv")
        sheet = self.make_sheet({"O-000001": "approve", "O-000002": "reject", "O-000003": "hold",
                                 "O-000004": "rematch:test-park/osm-n200"})
        added, bdir = self.apply(sheet)
        main = {r["obs_id"]: r for r in self.ws.rows("spot_obs.csv")}
        self.assertEqual([main[i]["status"] for i in ("O-000001", "O-000002", "O-000003")],
                         ["approved", "rejected", "hold"])
        self.assertEqual((main["O-000004"]["spot_key"], main["O-000004"]["match"], main["O-000004"]["status"]),
                         ("test-park/osm-n200", "manual", "pending"))
        self.assertNotIn("O-000005", main)
        rv = self.ws.rows("reviews.csv")
        self.assertEqual([r["action"] for r in rv], ["approve", "reject", "hold", "rematch"])
        self.assertEqual(rv[3]["before"], "")
        self.assertEqual(rv[3]["after"], "test-park/osm-n200")
        self.assertTrue(all(r["by"] == "管理者" and r["reason"] == "テスト" for r in rv))
        # staging からは消さない
        self.assertEqual(len(self.ws.rows(os.path.join("staging", "spot_obs.csv"))), 5)
        # 写しと作業の記録
        m = read_json(os.path.join(bdir, "manifest.json"))
        self.assertEqual(m["state"], "完了")
        self.assertFalse(os.path.exists(C.lock_path(self.store)))

    def test_second_apply_changes_only_target_rows(self):
        self.load("mock-museum", "museum.csv")
        self.apply(self.make_sheet({"O-000001": "approve", "O-000002": "hold", "O-000004": "rematch:test-park/museum"}))
        before = self.ws.rows("spot_obs.csv")
        self.apply(self.make_sheet({"O-000002": "reject", "O-000004": "approve"}))
        after = self.ws.rows("spot_obs.csv")
        self.assertEqual(len(after), len(before))
        for b, a in zip(before, after):
            for c in C.STORE_COLUMNS["spot_obs.csv"]:
                if b["obs_id"] in ("O-000002", "O-000004") and c == "status":
                    continue
                self.assertEqual(a[c], b[c], (b["obs_id"], c))
        self.assertEqual(after[1]["status"], "rejected")
        self.assertEqual(after[2]["status"], "approved")
        self.assertEqual(len(self.ws.rows("reviews.csv")), 5)

    def test_errors_change_nothing(self):
        self.load("mock-museum", "museum.csv")
        cases = [{"O-000004": "approve"},                            # 結べていない行は承認できない
                 {"O-000001": "ok"},                                 # 使えない言葉
                 {"O-000001": "rematch:test-park/nowhere"},          # ないスポット
                 {"O-000001": "approve", "O-000002": "approve", "O-000004": "approve"}]   # 1つでも誤りがあれば全部止める
        for dec in cases:
            sheet = self.make_sheet(dec)
            before = {k: v for k, v in helpers.snapshot(self.store).items() if "review_sheets" not in k}
            with self.assertRaises(review.ReviewError):
                self.apply(sheet)
            after = {k: v for k, v in helpers.snapshot(self.store).items() if "review_sheets" not in k}
            self.assertEqual(after, before, dec)

    def test_cannot_approve_paused_source(self):
        self.load("mock-museum", "museum.csv")
        sheet = self.make_sheet({"O-000001": "approve"})
        header, rows = C.read_csv(os.path.join(self.ws.crowd, "sources.csv"))
        for r in rows:
            if r["source_id"] == "mock-museum":
                r["license_status"] = "review_required"
        with open(os.path.join(self.ws.crowd, "sources.csv"), "w", encoding="utf-8", newline="") as fo:
            fo.write(C.csv_text(header, rows))
        with self.assertRaises(review.ReviewError):
            self.apply(sheet)

    def test_photo_details_follow_obs(self):
        self.load("mock-photos", "photos.csv")
        oid = self.photo_obs()
        self.apply(self.make_sheet({oid: "approve"}))
        d = self.ws.rows("discovery_source_details.csv")
        self.assertEqual(len(d), 3)                       # 写真3枚分（ライセンスと公開日だけ）
        self.assertTrue(all(x["obs_id"] == oid for x in d))
        self.assertTrue(all(x[c] == "" for x in d for c in C.NEVER_STORE["discovery_source_details.csv"]))
        self.ws.assert_no_private_data(self)

    def test_bad_main_header_stops(self):
        self.load("mock-museum", "museum.csv")
        sheet = self.make_sheet({"O-000001": "approve"})
        self.ws.write(os.path.join("store-mock", "spot_obs.csv"), "obs_id,status")
        before = helpers.snapshot(self.store)
        with self.assertRaises(C.StoreError):
            self.apply(sheet)
        self.assertEqual(helpers.snapshot(self.store), before)

    def test_apply_locked(self):
        self.load("mock-museum", "museum.csv")
        sheet = self.make_sheet({"O-000001": "approve"})
        open(C.lock_path(self.store), "w").close()
        with self.assertRaises(C.StoreLocked):
            self.apply(sheet)
        self.assertEqual(self.ws.rows("spot_obs.csv"), [])

    def test_mock_rows_cannot_go_to_real_store(self):
        self.assertIsNotNone(C.check_store_for_source(self.ws.path("crowd"), "mock-museum"))


class TestNoFetchLog(Base):
    """取得の記録（fetch_log.csv の result=ok）がない取得の行：承認・結び直しはできない（却下・保留だけ）"""

    def add_orphan(self):
        self.load("mock-museum", "museum.csv")
        st = os.path.join(self.store, "staging", "spot_obs.csv")
        with open(st, "a", encoding="utf-8") as f:   # 手で書き足した、記録のない取得の行
            f.write("O-000099,F20270301-099,mock-museum,test-park/museum,id,1.0,visitors_month,700,人,"
                    "2026-03-01,2026-03-31,all,all,0,2026-04-10,pending,\n")

    def test_flag_and_suggest(self):
        self.add_orphan()
        path, _ = review.make(self.store, self.ws.crowd)
        rows = {r["target_id"]: r for r in C.read_csv(path)[1]}
        self.assertIn("no_fetch_log", rows["O-000099"]["flags"])
        self.assertEqual(rows["O-000099"]["suggest"], "reject")
        self.assertNotIn("no_fetch_log", rows["O-000001"]["flags"])

    def test_approve_and_rematch_are_refused(self):
        self.add_orphan()
        for dec in ("approve", "rematch:test-park/osm-n200"):
            with self.subTest(dec=dec):
                sheet = self.make_sheet({"O-000099": dec, "O-000001": "approve"})
                before = {k: v for k, v in helpers.snapshot(self.store).items() if "review_sheets" not in k}
                with self.assertRaises(review.ReviewError) as cm:
                    self.apply(sheet)
                self.assertIn("取得の記録", str(cm.exception))
                after = {k: v for k, v in helpers.snapshot(self.store).items() if "review_sheets" not in k}
                self.assertEqual(after, before)   # 一緒に書いた O-000001 の承認も反映しない

    def test_reject_and_hold_are_allowed(self):
        self.add_orphan()
        self.apply(self.make_sheet({"O-000099": "hold"}))
        self.apply(self.make_sheet({"O-000099": "reject"}))
        main = {r["obs_id"]: r for r in self.ws.rows("spot_obs.csv")}
        self.assertEqual(main["O-000099"]["status"], "rejected")


class TestTransaction(Base):
    """4つのファイル（spot_obs・discovery_obs・discovery_source_details・reviews）を1つの処理として書き換える"""

    def prepare(self):
        self.load("mock-museum", "museum.csv")
        self.load("mock-photos", "photos.csv")
        os.remove(os.path.join(self.store, "discovery_source_details.csv"))   # 処理の前には「ない」ファイル
        self.sheet = self.make_sheet({"O-000001": "approve", self.photo_obs(): "approve"})
        self.before = helpers.snapshot(self.store)

    def body(self):
        """承認の対象のファイルと、作業用の印・途中のファイル（.new）"""
        snap = helpers.snapshot(self.store)
        return {k: v for k, v in snap.items() if k.replace(os.sep, "/") in txn.TXN_FILES or k.endswith((".new", C.LOCK_NAME))}

    def expected(self):
        return {k: v for k, v in self.before.items() if k.replace(os.sep, "/") in txn.TXN_FILES}

    def test_success_changes_all_four(self):
        self.prepare()
        added, bdir = self.apply(self.sheet)
        m = read_json(os.path.join(bdir, "manifest.json"))
        self.assertEqual(sorted(f["name"] for f in m["files"]),
                         ["discovery_obs.csv", "discovery_source_details.csv", "reviews.csv", "spot_obs.csv"])
        self.assertFalse(next(f for f in m["files"] if f["name"] == "discovery_source_details.csv")["existed"])
        for f in m["files"]:
            self.assertEqual(C.sha256_file(os.path.join(self.store, f["name"])), f["after"])
            if f["existed"]:
                self.assertEqual(C.sha256_file(os.path.join(bdir, f["name"])), f["before"])

    def test_failure_at_each_replace_restores_all(self):
        for fail_at in (1, 2, 3, 4):
            with self.subTest(fail_at=fail_at):
                self.tearDown()
                self.setUp()
                self.prepare()
                count = {"n": 0}

                def flaky(src, dst):
                    count["n"] += 1
                    if count["n"] == fail_at:
                        raise OSError("テストでわざと失敗させた")
                    os.replace(src, dst)
                txn._replace = flaky
                with self.assertRaises(OSError):
                    self.apply(self.sheet)
                self.assertEqual(self.body(), self.expected())   # 4つとも元どおり（なかったファイルはない）
                self.assertFalse(os.path.exists(os.path.join(self.store, "discovery_source_details.csv")))
                bdir = max(os.path.join(self.store, "backup", d) for d in os.listdir(os.path.join(self.store, "backup"))
                           if "-apply" in d)
                state = read_json(os.path.join(bdir, "manifest.json"))["state"]
                self.assertEqual(state, "戻した")

    def test_keyboard_interrupt_restores_all(self):
        self.prepare()
        count = {"n": 0}

        def interrupted(src, dst):
            count["n"] += 1
            if count["n"] == 3:
                raise KeyboardInterrupt
            os.replace(src, dst)
        txn._replace = interrupted
        with self.assertRaises(KeyboardInterrupt):
            self.apply(self.sheet)
        self.assertEqual(self.body(), self.expected())

    def test_verify_failure_restores_all(self):
        self.prepare()

        def corrupt(src, dst):
            os.replace(src, dst)
            if dst.endswith("reviews.csv"):
                with open(dst, "ab") as f:
                    f.write(b"x")
        txn._replace = corrupt
        with self.assertRaises(C.StoreError):
            self.apply(self.sheet)
        self.assertEqual(self.body(), self.expected())

    def test_failure_before_replace_changes_nothing(self):
        self.prepare()
        orig = txn._write_manifest
        txn._write_manifest = lambda *a: (_ for _ in ()).throw(OSError("書けない"))
        try:
            with self.assertRaises(OSError):
                self.apply(self.sheet)
        finally:
            txn._write_manifest = orig
        self.assertEqual(self.body(), self.expected())

    def crash(self, at):
        """置き換えの途中で強制終了したのと同じ状態を作る（戻す処理を動かさない）"""
        self.prepare()
        count = {"n": 0}

        def crash(src, dst):
            count["n"] += 1
            if count["n"] == at:
                raise SystemExit("強制終了")
            os.replace(src, dst)
        txn._replace = crash
        txn._ROLLBACK = False
        with self.assertRaises(SystemExit):
            self.apply(self.sheet)
        txn._replace = os.replace
        txn._ROLLBACK = True
        self.assertTrue(os.path.exists(C.lock_path(self.store)))
        self.assertNotEqual(self.body(), self.expected())   # 一部だけ変わった状態

    def test_crash_then_recover_restores_all(self):
        for at in (2, 3, 4):
            with self.subTest(at=at):
                self.tearDown()
                self.setUp()
                self.crash(at)
                # 印があるあいだ、ほかの処理は止まる
                for fn in (lambda: check.run(self.store, self.ws.crowd),
                           lambda: review.make(self.store, self.ws.crowd),
                           lambda: self.apply(self.sheet),
                           lambda: fetch.fetch("mock-museum", self.ws.fixture("museum.csv"), store=self.store,
                                               crowd_dir=self.ws.crowd, packs_dir=self.ws.packs),
                           lambda: sources_status.status_rows(self.store, self.ws.crowd)):
                    with self.assertRaises(C.StoreLocked):
                        fn()
                msg = review.recover(self.store)
                self.assertIn("元に戻しました", msg)
                self.assertEqual(self.body(), self.expected())
                # 何回動かしても同じ
                self.assertIn("必要はありません", review.recover(self.store))
                self.assertEqual(self.body(), self.expected())
                # 戻した後は、もう一度承認できる
                self.apply(self.sheet)
                self.assertEqual(len(self.ws.rows("reviews.csv")), 2)

    def test_recover_after_done_only_unlocks(self):
        self.prepare()
        added, bdir = self.apply(self.sheet)
        after = self.body()
        with open(C.lock_path(self.store), "w", encoding="utf-8") as f:
            f.write(os.path.basename(bdir))
        self.assertIn("最後まで終わって", review.recover(self.store))
        self.assertEqual(self.body(), after)

    def test_recover_before_manifest(self):
        self.prepare()
        with open(C.lock_path(self.store), "w", encoding="utf-8") as f:
            f.write("20270301-100000-apply01")
        with open(os.path.join(self.store, "spot_obs.csv.new"), "w") as f:
            f.write("途中")
        self.assertIn("変わっていません", review.recover(self.store))
        self.assertEqual(self.body(), self.expected())

    def test_recover_stays_inside_store(self):
        self.prepare()
        outside = self.ws.path("outside.csv")
        with open(outside, "w", encoding="utf-8") as f:
            f.write("保存先の外のファイル")
        # 印に、保存先の外を指す名前
        with open(C.lock_path(self.store), "w", encoding="utf-8") as f:
            f.write("..\\..\\outside")
        with self.assertRaises(C.StoreError):
            review.recover(self.store)
        # 作業の記録に、対象でないファイル名
        bdir = os.path.join(self.store, "backup", "20270301-100000-apply09")
        os.makedirs(bdir)
        with open(os.path.join(bdir, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"state": "置き換え中", "files": [{"name": "../outside.csv", "existed": False, "before": "",
                                                       "after": ""}]}, f)
        with open(C.lock_path(self.store), "w", encoding="utf-8") as f:
            f.write("20270301-100000-apply09")
        with self.assertRaises(C.StoreError):
            review.recover(self.store)
        with open(os.path.join(bdir, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"state": "置き換え中", "files": [{"name": "admin_observations.csv", "existed": False,
                                                       "before": "", "after": ""}]}, f)
        with self.assertRaises(C.StoreError):
            review.recover(self.store)
        self.assertTrue(os.path.exists(outside))
        self.assertTrue(os.path.exists(os.path.join(self.store, "admin_observations.csv")))
        self.assertEqual(self.body() | {C.LOCK_NAME: b""}, self.expected() | {C.LOCK_NAME: b""})

    def test_commit_refuses_other_files(self):
        self.prepare()
        with self.assertRaises(C.StoreError):
            review.commit(self.store, {"admin_observations.csv": b"x"})
        self.assertFalse(os.path.exists(C.lock_path(self.store)))


if __name__ == "__main__":
    unittest.main()
