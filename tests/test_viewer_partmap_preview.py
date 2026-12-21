# -*- coding: utf-8 -*-
"""partmap 低成本预览元数据：有 PNG 才给直链与体积/像素；缺图绝不编造 URL。"""
import json
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.viewer import viewer_serve as vs  # noqa: E402
from tools.viewer.mesh_preview import render_preview  # noqa: E402


def _png(w=4, h=3):
    raw = b"".join(b"\x00" + b"\x30\x78\xa0\xff" * w for _ in range(h))
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _glb_triangle():
    xyz = struct.pack("<9f", 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 2.0, 0.0)
    idx = struct.pack("<3H", 0, 1, 2)
    body = xyz + idx + b"\x00\x00"
    doc = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "translation": [1.0, 0.0, 0.0]}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
             "min": [0.0, 0.0, 0.0], "max": [1.0, 2.0, 0.0]},
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 36},
            {"buffer": 0, "byteOffset": 36, "byteLength": 6},
        ],
        "buffers": [{"byteLength": 42}],
    }
    raw = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    raw += b" " * ((4 - len(raw) % 4) % 4)
    total = 12 + 8 + len(raw) + 8 + len(body)
    return (struct.pack("<4sII", b"glTF", 2, total)
            + struct.pack("<I4s", len(raw), b"JSON") + raw
            + struct.pack("<I4s", len(body), b"BIN\x00") + body)


class PartmapPreviewTest(unittest.TestCase):
    def _run(self, with_png):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "角色" / "v1.obj"
            src.parent.mkdir(parents=True)
            src.write_text("v 0 0 0\n", encoding="ascii")
            pdir = root / "角色_parts"
            pdir.mkdir()
            if with_png:
                (pdir / "front.png").write_bytes(_png())
            (pdir / "v1_p_meta.json").write_text(json.dumps({
                "in": "v1.obj", "tag": "v1_p", "total_parts": 1, "pngs": ["front.png"]}),
                encoding="utf-8")
            rec = {"dir": "角色", "model_dirs": [{"dir": "角色", "objs": ["v1.obj"]}]}
            with mock.patch.object(vs, "_status_asset", return_value=rec), \
                 mock.patch.object(vs, "REPORTS", td), \
                 mock.patch.object(vs, "_asset_file", side_effect=lambda _a, p: str(root / p)):
                out = vs._partmap("角色")
            row = next(r for r in out["pngs"] if r.get("tag") == "v1_p")
            return row, out

    def test_existing_png_exposes_preview_url_and_dimensions(self):
        row, out = self._run(True)
        self.assertEqual(row["preview"], "/_rigcheck/reports/角色_parts/front.png")
        self.assertEqual(row["preview_bytes"], len(_png()))
        self.assertEqual((row["preview_w"], row["preview_h"]), (4, 3))
        vrow = out["variants"][0]
        self.assertEqual(vrow["preview_url"], "/api/mesh-preview?dir=%E8%A7%92%E8%89%B2&obj=v1.obj&exact=1")

    def test_missing_png_returns_null_preview_without_fake_url(self):
        row, out = self._run(False)
        self.assertIsNone(row["preview"])
        self.assertEqual(row["preview_bytes"], 0)
        self.assertIsNone(row["preview_w"])
        self.assertIsNone(row["preview_h"])
        self.assertTrue(out["variants"][0]["preview_url"].startswith("/api/mesh-preview?"))

    def test_mesh_preview_renders_obj_and_glb_png_without_blender(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "tri.obj"
            fp.write_text("v 0 0 0\nv 1 0 0\nv 0 2 0\nv 1 2 0\nf 1 2 4 3\n", encoding="ascii")
            body = render_preview(str(fp), width=64, height=48)
            glbp = Path(td) / "tri.glb"
            glbp.write_bytes(_glb_triangle())
            gbody = render_preview(str(glbp), width=64, height=48)
        for b in (body, gbody):
            self.assertTrue(b.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(struct.unpack(">II", b[16:24]), (64, 48))


if __name__ == "__main__":
    unittest.main()
