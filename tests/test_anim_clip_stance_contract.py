# -*- coding: utf-8 -*-
"""纯逻辑契约：stance 侧向位移必须接受 2D 水平投影，不再出现 3D 点 × 2D LAT 崩溃。"""
from __future__ import annotations
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from anim.anim_ik_math import lateral_spread_mm  # noqa: E402


def test_stance_spread_numeric_and_empty():
    # 世界水平投影沿 X 外移 75mm（LAT=+X）
    ank = [(0.0, 0.0), (0.04, 0.0), (0.075, 0.0), (0.02, 0.0)]
    end, mx = lateral_spread_mm(ank, (0.0, 0.0), (1.0, 0.0))
    assert end == 20.0 and mx == 75.0
    # 负向（另一侧腿）取绝对值
    end2, mx2 = lateral_spread_mm([(0.0, 0.0), (-0.074, 0.0)], (0.0, 0.0), (1.0, 0.0))
    assert end2 == 74.0 and mx2 == 74.0
    assert lateral_spread_mm([], (0.0, 0.0), (1.0, 0.0)) == (0.0, 0.0)


def test_clip_suite_stance_branch_uses_shared_2d_helper():
    src = (HERE / "core/anim_clip_suite.py").read_text(encoding="utf-8")
    assert "lateral_spread_mm(" in src
    assert "np.dot(ank[s_][-1] - ANK[s_], LAT)" not in src


if __name__ == "__main__":
    test_stance_spread_numeric_and_empty()
    test_clip_suite_stance_branch_uses_shared_2d_helper()
    print("anim stance contract 2 项全过")
