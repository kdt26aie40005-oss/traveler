# 祝日表の比べ方（gen_holidays.py --check）と書き出し（--write）のテスト
import contextlib
import hashlib
import io
import os
import shutil
import tempfile
import unittest

import helpers  # noqa: F401
import gen_holidays as G


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class GenHolidaysTest(unittest.TestCase):
    def test_extract_from_real_files(self):
        for name, path, pattern in G.TARGETS:
            got = G.extract(path, pattern)
            self.assertIsNotNone(got, name)
            self.assertIn("2027-03-22", got, name)

    def test_compare(self):
        only_csv, only_file = G.compare({"2027-01-01", "2027-05-03"}, {"2027-01-01", "2026-01-01"})
        self.assertEqual(only_csv, ["2027-05-03"])
        self.assertEqual(only_file, ["2026-01-01"])

    # 13. --check は表示するだけで、ファイルを書き換えない。段階2で書き出したので、今は違いがない
    def test_check_without_writing_and_no_differences(self):
        before = {path: digest(path) for _, path, _ in G.TARGETS}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = G.main(["--check"])
        self.assertEqual(code, 0)
        self.assertNotIn("にだけある日", out.getvalue())
        self.assertEqual(out.getvalue().count("違いなし"), len(G.TARGETS))
        self.assertEqual(before, {path: digest(path) for _, path, _ in G.TARGETS})

    def test_real_tables_match_holidays_csv(self):
        _, rows = G.C.read_csv(os.path.join(G.C.CROWD_DIR, "holidays.csv"))
        csv_dates = {r["date"] for r in rows}
        for name, path, pattern in G.TARGETS:
            self.assertEqual(G.extract(path, pattern), csv_dates, name)

    # --write：違う祝日表を書き戻せる・祝日表の外の行は変えない・2回目は変更なし
    def test_write_on_copies(self):
        d = tempfile.mkdtemp(prefix="holidays-test-")
        try:
            copies = []
            for _, path, _ in G.TARGETS:
                p = os.path.join(d, os.path.basename(path))
                shutil.copy(path, p)
                copies.append(p)
            hol = os.path.join(d, "holidays.csv")
            with open(hol, "w", encoding="utf-8") as f:
                f.write("date,name,note\n2030-01-01,元日,テスト\n2030-01-14,成人の日,テスト\n")
            with open(copies[0], encoding="utf-8") as f:
                js_before = f.read()
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = G.main(["--write", "--holidays", hol, "--targets", *copies])
            self.assertEqual(code, 0)
            self.assertEqual(out.getvalue().count("書き換えました"), 2)
            for p, (_, _, pattern) in zip(copies, G.TARGETS):
                self.assertEqual(G.extract(p, pattern), {"2030-01-01", "2030-01-14"})
            with open(copies[0], encoding="utf-8") as f:
                js_after = f.read()
            # 祝日表の外（ファイルの最初と最後）は変わらない
            self.assertEqual(js_before.split("const HOLIDAYS")[0], js_after.split("const HOLIDAYS")[0])
            self.assertEqual(js_before.split("]);", 1)[1], js_after.split("]);", 1)[1])
            self.assertIn('"2030-01-01", "2030-01-14"\n  ]);', js_after)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                G.main(["--write", "--holidays", hol, "--targets", *copies])
            self.assertEqual(out.getvalue().count("変更なし"), 2)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
