# -*- coding: utf-8 -*-
"""facing.py（骨架朝向）与 rigfit.py（预检表朝向行）人话说明回归测试。

只测纯函数，不需要 bpy / Blender；原有 JSON 键、退出码、行结构与判定 level 保持不变。
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from core import facing  # noqa: E402
from tools.rig import rigfit  # noqa: E402


class TestRigFacingPlain(unittest.TestCase):
    def test_normal_plus_y_explains_toe_cam_and_standard(self):
        r = {"ok": True, "armature": "Rig", "facing": "+Y", "facing_vec": [0.0, 1.0],
             "toe_bone": "DEF-toe.L", "base_bone": "DEF-foot.L", "toe_minus_base": [0.0, 0.12, 0.01],
             "l_side": "canonical(.L 在解剖左手侧)", "facing_spec_ok": True, "armature_count": 1}
        text = "\n".join(facing.plain_rig_lines(r))
        self.assertIn("脚尖朝向", text)
        self.assertIn("Y+ 侧", text)
        self.assertIn("镜头朝 Y- 看", text)
        self.assertIn("符合本仓交付基准（+Y）", text)
        self.assertIn("左手侧", text)
        self.assertNotIn("toe_minus_base", text)

    def test_foot_fallback_nonstandard_and_wrong_l_side_warn_plainly(self):
        r = {"ok": True, "armature": "Rig", "facing": "-X", "facing_vec": [-1.0, 0.0],
             "toe_bone": "Foot.L", "base_bone": "Foot.L", "toe_minus_base": [-0.08, 0.0, -0.04],
             "l_side": "非canonical(.L 落在解剖右手侧 → rig 左右与标准相反)",
             "facing_spec_ok": False, "armature_count": 1}
        text = "\n".join(facing.plain_rig_lines(r))
        self.assertIn("脚掌骨自身指向", text)
        self.assertIn("X- 侧", text)
        self.assertIn("不是默认的 +Y", text)
        self.assertIn(".L", text)
        self.assertIn("解剖右手侧", text)

    def test_refusal_guides_to_geometry_objface(self):
        t1 = facing.plain_rig_refusal({"ok": False, "reason": "场景里没有骨架（无 rig 资产判不出朝向）"})
        self.assertIn("objface", t1)
        self.assertIn("还没绑骨", t1)
        t2 = facing.plain_rig_refusal({"ok": False, "reason": "找不到脚趾/脚掌骨（DEF-toe.* / Foot.*），也无脚骨可兜底"})
        self.assertIn("骨名", t2)
        self.assertIn("objface", t2)


class TestRigfitFacingRowPlain(unittest.TestCase):
    def _fr(self, conf="MEDIUM"):
        return {"ok": True, "front": "-X", "back": "+X", "confidence": conf,
                "axis_confidence": "HIGH", "sign_confidence": "MEDIUM" if conf == "MEDIUM" else "HIGH",
                "verdict": "OK", "candidates": ["-X"], "mirror_iou": 0.667,
                "up_axis": "Y", "height_m": 1.0, "frame": "file"}

    def test_detail_plain_and_keeps_legacy_prefix_and_level(self):
        lv, det, act = rigfit._facing_row_plain(self._fr("MEDIUM"), "/tmp/a.obj")
        self.assertEqual(lv, "WARN")
        self.assertTrue(det.startswith("面朝 -X"))
        self.assertIn("正脸", det)
        self.assertNotIn("矢状面", det)
        self.assertIn("--render", act)

    def test_high_confidence_keeps_ok_and_empty_action(self):
        lv, det, act = rigfit._facing_row_plain(self._fr("HIGH"), "/tmp/a.obj")
        self.assertEqual(lv, "OK")
        self.assertEqual(act, "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
