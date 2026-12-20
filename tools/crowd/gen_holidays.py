# 祝日表（crowd/holidays.csv）から、アプリと学習のスクリプトの祝日表を作る（開発者のPCで実行する）
#
# 使い方（作業フォルダで）：
#   python tools/crowd/gen_holidays.py --check   … 比べて違いを表示するだけ（ファイルは書き換えない）
#   python tools/crowd/gen_holidays.py --write   … js/crowd.js と tools/train_crowd.py の祝日表を書き換える
#
# - 祝日表を直すときは crowd/holidays.csv だけを直し、--write で書き出す（js・py の祝日表は手で直さない）
# - --check：違いがあっても誤りにはしない（終了コード0）。祝日表が読めないときだけ終了コード2
# - --write：書き換えるのは祝日表の部分だけ。ほかの行は変えない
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
PER_LINE = 7   # 1行に並べる日付の数


def extract(path, pattern):
    """ファイルの中の祝日表から日付を取り出す。見つからなければ None"""
    with open(path, encoding="utf-8") as f:
        m = re.search(pattern, f.read(), re.S | re.M)
    return set(DATE_IN_TEXT.findall(m.group(1))) if m else None


def compare(csv_dates, file_dates):
    """(holidays.csv にだけある日, ファイルにだけある日)"""
    return sorted(csv_dates - file_dates), sorted(file_dates - csv_dates)


def render(dates, indent):
    """日付の並びを、祝日表の中身（年ごとに改行、1行7つまで）の文字にする"""
    lines = []
    for year in sorted({d[:4] for d in dates}):
        ds = [d for d in sorted(dates) if d.startswith(year)]
        for i in range(0, len(ds), PER_LINE):
            lines.append(indent + ", ".join(f'"{d}"' for d in ds[i:i + PER_LINE]) + ",")
    return "\n" + "\n".join(lines) + "\n"


def write(path, pattern, dates):
    """祝日表の部分だけを書き換える。変わったら True"""
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    m = re.search(pattern, text, re.S | re.M)
    if not m:
        raise ValueError(f"{path} に祝日表が見つかりません")
    if path.endswith(".js"):
        body = render(dates, "    ")[:-1].rstrip(",") + "\n  "   # js：最後の「,」は付けない
    else:
        body = render(dates, "    ")
    new = text[:m.start(1)] + body + text[m.end(1):]
    if new == text:
        return False
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(new)
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="祝日表を比べる／書き出す")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true", help="違いを表示するだけ")
    g.add_argument("--write", action="store_true", help="js/crowd.js と tools/train_crowd.py の祝日表を書き換える")
    ap.add_argument("--holidays", default=os.path.join(C.CROWD_DIR, "holidays.csv"))
    ap.add_argument("--targets", nargs="*", help=argparse.SUPPRESS)   # テスト用：書き換えるファイルを差し替える
    a = ap.parse_args(argv)

    _, rows = C.read_csv(a.holidays)
    csv_dates = {r["date"] for r in rows}
    if not csv_dates:
        print("祝日表（holidays.csv）が読めません")
        return 2
    targets = TARGETS
    if a.targets:
        targets = [(os.path.basename(p), p, pat) for p, (_, _, pat) in zip(a.targets, TARGETS)]
    print(f"holidays.csv：{min(csv_dates)}〜{max(csv_dates)}（{len(csv_dates)}日）")
    for name, path, pattern in targets:
        got = extract(path, pattern)
        if got is None:
            print(f"{name}：祝日表が見つかりません")
            return 2
        if a.write:
            changed = write(path, pattern, csv_dates)
            print(f"{name}：{'書き換えました' if changed else '変更なし（すでに同じ）'}（{len(csv_dates)}日）")
            continue
        only_csv, only_file = compare(csv_dates, got)
        print(f"\n{name}：{(min(got) + '〜' + max(got)) if got else '（空）'}（{len(got)}日）")
        if not only_csv and not only_file:
            print("  違いなし")
        if only_csv:
            print(f"  holidays.csv にだけある日（{len(only_csv)}日）：{' '.join(only_csv)}")
        if only_file:
            print(f"  {name} にだけある日（{len(only_file)}日）：{' '.join(only_file)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
