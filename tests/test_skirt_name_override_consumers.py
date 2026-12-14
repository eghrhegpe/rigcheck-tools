"""test_skirt_name_override_consumers.py — 主链路验收件必须能吃换名件（Step 3 边界）

钉什么：
1. `skirt_fix_verify` / `skirt_edge_attr` 接了 `skirt_name_override.apply` 与
   `parse_argv`（不是自己再写一套 argv）；
2. 两件里不再出现 `tripo_part_*` 字面量（默认名只许留在 lib 的默认值里）；
3. 穿透门数值不再以 `10.0` 字面量出现（要读 `L.PEN_GATE.max_mm`）。

不跑 Blender：这三条是静态契约，跑 Blender 的等价回归另在 test_skirt_pen_baseline。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SRC = HERE / "skirt"


class NameOverrideConsumers(unittest.TestCase):
    TARGETS = ("skirt_fix_verify.py", "skirt_edge_attr.py")

    def _read(self, name):
        return (SRC / name).read_text(encoding="utf-8")

    def test_apply_names_wired(self):
        for name in self.TARGETS:
            s = self._read(name)
            self.assertIn("apply_names", s, "%s 没接名字覆盖" % name)
            self.assertIn("parse_argv", s, "%s 没接统一 argv 解析" % name)
            self.assertIn('OPTS["--objs"]', s, "%s 没判 --objs" % name)

    def test_no_literal_asset_names(self):
        for name in self.TARGETS:
            s = self._read(name)
            self.assertNotIn("tripo_part_7", s, "%s 仍写死 tripo_part_7" % name)
            self.assertNotIn("tripo_part_4", s, "%s 仍写死 tripo_part_4" % name)

    def test_pen_gate_not_literal(self):
        for name in self.TARGETS:
            s = self._read(name)
            self.assertNotIn("> 10.0", s, "%s 仍把穿透门写成 10.0" % name)

    def test_fix_verify_uses_gate_config(self):
        self.assertIn("L.PEN_GATE.max_mm", self._read("skirt_fix_verify.py"))



class LegGroupRule(unittest.TestCase):
    """core.pose.is_leg_group：换名件与历史件的腿顶点组都要认，别认头/裙。"""

    def _read(self, name):
        return (SRC / name).read_text(encoding="utf-8")

    def test_table(self):
        import sys
        sys.path.insert(0, str(HERE))
        from core.pose import is_leg_group
        cases = [("L_Thigh", True), ("L_Calf", True), ("L_Foot", True), ("L_ToeBase", True),
                 ("DEF-thigh.L", True), ("DEF-shin.L", True), ("DEF-foot.L", True),
                 ("DEF-toe.R", True),
                 ("SKIRT-0-0", False), ("head", False), ("tripo_part_7", False), ("Thigh", False)]
        for name, want in cases:
            self.assertEqual(is_leg_group(name), want, name)

    def test_explicit_bone_list_wins(self):
        import sys
        sys.path.insert(0, str(HERE))
        from core.pose import is_leg_group
        self.assertTrue(is_leg_group("weird_leg_bone", ["weird_leg_bone"]))
        self.assertFalse(is_leg_group("weird_leg_bone"))

    def test_pose_sweep_uses_shared_rule(self):
        s = self._read("skirt_pose_sweep.py")
        self.assertIn("is_leg_group", s)
        self.assertNotIn("def is_leg_group", s, "pose_sweep 又抄了一份腿名判定")

if __name__ == "__main__":
    unittest.main(verbosity=2)
