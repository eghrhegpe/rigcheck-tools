# -*- coding: utf-8 -*-
"""test_anim_limits.py — 动作可用性判定（anim_limits）钉住。

背景（docs/765）：`anim_playback` 只回答「动没动」，但「脚抬了 83.8mm」不等于能用。
本测试钉住 `joint_verdict` 的五档边界——尤其两件容易互相遮蔽的事：

1. **幅度优先**：整段只抖 15mm 时，膝角算出 -5° 是噪声，不是反关节（先判 `NEAR_STATIC`）；
2. **反关节优先于相位**：膝折到 -10° 的 clip，不该被 `WRONG_PHASE` 掩盖。

另加源码守卫：rest 基准要在绑 action **之前**取（否则基准=第一帧姿态，ROM 全归零），
播前静音 NLA，`clear_pose(keep_mode=True)`。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anim.anim_limits import LIMITS, joint_verdict  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def main():
    ok_knee = {"knee": (0.0, 25.0), "hip": (-34.0, 32.0), "elbow": (0.0, 0.0)}

    check("冻住", joint_verdict({"knee": (0.0, 0.3)}, amp_mm=0.0), "FROZEN")
    check("微动", joint_verdict({"knee": (-5.0, 8.0)}, amp_mm=15.0), "NEAR_STATIC")
    check("正常走", joint_verdict(ok_knee, phase=-0.68, amp_mm=274.0), "OK")
    check("反关节", joint_verdict({"knee": (-10.0, 25.0)}, amp_mm=274.0), "LIMIT_VIOLATION")
    check("超范围肘", joint_verdict({"elbow": (0.0, 160.0)}, amp_mm=274.0), "LIMIT_VIOLATION")
    check("整体动关节不弯", joint_verdict({"knee": (0.0, 0.2), "hip": (0.0, 0.3)}, amp_mm=200.0),
          "RIGID")
    check("同相", joint_verdict(ok_knee, phase=0.95, amp_mm=274.0), "WRONG_PHASE")
    check("反关节压过相位",
          joint_verdict({"knee": (-12.0, 20.0)}, phase=0.95, amp_mm=274.0), "LIMIT_VIOLATION")

    # 阈表本身别被随手改松
    check("膝下界为负且小", LIMITS["knee"][0] <= -3.0, True)
    check("肘上界合理", 140.0 <= LIMITS["elbow"][1] <= 160.0, True)
    # 绝对角口径：下界必须是 0（直臂），不是 -3——本库 bind 肘 1.7–63° 不等，
    # 按「相对 rest 增量」判会把「把手放下来」当成过伸（docs/771）
    check("肘下界=直臂（绝对角口径）", LIMITS["elbow"][0], 0.0)

    src = (Path(__file__).resolve().parent.parent / "anim/anim_limits.py").read_text(encoding="utf-8")
    if "keep_mode=True" not in src:
        FAILS.append("clear_pose 没传 keep_mode=True（四元数通道会失效）")
    if "t.mute = True" not in src:
        FAILS.append("播前没静音 NLA（会量到叠加轨）")
    if "def rest_angles" not in src:
        FAILS.append("缺少 rest 基准：把第一帧当 0 会把静态偏移算成动作")
    if "act.slots[0]" in src:
        FAILS.append("盲取 slots[0]（F62 同款坑）")

    if FAILS:
        print("FAIL")
        for f in FAILS:
            print("  -", f)
        return 1
    print("PASS test_anim_limits（10 项判定 + 4 条守卫）")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
