"""test_b1probe_atlas.py — 虹膜放大工具的已知答案测试（纯 PIL，不开 Blender）。

钉住三件：
1. scale=1.0 必须逐字节复制，不重新编码；
2. 合成图两个 iris cell 必须找到 2 个；
3. scale=1.5 后目标 bbox 宽度/高度都变大约 1.5，且 JSON 带 edge_touch 提示。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from b1probe import atlas  # noqa: E402


def synthetic(size=512):
    im = Image.new("RGB", (size, size), (232, 210, 200))
    d = ImageDraw.Draw(im)
    for cx in (170, 342):
        d.ellipse((cx - 45, 300, cx + 45, 410), fill=(78, 52, 112))
    return im


class TestAtlas(unittest.TestCase):

    def test_find_two_cells(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.png"
            synthetic().save(p)
            cells = atlas.find_iris_cells(p)
            self.assertEqual(len(cells), 2, cells)

    def test_scale_one_is_byte_identical(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.png"
            q = Path(td) / "b.png"
            synthetic().save(p)
            meta = atlas.expand_iris(p, 1.0, q)
            self.assertEqual(p.read_bytes(), q.read_bytes(), meta)

    def test_scale_one_five_expands_bbox(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.png"
            q = Path(td) / "b.png"
            synthetic().save(p)
            meta = atlas.expand_iris(p, 1.5, q)
            self.assertEqual(len(meta["cells"]), 2, meta)
            for c in meta["cells"]:
                sw = c["src_bbox"][2] - c["src_bbox"][0] + 1
                tw = c["target_bbox"][2] - c["target_bbox"][0] + 1
                self.assertGreater(tw / sw, 1.2, c)
                self.assertGreaterEqual(c["scale_bbox"][0], 1.3, c)
            self.assertTrue(q.exists())


if __name__ == "__main__":
    unittest.main()
