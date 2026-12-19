# -*- coding: utf-8 -*-
"""tools/animation/clip_util.py — 「动作存在性」按件判据（纯判词 + 取数），给 bind_gate G8 和 clip_part_probe 共用

为什么要单独一层：`bind_gate` 的 G3 只问「转这根骨有没有东西动」，G6 只问「边长拉伸比」，
两条都是**合成姿势**。真 clip 上「这件跟没跟上自己那根骨」没人问过；而第一次写这条判据
时踩的坑正是**静默通过**——slot 没绑上，全部 0 位移，分子分母同时归零，一条都不报。

所以 `clip_verdict` 把「没有动作」和「动作存在但件没跟上」分开：
  NO_MOTION  所有件的主导骨末端都没走过 20mm → 判词 SKIP（clip 可能没绑上/整段静止）
  DEAD       某件位移 < dead_r × 骨末端弧长 → FAIL
  RUNAWAY    某件位移 > wild_r × 骨末端弧长 + 20mm → 只 WARN（可能是被邻骨拖走）
  SUSPECT    这件自己的骨几乎没动、整段又在动、它自己也一动不动（≥big_share 顶点记 FAIL）
             —— 这条是负样本逼出来的：外套 100% 焊到 `DEF-f_pinky.03.L`（走路时那根骨
             不动），老判据把它排除在投票外，闸门照样 OK。**"分母里没有它"就是新的假绿。**
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/animation)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

DEAD_R = 0.20
WILD_R = 2.0
MIN_BONE_MM = 20.0
BIG_SHARE = 0.05


def clip_verdict(rows, dead_r=DEAD_R, wild_r=WILD_R, min_bone_mm=MIN_BONE_MM,
                 big_share=BIG_SHARE):
    """rows: [{"part","move_mm","bone_mm","dom"}] → (判词, 明细)。

    纯函数，不碰 bpy：判词的三种落点（NO_MOTION / DEAD / OK）必须先被单测钉住，
    否则「分子分母同时归零」这种静默通过还会再来一次。
    """
    alive = [r for r in rows if r.get("bone_mm", 0.0) >= min_bone_mm]
    total_n = sum(int(r.get("n", 1)) for r in rows) or 1
    # 整段"在动没动"用 p75，不用中位数：走路里大量小件本来就几乎不动（腰饰、碎发），
    # 中位数会被它们拉到 10mm 以下，把"整段明明在走"误判成 NO_MOTION。
    ms = sorted(r.get("move_mm", 0.0) for r in rows)
    model_mm = ms[min(len(ms) - 1, int(len(ms) * 0.75))] if ms else 0.0
    if not alive and model_mm < min_bone_mm:
        return "SKIP", {"reason": "NO_MOTION：整段没有一件动过 %.0fmm（clip 可能没绑上/整段静止）"
                        % min_bone_mm, "parts": len(rows), "dead": [], "wild": [], "suspect": []}
    # 骨不动、自己也一动不动、而整段在动 → 焊在了不该焊的"死骨"上
    suspect = [r for r in rows if r.get("bone_mm", 0.0) < min_bone_mm
               and r.get("move_mm", 0.0) < 2.0]
    big = [r for r in suspect if int(r.get("n", 1)) / total_n >= big_share]
    dead = [r for r in alive if r.get("move_mm", 0.0) < dead_r * r["bone_mm"]]
    wild = [r for r in alive
            if r.get("move_mm", 0.0) > wild_r * r["bone_mm"] + 20.0]
    dead.sort(key=lambda r: (r["move_mm"] / max(1e-6, r["bone_mm"]), r["part"]))
    return ("FAIL" if (dead or big) else "OK"), {"parts": len(rows), "alive": len(alive),
                                                 "dead": dead, "wild": wild, "suspect": suspect,
                                                 "big_suspect": big, "model_mm": round(model_mm, 1),
                                                 "dead_r": dead_r, "wild_r": wild_r}


def worst_line(row):
    return "%s 位移 %.1fmm / 骨 %.1fmm（%.2fx）" % (
        row["part"], row["move_mm"], row["bone_mm"],
        row["move_mm"] / max(1e-6, row["bone_mm"]))
