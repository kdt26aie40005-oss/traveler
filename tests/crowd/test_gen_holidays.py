# 祝日表の比べ方（gen_holidays.py --check）のテスト。ファイルを書き換えないことも確かめる
import contextlib
import hashlib
import io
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

    # 13. 違いを表示するだけで、誤りにしない・ファイルを書き換えない
    def test_check_shows_differences_without_writing(self):
        before = {path: digest(path) for _, path, _ in G.TARGETS}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = G.main(["--check"])
        self.assertEqual(code, 0)
        self.assertIn("holidays.csv にだけある日", out.getvalue())
        self.assertEqual(before, {path: digest(path) for _, path, _ in G.TARGETS})


if __name__ == "__main__":
    unittest.main()
