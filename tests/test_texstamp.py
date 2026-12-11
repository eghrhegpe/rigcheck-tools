# -*- coding: utf-8 -*-
"""test_texstamp.py — 账里补 `glb_tex` 的两个基础件：读图尺寸、判断包属于哪套服装

`glb_tex` 要记「用哪套包 + 实际分辨率 + 各通道 sha」，所以两件小事必须先对：
① 从文件头读出真实像素（不能信目录名——实测标 8K 的包实际是 4096²）；
② 判断包属于哪个服装（决定能不能给这件用，防止校服拿到和服贴图）。
"""
from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import run as runmod  # noqa: E402


def _jpg(w, h):
    return (b"\xff\xd8" + b"\xff\xc0" + b"\x00\x11\x08"
            + struct.pack(">HH", h, w) + b"\x00" * 16)


def _png(w, h):
    return (b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR"
            + struct.pack(">II", w, h) + b"\x00" * 8)


class ImgSize(unittest.TestCase):
    def test_jpg(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "a.jpg"
            p.write_bytes(_jpg(4096, 4096))
            self.assertEqual(runmod._img_size(p), (4096, 4096))

    def test_png(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "a.png"
            p.write_bytes(_png(2048, 1024))
            self.assertEqual(runmod._img_size(p), (2048, 1024))


class PackScope(unittest.TestCase):
    def test_asset_level_pack_is_empty_scope(self):
        """芦花/莲：包直接在 生成源（tripo3d-p2）/贴图生成* → 任何服装可用。"""
        root = Path("/x/芦花")
        self.assertEqual(runmod._pack_scope(root / "生成源（tripo3d-p2）" / "贴图生成（8Kpbr）", root), "")

    def test_outfit_level_pack_returns_outfit(self):
        root = Path("/x/丛雨")
        self.assertEqual(runmod._pack_scope(root / "私服" / "生成源（tripo3d-p2）" / "贴图生成（2Kpbr）", root),
                         "私服")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
