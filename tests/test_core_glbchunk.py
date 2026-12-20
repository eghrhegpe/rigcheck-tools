# -*- coding: utf-8 -*-
"""core.glbchunk 回归：纯 stdlib，验证编解码与 tools/glb 兼容转发。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import glbchunk
from tools.glb import glbchunk as compat


def main():
    assert compat.load is glbchunk.load
    assert compat.parse_strict is glbchunk.parse_strict
    assert compat.read_accessor is glbchunk.read_accessor

    doc = {"asset": {"version": "2.0"}, "nodes": []}
    raw = glbchunk.encode_bytes(doc, b"\x01\x02\x03")
    js, binc = glbchunk.load_bytes(raw)
    assert js == doc and binc == b"\x01\x02\x03\x00", (js, binc)
    assert compat.encode_bytes(doc, b"\x01\x02\x03") == raw

    print("core glbchunk OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())