# -*- coding: utf-8 -*-
"""test_uv_atlas_match.py — 图集匹配入口参数兼容钉桩。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_atlas_match as AM


def _fixtures(tmp_path):
    obj = tmp_path / "a.obj"
    obj.write_text(
        "vt 0.2 0.2\nvt 0.8 0.2\nvt 0.8 0.8\nvt 0.2 0.8\n"
        "f 1/1 2/2 3/3\nf 1/1 3/3 4/4\n", encoding="utf-8")
    atlas = tmp_path / "atlas.png"
    im = Image.new("RGB", (64, 64), (0, 0, 0))
    ImageDraw.Draw(im).rectangle([12, 12, 51, 51], fill=(200, 180, 170))
    im.save(atlas)
    return str(obj), str(atlas)


def _strip_vis(result):
    out = dict(result)
    vis = out.pop("_vis")
    assert np.array_equal(np.asarray(vis), np.asarray(result["_vis"]))
    return out


def _fails(fn, error):
    try:
        fn()
    except error:
        return True
    return False


def test_normalize_match_params_and_call_modes_equivalence(tmp_path):
    obj, atlas = _fixtures(tmp_path)
    base = AM.normalize_match_params()
    assert base == {"res": 1024, "erode": 2, "min_cover": 0.97, "min_fill": 0.55}
    opts = {"res": 32, "erode": 0, "min_cover": 0.9, "min_fill": 0.5}
    rk = AM.match(obj, atlas, **opts)
    rp = AM.match(obj, atlas, params=opts)
    assert _strip_vis(rk) == _strip_vis(rp)
    assert rk["verdict"] == "MATCH" and rk["cover_eroded"] == 1.0
    assert _strip_vis(AM.match(obj, atlas, params={"res": 32}, erode=0))
    assert AM.match(obj, atlas, params={}) == AM.match(obj, atlas, params=None)
    assert _fails(lambda: AM.normalize_match_params({"not_a_param": 1}), ValueError)
    assert _fails(lambda: AM.normalize_match_params(not_a_param=1), TypeError)
    assert _fails(lambda: AM.match(obj, atlas, *opts.values()), TypeError)
    assert _fails(lambda: AM.match(obj, atlas, 32), TypeError)
    assert _fails(lambda: AM.match(obj, atlas, 32, res=32), TypeError)
    assert _fails(lambda: AM.match(obj, atlas, 32, params={"res": 32}), TypeError)
    assert _fails(lambda: AM.match(obj, atlas, foo=1), TypeError)
    assert _fails(lambda: AM.match(obj, atlas, 32, 0, 0.9, 0.5, 1), TypeError)


class TestUvAtlasMatch(unittest.TestCase):
    """pytest tmp_path 风格函数在 testrun 下补标准 unittest 入口。"""

    def test_normalize_match_params_and_call_modes_equivalence(self):
        with tempfile.TemporaryDirectory() as d:
            test_normalize_match_params_and_call_modes_equivalence(Path(d))
