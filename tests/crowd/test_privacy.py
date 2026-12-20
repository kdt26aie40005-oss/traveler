# 段階3a：元データ・個人情報を保存しない方針（2026-12-20）のテスト
#   原本・口コミの本文・投稿者名・投稿者の id（ハッシュも含む）・写真の位置・写真ごとの URL・写真の id・raw_reference を、
#   保存先のどのファイル（staging・本体・backup・記録・一時ファイル）にも残さない
import os
import unittest

import helpers
import common as C
import check
import fetch
import match as M
import review
import validate


def tree_state(folder):
    """フォルダの中のファイルの中身と更新日時"""
    out = {}
    for base, _, files in os.walk(folder):
        for n in files:
            p = os.path.join(base, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, folder)] = (f.read(), os.path.getmtime(p))
    return out


class Base(unittest.TestCase):
    ACTIVATE = ("mock-museum", "mock-city-stats", "mock-photos", "mock-places")

    def setUp(self):
        self.ws = helpers.ImportWorkspace(activate=self.ACTIVATE)
        self.store = self.ws.store
        self.inputs_before = tree_state(helpers.IMPORT)

    def tearDown(self):
        review._replace = os.replace
        review._ROLLBACK = True
        self.ws.cleanup()
        # 受け取ったファイル（保存先の外）は、どのテストでも変えず、消さない
        self.assertEqual(tree_state(helpers.IMPORT), self.inputs_before)

    def go(self, sid, name, path=None):
        return fetch.fetch(sid, path or self.ws.fixture(name), store=self.store, crowd_dir=self.ws.crowd,
                           packs_dir=self.ws.packs)

    def load_all(self):
        for sid, name in (("mock-museum", "museum.csv"), ("mock-city-stats", "city_stats.csv"),
                          ("mock-photos", "photos.csv"), ("mock-places", "places.csv")):
            self.assertEqual(self.go(sid, name)["result"], "ok")

    def sheet(self, decisions):
        path, _ = review.make(self.store, self.ws.crowd)
        header, rows = C.read_csv(path)
        for r in rows:
            if r["target_id"] in decisions:
                r["decision"] = decisions[r["target_id"]]
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write(C.csv_text(header, rows))
        return path

    def validate_errors(self):
        rep = validate.validate(self.ws.crowd, self.ws.packs, obs_dir=self.store)
        return [(f, m) for f, _, m in rep.errors], [(f, m) for f, _, m in rep.warnings]

    def details_files(self):
        """staging・本体・backup のすべての discovery_source_details.csv と fetch_log.csv"""
        out = []
        for base, _, files in os.walk(self.store):
            for n in files:
                if n in C.NEVER_STORE:
                    out.append((os.path.join(base, n), n))
        return out


class TestWholeFlow(Base):
    def test_nothing_private_after_fetch_check_apply_and_backup(self):
        self.load_all()
        check.run(self.store, self.ws.crowd)
        photo = next(r["obs_id"] for r in self.ws.rows(os.path.join("staging", "discovery_obs.csv"))
                     if r["metric"] == "photo_count" and r["spot_key"] == "test-town/bigtemple"
                     and r["status"] == "pending")
        cm = next(r["obs_id"] for r in self.ws.rows(os.path.join("staging", "discovery_obs.csv"))
                  if r["metric"] == "crowd_mention_rate")
        review.apply(self.sheet({"O-000001": "approve", photo: "approve", cm: "approve", "G-000001": "approve"}),
                     self.store, self.ws.crowd, self.ws.packs, by="管理者")
        # 2回目の承認（写真の行も含む）で、1回目の本体が backup に写される
        photo2 = next(r["obs_id"] for r in self.ws.rows(os.path.join("staging", "discovery_obs.csv"))
                      if r["metric"] == "photo_count" and r["spot_key"] == "test-town/osm-w100")
        review.apply(self.sheet({"O-000002": "approve", photo2: "approve"}), self.store, self.ws.crowd,
                     self.ws.packs, by="管理者")
        backups = os.listdir(os.path.join(self.store, "backup"))
        self.assertEqual(len(backups), 2)
        self.assertTrue(os.path.exists(os.path.join(self.store, "backup", sorted(backups)[1],
                                                    "discovery_source_details.csv")))
        self.ws.assert_no_private_data(self)
        # 保存しない列は、どのファイルでも空欄
        files = self.details_files()
        self.assertTrue(any("backup" in p for p, _ in files))
        for path, name in files:
            for r in C.read_csv(path)[1]:
                for col in C.NEVER_STORE[name]:
                    self.assertEqual(r[col], "", f"{path} の {col}")
        # 利用条件の確認に要るライセンス・公開日は残る
        d = self.ws.rows("discovery_source_details.csv")
        self.assertEqual(len(d), 4)
        self.assertEqual(sorted(x["license"] for x in d), ["CC BY", "CC BY", "CC BY", "CC BY-SA"])
        self.assertTrue(all(x["published_at"] for x in d))
        errors, _ = self.validate_errors()
        self.assertEqual(errors, [])

    def test_raw_folder_never_created(self):
        self.load_all()
        self.assertFalse(os.path.exists(os.path.join(self.store, "raw")))
        self.assertNotIn("raw", C.STORE_DIRS)
        self.assertTrue(all(r["raw_path"] == "" for r in self.ws.rows("fetch_log.csv")))


class TestChecker(Base):
    """保存先を調べる仕組み（assert_no_private_data）が、本当に見つけられるか"""

    def test_detects_each_kind(self):
        samples = ["fake-poster-b", "ext-photo-004", "https://photos.example.invalid/x", "35.0002",
                   "模擬の口コミ本文", "h:0123456789abcdef", "raw/mock-photos/F1/photos.csv"]
        for s in samples:
            for rel in ("note.json", os.path.join("backup", "x", "a.csv"), os.path.join("tmp", "b.bin")):
                with self.subTest(sample=s, file=rel):
                    p = os.path.join(self.store, rel)
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    with open(p, "w", encoding="utf-8") as f:
                        f.write(s)
                    with self.assertRaises(AssertionError):
                        self.ws.assert_no_private_data(self)
                    os.remove(p)
        os.makedirs(os.path.join(self.store, "raw"))
        with self.assertRaises(AssertionError):
            self.ws.assert_no_private_data(self)


class TestWriteGuard(Base):
    """staging に書く直前の確かめ（normalize.write）。普段の流れでは保存しない列はいつも空なので、
    わざと値を入れた行を渡して、何も書かずに止まることを確かめる"""

    def test_write_refuses_filled_columns(self):
        import normalize
        for name, cols in C.NEVER_STORE.items():
            if name not in C.BODY_FILES:
                continue
            for col in cols:
                with self.subTest(file=name, col=col):
                    row = {c: "" for c in C.STORE_COLUMNS[name]}
                    row.update(obs_id="D-000001", license="CC BY")
                    row[col] = "fake-poster-a"
                    plan = {"rows": {n: [] for n in C.BODY_FILES}, "skipped": []}
                    plan["rows"]["discovery_obs.csv"] = [dict({c: "" for c in C.STORE_COLUMNS["discovery_obs.csv"]},
                                                              obs_id="D-000001", fetch_id="F1", status="pending")]
                    plan["rows"][name] = [row]
                    before = helpers.snapshot(self.store)
                    with self.assertRaises(C.StoreError):
                        normalize.write(self.store, plan)
                    self.assertEqual(helpers.snapshot(self.store), before)   # 1つのファイルにも書かない
                    self.ws.assert_no_private_data(self)

    def test_unmatched_row_with_position_keeps_only_name(self):
        # 位置があってもどのスポットにも結べない行：対象名（場所の名前）だけを残し、位置は書かない
        self.go("mock-places", "places.csv")
        rows = [r for r in self.ws.rows(os.path.join("staging", "discovery_obs.csv")) if r["match"] == "unmatched"]
        self.assertEqual(len(rows), 1)
        self.assertIn("対象名：名前のない広場", rows[0]["note"])
        self.ws.assert_no_private_data(self)


class TestValidate(Base):
    def test_raw_folder_is_error(self):
        os.makedirs(os.path.join(self.store, "raw", "mock-photos"))
        errors, _ = self.validate_errors()
        self.assertTrue(any(f == "raw/" for f, _ in errors))

    def test_filled_columns_are_errors_everywhere(self):
        self.go("mock-photos", "photos.csv")
        cols = C.STORE_COLUMNS["discovery_source_details.csv"]
        bad = ",".join({"obs_id": "D-000001", "external_id": "x1", "author_id": "", "source_url": "",
                        "license": "CC BY", "published_at": "", "raw_reference": ""}[c] for c in cols)
        for rel in (os.path.join("staging", "discovery_source_details.csv"), "discovery_source_details.csv",
                    os.path.join("backup", "20270101-000000-apply01", "discovery_source_details.csv")):
            os.makedirs(os.path.dirname(os.path.join(self.store, rel)) or self.store, exist_ok=True)
            with open(os.path.join(self.store, rel), "a", encoding="utf-8") as f:
                if os.path.getsize(os.path.join(self.store, rel)) == 0:
                    f.write(",".join(cols) + "\n")
                f.write(bad + "\n")
        with open(os.path.join(self.store, "fetch_log.csv"), "a", encoding="utf-8") as f:
            f.write("F20270101-009,mock-photos,,mock,,raw/x.csv,,,,,,,ok,,\n")
        errors, _ = self.validate_errors()
        where = {f for f, m in errors if "保存しない列" in m}
        self.assertEqual(where, {"staging/discovery_source_details.csv", "discovery_source_details.csv",
                                 "backup/20270101-000000-apply01/discovery_source_details.csv", "fetch_log.csv"})

    def test_apply_refuses_old_style_rows(self):
        # 前の作りで作った行（保存しない列に値がある）は、本体にも backup にも入れない
        self.go("mock-photos", "photos.csv")
        st = os.path.join(self.store, "staging", "discovery_source_details.csv")
        header, rows = C.read_csv(st)
        rows[0]["author_id"] = "h:0123456789abcdef"
        with open(st, "w", encoding="utf-8-sig", newline="") as f:
            f.write(C.csv_text(header, rows))
        sheet = self.sheet({rows[0]["obs_id"]: "approve"})
        before = {k: v for k, v in helpers.snapshot(self.store).items() if "review_sheets" not in k}
        with self.assertRaises(review.ReviewError):
            review.apply(sheet, self.store, self.ws.crowd, self.ws.packs)
        after = {k: v for k, v in helpers.snapshot(self.store).items() if "review_sheets" not in k}
        self.assertEqual(after, before)
        self.assertEqual(os.listdir(os.path.join(self.store, "backup")), [])

    def test_leftover_tmp_is_warning(self):
        os.makedirs(os.path.join(self.store, "tmp"))
        _, warnings = self.validate_errors()
        self.assertTrue(any(f == "tmp/" for f, _ in warnings))


class TestTempFiles(Base):
    def test_leftover_tmp_removed_on_next_fetch(self):
        left = os.path.join(self.store, "tmp", "abc")
        os.makedirs(left)
        with open(os.path.join(left, "part.csv"), "w", encoding="utf-8") as f:
            f.write("fake-poster-a,35.0001,135.0001\n")     # 強制終了で残った一時ファイルのつもり
        self.assertEqual(self.go("mock-museum", "museum.csv")["result"], "ok")
        self.assertFalse(os.path.exists(os.path.join(self.store, "tmp")))
        self.ws.assert_no_private_data(self)

    def test_temp_dir_removed_on_success_and_error(self):
        with C.temp_dir(self.store) as d:
            with open(os.path.join(d, "x.csv"), "w") as f:
                f.write("x")
        self.assertFalse(os.path.exists(os.path.join(self.store, "tmp")))
        for exc in (RuntimeError, KeyboardInterrupt):
            with self.assertRaises(exc):
                with C.temp_dir(self.store) as d:
                    with open(os.path.join(d, "x.csv"), "w") as f:
                        f.write("fake-poster-a")
                    raise exc()
            self.assertFalse(os.path.exists(os.path.join(self.store, "tmp")))

    def test_normal_fetch_makes_no_temp_files(self):
        made = []
        orig = C.temp_dir.__enter__

        def spy(self_):
            made.append(self_.path)
            return orig(self_)
        C.temp_dir.__enter__ = spy
        try:
            self.load_all()
        finally:
            C.temp_dir.__enter__ = orig
        self.assertEqual(made, [])


class TestFailures(Base):
    def test_error_while_normalizing_writes_no_rows(self):
        orig = M.match_target

        def broken(*a, **k):
            raise RuntimeError("fake-poster-a 35.0001")   # 元の値を含む誤りの文
        M.match_target = broken
        try:
            with self.assertRaises(RuntimeError):
                self.go("mock-photos", "photos.csv")
        finally:
            M.match_target = orig
        self.assertEqual(self.ws.rows(os.path.join("staging", "discovery_obs.csv")), [])
        self.assertEqual(self.ws.rows(os.path.join("staging", "discovery_source_details.csv")), [])
        log = self.ws.rows("fetch_log.csv")
        self.assertEqual([r["result"] for r in log], ["error"])
        self.assertIn("RuntimeError", log[0]["note"])     # 誤りの種類だけ。誤りの文（元の値）は残さない
        self.ws.assert_no_private_data(self)

    def test_interrupt_while_normalizing_writes_nothing(self):
        orig = M.match_target

        def interrupted(*a, **k):
            raise KeyboardInterrupt
        M.match_target = interrupted
        try:
            with self.assertRaises(KeyboardInterrupt):
                self.go("mock-photos", "photos.csv")
        finally:
            M.match_target = orig
        self.assertEqual(self.ws.rows(os.path.join("staging", "discovery_obs.csv")), [])
        self.ws.assert_no_private_data(self)

    def test_crash_between_staging_and_log(self):
        orig = C.append_rows

        def crash(path, columns, rows):
            if path.endswith("fetch_log.csv"):
                raise SystemExit("強制終了")
            return orig(path, columns, rows)
        C.append_rows = crash
        try:
            with self.assertRaises(SystemExit):
                self.go("mock-museum", "museum.csv")
        finally:
            C.append_rows = orig
        staged = self.ws.rows(os.path.join("staging", "spot_obs.csv"))
        self.assertEqual({r["fetch_id"] for r in staged}, {"F20270301-001"})
        self.assertEqual(self.ws.rows("fetch_log.csv"), [])
        # 同じファイルをもう一度：記録がないので取り込めるが、取得の id は重ならない
        row = self.go("mock-museum", "museum.csv")
        self.assertEqual((row["result"], row["fetch_id"]), ("ok", "F20270301-002"))
        flags = {}
        for r in check.run(self.store, self.ws.crowd):
            flags.setdefault(r["obs_id"], []).append(r["flag"].split(":", 1)[0])
        self.assertIn("no_fetch_log", flags["O-000001"])
        self.assertIn("duplicate", flags["O-000006"])      # 2回目の行は1回目の行の重複として知らせる
        self.ws.assert_no_private_data(self)

    def test_failed_apply_leaves_nothing_private(self):
        self.load_all()
        photo = next(r["obs_id"] for r in self.ws.rows(os.path.join("staging", "discovery_obs.csv"))
                     if r["metric"] == "photo_count" and r["status"] == "pending" and r["spot_key"])
        sheet = self.sheet({"O-000001": "approve", photo: "approve"})
        count = {"n": 0}

        def flaky(src, dst):
            count["n"] += 1
            if count["n"] == 2:
                raise OSError("わざと失敗")
            os.replace(src, dst)
        review._replace = flaky
        with self.assertRaises(OSError):
            review.apply(sheet, self.store, self.ws.crowd, self.ws.packs)
        self.ws.assert_no_private_data(self)
        self.assertEqual(self.ws.rows("discovery_source_details.csv"), [])


if __name__ == "__main__":
    unittest.main()
