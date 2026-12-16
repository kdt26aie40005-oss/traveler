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
