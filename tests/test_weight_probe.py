# -*- coding: utf-8 -*-
"""test_weight_probe.py — 动态权重探针（weight_probe）的判据钉住。

背景（docs/774）：`misbind_audit` 用的是「顶点到主导骨线段的欧氏距离」，这个判据在
T-pose 上会**结构性放行**——手伸出去，双马尾/袖口/裙摆欧氏上就在 5–10cm 内。换成
「转一根控制骨，看谁动」以后，要钉住的是**判定本身**，不是数字：

1. 纯度就是主判据，且**手/腿门限不同**（腿天生带裙，不能拿手的门限判腿）；
2. `NO_DRIVER` 优先于 `NO_GEOM`——找不到能驱出位移的骨，不能报「没刷权重」；
3. 驱动骨候选**必须 DEF 在最后**（DEF 被 Copy Transforms 覆盖，先试它会得出 0 位移，
   把「没驱动」误判成「没权重」——这条是本轮真踩过的坑，用源码守卫钉住）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import registry  # noqa: E402
from tools.weight.weight_probe import (CHAINS, EXPECT, chain_owns, chain_verdict,  # noqa: E402
                          driver_candidates, resolve_driver)
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

FAILS = []
N = [0]


def check(name, got, want):
    N[0] += 1
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def main():
    # ── 归属：链族 + 侧别 ────────────────────────────────────────────────
    check("DEF-手", chain_owns("DEF-hand.L", "hand", "L"), True)
    check("指节", chain_owns("DEF-f_pinky.03.L", "hand", "L"), True)
    check("另一侧", chain_owns("DEF-hand.R", "hand", "L"), False)
    check("小臂不进手链", chain_owns("DEF-forearm.L", "hand", "L"), False)
    check("小臂进臂链", chain_owns("DEF-forearm.L", "arm", "L"), True)
    check("大腿进腿链", chain_owns("DEF-thigh.L", "leg", "L"), True)
    check("裙子没有链", chain_owns("DEF-skirt.L", "hand", "L"), False)

    # ── 驱动骨：DEF 必须在最后 ───────────────────────────────────────────
    check("手候选顺序", driver_candidates("hand", "L"),
          ["hand_fk.L", "hand.L", "DEF-hand.L"])
    check("腿候选用 thigh 根名", driver_candidates("leg", "L")[0], "thigh_fk.L")
    check("臂候选用 upper_arm 根名", driver_candidates("arm", "R")[0], "upper_arm_fk.R")
    check("解析到控制骨",
          resolve_driver(["DEF-hand.L", "hand_fk.L"], "hand", "L"), "hand_fk.L")
    check("只有 DEF 时退到 DEF", resolve_driver(["DEF-hand.L"], "hand", "L"), "DEF-hand.L")
    check("全无则 None", resolve_driver(["x"], "hand", "L"), None)

    # ── 判定：纯度为主，链别门限 ─────────────────────────────────────────
    check("无驱动优先", chain_verdict(0, 0, None), "NO_DRIVER")
    check("几何没动", chain_verdict(5, 5, "hand_fk.L"), "NO_GEOM")
    check("莲实测 100%", chain_verdict(234, 234, "hand_fk.L"), "CLEAN")
    check("芦花实测 84.9%", chain_verdict(1196, 1016, "hand_fk.L"), "CLEAN")
    check("芦花实测 65.3%", chain_verdict(1649, 1076, "hand_fk.R"), "PARTIAL")
    check("丛雨实测 40.8%", chain_verdict(2404, 982, "hand_fk.L"), "LEAK")
    check("芳乃实测 15.4%", chain_verdict(596, 92, "hand_fk.R"), "LEAK")
    # 同一条读数换成腿：腿带裙是必然，不该判 LEAK
    check("腿放宽", chain_verdict(2404, 982, "thigh_fk.L", "leg"), "PARTIAL")
    check("腿 45% 不判 LEAK", chain_verdict(6390, 2896, "thigh_fk.L", "leg"), "PARTIAL")
    check("腿 28.9% 判 LEAK", chain_verdict(8174, 2363, "thigh_fk.R", "leg"), "LEAK")

    # ── 门限本身别被随手改松 ─────────────────────────────────────────────
    check("手合格线 80", EXPECT["hand"][0], 80.0)
    check("手红线 50", EXPECT["hand"][1], 50.0)
    check("腿比手松", EXPECT["leg"][0] < EXPECT["hand"][0], True)
    check("手链不含 forearm", "forearm" in CHAINS["hand"], False)

    # ── 源码守卫 ─────────────────────────────────────────────────────────
    src = registry.find_script(Path(__file__).resolve().parent.parent, "weight_probe.py").read_text(encoding="utf-8")
    check("DEF 骨在候选表末位", 'return [f"{root}_fk{suf}", f"{root}{suf}", f"{ref}{suf}"]' in src, True)
    check("探针前静音 NLA", "t.mute = True" in src, True)
    check("探针前摘 action", "ad.action = None" in src, True)
    # 2026-12-06：切 FK 的实现收敛到 riglib.fk_mode（原来 limb_probe / weight_probe 各一份，
    # 一份只设中第一根骨、一份设完不更新）。这里守「探针走公共件」，实现本身在 riglib 守。
    check("探针走 riglib.fk_mode", "fk_mode(arm)" in src, True)
    check("探针先清存量姿态", "clear_pose(arm, keep_mode=True)" in src, True)
    check("探针取稳定坐标", "settle(verts)" in src, True)
    rig = (Path(__file__).resolve().parent.parent / "riglib.py").read_text(encoding="utf-8")
    check("fk_mode 锁 IK_FK=1", 'pb["IK_FK"] = 1.0' in rig, True)
    check("fk_mode 补第二遍求值", rig.count("bpy.context.view_layer.update()") >= 2, True)
    lp = (Path(__file__).resolve().parent.parent / "diagnostics/probes/limb_probe.py").read_text(encoding="utf-8")
    check("limb_probe 不再自带 IK_FK 循环", 'pb["IK_FK"] = 1.0' in lp, False)
    check("判定不看距离", "dist_p90_mm" in src and "if dist" not in src, True)

    if FAILS:
        print(f"FAIL {len(FAILS)}")
        for f in FAILS:
            print("  " + f)
        return 1
    print(f"OK weight_probe 判据 {N[0]} 项")
    return 0


if __name__ == "__main__":
    sys.exit(main())
