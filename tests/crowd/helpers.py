# テストの共通の準備
# - tools/crowd を読み込めるようにする
# - テスト中はネットに接続させない（つながろうとしたらテストを失敗にする）
# - 見本のファイル（fixtures）を一時フォルダに写して、テストごとに書き換えられるようにする
import os
import shutil
import socket
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
FIXTURES = os.path.join(HERE, "fixtures")
sys.path.insert(0, os.path.join(ROOT, "tools", "crowd"))

NETWORK_CALLS = []


def _no_network(*args, **kwargs):
    NETWORK_CALLS.append(args)
    raise RuntimeError("テスト中にネットへ接続しようとしました")


socket.socket.connect = _no_network
socket.create_connection = _no_network


class Workspace:
    """fixtures の crowd・packs・obs を一時フォルダに写したもの"""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="crowd-test-")
        for name in ("crowd", "packs", "obs"):
            shutil.copytree(os.path.join(FIXTURES, name), os.path.join(self.dir, name))
        self.crowd = os.path.join(self.dir, "crowd")
        self.packs = os.path.join(self.dir, "packs")
        self.obs = os.path.join(self.dir, "obs")

    def path(self, *p):
        return os.path.join(self.dir, *p)

    def append(self, rel, *lines):
        with open(self.path(rel), "a", encoding="utf-8", newline="") as f:
            for line in lines:
                f.write(line + "\n")

    def write(self, rel, *lines):
        with open(self.path(rel), "w", encoding="utf-8", newline="") as f:
            for line in lines:
                f.write(line + "\n")

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


# ---- 段階3a：取り込みのテストの準備 ----
IMPORT = os.path.join(FIXTURES, "import")
TEST_NOW = "2027-03-01T10:00:00+09:00"


class ImportWorkspace(Workspace):
    """Workspace に、模擬データ用の保存先（名前が -mock で終わる）を足したもの。
    本番の保存先（private-data/crowd）は使わない"""

    def __init__(self, activate=("mock-museum",)):
        super().__init__()
        os.environ["CROWD_TEST_NOW"] = TEST_NOW
        self.store = os.path.join(self.dir, "store-mock")
        if activate:
            self.activate(*activate)
        import init_store
        init_store.init_store(self.store)

    def activate(self, *source_ids):
        """sources.csv の模擬の情報源を、取り込める状態（active・利用条件確認済み）にする"""
        import common as C
        header, rows = C.read_csv(os.path.join(self.crowd, "sources.csv"))
        for r in rows:
            if r["source_id"] in source_ids:
                r.update(status="active", license_status="confirmed", terms_checked_at="2026-12-16")
                if r["acquisition_method"] == "api":
                    r["api_status"] = "available"
        with open(os.path.join(self.crowd, "sources.csv"), "w", encoding="utf-8", newline="") as f:
            f.write(C.csv_text(header, rows))

    def fixture(self, name):
        return os.path.join(IMPORT, name)

    def rows(self, rel):
        import common as C
        if not os.path.exists(os.path.join(self.store, rel)):
            return []
        return C.read_csv(os.path.join(self.store, rel))[1]

    def text(self, rel):
        with open(os.path.join(self.store, rel), encoding="utf-8-sig") as f:
            return f.read()

    def all_text(self):
        """保存先の中のすべての CSV の中身（本文や位置が書かれていないかを確かめる）"""
        out = []
        for base, _, files in os.walk(self.store):
            if os.path.basename(base) == "raw" or os.sep + "raw" + os.sep in base + os.sep:
                continue
            for n in files:
                if n.endswith(".csv"):
                    with open(os.path.join(base, n), encoding="utf-8-sig") as f:
                        out.append(f.read())
        return "\n".join(out)

    def cleanup(self):
        os.environ.pop("CROWD_TEST_NOW", None)
        super().cleanup()


def snapshot(store):
    """保存先のすべてのファイルの中身（バイト列）。処理の前後で同じかを比べる"""
    out = {}
    for base, _, files in os.walk(store):
        for n in files:
            p = os.path.join(base, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, store)] = f.read()
    return out
