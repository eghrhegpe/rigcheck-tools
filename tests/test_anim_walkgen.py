# -*- coding: utf-8 -*-
"""test_anim_walkgen.py — 程序化步态（anim_walkgen）钉住。

背景（docs/766）：修好 IK_FK 的 walk 角度合规，但脚掌俯冲 64°、支撑相速度不匀。
`anim_walkgen` 用数值 IK 把脚按轨迹摆，再压平脚掌、圆周平滑。本测试钉住三处：

1. `foot_target` 的相位映射（支撑相匀速后移、摆动相抬脚前移、首尾闭合）；
2. `_clamp` 的膝方向约束——初版没有它，GN 解出膝 **-36°**（反关节）；
3. 源码守卫：网格 hide_viewport 提速、平滑在验收之前、`keep_mode=True`、不盲取 slots。
"""
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import registry  # noqa: E402  （分层后按名字解析，别拼根路径）
from anim.anim_walkgen import _clamp, foot_target  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

FAILS = []


def check(name, got, want, tol=1e-6):
    ok = (abs(got - want) <= tol) if isinstance(got, float) else (got == want)
    if not ok:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def main():
    # 现在只吃「共同中线 + 共同地面」两元组（各件 rest 左右不对称，见 docs/767）
    rest = np.array([-120.0, 51.0])
    stride, lift, stance = 300.0, 60.0, 0.6

    y, z = foot_target(0.0, rest, stride, lift, stance)
    check("支撑起点 y", y, rest[0] + stride / 2)
    check("支撑起点 z", z, rest[1])
    ym, _ = foot_target(stance, rest, stride, lift, stance)
    check("支撑终点 y", ym, rest[0] - stride / 2, tol=1e-6)
    _, zt = foot_target((1 + stance) / 2, rest, stride, lift, stance)
    check("摆动中点抬升", zt, rest[1] + lift, tol=1e-6)
    # 首尾闭合（p→1 回到 p=0）
    y1, z1 = foot_target(1.0 - 1e-9, rest, stride, lift, stance)
    check("闭合 y", y1, rest[0] + stride / 2, tol=1e-3)
    check("闭合 z", z1, rest[1], tol=1e-3)

    # 膝方向约束
    v = _clamp([0.0, 0.0, math.radians(-30.0)], 1.0)
    check("正屈膝不得为负", v[2] >= 0, True)
    v = _clamp([0.0, 0.0, math.radians(30.0)], -1.0)
    check("负屈膝不得为正", v[2] <= 0, True)
    v = _clamp([0.0, math.radians(40.0), math.radians(20.0)], 1.0)
    check("大腿外摆限 15°", abs(math.degrees(v[1])) <= 15.0 + 1e-6, True)

    src = registry.find_script(Path(__file__).resolve().parent.parent, "anim_walkgen.py").read_text(encoding="utf-8")
    for needle, why in [
        ("hide_viewport = True", "没关网格求值：逐帧 IK 会慢一个数量级"),
        ("keep_mode=True", "clear_pose 没 keep_mode：四元数通道失效"),
        ("_clamp(", "缺膝方向约束（会解出反关节 -36°）"),
        ("两段式打键", "解算期挂着 action，update 会用旧曲线覆盖姿态（存盘误差 18.5mm）"),
        ("ad.action = None", "解算前没摘 action"),
        ("雅可比奇点", "缺直腿奇点的屈膝种子（右腿会解成 [0,0,0]，差 148mm）"),
        ("base_z = float(min(", "没用两脚共同地面：照 rest 生成是天生跛脚"),
        ("press_foot(", "压平脚掌这一步丢了"),
        ("bob_mm", "髋高没把 bob 算进 drop：脚会悬空 8mm"),
        ("m[-1]", "支撑窗口没按环找段：右腿行程会读成 250/300"),
        ("elbow_sign(", "肘没接上（rest 63° 被当成 0°，只摆上臂=僵尸手）"),
        ("forearm_fk", "没给 forearm_fk 打键"),
        ("probe_axis(", "轴没按件探：莲会被摆成僵尸直伸"),
        ("arm_down(", "缺 T-pose 绑定的放手（莲 rest 手高=肩高）"),
    ]:
        if needle not in src:
            FAILS.append(f"源码守卫：{why}（缺 `{needle}`）")
    if 'default=0' not in src.split("--smooth")[1][:120]:
        FAILS.append("smooth 默认不是 0：平滑关节角会把脚抖出 18mm")
    if "slots[0]" in src:
        FAILS.append("盲取 slots[0]")

    if FAILS:
        print("FAIL")
        for f in FAILS:
            print("  -", f)
        return 1
    print("PASS test_anim_walkgen（相位 5 + 约束 3 + 守卫 14）")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
