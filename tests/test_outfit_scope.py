"""test_outfit_scope.py — 读数服装归属单一判据（2026-12-04）。

钉住「版本 1/2/3 按当前服装对齐」的前置条件：每条读数在后端就有 outfit 水印，
前端只是按顶栏服装过滤，不再拿 mtime 前 3 份冒充当前服装的版本。
真树证据：芳乃 reports/uv 三份 area_budget 文件名分别是 居家服/校服/私服，
但旧接口不返回归属，前端只能按 mtime 取前 3 → 私服视图第一份是居家服预算。

跑法：python _rigcheck\\run.py selftest --only outfit_scope
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import registry  # noqa: E402

import rigcheck_util  # noqa: E402
from tools.uv import outfit_scope  # noqa: E402

rigcheck_util.ensure_utf8_stdio()   # docs/143 修复 #6：GBK 控制台下中文断言会抛


# 芳乃 status.json 的最小等价结构（真树字段形态，去掉无关指标）
ASSET = {
    "dir": "千恋万花-朝武芳乃",
    "primary_outfit": "校服",
    "outfits": [{"name": "校服"}, {"name": "私服"}, {"name": "居家服"}],
    "files": {
        "glb": {"raw": "千恋万花-朝武芳乃/校服/绑定工作区（tripo-p2.0）/fangnai_sym_animated.glb"},
        "gen_obj": {"raw": "千恋万花-朝武芳乃/私服/生成源（tripo3d-p2）/智能网格/v4/朝武芳乃-私服-v4.obj"},
        "outfits": {
            "居家服": {"glb": {"raw": "千恋万花-朝武芳乃/居家服/绑定成品/朝武芳乃-居家服-v4_4K.glb"}},
        },
    },
    "generations": [
        {"name": "私服·tripo3d-p2", "outfit": "私服", "dir": "千恋万花-朝武芳乃/私服/生成源（tripo3d-p2）"},
        {"name": "校服·混元3d-3.1", "outfit": "校服", "dir": "千恋万花-朝武芳乃/校服/生成源（混元3d-3.1）"},
    ],
}


class T1_归属判据(unittest.TestCase):
    def setUp(self):
        self.idx = outfit_scope.build_index(ASSET)

    def test_index_认登记服装与主服装(self):
        self.assertEqual(self.idx["names"], ["校服", "私服", "居家服"])
        self.assertEqual(self.idx["primary"], "校服")

    def test_面积预算按文件名归服装(self):
        cases = [
            ("area_budget_居家服_20261203.json", "居家服"),
            ("area_budget_校服_2k_20261203.json", "校服"),
            ("area_budget_私服_20261203.json", "私服"),
            ("朝武芳乃-居家服-v4_副本.obj", "居家服"),
            ("朝武芳乃-私服-v4-uv.obj", "私服"),
        ]
        for fn, want in cases:
            with self.subTest(fn=fn):
                got, inferred = outfit_scope.classify(self.idx, fn)
                self.assertEqual(got, want)
                self.assertFalse(inferred, "文件名自证的不能标推定")

    def test_拼音别名归私服(self):
        got, inferred = outfit_scope.classify(self.idx, "fangnai_sifu_v4_uv.json")
        self.assertEqual(got, "私服")
        self.assertFalse(inferred)

    def test_文件指针反查(self):
        got, inferred = outfit_scope.classify(self.idx, "fangnai_sym_animated.glb")
        self.assertEqual(got, "校服")
        self.assertFalse(inferred)

    def test_无线索归主服装但标推定(self):
        for fn in ("千恋万花-朝武芳乃-v1.obj", "朝武芳乃-v4.obj", "fangnai_rigged_tex.glb"):
            with self.subTest(fn=fn):
                got, inferred = outfit_scope.classify(self.idx, fn)
                self.assertEqual(got, "校服")
                self.assertTrue(inferred, "没证据的必须标推定，不能冒充登记")

    def test_显式归属优先(self):
        # 读数自带 outfit 时不再被文件名/路径 token 或 primary 改写——这是产出端改造生效的前提
        got, inferred = outfit_scope.classify(
            self.idx, "fangnai_sym_animated.glb", explicit="私服")
        self.assertEqual(got, "私服")
        self.assertFalse(inferred)
        out2 = outfit_scope.with_outfit(
            self.idx, {"file": "fangnai_sym_animated.glb", "outfit": "私服"}, "file")
        self.assertEqual(out2["outfit"], "私服")
        self.assertFalse(out2["outfit_inferred"])

    def test_未登记服装名不接管(self):
        got, inferred = outfit_scope.classify(
            self.idx, "fangnai_常服_v1.glb", primary_fallback=True)
        self.assertEqual(got, "校服")
        self.assertTrue(inferred)

    def test_别名不被长词误命中(self):
        got, inferred = outfit_scope.classify(
            self.idx, "homework_v1_uv.json", primary_fallback=False)
        self.assertIsNone(got)
        self.assertFalse(inferred)

    def test_with_outfit_不改入参(self):
        rec = {"file": "fangnai_sifu_v4_uv.json", "tool": "glb_uv_peek"}
        out = outfit_scope.with_outfit(self.idx, rec, "file")
        self.assertEqual(out["outfit"], "私服")
        self.assertFalse(out["outfit_inferred"])
        self.assertNotIn("outfit", rec)

    def test_with_outfit_保留存量推定标记(self):
        # 存量迁移写进文件里的 inferred=True 不能被显式分支洗白成自证
        rec = {"file": "fangnai_v1.json", "outfit": "校服", "outfit_inferred": True}
        out = outfit_scope.with_outfit(self.idx, rec, "file")
        self.assertEqual(out["outfit"], "校服")
        self.assertTrue(out["outfit_inferred"], "存量推定件必须原样带推定")

    def test_with_outfit_自证件不误标推定(self):
        rec = {"file": "fangnai_sifu_v4_uv.json", "outfit": "私服", "outfit_inferred": False}
        out = outfit_scope.with_outfit(self.idx, rec, "file")
        self.assertFalse(out["outfit_inferred"])

    def test_无服装资产仍安静工作(self):
        idx = outfit_scope.build_index({"dir": "单套资产", "outfits": []})
        got, inferred = outfit_scope.classify(idx, "a_v1.glb")
        self.assertIsNone(got)
        self.assertFalse(inferred)


class T2_产出端入口(unittest.TestCase):
    """2026-12-04 第二轮：Blender 工具落盘时写 outfit，与读取端同一把尺。"""

    def test_out路径反查资产名(self):
        self.assertEqual(outfit_scope.asset_from_outpath(
            "_rigcheck/reports/defect/千恋万花-朝武芳乃/defect_x.json"), "千恋万花-朝武芳乃")
        self.assertEqual(outfit_scope.asset_from_outpath(
            r"_rigcheck\reports\uv\千恋万花-朝武芳乃\area.json"), "千恋万花-朝武芳乃")
        self.assertIsNone(outfit_scope.asset_from_outpath("defect_x.json"))

    def test_stamp_source_显式优先(self):
        idx = outfit_scope.build_index(ASSET)
        self.assertEqual(outfit_scope.stamp_source(idx, "绑定成品/fangnai.glb", explicit="私服"),
                         ("私服", False))

    def test_stamp_source_老路径经指针反查自证(self):
        idx = outfit_scope.build_index(ASSET)
        # 存量老路径「绑定成品/fangnai.glb」丢了服装层，但 stem 命中 files.glb 指针（校服）
        # → 仍判为自证，不标推定；这正是之前 viewer 能反查、但工具自己没写出来的那条证据
        self.assertEqual(outfit_scope.stamp_source(idx, "绑定成品/fangnai_sym_animated.glb"),
                         ("校服", False))

    def test_stamp_source_无线索标推定(self):
        idx = outfit_scope.build_index(ASSET)
        self.assertEqual(outfit_scope.stamp_source(idx, "random_v1.glb"), ("校服", True))

    def test_两工具落盘都带outfit字段(self):
        # 静态守卫：Blender 脚本不能在本环境 import bpy 直接跑，钉住 report 里有 outfit 键
        for fn in ("defect_export.py", "anim_defect_export.py"):
            with self.subTest(fn=fn):
                src = registry.find_script(HERE, fn).read_text(encoding="utf-8")
                self.assertIn('"outfit": _outfit', src, f"{fn} 没写 outfit 字段")
                self.assertIn('"outfit_inferred": _inferred', src, f"{fn} 没写 inferred 标记")
                self.assertIn("OS.status_index", src, f"{fn} 没走同一判据")


if __name__ == "__main__":
    unittest.main(verbosity=2)
