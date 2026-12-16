# 祝日表（crowd/holidays.csv）と、アプリ・学習のスクリプトに書いてある祝日表を比べる（開発者のPCで実行する）
#
# 使い方（作業フォルダで）：
#   python tools/crowd/gen_holidays.py --check
#
# - 今は「比べて違いを表示する」だけで、ファイルは書き換えない（段階1）
# - js/crowd.js と tools/train_crowd.py の祝日表を holidays.csv から書き出すのは段階2で行う
# - 違いがあっても誤りにはしない（終了コード0）。祝日表が読めないときだけ終了コード2
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

TARGETS = [
    # （表示名, ファイル, 祝日表の始まりと終わり）
    ("js/crowd.js", os.path.join(C.ROOT, "js", "crowd.js"), r"const HOLIDAYS = new Set\(\[(.*?)\]\)"),
    ("tools/train_crowd.py", os.path.join(C.ROOT, "tools", "train_crowd.py"), r"^HOLIDAYS = \{(.*?)\}"),
]
DATE_IN_TEXT = re.compile(r"\d{4}-\d{2}-\d{2}")


def extract(path, pattern):
    """ファイルの中の祝日表から日付を取り出す。見つからなければ None"""
    with open(path, encoding="utf-8") as f:
        m = re.search(pattern, f.read(), re.S | re.M)
    return set(DATE_IN_TEXT.findall(m.group(1))) if m else None


def compare(csv_dates, file_dates):
    """(holidays.csv にだけある日, ファイルにだけある日)"""
    return sorted(csv_dates - file_dates), sorted(file_dates - csv_dates)


def main(argv=None):
    ap = argparse.ArgumentParser(description="祝日表を比べる（段階1は確認だけ）")
    ap.add_argument("--check", action="store_true", help="違いを表示するだけ（今はこれだけ使える）")
    ap.add_argument("--holidays", default=os.path.join(C.CROWD_DIR, "holidays.csv"))
    a = ap.parse_args(argv)

    _, rows = C.read_csv(a.holidays)
    csv_dates = {r["date"] for r in rows}
    if not csv_dates:
        print("祝日表（holidays.csv）が読めません")
        return 2
    print(f"holidays.csv：{min(csv_dates)}〜{max(csv_dates)}（{len(csv_dates)}日）")
    for name, path, pattern in TARGETS:
        got = extract(path, pattern)
        if got is None:
            print(f"{name}：祝日表が見つかりません")
            return 2
        only_csv, only_file = compare(csv_dates, got)
        print(f"\n{name}：{min(got)}〜{max(got)}（{len(got)}日）")
        if not only_csv and not only_file:
            print("  違いなし")
        if only_csv:
            print(f"  holidays.csv にだけある日（{len(only_csv)}日）：{' '.join(only_csv)}")
        if only_file:
            print(f"  {name} にだけある日（{len(only_file)}日）：{' '.join(only_file)}")
    print("\n※ 今はファイルを書き換えません。書き出しは段階2で行います。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
