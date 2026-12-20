# 情報源ごとの読み方（adapter）。取得先を変えるときは、ここに読み方を足すだけにする（設計書第4版④・⑤の6）
#
# 段階3aにあるのは模擬の読み方（mock）だけ。本物の取得先の読み方（flickr.py など）は段階3b・6で足す。
# 読み方がない情報源は、fetch.py が取り込みを止める。
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common as C  # noqa: E402

from . import mock  # noqa: E402


class AdapterError(Exception):
    """元のファイルが読めない（壊れている・形が違う）。
    この文は fetch_log.csv の note に残るので、元のファイルの中身（値）は入れない"""


ADAPTERS = {mock.PARSER: mock}


def parser_for(source_id):
    """その情報源の読み方の名前（fetch_log.csv の parser 列）。なければ None"""
    if C.is_mock_source(source_id):
        return mock.PARSER
    return None


def get(parser):
    return ADAPTERS.get(parser)
