"""test_genintake_layout.py — 入库落点与 FBX UV 保留的回归（2026-12-07）

两件历史问题：
1) genintake 默认 dst 是资产级 `生成源（tripo3d-p2）/智能网格`。多服装资产再按默认收件，
   生成源会落在服装层之外（layout_audit A2 硬红、变体归属分不开）。本测试钉住：
   资产已有 ≥2 个服装层时，默认/资产级 dst 必须在写盘前被拦下；显式 `<服装>/…` 放行。
2) tools/part/fbx_to_obj.py 曾写死 `export_uv=False`，FBX 原生 UV 在入库转换时被丢掉（UV 件读成白模）。
   本测试静态钉住导出参数，防止再把 UV 关回去。

跑法：python _rigcheck\\run.py selftest --only genintake_layout
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.asset import genintake  # noqa: E402

OBJ = "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"


def _tree(td: str, outfits=("私服", "甜品店服")) -> tuple[Path, Path]:
    root = Path(td) / "rigcheck-assets"
    adir = root / "角色"
    for o in outfits:
        (adir / o / "参考图").mkdir(parents=True)
        (adir / o / "生成源（tripo3d-p2）" / "智能网格").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root, adir


def _run(root: Path, adir: Path, dst, obj: Path):
    a = argparse.Namespace(root=str(root), asset=adir.name, zips=[str(obj)],
                           dst=dst, force=False)
    return genintake.run(a)


class T1_多服装禁止资产级生成源(unittest.TestCase):
    def test_default_dst_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            root, adir = _tree(td)
            obj = Path(td) / "x.obj"
            obj.write_text(OBJ, encoding="utf-8")
            with self.assertRaises(SystemExit) as cm:
                _run(root, adir, None, obj)
            msg = str(cm.exception)
            self.assertIn("服装层", msg)
            self.assertIn("--dst", msg)
            self.assertFalse((adir / "生成源（tripo3d-p2）").exists(), "拦截前不许写盘")

    def test_explicit_outfit_dst_allowed(self):
        with tempfile.TemporaryDirectory() as td:
            root, adir = _tree(td)
            obj = Path(td) / "x.obj"
            obj.write_text(OBJ, encoding="utf-8")
            rc = _run(root, adir, "甜品店服/生成源（tripo3d-p2）/智能网格", obj)
            self.assertEqual(rc, 0)
            self.assertTrue((adir / "甜品店服/生成源（tripo3d-p2）/智能网格/x-v1.obj").is_file())


class T2_FBX转换保留UV(unittest.TestCase):
    def test_export_uv_enabled(self):
        src = (HERE / "tools/part/fbx_to_obj.py").read_text(encoding="utf-8")
        self.assertIn("export_uv=True", src)
        self.assertNotIn("export_uv=False", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
