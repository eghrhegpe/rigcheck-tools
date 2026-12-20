# -*- coding: utf-8 -*-
"""arm_sweep_rules 纯函数单测：--extra 解析与 rig_parts2 输出读数抽取。"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from core.arm import sweep_rules as sr


def t_parse_extra():
    assert sr.parse_extra("") == {}
    assert sr.parse_extra("A=1,B=2") == {"A": "1", "B": "2"}
    assert sr.parse_extra(" SH_T = 0.25 , , SPAN=0.03 ") == {"SH_T": "0.25", "SPAN": "0.03"}
    assert sr.parse_extra("URL=a=b") == {"URL": "a=b"}, "只按第一个 = 切"


def t_parse_run_output_full():
    txt = ("noise line\n"
           "DISP T 0.2\n"
           "STRETCH UP60 max=0.712 arm n=120 max=0.421\n"
           "THICK arm 3.2\n"
           "SEAM foo 12\n"
           "LEAK_TOTAL 0\n"
           "PREP arm verts=4321\n")
    r = sr.parse_run_output(txt)
    assert list(r) == ["ok", "raw", "stretch_global", "stretch_arm", "verts"], list(r)
    assert r["ok"] is True
    assert r["raw"] == {
        "DISP_T": "DISP T 0.2",
        "STRETCH_UP60": "STRETCH UP60 max=0.712 arm n=120 max=0.421",
        "THICK_arm": "THICK arm 3.2",
        "SEAM_foo": "SEAM foo 12",
    }
    assert r["stretch_global"] == 0.712
    assert r["stretch_arm"] == 0.421
    assert r["verts"] == 4321


def t_parse_run_output_missing_fields():
    r = sr.parse_run_output("DISP T 0.1\n")
    assert r["ok"] is False
    assert "stretch_global" not in r and "stretch_arm" not in r
    assert r["verts"] is None
    assert r["raw"] == {"DISP_T": "DISP T 0.1"}


def t_parse_baseline_stretch_filters_pose_and_keeps_last():
    txt = ("STRETCH DN60 max=9.9 arm n=10 max=8.8\n"
           "STRETCH UP60a max=0.50 arm n=10 max=0.20\n"
           "STRETCH UP60 max=1.20 arm n=10 max=0.45\n"
           "OTHER UP60 max=7.7 arm n=1 max=6.6\n"
           "STRETCH UP60 max=1.30 ARM n=1 max=0.99\n")
    arm_max, gmax = sr.parse_baseline_stretch(txt, "UP60")
    assert (arm_max, gmax) == (0.45, 1.30), (arm_max, gmax)  # 大写 ARM 不匹配小写正则
    assert sr.parse_baseline_stretch("", "UP60") == (None, None)


def t_parse_baseline_stretch_partial_lines():
    txt = ("STRETCH UP60 max=0.8\n"
           "STRETCH UP60 max=0.9 arm n=4 max=0.3\n")
    arm_max, gmax = sr.parse_baseline_stretch(txt, "UP60")
    assert (arm_max, gmax) == (0.3, 0.9), "逐行覆盖，最终取最后一次读到的值"
    arm2, g2 = sr.parse_baseline_stretch("STRETCH UP60 max=0.8\n", "UP60")
    assert (arm2, g2) == (None, 0.8), "只有全局 max 时 arm_max 保持 None"


def t_scripts_use_shared_core():
    root = HERE
    with open(os.path.join(root, "pose/pose_arm_sweep.py"), encoding="utf-8") as fh:
        src = fh.read()
    assert "from core.arm import sweep_rules as SR" in src
    assert "SR.parse_run_output(" in src
    assert "SR.parse_baseline_stretch(" in src
    assert "SR.parse_extra(" in src
    assert 're.search(r"STRETCH\\s+\\S+\\s+max="' not in src, "读数正则已收归 core.arm.sweep_rules"


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))