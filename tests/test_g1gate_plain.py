# -*- coding: utf-8 -*-
"""g1gate 人话解读层测试：PASS / PASS_WITH_LIMITS / BLOCKED 讲清「能不能往下走、先修哪项」。

不修改判据、level、退出码、HOWTO 展开规则或 JSON schema；且新增行不得含 "· "，
以守住 test_g1gate_howto.py 对 "· " 计数的不变量。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tools.gate import g1gate  # noqa: E402


def _base(checks, verdict):
    return {"file": "demo.obj", "ext": ".obj", "src_sha": "-", "g1gate_rev": "-",
            "readouts": {}, "topk": [], "verdict": verdict, "checks": checks}


class TestG1GatePlainLayer(unittest.TestCase):
    def test_blocked_explains_priorities_and_structure_signature_without_extra_dots(self):
        r = _base([
            {"code": "SELF_INTERSECT", "level": "BLOCKED", "detail": "≥20mm 穿深 5 处", "action": "先修穿模", "exec": "OK"},
            {"code": "STRUCT_HAND_COUNT", "level": "BLOCKED", "detail": "手指计数无证据", "action": "", "exec": "UNVERIFIED"},
            {"code": "WELD_OK", "level": "PASS", "detail": "ok", "action": "", "exec": "OK"},
        ], "BLOCKED")
        plain = "\n".join(g1gate.plain_gate_lines(r))
        self.assertIn("先别进下一关", plain)
        self.assertIn("SELF_INTERSECT", plain)
        self.assertIn("穿插", plain)
        self.assertIn("--accept-struct", plain)
        self.assertIn("结构", plain)
        # 原有 test_g1gate_howto 的 "· " 计数不变量不得被新增人话段破坏
        out = g1gate.render(r)
        expected_howto = sum(len(g1gate.HOWTO.get(c["code"], g1gate._DEFAULT_HOWTO))
                             for c in r["checks"] if c["level"] == "BLOCKED")
        self.assertEqual(expected_howto, out.count("· "), "人话段不得新增任何 '· ' 标记")
        self.assertIn("PASS_WITH_LIMITS" if "PASS_WITH_LIMITS" in out else "BLOCKED", out)

    def test_pass_with_limits_means_go_with_notes_and_only_lists_non_pass(self):
        r = _base([
            {"code": "UV_ABSENT", "level": "PASS_WITH_LIMITS", "detail": "零 vt（当前件未带 UV）", "action": "G2 展 UV", "exec": "OK"},
            {"code": "WELD_OK", "level": "PASS", "detail": "焊后无问题", "action": "", "exec": "OK"},
        ], "PASS_WITH_LIMITS")
        plain_lines = g1gate.plain_gate_lines(r)
        text = "\n".join(plain_lines)
        self.assertIn("能往前走", text)
        self.assertIn("UV_ABSENT", text)
        self.assertIn("UV", text)
        bullets = [ln for ln in plain_lines if ln.startswith("- ")]
        self.assertEqual(len(bullets), 1, "PASS 项不应逐条在人话段啰嗦展开")

    def test_pass_plain_points_to_paint_and_no_skip_bind_gate(self):
        r = _base([
            {"code": "WELD_OK", "level": "PASS", "detail": "ok", "action": "", "exec": "OK"},
        ], "PASS")
        text = "\n".join(g1gate.plain_gate_lines(r))
        self.assertIn("通过", text)
        self.assertIn("贴图", text)
        self.assertIn("绑定", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
