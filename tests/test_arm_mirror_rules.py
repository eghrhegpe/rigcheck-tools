# -*- coding: utf-8 -*-
"""arm_mirror_rules 纯函数单测：右臂 DEF 骨筛选与镜像变换（不需要 bpy）。"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from core.arm import mirror_rules as mr


def t_arm_mirror_base_selects_right_arm_chain_only():
    for base in ("shoulder", "upper_arm", "forearm", "hand", "palm", "thumb",
                 "f_index", "f_middle", "f_ring", "f_pinky"):
        assert mr.arm_mirror_base(f"DEF-{base}.R") == base, base
        assert mr.arm_mirror_base(f"DEF-{base}.L") is None, "只修 .R 侧"
    assert mr.arm_mirror_base("DEF-spine.R") is None, "躯干不归手臂镜像"
    assert mr.arm_mirror_base("DEF-thigh.R") is None
    assert mr.arm_mirror_base("ORG-upper_arm.R") is None, "只动 DEF 层"
    assert mr.arm_mirror_base("DEF-upper_arm.R.001") is None, "带序号后缀不是链主骨"
    assert mr.arm_mirror_base("DEF-upper_arm") is None
    assert mr.arm_mirror_base("") is None


def t_mirror_point_and_roll():
    assert mr.mirror_point((0.2, -0.1, 0.3)) == (-0.2, -0.1, 0.3)
    assert mr.mirror_point((0.0, 0.0, 0.0)) == (0.0, 0.0, 0.0)
    assert mr.mirror_roll(0.7) == -0.7
    assert mr.mirror_roll(0.0) == 0.0
    # 支持 tuple/list 与带属性的对象（mathutils.Vector）
    assert mr.mirror_point([0.5, 0.0, 0.0]) == (-0.5, 0.0, 0.0)


def t_scripts_use_shared_core():
    root = HERE
    with open(os.path.join(root, "tools/rig/arm_mirror_fix.py"), encoding="utf-8") as _fh:
        src = _fh.read()
    assert "from core.arm import mirror_rules as MR" in src
    assert "ARM_BASES = {" not in src, "臂骨名单已收归 arm.mirror_rules"
    for needle in ("MR.ARM_BASES", "MR.arm_mirror_base(", "MR.mirror_point(", "MR.mirror_roll("):
        assert needle in src, needle


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))