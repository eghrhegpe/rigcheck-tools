# -*- coding: utf-8 -*-
"""test_anim_playback.py — 动作播后体检（anim_playback）钉住。

背景（docs/764）：`asset.json` 记着 5 段动作名、`docs/102` 写着「IK_FK=1.0 否则 FK 键被
Rigify IK 吞成假动画」，但**没有一步验播出来的结果**。2026-12-05 实测：丛雨/芳乃/芦花
三件存盘 IK_FK=0.0，`walk_cycle` 播完脚 z 摆幅 0.0mm —— 走路时脚一次没抬；
茉子/小春/莲 三件 IK_FK=1.0，脚摆 86~131mm。

本测试钉住四件容易悄悄坏掉的东西：

1. `wanted_slot` 的命名口径（`OB` + 骨架名，跨件复制后 slot 会悬空指向旧骨架）；
2. `classify_group` 的身区分区（腿/臂判错，"ARMS_ONLY" 这类判定就全歪）；
3. `verdict` 的四档边界（尤其 `NO_LIFT`：腿在动、脚不离地）；
4. 源码里的三条保命线：不盲取 `slots[0]`、播前静音 NLA、`clear_pose(keep_mode=True)`
   —— 后两条都是 2026-12-05 当天各踩一次的坑（读数全 0 / 两段 clip 量成同一组数）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import registry  # noqa: E402  （分层后按名字解析，别拼根路径）
from anim.anim_playback import classify_group, verdict, wanted_slot  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def main():
    # 1. slot 命名
    check("slot/congyu", wanted_slot("Congyu_Rig"), "OBCongyu_Rig")
    check("slot/matsuri", wanted_slot("RIG-Matsuri_Tripo_Rig"), "OBRIG-Matsuri_Tripo_Rig")

    # 2. 身区分区：DEF 名与 *(_fk) 控制骨名都要认
    for name, want in [
        ("DEF-thigh.L", "leg"), ("thigh_fk.L", "leg"), ("DEF-shin.L.001", "leg"),
        ("DEF-foot.L", "leg"), ("DEF-toe.R", "leg"), ("foot_fk.R", "leg"),
        ("DEF-upper_arm.L", "arm"), ("upper_arm_fk.L", "arm"), ("DEF-forearm.R.001", "arm"),
        ("DEF-hand.L", "arm"), ("DEF-palm.04.R", "arm"), ("DEF-shoulder.L", "arm"),
        ("DEF-f_index.01.L", "arm"), ("DEF-spine.003", "torso"), ("DEF-breast.L", "torso"),
        ("DEF-pelvis.L", "torso"), ("DEF-hips", "torso"),
    ]:
        check(f"zone/{name}", classify_group(name), want)

    # 3. 判定四档（阈值 1mm / 抬脚 5mm）
    check("verdict/dead", verdict(0.0, 0.0, True, 0.0), "DEAD")
    check("verdict/arms_only", verdict(0.0, 30.0, True, 0.0), "ARMS_ONLY")
    check("verdict/no_lift", verdict(21.7, 30.0, True, 0.0), "NO_LIFT")
    check("verdict/plays", verdict(343.6, 146.3, True, 83.8), "PLAYS")
    check("verdict/idle_no_leg", verdict(14.9, 22.0, False, 0.4), "PLAYS")
    check("verdict/no_leg_but_dead", verdict(0.0, 0.0, False, 0.0), "DEAD")

    # 4. 源码保命线
    src = registry.find_script(Path(__file__).resolve().parent.parent, "anim_playback.py").read_text(encoding="utf-8")
    if "act.slots[0]" in src or "slots[0].identifier" in src:
        FAILS.append("源码里出现盲取 slots[0]（test_anim_readout F62 同款坑）")
    if "t.mute = True" not in src:
        FAILS.append("播前没静音 NLA：两段 clip 会量出同一组数（实测腿/臂逐位相同）")
    if "clear_pose(arm, keep_mode=True)" not in src:
        FAILS.append("clear_pose 没传 keep_mode=True：四元数骨被改 XYZ，读数全 0")
    if "bind_action" not in src:
        FAILS.append("没用 riglib.bind_action：slot 兜底逻辑会被各写一份")

    if FAILS:
        print("FAIL")
        for f in FAILS:
            print("  -", f)
        return 1
    print("PASS test_anim_playback（%d 项）" % (4 + 17 + 6))
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
