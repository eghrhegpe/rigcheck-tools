# -*- coding: utf-8 -*-
"""run.py hand 判词纯函数测试（不依赖 blender）。"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from run import hand_block_state


def rep(v, states):
    return {"verdict": v, "sides": {"R": {"rows": [{"row": n, "state": s} for n, s in states]}}}


def t_fail_red():
    assert hand_block_state(rep("FAIL", [("finger_count", "FAIL")]))[0] == "FAIL"


def t_warn_not_blocking():
    assert hand_block_state(rep("PASS-WARN", [("pose", "WARN")]))[0] == "PASS-WARN"


def t_skip_only_is_pass():
    assert hand_block_state(rep("PASS", [("cross", "SKIP"), ("pose", "PASS")]))[0] == "PASS"


def t_broken_report():
    assert hand_block_state(None)[0] == "SKIP_OR_BROKEN"
    assert hand_block_state({"verdict": "PASS-WAR"})[0] == "SKIP_OR_BROKEN"


def t_explicit_task():
    # 只用于确认 import 路径正常（mode 参数目前只影响调用方是否阻断）
    assert hand_block_state(rep("FAIL", []), mode="warn")[0] == "FAIL"
import testkit  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep(globals())
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
