# -*- coding: utf-8 -*-
"""test_glb_tex_dump.py — 从内嵌贴图的 GLB 导出 PBR（纯 python，构造假 GLB）

有些件的贴图只嵌在原始 glb 里（实测鞍马小春：智能网格里只有
`鞍马小春-带贴图.glb`，没有独立 jpg）。`glb_tex_dump.py` 从 BIN chunk 里切出
baseColor / normal / metallicRoughness 三槽，交给 texlink 接回材质。

钉住三件事：槽位映射对、没有贴图时 rc=2（不是静默 0）、非 GLB 文件 rc=2。
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tools.glb.glbchunk import encode_bytes  # noqa: E402
from registry import script_file  # noqa: E402
SCRIPT = script_file(HERE, "glb_tex_dump.py")


def _make_glb(tex: bool, trim_declared=0) -> bytes:
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    js = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(png) - trim_declared}],
          "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(png)}],
          "images": [{"bufferView": 0, "mimeType": "image/png"}],
          "textures": [{"source": 0}]}
    m = {"name": "m"}
    if tex:
        m["pbrMetallicRoughness"] = {"baseColorTexture": {"index": 0},
                                     "metallicRoughnessTexture": {"index": 0}}
        m["normalTexture"] = {"index": 0}
    js["materials"] = [m]
    return encode_bytes(js, png)


class GlbTexDump(unittest.TestCase):
    def _run(self, data, name="x.glb"):
        self.assertTrue(SCRIPT.is_file(), f"GLB 贴图入口不存在：{SCRIPT}")
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        src = Path(t.name) / name
        src.write_bytes(data)
        out = Path(t.name) / "out"
        r = subprocess.run([sys.executable, str(SCRIPT), str(src), "--outdir", str(out)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        return r, out

    def test_exports_three_slots(self):
        r, out = self._run(_make_glb(True))
        self.assertEqual(r.returncode, 0, r.stderr)
        names = {p.stem for p in out.iterdir()}
        self.assertEqual(names, {"basecolor", "normal", "mr"})

    def test_declared_end_cannot_borrow_padding(self):
        r, out = self._run(_make_glb(True, trim_declared=1))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(list(out.iterdir()), [])

    def test_no_texture_is_rc2(self):
        r, _ = self._run(_make_glb(False))
        self.assertEqual(r.returncode, 2)
        self.assertIn("没有任何 texture", r.stdout)

    def test_not_a_glb_is_rc2(self):
        r, _ = self._run(b"not a glb at all")
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
