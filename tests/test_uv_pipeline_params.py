# -*- coding: utf-8 -*-
"""uv_regen.regen / uv_swap.run_swap 参数调用模式与旧位置兼容回归。"""
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_regen as R
from tools.uv import uv_swap as S


def _write_obj(path):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n"
                 "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
                 "f 1/1 2/2 3/3\nf 1/1 3/3 4/4\n")


class TestPipelineParamModes(unittest.TestCase):
    def test_regen_param_modes_and_bind_legacy(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "a.obj")
            _write_obj(src)
            kw = dict(engine="optcuts", upper_bound=2.5, pack=True, pack_margin=0.002,
                      protect=None, seam_weight=8, uvgami=R.DEFAULT_UVGAMI,
                      blender=R.DEFAULT_BLENDER, do_tidy=True, log=None)
            a = R.regen(src, os.path.join(d, "a.obj"), engine="none", pack=False, do_tidy=True)
            b = R.regen(src, os.path.join(d, "a.obj"), params={"engine": "none", "pack": False, "do_tidy": True})
            c = R.regen(src, os.path.join(d, "a.obj"), "none", 2.5, False, 0.002, None, 8,
                        R.DEFAULT_UVGAMI, R.DEFAULT_BLENDER, True, None)
            self.assertEqual(a["steps"], b["steps"])
            self.assertEqual(a["steps"], c["steps"])
            self.assertEqual(a["metrics"], b["metrics"])
            self.assertEqual(a["metrics"], c["metrics"])
            self.assertEqual(R.normalize_regen_params(), kw)
            with self.assertRaisesRegex(TypeError, "unknown regen params"):
                R.regen(src, src, bogus=1)
            with self.assertRaisesRegex(ValueError, "unknown regen params"):
                R.regen(src, src, params={"bogus": 1})
            with self.assertRaisesRegex(TypeError, "got multiple values for argument 'engine'"):
                R.regen(src, src, "none", engine="none")
            with self.assertRaisesRegex(TypeError, "takes at most 10 positional config arguments"):
                R.regen(src, src, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11)

    def test_run_swap_param_modes_and_bind_legacy(self):
        calls = []

        def fake_capture(cmd, timeout=None):
            calls.append((list(cmd), timeout))
            return SimpleNamespace(returncode=0,
                                   stdout="SWAP uv_written=4 mismatched_faces=1\nSWAPSTATS {\"charts\": 2}\n",
                                   stderr="")

        kw = dict(out_blend="/o.blend", checker="/c.png", baked="/b.png", res=512,
                  q=1e-3, blender="/B", timeout=30, tex=["/t1.png", "/t2.png"])
        args = ("/a.blend", "body", "/old.obj", "/new.obj")
        with patch.object(S.blender_path, "blender_argv", lambda *a, **k: ["B"]), \
                patch.object(S, "run_capture", fake_capture):
            a = S.run_swap(*args, **kw)
            b = S.run_swap(*args, params=kw)
            c = S.run_swap(*args, *kw.values())
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        self.assertEqual(len(calls), 3)
        self.assertTrue(calls[0][0] == calls[1][0] == calls[2][0])
        self.assertTrue(calls[0][1] == calls[1][1] == calls[2][1] == 30)
        self.assertEqual(S.normalize_run_swap_params()["blender"], S.DEFAULT_BLENDER)
        with self.assertRaisesRegex(TypeError, "unknown run_swap params"):
            S.run_swap(*args, bogus=1)
        with self.assertRaisesRegex(ValueError, "unknown run_swap params"):
            S.run_swap(*args, params={"bogus": 1})
        with self.assertRaisesRegex(TypeError, "got multiple values for argument 'out_blend'"):
            S.run_swap(*args, "/o", out_blend="/o")
        with self.assertRaisesRegex(TypeError, "takes at most 8 positional config arguments"):
            S.run_swap(*args, 1, 2, 3, 4, 5, 6, 7, 8, 9)
        with self.assertRaises(TypeError):
            S.run_swap("/a.blend", "body", "/old.obj")


if __name__ == "__main__":
    unittest.main()
