# 段階3a：1つの処理として書き換える仕組み（txn.py）のテスト
#   取得（fetch.py）：staging の各ファイルと fetch_log を、全部置き換えるか、全部元に戻す。処理のあいだは印を置く
#   承認・取得の共通：Excel などで開いていて書き換えられないとき、移す前の形の作業記録、作業記録が壊れているとき
import json
import os
import unittest

import helpers
import common as C
import check
import fetch
import normalize
import review
import sources_status
import txn


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Base(unittest.TestCase):
    ACTIVATE = ("mock-museum", "mock-photos", "mock-places")

    def setUp(self):
        self.ws = helpers.ImportWorkspace(activate=self.ACTIVATE)
        self.store = self.ws.store

    def tearDown(self):
        txn._replace = os.replace
        txn._ROLLBACK = True
        self.ws.cleanup()

    def go(self, sid, name):
        return fetch.fetch(sid, self.ws.fixture(name), store=self.store, crowd_dir=self.ws.crowd,
                           packs_dir=self.ws.packs)

    def files(self):
        """取得・承認で書くファイル（staging・fetch_log・本体・reviews）と、途中のファイル・印"""
        out = {}
        for k, v in helpers.snapshot(self.store).items():
            name = k.replace(os.sep, "/")
            if name in txn.TXN_FILES or name.endswith((".new", ".recover")) or name == C.LOCK_NAME:
                out[name] = v
        return out

    def backups(self, kind):
        root = os.path.join(self.store, "backup")
        return sorted(d for d in os.listdir(root) if f"-{kind}" in d) if os.path.isdir(root) else []

    def failing(self, at, exc):
        count = {"n": 0}

        def replace(src, dst):
            count["n"] += 1
            if count["n"] == at:
                raise exc
            os.replace(src, dst)
        txn._replace = replace
        return count


class TestFetchTransaction(Base):
    def prepare(self):
        """1回目の取得をしておき、2回目（写真）の取得で staging 4つと fetch_log の5つを書き換える"""
        self.assertEqual(self.go("mock-places", "places.csv")["result"], "ok")
        self.before = self.files()

    def count_replaces(self):
        """2回目の取得で置き換えるファイルの数（別の保存先で数える）"""
        other = helpers.ImportWorkspace(activate=self.ACTIVATE)
        try:
            fetch.fetch("mock-places", other.fixture("places.csv"), store=other.store, crowd_dir=other.crowd,
                        packs_dir=other.packs)
            count = {"n": 0}

            def spy(src, dst):
                count["n"] += 1
                os.replace(src, dst)
            txn._replace = spy
            fetch.fetch("mock-photos", other.fixture("photos.csv"), store=other.store, crowd_dir=other.crowd,
                        packs_dir=other.packs)
            txn._replace = os.replace
            return count["n"]
        finally:
            other.cleanup()

    def test_success_writes_all_with_backup(self):
        self.prepare()
        row = self.go("mock-photos", "photos.csv")
        self.assertEqual(row["result"], "ok")
        m = read_json(os.path.join(self.store, "backup", self.backups("fetch")[-1], "manifest.json"))
        self.assertEqual(m["state"], "完了")
        self.assertEqual(sorted(f["name"] for f in m["files"]),
                         ["fetch_log.csv", "staging/discovery_obs.csv", "staging/discovery_source_details.csv",
                          "staging/skipped.csv"])
        self.assertFalse(os.path.exists(C.lock_path(self.store)))
        # 写し：今あったファイルだけ、保存先の中と同じ形で
        for f in m["files"]:
            copy = txn.path_of(os.path.join(self.store, "backup", self.backups("fetch")[-1]), f["name"])
            self.assertEqual(os.path.exists(copy), f["existed"], f["name"])
        self.ws.assert_no_private_data(self)

    def test_failure_at_each_replace_restores_all(self):
        n = self.count_replaces()
        self.assertEqual(n, 4)
        for at in range(1, n + 1):
            with self.subTest(at=at):
                self.tearDown()
                self.setUp()
                self.prepare()
                self.failing(at, OSError("テストでわざと失敗させた"))
                with self.assertRaises(OSError):
                    self.go("mock-photos", "photos.csv")
                self.assertEqual(self.files(), self.before)   # staging も fetch_log も元どおり（印も外れている）
                m = read_json(os.path.join(self.store, "backup", self.backups("fetch")[-1], "manifest.json"))
                self.assertEqual(m["state"], "戻した")
                txn._replace = os.replace
                # もう一度取り込むと、同じ取得の id で成功する
                row = self.go("mock-photos", "photos.csv")
                self.assertEqual((row["result"], row["fetch_id"]), ("ok", "F20270301-002"))

    def test_keyboard_interrupt_and_verify_failure_restore_all(self):
        self.prepare()
        self.failing(2, KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.go("mock-photos", "photos.csv")
        self.assertEqual(self.files(), self.before)

        def corrupt(src, dst):
            os.replace(src, dst)
            if dst.endswith("fetch_log.csv"):
                with open(dst, "ab") as f:
                    f.write(b"x")
        txn._replace = corrupt
        with self.assertRaises(C.StoreError):
            self.go("mock-photos", "photos.csv")
        self.assertEqual(self.files(), self.before)

    def test_log_only_fetches_make_no_backup(self):
        r1 = self.go("mock-city-stats", "city_stats.csv")      # paused なので断る
        r2 = self.go("mock-places", "places.csv")
        r3 = self.go("mock-places", "places.csv")             # 重複
        self.assertEqual([r1["result"], r2["result"], r3["result"]], ["refused", "ok", "duplicate"])
        self.assertEqual(len(self.backups("fetch")), 1)       # staging に書いた取得だけ写しを作る
        m = read_json(os.path.join(self.store, "backup", self.backups("fetch")[0], "manifest.json"))
        self.assertEqual(m["state"], "完了")
        self.assertEqual([r["result"] for r in self.ws.rows("fetch_log.csv")], ["refused", "ok", "duplicate"])
        self.assertFalse(os.path.exists(C.lock_path(self.store)))
        self.assertEqual([k for k in self.files() if k.endswith(".new")], [])

    def test_log_only_failure_keeps_log(self):
        self.assertEqual(self.go("mock-places", "places.csv")["result"], "ok")
        before = self.files()
        # 置き換えで失敗（Excel で開いている）
        self.failing(1, PermissionError(13, "別のプロセスが使用中", "fetch_log.csv"))
        with self.assertRaises(txn.FileBusy):
            self.go("mock-places", "places.csv")
        self.assertEqual(self.files(), before)

        # 置き換えた後の確かめで中身が違う：記憶の中の元の中身に戻す
        def corrupt(src, dst):
            os.replace(src, dst)
            with open(dst, "ab") as f:
                f.write(b"x")
        txn._replace = corrupt
        with self.assertRaises(C.StoreError):
            self.go("mock-places", "places.csv")
        self.assertEqual(self.files(), before)
        self.assertEqual(len(self.backups("fetch")), 1)

    def test_log_only_crash_then_recover(self):
        for at_replace in (False, True):
            with self.subTest(after_replace=at_replace):
                self.tearDown()
                self.setUp()
                self.assertEqual(self.go("mock-places", "places.csv")["result"], "ok")
                before_log = self.ws.rows("fetch_log.csv")

                def crash(src, dst, after=at_replace):
                    if after:
                        os.replace(src, dst)
                    raise SystemExit("強制終了")
                txn._replace = crash
                txn._ROLLBACK = False
                with self.assertRaises(SystemExit):
                    self.go("mock-places", "places.csv")   # 重複：記録1行だけ
                txn._replace = os.replace
                txn._ROLLBACK = True
                self.assertTrue(os.path.exists(C.lock_path(self.store)))
                msg = review.recover(self.store)
                self.assertIn("壊れていません", msg)
                self.assertFalse(os.path.exists(C.lock_path(self.store)))
                log = self.ws.rows("fetch_log.csv")
                self.assertEqual(len(log), len(before_log) + (1 if at_replace else 0))
                self.assertEqual([k for k in self.files() if k.endswith(".new")], [])

    def test_lock_is_held_during_fetch(self):
        seen = {}
        orig = normalize.build

        def spy(*a, **k):
            seen["locked"] = os.path.exists(C.lock_path(self.store))
            # 同時に動かしたもう1つの取得・承認の表づくりは止まる
            with self.assertRaises(C.StoreLocked):
                fetch.fetch("mock-museum", self.ws.fixture("museum.csv"), store=self.store, crowd_dir=self.ws.crowd,
                            packs_dir=self.ws.packs)
            with self.assertRaises(C.StoreLocked):
                review.make(self.store, self.ws.crowd)
            return orig(*a, **k)
        normalize.build = spy
        try:
            self.assertEqual(self.go("mock-places", "places.csv")["result"], "ok")
        finally:
            normalize.build = orig
        self.assertTrue(seen["locked"])
        self.assertFalse(os.path.exists(C.lock_path(self.store)))
        self.assertEqual([r["source_id"] for r in self.ws.rows("fetch_log.csv")], ["mock-places"])

    def test_lock_is_held_while_apply_reads_sheet(self):
        # 承認は、表と staging を読む前に印を置く（読んでいるあいだに取得が割り込めない）
        self.assertEqual(self.go("mock-museum", "museum.csv")["result"], "ok")
        path, _ = review.make(self.store, self.ws.crowd)
        header, rows = C.read_csv(path)
        rows[0]["decision"] = "approve"
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write(C.csv_text(header, rows))
        seen = {}
        orig = review._plan

        def spy(*a, **k):
            seen["locked"] = os.path.exists(C.lock_path(self.store))
            with self.assertRaises(C.StoreLocked):
                self.go("mock-places", "places.csv")
            return orig(*a, **k)
        review._plan = spy
        try:
            review.apply(path, self.store, self.ws.crowd, self.ws.packs)
        finally:
            review._plan = orig
        self.assertTrue(seen["locked"])
        self.assertFalse(os.path.exists(C.lock_path(self.store)))
        self.assertEqual([r["source_id"] for r in self.ws.rows("fetch_log.csv")], ["mock-museum"])

    def test_crash_then_recover(self):
        for at in (1, 2, 4):
            with self.subTest(at=at):
                self.tearDown()
                self.setUp()
                self.prepare()
                self.failing(at, SystemExit("強制終了"))
                txn._ROLLBACK = False
                with self.assertRaises(SystemExit):
                    self.go("mock-photos", "photos.csv")
                txn._replace = os.replace
                txn._ROLLBACK = True
                self.assertTrue(os.path.exists(C.lock_path(self.store)))
                self.assertNotEqual(self.files(), self.before)
                for fn in (lambda: self.go("mock-museum", "museum.csv"),
                           lambda: check.run(self.store, self.ws.crowd),
                           lambda: review.make(self.store, self.ws.crowd),
                           lambda: sources_status.status_rows(self.store, self.ws.crowd)):
                    with self.assertRaises(C.StoreLocked):
                        fn()
                self.assertIn("元に戻しました", review.recover(self.store))
                self.assertEqual(self.files(), self.before)   # 記録のない取得の行は残らない
                self.assertIn("必要はありません", review.recover(self.store))
                self.assertEqual(self.files(), self.before)
                self.assertEqual(self.go("mock-photos", "photos.csv")["fetch_id"], "F20270301-002")
                self.ws.assert_no_private_data(self)

    def test_crash_before_manifest(self):
        self.prepare()
        orig = txn._write_manifest

        def crash(*a):
            raise SystemExit("強制終了")
        txn._write_manifest = crash
        txn._ROLLBACK = False
        try:
            with self.assertRaises(SystemExit):
                self.go("mock-photos", "photos.csv")
        finally:
            txn._write_manifest = orig
            txn._ROLLBACK = True
        self.assertIn("変わっていません", review.recover(self.store))
        self.assertEqual(self.files(), self.before)


class TestFileBusy(Base):
    """Excel などで CSV を開いたままだと、Windows では置き換えが PermissionError になる"""

    def test_fetch_with_open_file(self):
        self.assertEqual(self.go("mock-places", "places.csv")["result"], "ok")
        before = self.files()
        self.failing(2, PermissionError(13, "別のプロセスが使用中", "staging\\discovery_source_details.csv"))
        with self.assertRaises(txn.FileBusy) as cm:
            self.go("mock-photos", "photos.csv")
        msg = str(cm.exception)
        self.assertIn("Excel", msg)
        self.assertIn("元に戻しました", msg)
        self.assertIn("discovery_source_details.csv", msg)
        self.assertEqual(self.files(), before)
        self.assertFalse(os.path.exists(C.lock_path(self.store)))

    def test_apply_with_open_file(self):
        self.assertEqual(self.go("mock-museum", "museum.csv")["result"], "ok")
        path, _ = review.make(self.store, self.ws.crowd)
        header, rows = C.read_csv(path)
        rows[0]["decision"] = "approve"
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write(C.csv_text(header, rows))
        before = self.files()
        self.failing(1, PermissionError(13, "別のプロセスが使用中", "spot_obs.csv"))
        with self.assertRaises(txn.FileBusy):
            review.apply(path, self.store, self.ws.crowd, self.ws.packs)
        self.assertEqual(self.files(), before)
        self.assertFalse(os.path.exists(C.lock_path(self.store)))
        txn._replace = os.replace
        self.assertEqual(review.main(["--apply", path, "--store", self.store, "--crowd-dir", self.ws.crowd,
                                      "--packs-dir", self.ws.packs]), 0)   # 閉じた後なら反映できる

    def test_cli_shows_guidance(self):
        import contextlib
        import io
        self.failing(1, PermissionError(13, "別のプロセスが使用中", "fetch_log.csv"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fetch.main(["mock-museum", "--file", self.ws.fixture("museum.csv"), "--store", self.store,
                               "--crowd-dir", self.ws.crowd, "--packs-dir", self.ws.packs])
        self.assertEqual(code, 1)
        self.assertIn("閉じてからもう一度", out.getvalue())
        self.assertEqual(self.ws.rows("fetch_log.csv"), [])


class TestOldManifest(Base):
    """txn.py に移す前（commit 94073d6 まで）の review.py が残した作業記録"""

    def make_old_crash(self, state="置き換え中", extra=None):
        self.assertEqual(self.go("mock-museum", "museum.csv")["result"], "ok")
        spot = os.path.join(self.store, "spot_obs.csv")
        with open(spot, "rb") as f:
            original = f.read()
        bname = "20270301-090000-apply01"
        bdir = os.path.join(self.store, "backup", bname)
        os.makedirs(bdir)
        with open(os.path.join(bdir, "spot_obs.csv"), "wb") as f:
            f.write(original)
        changed = original + b"O-000001,F20270301-001,mock-museum,test-park/museum,id,1.0,visitors_year,12000,\n"
        with open(spot, "wb") as f:
            f.write(changed)
        reviews = os.path.join(self.store, "reviews.csv")
        os.remove(reviews)
        with open(reviews, "w", encoding="utf-8") as f:
            f.write("途中で作られた\n")
        files = [{"name": "spot_obs.csv", "existed": True, "before": C.sha256_file(os.path.join(bdir, "spot_obs.csv")),
                  "after": "x"},
                 {"name": "reviews.csv", "existed": False, "before": "", "after": "y"}] + (extra or [])
        with open(os.path.join(bdir, "manifest.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"state": state, "files": files}, ensure_ascii=False, indent=1))
        with open(C.lock_path(self.store), "w", encoding="utf-8") as f:
            f.write(bname)
        return original

    def test_old_manifest_is_restored(self):
        original = self.make_old_crash()
        self.assertIn("元に戻しました", review.recover(self.store))
        with open(os.path.join(self.store, "spot_obs.csv"), "rb") as f:
            self.assertEqual(f.read(), original)
        self.assertFalse(os.path.exists(os.path.join(self.store, "reviews.csv")))
        self.assertFalse(os.path.exists(C.lock_path(self.store)))

    def test_bad_entry_stops_before_touching_anything(self):
        self.make_old_crash(extra=[{"name": "../outside.csv", "existed": False, "before": "", "after": ""}])
        before = helpers.snapshot(self.store)
        with self.assertRaises(C.StoreError):
            review.recover(self.store)
        self.assertEqual(helpers.snapshot(self.store), before)   # 1つ目の正しい行も戻していない。印も残る

    def test_broken_or_unknown_manifest_stops(self):
        self.make_old_crash()
        bdir = os.path.join(self.store, "backup", "20270301-090000-apply01")
        for content in ("{壊れた", json.dumps({"state": "知らない状態", "files": []}),
                        json.dumps({"state": "置き換え中", "files": [{"name": "spot_obs.csv"}]})):
            with self.subTest(content=content[:10]):
                with open(os.path.join(bdir, "manifest.json"), "w", encoding="utf-8") as f:
                    f.write(content)
                before = helpers.snapshot(self.store)
                with self.assertRaises(C.StoreError) as cm:
                    review.recover(self.store)
                self.assertIn("何もしていません", str(cm.exception))
                self.assertEqual(helpers.snapshot(self.store), before)

    def test_recover_rejects_paths_outside(self):
        self.assertEqual(self.go("mock-museum", "museum.csv")["result"], "ok")
        bname = "20270301-090000-fetch01"
        bdir = os.path.join(self.store, "backup", bname)
        os.makedirs(bdir)
        with open(C.lock_path(self.store), "w", encoding="utf-8") as f:
            f.write(bname)
        for name in ("staging/../outside.csv", "..\\..\\x.csv", "C:\\Windows\\x.csv", "/etc/x", "staging\\spot_obs.csv",
                     "staging/admin.csv", "staging/check_flags.csv"):
            with self.subTest(name=name):
                with open(os.path.join(bdir, "manifest.json"), "w", encoding="utf-8") as f:
                    json.dump({"state": "置き換え中", "files": [{"name": name, "existed": False, "before": "",
                                                               "after": ""}]}, f)
                before = helpers.snapshot(self.store)
                with self.assertRaises(C.StoreError):
                    review.recover(self.store)
                self.assertEqual(helpers.snapshot(self.store), before)


if __name__ == "__main__":
    unittest.main()
