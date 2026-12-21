#!/usr/bin/env python3
"""g1gate 的「人话层」不变量：阻断项必须告诉用户鼠标该点哪。

## 为什么需要

外部评审（2026-12-13）原话：detail 是资深技术美术内部黑话——
「跨关节长壳要热权重+吸附」「单骨 ±45° 接缝滑移」——创作者看完不知道从哪下手。

detail 不能为此变模糊（那会毁掉复核性），所以单独加 `HOWTO`。
但这层很容易腐化：新加一个阻断判据、忘了写操作步骤，用户就卡在那里。

本测试用 AST 扫源码，把「所有判为 BLOCKED 的 code」和 HOWTO 的键对齐。
新增阻断项而不写步骤，这里立刻红。
"""
from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.gate import g1gate  # noqa: E402


def blocking_codes() -> set:
    """从 g1gate.py 的 AST 里取出所有 `_row(checks, "CODE", "BLOCKED", ...)` 的 CODE。"""
    tree = ast.parse((ROOT / "tools/gate/g1gate.py").read_text(encoding="utf-8"))
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if getattr(node.func, "id", None) != "_row":
            continue
        if len(node.args) < 3:
            continue
        code, lvl = node.args[1], node.args[2]
        if (isinstance(code, ast.Constant) and isinstance(lvl, ast.Constant)
                and lvl.value == "BLOCKED" and isinstance(code.value, str)):
            out.add(code.value)
    return out


class T(unittest.TestCase):
    def test_every_blocking_code_has_howto(self):
        codes = blocking_codes()
        self.assertTrue(codes, "AST 一个阻断项都没扫到——扫描逻辑本身失效了")
        missing = codes - set(g1gate.HOWTO)
        self.assertFalse(missing, f"这些阻断项没写「鼠标该点哪」：{sorted(missing)}")

    def test_howto_steps_are_actionable(self):
        """每步必须像一个动作：有动词或快捷键，不能是「请检查是否…」这种空话。"""
        verbs = ("按", "打开", "选", "设", "回", "跑", "看", "调", "改", "别", "先", "把", "全选")
        for code, steps in g1gate.HOWTO.items():
            self.assertGreaterEqual(len(steps), 2, f"{code} 至少两步——一步通常只是标语")
            for st in steps:
                self.assertTrue(any(v in st for v in verbs), f"{code} 的这步不像动作：{st!r}")

    def test_howto_has_no_unknown_codes(self):
        """HOWTO 里的 code 必须真在源码里出现过，防止改名后留下死条目。"""
        src = (ROOT / "tools/gate/g1gate.py").read_text(encoding="utf-8")
        for code in g1gate.HOWTO:
            self.assertIn(f'"{code}"', src, f"HOWTO 里的 {code} 在 g1gate.py 中已不存在（改名了？）")

    def test_render_expands_blocked_only(self):
        """render 只对 BLOCKED 展开步骤；PASS 行不许啰嗦。"""
        r = dict(file="x.obj", ext=".obj", src_sha="-", g1gate_rev="-", readouts={}, topk=[],
                 verdict="BLOCKED", checks=[
                     dict(code="SELF_INTERSECT", level="BLOCKED", detail="d", action="a", exec="OK"),
                     dict(code="WELD_OK", level="PASS", detail="d", action="", exec="OK"),
                 ])
        out = g1gate.render(r)
        self.assertIn("3D 游标", out, "阻断项必须展开到具体鼠标动作")
        self.assertEqual(len(g1gate.HOWTO["SELF_INTERSECT"]), out.count("· "),
                         "只有一条阻断，不该展开别的")

    def test_render_falls_back_for_new_blocking_code(self):
        """新增阻断项、还没写 HOWTO 时，必须给兜底提示而不是静默什么都不说。"""
        r = dict(file="x.obj", ext=".obj", src_sha="-", g1gate_rev="-", readouts={}, topk=[],
                 verdict="BLOCKED", checks=[
                     dict(code="BRAND_NEW_GATE", level="BLOCKED", detail="d", action="a", exec="OK")])
        out = g1gate.render(r)
        self.assertIn("无预置操作步骤", out)


    def test_quick_mode_says_undefined(self):
        """--quick 必须报「未判」，不许给一个采样出来的穿模数。

        2026-12-13 实测：同一件 cap=40 万报 22 处，全量 259 处（差 9.6 倍），
        换枚举顺序还变 27。快，但不能用快出来的假数字冒充结论。
        """
        import os
        import subprocess
        f = os.environ.get("RIGCHECK_SRC_H31") or str(
            ROOT.parent / ".work" / "tripo_h35_miko_2026-12-08" / "uvcheck" / "src_h31.obj")
        if not os.path.exists(f):
            # 快照件不入库（.work 清仓即无）：属于「本机缺料」环境条件，不是临时债务；
            # 需要时设 RIGCHECK_SRC_H31 指向真实 H31 快照件。
            self.skipTest("本机无 src_h31.obj 测试件（设 RIGCHECK_SRC_H31 指定快照件；快照件不入库）")
        env = dict(os.environ, PYTHONPATH=f"{ROOT}:{ROOT}/rig")
        r = subprocess.run([sys.executable, str(ROOT / "tools/gate/g1gate.py"), f, "--quick"],
                           capture_output=True, text=True, env=env, timeout=280)
        out = r.stdout
        self.assertIn("SELF_INTERSECT", out)
        line = [x for x in out.splitlines() if "SELF_INTERSECT" in x][0]
        self.assertIn("未判", line)
        self.assertNotIn("真穿模", line, "--quick 不许报采样穿模数")


if __name__ == "__main__":
    unittest.main(verbosity=2)
