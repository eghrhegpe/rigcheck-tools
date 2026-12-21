# -*- coding: utf-8 -*-
"""bind_gate G6 影子验证纯逻辑测试（系统 python，不需要 bpy）。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bind import bind_gate as bg  # noqa: E402


def _row(x, z, p999, cls="cloth", part="p", abs_mm=20.0):
    return {"bone": "b", "x": x, "z": z, "p999": p999, "ratio": p999,
            "class": cls, "part": part, "spike_rate": 0.0, "at": [0, 0, 0],
            "abs_p999_mm": abs_mm}


class ShadowGateTest(unittest.TestCase):
    def test_split_grid_vs_extra_rows(self):
        xs, zs = [-60, 0, 60], [-60, 0, 60]
        rows = [_row(-60, 0, 2.0), _row(0, 0, 2.1), _row(-30, 0, 2.2),
                _row(30, 30, 2.3), _row(0.0, 60.0, 2.4)]
        grid, extra = bg.split_sweep_grid_rows(rows, xs, zs)
        self.assertEqual(len(grid), 3)
        self.assertEqual(len(extra), 2)
        self.assertEqual([r["p999"] for r in grid], [2.0, 2.1, 2.4])

    def test_shadow_only_flags_new_defect_fixed_untouched(self):
        fixed = [_row(0, 0, 2.0)]
        extra = [_row(15, 0, 4.0)]
        lim = {"skin": 2.0, "hair": 3.0, "cloth": 3.0}
        sh = bg.shadow_g6_compare(fixed, extra, lim, abs_floor=8.0)
        self.assertEqual(sh["verdict_fixed"], "OK")
        self.assertEqual(sh["verdict_shadow"], "FAIL CLOTH")
        self.assertEqual(sh["new_class_fail"], ["cloth"])
        self.assertEqual(sh["delta_p999"]["cloth"], 2.0)
        self.assertEqual(sh["extra_cells"], 1)
        self.assertEqual(sh["extra_poses"], 1)

    def test_shadow_abs_floor_and_no_extra_keeps_ok(self):
        fixed = [_row(0, 0, 2.5)]
        lim = {"skin": 2.0, "hair": 3.0, "cloth": 3.0}
        sh = bg.shadow_g6_compare(fixed, [], lim, abs_floor=8.0)
        self.assertEqual(sh["verdict_fixed"], "OK")
        self.assertEqual(sh["verdict_shadow"], "OK")
        self.assertEqual(sh["new_class_fail"], [])
        self.assertEqual(sh["extra_poses"], 0)
        # 比例超线但绝对 < 8mm：影子也按同一 abs_floor 降级，不放大告警
        small = [_row(0, 0, 4.0, abs_mm=5.0)]
        sh2 = bg.shadow_g6_compare(small, [], lim, abs_floor=8.0)
        self.assertEqual(sh2["verdict_shadow"], "WARN CLOTH")

    def test_default_shadow_contract_unchanged(self):
        src = (ROOT / "bind/bind_gate.py").read_text(encoding="utf-8")
        self.assertIn('o.get("g6-shadow-refine", 0)', src)
        self.assertIn('if shadow:', src)

    def test_parse_gate_options_reads_shadow_flags(self):
        o, _cfg = bg.parse_gate_options(
            ["--", "--g6-shadow-refine", "36", "--g6-shadow-mode", "sobol"])
        self.assertEqual(o.get("g6-shadow-refine"), "36")
        self.assertEqual(o.get("g6-shadow-mode"), "sobol")

    def test_shadow_flag_controls_block_and_formal_isolated(self):
        import inspect
        sig = inspect.signature(bg.run_deform_gate)
        self.assertEqual(sig.parameters["shadow_refine"].default, 0)
        self.assertEqual(sig.parameters["shadow_mode"].default, "risk")
        src = (ROOT / "bind/bind_gate.py").read_text(encoding="utf-8")
        # 正式 verdict 只从 fixed rows（rows6）计算；影子不参与。
        self.assertIn("worst6, g6 = ps.verdict(rows6, lim6)", src)
        self.assertIn("if shadow_refine > 0:", src)
        self.assertIn('shadow.update({"mode": str(shadow_mode)', src)

    def test_cli_parser_exposes_shadow_flags(self):
        from infrastructure.registry import cli_parser
        ap = cli_parser.build_parser(__import__("collections").defaultdict(lambda: (lambda *_: 0)))
        a = ap.parse_args(["bindgate", "--blend", "x.blend",
                           "--g6-shadow-refine", "36", "--g6-shadow-mode", "sobol"])
        self.assertEqual(a.g6_shadow_refine, 36)
        self.assertEqual(a.g6_shadow_mode, "sobol")


if __name__ == "__main__":
    unittest.main()
