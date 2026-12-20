# 段階4a：地域パックの欄（judgeMode・crowdMeta・judge）のテスト。どれも一時フォルダの模擬パックだけを使う
#   --write-packs：書いてよい欄だけが変わる・本物の data/packs/ は断る・途中で失敗したら全部戻る・強制終了から戻せる
#   osm_import.py：取り込み直しても judge・crowd・comfort が残る（ネットにはつながない）
#   train_crowd.py：集計とどちらを先に動かしても、相手の欄を消さない
#   validate.py：judge・judgeMode の形の点検
import contextlib
import ctypes
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

import helpers
import common as C
import aggregate as A
import review
import txn
import validate as V

sys.path.insert(0, os.path.join(helpers.ROOT, "tools"))
import osm_import  # noqa: E402
import train_crowd  # noqa: E402

FILES = ("town.json", "park.json")


def sha_all(d):
    return {n: C.sha256_file(os.path.join(d, n)) for n in sorted(os.listdir(d))}


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = helpers.ImportWorkspace(activate=("mock-museum",))
        self.store = self.ws.store
        self.packs = self.ws.packs

    def tearDown(self):
        txn._ROLLBACK = True
        A._replace = os.replace
        A._copy = shutil.copyfile
        self.ws.cleanup()

    def load(self, name):
        with open(os.path.join(self.packs, name), encoding="utf-8") as f:
            return json.load(f)

    def write(self, **kw):
        return A.run(self.store, self.ws.crowd, self.packs, write_packs_flag=True, **kw)

    def failing(self, at, exc):
        count = {"n": 0}

        def replace(src, dst):
            count["n"] += 1
            if count["n"] == at:
                raise exc
            os.replace(src, dst)
        A._replace = replace


class TestWritePacks(Base):
    def test_refuses_real_packs(self):
        before = sha_all(C.PACKS_DIR)
        with self.assertRaises(C.StoreError) as cm:
            A.run(self.store, self.ws.crowd, C.PACKS_DIR, write_packs_flag=True)
        self.assertIn("本物の地域パック", str(cm.exception))
        self.assertEqual(sha_all(C.PACKS_DIR), before)
        self.assertFalse(os.path.exists(C.lock_path(self.store)))
        with contextlib.redirect_stdout(io.StringIO()):   # 画面から動かしても同じ（--packs-dir を省くと本物）
            self.assertEqual(A.main(["--store", self.store, "--crowd-dir", self.ws.crowd, "--write-packs"]), 1)
        self.assertEqual(sha_all(C.PACKS_DIR), before)

    def test_only_owned_fields_change(self):
        olds = {n: self.load(n) for n in FILES}
        res = self.write()
        self.assertTrue(res["packs_backup"])
        for n in FILES:
            new = self.load(n)
            self.assertEqual(A._strip(new), A._strip(olds[n]))
            self.assertEqual(new["judgeMode"], "legacy")
            self.assertEqual(new["crowdMeta"]["asOf"], "2027-03-01")
            for s in new["spots"]:
                self.assertEqual(s["judge"], {"status": "evaluating", "since": "2027-03-01",
                                              "axes": {"crowd": "nodata", "fame": "unrated", "appeal": "unrated"},
                                              "missing": ["混雑：情報なし", "知名度：未評価", "魅力：未評価"]})
                self.assertEqual(s["famous"], [o for o in olds[n]["spots"] if o["id"] == s["id"]][0]["famous"])
            # judge は1か所あたり 230 バイトまで（missing の日本語の文を含む。設計書の crowd・comfort の見込みは約120バイト）
            per = [len(json.dumps({"judge": s["judge"]}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) - 2
                   for s in new["spots"]]
            self.assertLess(max(per), 230)
        self.assertFalse(os.path.exists(C.lock_path(self.store)))
        self.assertEqual(V.validate(crowd_dir=self.ws.crowd, packs_dir=self.packs).errors, [])

    def test_since_is_kept_and_reference_axis(self):
        self.write()
        os.environ["CROWD_TEST_NOW"] = "2027-04-01T10:00:00+09:00"
        with open(os.path.join(self.store, "fetch_log.csv"), "w", encoding="utf-8", newline="") as f:
            f.write(C.csv_text(C.STORE_COLUMNS["fetch_log.csv"], [
                {"fetch_id": "F-1", "source_id": "mock-museum", "fetched_at": "2027-03-10T10:00:00+09:00", "result": "ok"}]))
        with open(os.path.join(self.store, "spot_obs.csv"), "w", encoding="utf-8", newline="") as f:
            f.write(C.csv_text(C.STORE_COLUMNS["spot_obs.csv"], [
                {"obs_id": "O-1", "fetch_id": "F-1", "source_id": "mock-museum", "spot_key": "test-park/museum",
                 "match": "id", "metric": "visitors_year", "value": "100", "unit": "人", "period_end": "2026-12-31",
                 "day_type": "all", "time_band": "all", "is_event": "0", "status": "approved"}]))
        self.write()
        spots = {s["id"]: s for s in self.load("park.json")["spots"]}
        self.assertEqual(spots["museum"]["judge"]["since"], "2027-03-01")   # evaluating のままなので、前の日を引き継ぐ
        self.assertEqual(spots["museum"]["judge"]["axes"]["crowd"], "reference")
        self.assertEqual(spots["museum"]["judge"]["status"], "evaluating")  # 外部情報があっても認定しない
        self.assertEqual(self.load("park.json")["crowdMeta"]["asOf"], "2027-04-01")

    def test_refuses_new_judge_mode(self):
        p = self.load("town.json")
        p["judgeMode"] = "new"
        with open(os.path.join(self.packs, "town.json"), "w", encoding="utf-8") as f:
            json.dump(p, f, ensure_ascii=False)
        before = sha_all(self.packs)
        with self.assertRaises(C.StoreError):
            self.write()
        self.assertEqual(sha_all(self.packs), before)

    def test_failure_restores_all_packs(self):
        for at, exc in ((1, OSError("わざと")), (2, OSError("わざと")), (2, KeyboardInterrupt())):
            with self.subTest(at=at, exc=type(exc).__name__):
                before = sha_all(self.packs)
                self.failing(at, exc)
                with self.assertRaises(type(exc)):
                    self.write()
                A._replace = os.replace
                self.assertEqual(sha_all(self.packs), before)
                self.assertFalse(os.path.exists(C.lock_path(self.store)))

    def test_file_open_in_excel(self):
        before = sha_all(self.packs)
        self.failing(2, PermissionError(13, "使用中", "park.json"))
        with self.assertRaises(txn.FileBusy) as cm:
            self.write()
        self.assertIn("Excel", str(cm.exception))
        self.assertEqual(sha_all(self.packs), before)

    def test_crash_then_recover_packs(self):
        before = sha_all(self.packs)
        self.failing(2, SystemExit("強制終了"))
        txn._ROLLBACK = False
        with self.assertRaises(SystemExit):
            self.write()
        txn._ROLLBACK = True
        A._replace = os.replace
        self.assertNotEqual(sha_all(self.packs), before)     # 1つ目のパックだけ変わった
        self.assertTrue(os.path.exists(C.lock_path(self.store)))
        with self.assertRaises(C.StoreError) as cm:          # 普通の --recover は触らずに案内する
            review.recover(self.store)
        self.assertIn("--recover-packs", str(cm.exception))
        self.assertNotEqual(sha_all(self.packs), before)
        # 別のフォルダを指定したら、何もせずに止まる
        other = self.ws.path("packs-other")
        import shutil
        shutil.copytree(helpers.os.path.join(helpers.FIXTURES, "packs"), other)
        with self.assertRaises(C.StoreError):
            A.recover_packs(self.store, other)
        self.assertTrue(os.path.exists(C.lock_path(self.store)))
        self.assertIn("元に戻しました", A.recover_packs(self.store, self.packs))
        self.assertEqual(sha_all(self.packs), before)
        self.assertIn("必要はありません", A.recover_packs(self.store, self.packs))

    def test_crash_before_manifest(self):
        before = sha_all(self.packs)
        orig = txn._write_manifest

        def crash(*a):
            raise SystemExit("強制終了")
        txn._write_manifest = crash
        txn._ROLLBACK = False
        try:
            with self.assertRaises(SystemExit):
                self.write()
        finally:
            txn._write_manifest = orig
            txn._ROLLBACK = True
        with self.assertRaises(C.StoreError):
            review.recover(self.store)
        self.assertIn("変わっていません", A.recover_packs(self.store, self.packs))
        self.assertEqual(sha_all(self.packs), before)          # 残った .new も片付く
        self.assertFalse(os.path.exists(C.lock_path(self.store)))


class TestRealPacksGuard(Base):
    """本物の data/packs/ は、どんな書き方で指定しても断る（中身は1バイトも変わらない）"""

    def refused(self, packs_dir, word="本物の地域パック（data/packs/）のフォルダです"):
        # word：断った理由（フォルダそのものが本物／ファイルがハードリンク／確かめられない）。
        # フォルダの見分けとファイルの見分けは二重の守りなので、どちらで断ったかも確かめる
        real_before = sha_all(C.PACKS_DIR)
        self.assertIn(word, A.real_packs_problem(packs_dir) or "")
        with self.assertRaises(A.AggregateError) as cm:
            A.run(self.store, self.ws.crowd, packs_dir, write_packs_flag=True)
        self.assertIn(word, str(cm.exception))
        self.assertEqual(sha_all(C.PACKS_DIR), real_before)
        self.assertFalse(os.path.exists(C.lock_path(self.store)))
        self.assertEqual(os.listdir(os.path.join(self.store, "backup")), [])

    def test_path_forms(self):
        real = C.PACKS_DIR
        forms = {"絶対パス": real, "末尾の区切り": real + os.sep, "末尾の /": real + "/", "大文字": real.upper(),
                 "小文字": real.lower(), "..": os.path.join(real, "..", "packs"),
                 "\\\\?\\ 形式": "\\\\?\\" + real, "区切りが /": real.replace("\\", "/")}
        try:
            forms["相対パス"] = os.path.relpath(real)
        except ValueError:
            pass
        for name, path in forms.items():
            with self.subTest(form=name):
                self.refused(path)

    def test_relative_path_from_repo(self):
        cwd = os.getcwd()
        os.chdir(helpers.ROOT)
        try:
            self.refused("data/packs")
            self.refused(os.path.join("tools", "..", "data", "packs") + os.sep)
        finally:
            os.chdir(cwd)

    def test_short_name(self):
        buf = ctypes.create_unicode_buffer(1024)
        if not ctypes.windll.kernel32.GetShortPathNameW(C.PACKS_DIR, buf, 1024) or buf.value.lower() == C.PACKS_DIR.lower():
            self.skipTest("このパソコンでは 8.3 形式の名前がない")
        self.refused(buf.value)

    def test_unc_admin_share(self):
        unc = "\\\\localhost\\" + C.PACKS_DIR[0] + "$" + C.PACKS_DIR[2:]
        if not os.path.isdir(unc):
            self.skipTest("管理共有（\\\\localhost\\C$）が使えない")
        self.refused(unc)

    def fake_real(self):
        """本物の代わりのフォルダ（ジャンクション・ハードリンクは、本物を触らずにこちらで確かめる）"""
        fake = self.ws.path("real-packs")
        shutil.copytree(os.path.join(helpers.FIXTURES, "packs"), fake)
        p = mock.patch.object(C, "PACKS_DIR", fake)
        p.start()
        self.addCleanup(p.stop)
        return fake

    def test_junction(self):
        fake = self.fake_real()
        j = self.ws.path("junction-packs")
        subprocess.run(["cmd", "/c", "mklink", "/J", j, fake], capture_output=True)
        if not os.path.isdir(j):
            self.skipTest("ジャンクションを作れない")
        try:
            before = sha_all(fake)
            self.refused(j)
            self.assertEqual(sha_all(fake), before)
        finally:
            os.rmdir(j)   # ジャンクションだけを消す（中身は消えない）
        self.assertTrue(os.path.exists(os.path.join(fake, "town.json")))

    def test_hardlinked_pack_file(self):
        fake = self.fake_real()
        before = sha_all(fake)
        os.remove(os.path.join(self.packs, "town.json"))
        os.link(os.path.join(fake, "town.json"), os.path.join(self.packs, "town.json"))
        self.refused(self.packs, "ハードリンク")
        self.assertEqual(sha_all(fake), before)

    def test_cannot_check_means_refuse(self):
        self.refused(self.ws.path("no-such-folder"), "確かめられません")
        with mock.patch.object(A, "_stat_id", side_effect=A.AggregateError("見分けられない")):
            self.refused(self.packs, "確かめられません")

    def test_mock_copy_is_allowed(self):
        self.assertIsNone(A.real_packs_problem(self.packs))


class TestRecoverPacks(Base):
    """パックの書き込みの異常：強制終了・写しがない・戻す途中の失敗・戻した後の不一致"""

    def bdir(self):
        with open(C.lock_path(self.store), encoding="utf-8") as f:
            return os.path.join(self.store, "backup", f.read().strip())

    def state(self, bdir):
        with open(os.path.join(bdir, "manifest.json"), encoding="utf-8") as f:
            return json.load(f)["state"]

    def crash_mid(self):
        """1つ目のパックを置き換えた後に強制終了"""
        self.failing(2, SystemExit("強制終了"))
        txn._ROLLBACK = False
        try:
            with self.assertRaises(SystemExit):
                self.write()
        finally:
            txn._ROLLBACK = True
            A._replace = os.replace
        return self.bdir()

    def assert_locked(self):
        self.assertTrue(os.path.exists(C.lock_path(self.store)))
        with self.assertRaises(C.StoreLocked):   # ほかの処理は止まる
            A.run(self.store, self.ws.crowd, self.packs)

    def test_restore_failure_keeps_lock(self):
        before = sha_all(self.packs)
        self.failing(2, OSError("置き換えで失敗"))

        def busy(src, dst):
            raise PermissionError(13, "使用中", dst)
        A._copy = busy
        with self.assertRaises(A.AggregateError) as cm:
            self.write()
        self.assertIn("印", str(cm.exception))
        self.assertIn("--recover-packs", str(cm.exception))
        bdir = self.bdir()
        self.assertEqual(self.state(bdir), "置き換え中")       # 「戻した」にしていない
        self.assertNotEqual(sha_all(self.packs), before)
        self.assert_locked()
        A._copy, A._replace = shutil.copyfile, os.replace
        self.assertIn("元に戻しました", A.recover_packs(self.store, self.packs))
        self.assertEqual(sha_all(self.packs), before)
        self.assertEqual(self.state(bdir), "戻した")
        self.assertFalse(os.path.exists(C.lock_path(self.store)))

    def test_recover_failure_midway_can_retry(self):
        before = sha_all(self.packs)
        bdir = self.crash_mid()
        mid = sha_all(self.packs)
        A._copy = lambda src, dst: (_ for _ in ()).throw(PermissionError(13, "使用中", dst))
        with self.assertRaises(PermissionError):
            A.recover_packs(self.store, self.packs)
        self.assertEqual(self.state(bdir), "置き換え中")
        self.assertEqual(sha_all(self.packs), mid)
        self.assert_locked()
        with contextlib.redirect_stdout(io.StringIO()) as out:   # 画面から動かしたときは案内を出して止まる
            self.assertEqual(A.main(["--store", self.store, "--packs-dir", self.packs, "--recover-packs"]), 1)
        self.assertIn("--recover-packs", out.getvalue())
        A._copy = shutil.copyfile
        self.assertIn("元に戻しました", A.recover_packs(self.store, self.packs))
        self.assertEqual(sha_all(self.packs), before)

    def test_wrong_copy_is_never_put_in_place(self):
        before = sha_all(self.packs)
        bdir = self.crash_mid()
        mid = sha_all(self.packs)

        def broken(src, dst):
            with open(dst, "wb") as f:
                f.write(b"broken")
        A._copy = broken
        with self.assertRaises(A.AggregateError) as cm:
            A.recover_packs(self.store, self.packs)
        self.assertIn("合いません", str(cm.exception))
        self.assertEqual(sha_all(self.packs), mid)             # 合わない中身は置かない
        self.assertEqual(self.state(bdir), "置き換え中")
        self.assert_locked()
        A._copy = shutil.copyfile
        self.assertIn("元に戻しました", A.recover_packs(self.store, self.packs))   # やり直せる
        self.assertEqual(sha_all(self.packs), before)

    def test_mismatch_after_restore_is_not_marked_done(self):
        bdir = self.crash_mid()

        def corrupt(src, dst):
            os.remove(src)
            with open(dst, "wb") as f:
                f.write(b"broken")
        A._replace = corrupt
        with self.assertRaises(A.AggregateError) as cm:
            A.recover_packs(self.store, self.packs)
        self.assertIn("「戻した」にしていません", str(cm.exception))
        self.assertEqual(self.state(bdir), "置き換え中")
        self.assert_locked()
        A._replace = os.replace
        with self.assertRaises(A.AggregateError):              # 中身が分からないので、復旧済みとは言わない
            A.recover_packs(self.store, self.packs)
        self.assert_locked()

    def test_missing_backup(self):
        bdir = self.crash_mid()
        mid = sha_all(self.packs)
        for name in ("park.json", "town.json"):                 # 置き換えていないほうの写しがなくても止まる
            with self.subTest(missing=name):
                keep = os.path.join(self.ws.dir, "keep-" + name)
                shutil.move(os.path.join(bdir, "packs", name), keep)
                with self.assertRaises(A.AggregateError) as cm:
                    A.recover_packs(self.store, self.packs)
                self.assertIn("写し", str(cm.exception))
                self.assertEqual(sha_all(self.packs), mid)
                self.assert_locked()
                shutil.move(keep, os.path.join(bdir, "packs", name))
        shutil.rmtree(bdir)                                    # 写しのフォルダごとない
        with self.assertRaises(A.AggregateError) as cm:
            A.recover_packs(self.store, self.packs)
        self.assertIn("写しのフォルダ", str(cm.exception))
        with self.assertRaises(C.StoreError):                  # 普通の --recover も印を残す
            review.recover(self.store)
        self.assertEqual(sha_all(self.packs), mid)
        self.assert_locked()

    def test_missing_start_record(self):
        txn._ROLLBACK = False
        try:
            with mock.patch.object(A, "_write_json", side_effect=SystemExit("強制終了")):
                with self.assertRaises(SystemExit):
                    self.write()
        finally:
            txn._ROLLBACK = True
        with self.assertRaises(A.AggregateError) as cm:
            A.recover_packs(self.store, self.packs)
        self.assertIn("初めの記録", str(cm.exception))
        self.assert_locked()
        shutil.rmtree(self.bdir())   # 印を置いた直後（写しのフォルダを作る前）に止まった
        with self.assertRaises(A.AggregateError):
            A.recover_packs(self.store, self.packs)
        self.assert_locked()

    def crash_before_manifest(self):
        txn._ROLLBACK = False
        try:
            with mock.patch.object(txn, "_write_manifest", side_effect=SystemExit("強制終了")):
                with self.assertRaises(SystemExit):
                    self.write()
        finally:
            txn._ROLLBACK = True

    def test_wrong_folder_before_manifest(self):
        before = sha_all(self.packs)
        self.crash_before_manifest()
        other = self.ws.path("packs-other")
        shutil.copytree(os.path.join(helpers.FIXTURES, "packs"), other)
        with self.assertRaises(A.AggregateError) as cm:
            A.recover_packs(self.store, other)
        self.assertIn("フォルダと違います", str(cm.exception))
        self.assert_locked()
        self.assertTrue(any(n.endswith(".new") for n in os.listdir(self.packs)))
        self.assertIn("変わっていません", A.recover_packs(self.store, self.packs))
        self.assertEqual(sha_all(self.packs), before)

    def test_changed_by_hand_before_manifest(self):
        self.crash_before_manifest()
        with open(os.path.join(self.packs, "town.json"), "a", encoding="utf-8") as f:
            f.write(" ")
        with self.assertRaises(A.AggregateError) as cm:
            A.recover_packs(self.store, self.packs)
        self.assertIn("書き込み前と違います", str(cm.exception))
        self.assert_locked()

    def test_done_and_restored_states_are_checked(self):
        res = self.write()
        lock = C.lock_path(self.store)
        with open(lock, "w", encoding="utf-8") as f:            # 「完了」を書いた直後に止まった形
            f.write(os.path.basename(res["packs_backup"]))
        town = os.path.join(self.packs, "town.json")
        with open(town, "rb") as f:
            done = f.read()
        with open(town, "ab") as f:
            f.write(b" ")
        with self.assertRaises(A.AggregateError) as cm:
            A.recover_packs(self.store, self.packs)
        self.assertIn("完了", str(cm.exception))
        self.assert_locked()
        with open(town, "wb") as f:
            f.write(done)
        self.assertIn("最後まで終わっていました", A.recover_packs(self.store, self.packs))
        self.assertFalse(os.path.exists(lock))
        # 「戻した」の後に止まった形
        bdir = self.crash_mid()
        A.recover_packs(self.store, self.packs)
        with open(lock, "w", encoding="utf-8") as f:
            f.write(os.path.basename(bdir))
        self.assertIn("すでに元に戻してありました", A.recover_packs(self.store, self.packs))
        self.assertFalse(os.path.exists(lock))

    def test_pack_changed_during_aggregation(self):
        town = os.path.join(self.packs, "town.json")
        orig = A.spot_summary

        def edit_then(inp):
            with open(town, "a", encoding="utf-8") as f:
                f.write(" ")
            return orig(inp)
        with mock.patch.object(A, "spot_summary", edit_then):
            with self.assertRaises(A.AggregateError) as cm:
                self.write()
        self.assertIn("集計のあいだに", str(cm.exception))
        for n in FILES:
            self.assertNotIn("judgeMode", self.load(n))         # どのパックにも書いていない
        self.assertFalse(any(n.endswith(".new") for n in os.listdir(self.packs)))
        self.assertFalse(os.path.exists(C.lock_path(self.store)))

    def test_aggregate_crash_guidance(self):
        A.run(self.store, self.ws.crowd, self.packs)
        orig = C.write_generated
        calls = {"n": 0}

        def crash(*a):
            calls["n"] += 1
            if calls["n"] == 2:
                raise SystemExit("強制終了")
            return orig(*a)
        txn._ROLLBACK = False
        try:
            with mock.patch.object(C, "write_generated", crash):
                with self.assertRaises(SystemExit):
                    A.run(self.store, self.ws.crowd, self.packs)
        finally:
            txn._ROLLBACK = True
        msg = review.recover(self.store)
        self.assertIn("build/", msg)
        self.assertIn("作り直", msg)
        self.assertFalse(os.path.exists(C.lock_path(self.store)))


class TestOsmImport(Base):
    def cache(self, elements):
        path = self.ws.path("osm.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"elements": elements}, f, ensure_ascii=False)
        return path

    def test_reimport_keeps_judge_crowd_comfort(self):
        self.write()
        town = os.path.join(self.packs, "town.json")
        p = self.load("town.json")
        for s in p["spots"]:
            if s["id"] == "osm-w100":
                s["crowd"] = {"c": 0.3}
                s["comfort"] = {"wd": {"am": [70, 2]}}
        p["model"] = {"kind": "見本"}
        with open(town, "w", encoding="utf-8") as f:
            json.dump(p, f, ensure_ascii=False)
        old = {s["id"]: s for s in p["spots"]}
        el = [{"type": "way", "id": 100, "center": {"lat": 35.02, "lon": 135.02},
               "tags": {"name": "小さなお寺", "amenity": "place_of_worship", "religion": "buddhist", "wikipedia": "ja:x"}},
              {"type": "node", "id": 300, "lat": 35.04, "lon": 135.04,
               "tags": {"name": "新しい神社", "amenity": "place_of_worship", "religion": "shinto", "wikidata": "Q1"}}]
        with contextlib.redirect_stdout(io.StringIO()):
            info = osm_import.main([town, "--cache", self.cache(el)])
        self.assertEqual(helpers.NETWORK_CALLS, [])
        new = {s["id"]: s for s in self.load("town.json")["spots"]}
        self.assertEqual(new["osm-w100"]["lat"], 35.02)                         # 作り直された
        for k in ("judge", "crowd", "comfort"):
            self.assertEqual(new["osm-w100"][k], old["osm-w100"][k], k)         # 集計の欄は残る
        self.assertNotIn("judge", new["osm-n300"])                              # 新しいスポットは次の集計で evaluating
        self.assertEqual(new["bigtemple"]["judge"], old["bigtemple"]["judge"])  # 手作りのスポットはそのまま
        p2 = self.load("town.json")
        self.assertEqual((p2["judgeMode"], p2["model"]), ("legacy", {"kind": "見本"}))
        self.assertEqual(info["lost"], [])
        # 次の集計で、新しいスポットにも judge が付く
        self.write()
        self.assertEqual({s["id"]: s for s in self.load("town.json")["spots"]}["osm-n300"]["judge"]["status"],
                         "evaluating")

    def test_lost_spot_is_reported(self):
        self.write()
        town = os.path.join(self.packs, "town.json")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            info = osm_import.main([town, "--cache", self.cache([])])
        self.assertEqual(info["lost"], ["osm-w100"])
        self.assertIn("OSM から消えたスポット：osm-w100", out.getvalue())


class TestTrainCrowdOrder(Base):
    def obs(self):
        path = self.ws.path("obs.csv")
        lines = ["spot,datetime,level"]
        for d in range(1, 21):
            lines.append(f"bigtemple,2026-10-{d:02d} 10:00,{1 + d % 5}")
            lines.append(f"riverside,2026-10-{d:02d} 15:00,{1 + (d + 2) % 5}")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        return path

    def train(self):
        argv = sys.argv
        sys.argv = ["train_crowd.py", os.path.join(self.packs, "town.json"), self.obs()]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                train_crowd.main()
        finally:
            sys.argv = argv

    def test_either_order(self):
        self.write()
        self.train()
        a = self.load("town.json")
        self.assertIn("model", a)
        self.assertTrue(all("judge" in s for s in a["spots"]))
        self.assertEqual(a["judgeMode"], "legacy")
        # 逆の順番（別の一時フォルダ）
        other = Base()
        other.setUp()
        try:
            other.train = lambda: TestTrainCrowdOrder.train(other)
            other.obs = lambda: TestTrainCrowdOrder.obs(other)
            other.train()
            other.write()
            b = other.load("town.json")
        finally:
            other.tearDown()
        self.assertEqual(a, b)   # どちらを先に動かしても同じ


class TestValidateJudge(Base):
    def edit(self, fn):
        p = self.load("town.json")
        fn(p)
        with open(os.path.join(self.packs, "town.json"), "w", encoding="utf-8") as f:
            json.dump(p, f, ensure_ascii=False)
        return [m for _, _, m in V.validate(crowd_dir=self.ws.crowd, packs_dir=self.packs).errors]

    def test_shapes(self):
        self.write()
        cases = {
            "certified": lambda p: p["spots"][0]["judge"].update(status="certified"),
            "judgeMode new": lambda p: p.update(judgeMode="new"),
            "no judgeMode": lambda p: p.pop("judgeMode"),
            "axes": lambda p: p["spots"][0]["judge"]["axes"].update(crowd="good"),
            "missing": lambda p: p["spots"][0]["judge"].update(missing="なし"),
            "since": lambda p: p["spots"][0]["judge"].update(since="きのう"),
        }
        for name, fn in cases.items():
            with self.subTest(name=name):
                self.ws.cleanup()
                self.setUp()
                self.write()
                self.assertTrue(self.edit(fn), name)

    def test_wrong_types_are_reported_without_crashing(self):
        # judge の各欄に文字列以外（配列・辞書など）が入っていても、点検は止まらず、その欄の誤りがちょうど1件出る
        self.write()
        good = self.load("town.json")
        gone = object()   # 欄そのものがない
        values = {"配列": ["evaluating"], "空の配列": [], "辞書": {"a": 1}, "数値": 3, "小数": 1.5,
                  "真偽値": True, "null": None, "欠損": gone}
        fields = {("status",): "status", ("axes", "crowd"): "axes", ("axes", "fame"): "axes",
                  ("axes", "appeal"): "axes", ("since",): "since"}
        for path, word in fields.items():
            for name, v in values.items():
                with self.subTest(field=".".join(path), value=name):
                    p = json.loads(json.dumps(good))
                    target = p["spots"][0]["judge"]
                    for k in path[:-1]:
                        target = target[k]
                    if v is gone:
                        target.pop(path[-1])
                    else:
                        target[path[-1]] = v
                    with open(os.path.join(self.packs, "town.json"), "w", encoding="utf-8") as f:
                        json.dump(p, f, ensure_ascii=False)
                    errs = [m for _, _, m in V.validate(crowd_dir=self.ws.crowd, packs_dir=self.packs).errors]
                    judge_errs = [m for m in errs if "の judge" in m]
                    self.assertEqual(len(judge_errs), 1, errs)
                    self.assertIn(word, judge_errs[0])
        # スポットに crowd 欄があり、judge.axes.crowd が配列のときも止まらない（crowd の点検まで進む）
        p = json.loads(json.dumps(good))
        s = p["spots"][0]
        self.assertIn("crowd", s)   # 集計が書いた crowd 欄がある
        s["judge"]["axes"]["crowd"] = ["nodata"]
        with open(os.path.join(self.packs, "town.json"), "w", encoding="utf-8") as f:
            json.dump(p, f, ensure_ascii=False)
        errs = [m for _, _, m in V.validate(crowd_dir=self.ws.crowd, packs_dir=self.packs).errors]
        self.assertTrue(any("の judge：axes" in m for m in errs), errs)
        self.assertTrue(any("state と judge.axes.crowd が合いません" in m for m in errs), errs)
        # 集計が書いたそのままのパックは誤り0
        with open(os.path.join(self.packs, "town.json"), "w", encoding="utf-8") as f:
            json.dump(good, f, ensure_ascii=False)
        self.assertEqual(V.validate(crowd_dir=self.ws.crowd, packs_dir=self.packs).errors, [])

    def test_cross_pack_duplicate_is_warning(self):
        p = self.load("park.json")
        p["spots"].append({"id": "dup", "name": "大きなお寺", "type": "temple", "famous": False,
                           "lat": 35.0001, "lng": 135.0})
        with open(os.path.join(self.packs, "park.json"), "w", encoding="utf-8") as f:
            json.dump(p, f, ensure_ascii=False)
        rep = V.validate(crowd_dir=self.ws.crowd, packs_dir=self.packs)
        self.assertEqual(rep.errors, [])
        self.assertTrue(any("同じ名前（大きなお寺）" in m for _, _, m in rep.warnings))


if __name__ == "__main__":
    unittest.main()
