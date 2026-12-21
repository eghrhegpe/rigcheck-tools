# -*- coding: utf-8 -*-
"""bind_views 真实资产出图回归：foot_rigid.blend 实渲两视角并产出汇总表。

真出图才覆盖得到相机取景/Workbench alpha/裁边守门/汇总表命令行这条链路。
foot_rigid 是 2m 立方体包围盒：旧取景用 max(hi-lo)*margin 当 ortho_scale，
竖幅里横向可见宽只有 跨度×aspect，第一次真渲就被 assert_framed 拦下。

用法：python3 -m unittest tests.test_bind_views_blender -v
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from infrastructure.registry.blender_path import try_find  # noqa: E402

VIEWS = ROOT / "bind" / "bind_views.py"
ASSET = ROOT / "fixtures" / "foot_rigid.blend"


class TestBindViewsBlenderRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_real_asset_render_sheet_and_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            r = subprocess.run(
                [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                 str(ASSET), "-P", str(VIEWS), "--",
                 "--outdir", td, "--tag", "foot", "--preset", "parts",
                 "--views", "front,right", "--res", "140x200"],
                capture_output=True, text=True, timeout=240, cwd=str(ROOT))
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, log[-3000:])
            self.assertNotIn("Traceback", log)
            self.assertIn("VIEWS  SHEET 1 页", log)
            idx = Path(td) / "foot_index.json"
            self.assertTrue(idx.is_file(), str(idx))
            doc = json.loads(idx.read_text(encoding="utf-8"))
            self.assertEqual(doc["columns"], ["front", "right"])
            self.assertEqual(len(doc["rows"]), 1)
            self.assertEqual(doc["rows"][0]["state"], "rest")
            for v in ("front", "right"):
                tile = Path(doc["rows"][0]["tiles"][v])
                self.assertTrue(tile.is_file(), str(tile))
                self.assertGreater(tile.stat().st_size, 1000)
            self.assertTrue((Path(td) / "foot_sheet.png").is_file())
            self.assertTrue((Path(td) / "manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
