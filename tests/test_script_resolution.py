# -*- coding: utf-8 -*-
"""脚本解析与侧别口径：分层搬迁后最容易断的两类引用。

背景（2026-12-12 摸排）：族目录化（part/ anim/ uv/ core/ hair/）之后，
全仓还有 4 处自己拼 `os.path.join(HERE, "x.py")` 的调用点，其中 run.py 的
发件权重场一步会直接崩子命令；`part_roles.bone_side` 则自备了一份只认
".L" 结尾的正则，634 个真实骨名里漏 6 个（DEF-hair_long_L_01_01 这类）。
"""
import os
import sys
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
sys.path[:0] = [str(_ROOT), str(_ROOT / "part")]

import registry  # noqa: E402
import part_roles  # noqa: E402


class FindScript(unittest.TestCase):
    def test_resolves_family_dir(self):
        """搬到族目录的脚本，按旧名字也要找得到。"""
        for name, fam in (("part_sheet.py", "part"), ("part_peek.py", "part"),
                          ("hair_weight_field.py", "hair")):
            p = registry.find_script(_ROOT, name)
            self.assertTrue(p.exists(), f"{name} 没找到")
            self.assertEqual(p.parent.name, fam, f"{name} 落到了 {p}")

    def test_root_wins(self):
        """根目录还在的脚本不受影响。"""
        p = registry.find_script(_ROOT, "toollint.py")
        self.assertEqual(p.parent, _ROOT)

    def test_missing_returns_root_path(self):
        """找不到时原样返回根路径，不静默给个 None。"""
        p = registry.find_script(_ROOT, "no_such_script_xyz.py")
        self.assertEqual(p, _ROOT / "no_such_script_xyz.py")
        self.assertFalse(p.exists())


class BoneSide(unittest.TestCase):
    CASES = (
        ("DEF-shin.L", "L"), ("DEF-hand.R", "R"), ("DEF-upper_arm.L.001", "L"),
        ("DEF-hair_long_L_01_01", "L"), ("DEF-hair_long_R_02_01", "R"),
        ("foot_fk.L", "L"), ("leg_R_01", "R"),
    )

    def test_matches_unique_ruler(self):
        """必须与 core/side.py 的唯一口径一致（含下划线中段写法）。"""
        from core.side import side_of_name
        for name, want in self.CASES:
            self.assertEqual(part_roles.bone_side(name), want, name)
            self.assertEqual(side_of_name(name, ""), want, name)

    def test_center_bone_has_no_side(self):
        for name in ("DEF-spine", "DEF-spine.003", "DEF-pelvis", "DEF-breast"):
            self.assertEqual(part_roles.bone_side(name), "", name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
