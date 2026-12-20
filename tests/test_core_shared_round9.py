# -*- coding: utf-8 -*-
"""架构治理第 9 批：bone/pose/parts 共享实现下沉 core 后的兼容与依赖回归。"""
import importlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class CoreSharedRound9Test(unittest.TestCase):
    def test_old_paths_alias_core_modules(self):
        from pose import pose_sweep as old_ps
        from core import pose_sweep as core_ps
        from bone import bone_geom as old_bg
        from core import bone_geom as core_bg
        from bone import bone_inside as bi
        from core import bone_render as br

        self.assertIs(old_ps, core_ps)
        self.assertIs(old_bg, core_bg)
        self.assertIs(bi._shoot, br._shoot)
        self.assertIs(bi.shot_color, br.shot_color)
        self.assertIs(bi.shot_legend, br.shot_legend)
        self.assertIs(bi.bone_chain, br.bone_chain)

    def test_parts_package_alias_and_lazy_bmesh(self):
        import parts
        from core import parts as core_parts
        from core.parts import arm
        from core.parts import hair
        from core.parts import leg
        from core.parts import headneck
        from core.parts import torso
        from core.parts import contract

        self.assertIs(parts, core_parts)
        self.assertEqual(contract._selftest(), 0)
        for name in ("base", "contract", "core", "hair", "headneck", "leg",
                     "skirt", "torso", "arm"):
            self.assertIs(importlib.import_module("parts." + name),
                          importlib.import_module("core.parts." + name))
        self.assertEqual([c.__name__ for c in parts.ORDER],
                         [c.__name__ for c in core_parts.ORDER])
        self.assertTrue(hair.Hair and leg.Leg and arm.Arm and headneck.HeadNeck and torso.Torso)

    def test_callers_wire_to_core_and_core_has_no_domain_imports(self):
        wiring = {
            "bind/bind_gate.py": "from core import pose_sweep as ps",
            "section/section_matrix.py": "from core import pose_sweep as ps",
            "skirt/skirt_gt_merged.py": "from core.parts import hair as hair_mod",
            "skirt/skirt_rule_eval.py": "from core import parts",
            "bone/bone_inside.py": "from core.bone_render import",
        }
        for rel, needle in wiring.items():
            self.assertIn(needle, (ROOT / rel).read_text(encoding="utf-8"), rel)
        src = (ROOT / "bind" / "bind_gate.py").read_text(encoding="utf-8")
        self.assertNotIn("from pose import pose_sweep", src)
        for stem in ("bone_geom", "bone_render", "pose_sweep"):
            text = (ROOT / "core" / ("%s.py" % stem)).read_text(encoding="utf-8")
            for forbidden in ("from tools", "import tools", "from bind", "from bone",
                              "from pose", "from shot", "from split", "from variant",
                              "from tripo", "from skirt", "from parts", "from hand"):
                self.assertNotIn(forbidden, text, "%s: %s" % (stem, forbidden))
        for p in (ROOT / "core" / "parts").glob("*.py"):
            text = p.read_text(encoding="utf-8")
            for forbidden in ("from tools", "from bind", "from pose", "from shot",
                              "from skirt", "from parts"):
                self.assertNotIn(forbidden, text, "%s: %s" % (p.name, forbidden))


if __name__ == "__main__":
    unittest.main()