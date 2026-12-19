# -*- coding: utf-8 -*-
"""response_core 单测：把「该不该报」的规则钉死，别靠手感调。

跑法：python3 _rigcheck/test_response_core.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from diagnostics.probes import response_core as rc  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

OK, BAD = 0, []


def check(name, cond):
    global OK
    if cond:
        OK += 1
    else:
        BAD.append((name, cond))


# 线段距离：端点外、端点内、垂足
check("点到线段：端点上", abs(rc.seg_dist(np.array([0.0, 0, 0]), np.array([0.0, 0, 0]),
                                        np.array([1.0, 0, 0]))) < 1e-9)
check("点到线段：延长线外取端点距离",
      abs(rc.seg_dist(np.array([2.0, 0, 0]), np.array([0.0, 0, 0]),
                      np.array([1.0, 0, 0])) - 1.0) < 1e-9)
check("点到线段：垂足 0.5 处",
      abs(rc.seg_dist(np.array([0.5, 0.3, 0]), np.array([0.0, 0, 0]),
                      np.array([1.0, 0, 0])) - 0.3) < 1e-9)

# 候选骨：按"相对最近"取，绝对距离不参与
means = {"DEF-shoulder.L": 0.011, "DEF-upper_arm.L": 0.051, "DEF-spine.003": 0.057}
check("anchors 只留最近", rc.anchors(means, 1.10) == ["DEF-shoulder.L"])
check("anchors k=6.0 收全部三根",
      len(rc.anchors(means, 6.0)) == 3)

# 身体区
check("region head", rc.region_of("DEF-spine.006") == "head")
check("region arm", rc.region_of("DEF-upper_arm.R.001") == "arm")
check("region leg", rc.region_of("DEF-shin.L.001") == "leg")
check("region spine", rc.region_of("DEF-breast.L") == "spine")

# OWNER_OFF：跨区才算；同区（裙摆 thigh vs shin）不算
check("外套挂头骨 → 错绑",
      rc.owner_off("DEF-spine.006", ["DEF-upper_arm.R", "DEF-forearm.R"],
                   means={"DEF-upper_arm.R": 0.135, "DEF-spine.006": 0.171}))
check("长裙 thigh vs shin（同区）不报",
      not rc.owner_off("DEF-thigh.L", ["DEF-shin.L", "DEF-shin.R"],
                       means={"DEF-shin.L": 0.108, "DEF-thigh.L": 0.150}))
check("主导骨就是最近骨 → 不报",
      not rc.owner_off("DEF-foot.L", ["DEF-foot.L"], means={"DEF-foot.L": 0.02}))
check("候选空 → 不报（避免长壳噪声，交 CLASS_HINT/人工）",
      not rc.owner_off("DEF-spine.006", []))

# RIGID
check("R 0.05 判 rigid", rc.rigid(0.05, 0.5))
check("R 0.65 不判", not rc.rigid(0.65, 0.5))

# 弦长：0.0543m 转 90° ≈ 76.8mm（芦花 upper_arm 实测）
check("arc 90°", abs(rc.arc_mm(0.0543, 90.0) - 76.8) < 0.5)
check("arc 0°=0", rc.arc_mm(0.1, 0.0) == 0.0)
check("R = p95/arc", abs(rc.response_r(76.8, 0.0543, 90.0) - 1.0) < 1e-3)

# CLASS_HINT：袖子挂手臂骨
check("外套最近骨是手臂 → 提示",
      rc.class_hint("hair_long_R_01", "DEF-forearm.R"))
check("手件本身不提示", not rc.class_hint("hand_L_01", "DEF-palm.03.L"))

if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, _ in BAD:
        print("  -", n)
    sys.exit(1)
print("OK %d 项（响应判据：候选骨/身体区/错绑/刚性/弦长/袖子提示）" % OK)

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
