# 取り込んだデータの保存先を用意する（フォルダと、見出しだけのファイル）
#
# 使い方（作業フォルダで）：
#   python tools/crowd/init_store.py --store private-data/crowd-mock   … 模擬データで試す保存先
#   python tools/crowd/init_store.py                                   … 本番の保存先（private-data/crowd）
#
# 決まり：
#   - すでにあるファイルは、中身があってもなくても開かない（「既存のため作らない」と出す）
#   - 作るときも「なければ作る（あれば失敗する）」開き方にして、あとから同時に作られた物も上書きしない
#   - 承認の途中の印（.apply.lock）があれば何もしない
#   - 原本の保存フォルダ raw/ は作らない（2026-12-20 の方針：原本は保存しない）
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

# 見出しだけで作るファイル（保存先の直下）
INIT_FILES = ("fetch_log.csv", "spot_obs.csv", "region_obs.csv", "discovery_obs.csv",
              "discovery_source_details.csv", "reviews.csv", "admin_observations.csv")


def init_store(store):
    """保存先を用意する。(作った物, 既存のため作らなかった物) を返す"""
    if os.path.exists(C.lock_path(store)):
        C.assert_unlocked(store)
    made, kept = [], []
    for d in C.STORE_DIRS:
        p = os.path.join(store, d)
        if os.path.isdir(p):
            kept.append(d + "/")
        else:
            os.makedirs(p)
            made.append(d + "/")
    for name in INIT_FILES:
        p = C.store_file(store, name)
        if os.path.exists(p):
            kept.append(name)
            continue
        try:
            with open(p, "x", encoding="utf-8-sig", newline="") as f:   # x：あれば失敗する（上書きしない）
                f.write(C.csv_text(C.STORE_COLUMNS[name], []))
            made.append(name)
        except FileExistsError:
            kept.append(name)
    return made, kept


def main(argv=None):
    ap = argparse.ArgumentParser(description="取り込んだデータの保存先を用意する（既存のファイルは変えない）")
    ap.add_argument("--store", default=C.STORE_DIR, help="保存先（指定しなければ private-data/crowd）")
    a = ap.parse_args(argv)
    try:
        made, kept = init_store(a.store)
    except C.StoreError as e:
        print(f"止めました：{e}")
        return 1
    print(f"保存先：{a.store}")
    for m in made:
        print(f"  作成：{m}")
    for k in kept:
        print(f"  既存のため作らない：{k}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
