# -*- coding: utf-8 -*-
"""test_texlink.py — 贴图包选择：通道齐的优先，其次 2K 默认口径

`texlink` 只在「贴图生成*」目录里找图（用户提醒：不少角色专门放这里，不是塞智能网格）。
选包规则两条，顺序不能反：

1. **通道齐的优先**——芳乃私服同时有 `（2Kpbr）` 4 图 和 `（2K）` 1 图；
   若先按分辨率选会挑到只有 basecolor 的那包，PBR 就补不全。
2. 同通道数下按 2K → 无标注 → 4K → 8K。

另外钉住：找不到包时是「纯色件」而非错误（rc 0，--strict 才 1）。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import run as runmod  # noqa: E402


def _pack(root: Path, *dirs_and_files):
    for d, files in dirs_and_files:
        p = root / d
        p.mkdir(parents=True, exist_ok=True)
        for f in files:
            (p / f).write_bytes(b"x")


class PickPack(unittest.TestCase):
    def test_four_channel_beats_single_even_if_lower_res(self):
        """芳乃私服：2Kpbr(4 图) 必须赢 2K(1 图)。"""
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            _pack(root, ("贴图生成（2K）", ["a_basecolor.jpg"]),
                   ("贴图生成（4Kpbr）", ["b_basecolor.jpg", "b_normal.jpg",
                                          "b_roughness.jpg", "b_metallic.jpg"]))
            picks = runmod.find_texpacks(root)
            self.assertEqual(picks[0]["name"], "贴图生成（4Kpbr）")
            self.assertEqual(picks[0]["n"], 4)

    def test_2k_wins_over_unlabeled_when_same_channels(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            four = ["x_basecolor.jpg", "x_normal.jpg", "x_roughness.jpg", "x_metallic.jpg"]
            _pack(root, ("贴图生成", four), ("贴图生成（2Kpbr）", ["y_" + f.split("_", 1)[1] for f in four]))
            picks = runmod.find_texpacks(root)
            self.assertEqual(picks[0]["name"], "贴图生成（2Kpbr）")

    def test_tripo_uuid_naming_is_recognized(self):
        """`X-v1_tripo_rgb_<uuid>.jpg` / `_tripo_normal_<uuid>.jpg` 也要认成 basecolor/normal。"""
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            _pack(root, ("贴图生成（8Kpbr）", [
                "m-v1_tripo_rgb_92b15838.jpg", "m-v1_tripo_normal_92b15838.jpg",
                "m-v1_m_metallic.jpg", "m-v1_m_roughness.jpg"]))
            picks = runmod.find_texpacks(root)
            self.assertEqual(picks[0]["n"], 4)
            self.assertIn("basecolor", picks[0]["channels"])
            self.assertIn("normal", picks[0]["channels"])

    def test_no_pack_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(runmod.find_texpacks(Path(t)), [])

    def test_res_rank_order(self):
        self.assertEqual([runmod._res_rank(x) for x in
                          ("贴图生成（2Kpbr）", "贴图生成", "贴图生成（4Kpbr）", "贴图生成（8Kpbr）")],
                         [0, 1, 2, 3])

    def test_no_cross_outfit_fallback(self):
        """有服装层时不许回退到资产层——否则校服会拿到和服的贴图（12-06 实测踩过）。"""
        import json
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            # 构造：A/制服 只有 智能网格 四图；A/私服 有 2Kpbr 四图
            grid = root / "rigcheck-assets/A/制服/生成源/智能网格"
            grid.mkdir(parents=True)
            for ch in ("basecolor", "normal", "roughness", "metallic"):
                (grid / f"校服_{ch}.jpg").write_bytes(b"x")
            pk = root / "rigcheck-assets/A/私服/生成源/贴图生成（2Kpbr）"
            pk.mkdir(parents=True)
            for ch in ("basecolor", "normal", "roughness", "metallic"):
                (pk / f"和服_{ch}.jpg").write_bytes(b"x")
            blend = root / "rigcheck-dist/A/制服/b.blend"
            blend.parent.mkdir(parents=True)
            blend.write_bytes(b"x")
            with mock.patch.object(runmod, "ROOT", root):
                pick, args = runmod.texlink_plan(blend)
            self.assertIsNotNone(pick)
            self.assertIn("智能网格", pick["name"])
            joined = " ".join(args)
            self.assertIn("校服_basecolor", joined)
            self.assertNotIn("和服", joined)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
