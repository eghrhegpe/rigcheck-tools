# -*- coding: utf-8 -*-
"""hand_follow.py — 中节跟随率：.02 到底跟不跟

    blender -b x.blend -P _rigcheck/hand_follow.py -- [--side R] [--deg 30] [--json r.json]

三路对照（同一件、同一角度、仅动边口径）：
- `down`：只转 .03，看 .02 区域是否被曲线带上去（下游驱动）
- `up`  ：只转 .01，看 .02 区域是否被父骨带上去（上游驱动）
- `self`：只转 .02 自身，看表面动没动（B-Bone 中间段预期 0）
`跟随率` = .02 区域位移 / 全指位移（同一次驱动下的比值，0..1）。判据：down 与 up 都 >0.3
即说明中节不是「死肉」；self 为 0 属机制（曲线形状由父/子骨定，不是 bug）。
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
import limits as LIM

try:
    import bpy
except ModuleNotFoundError:                        # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))

FOLLOW_MIN = 0.30


def ratio(d02, d_all):
    """跟随率：中节位移 / 全指位移；分母过小（<0.2mm）视为没驱动起来。"""
    if d_all <= 0.0002:
        return 0.0
    return max(0.0, min(1.0, d02 / d_all))


def verdict(follow_up, follow_down, self_mm):
    if self_mm < LIM.tol("float32") and max(follow_up, follow_down) < FOLLOW_MIN:
        return "FAIL"                       # 既不自驱、也不跟随 = 真死肉
    if max(follow_up, follow_down) < FOLLOW_MIN:
        return "WARN 跟随弱"
    return "OK 跟随 %.2f/%.2f" % (follow_up, follow_down)


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    from weight import weight_cross as wc
    import hand_pose as hp
    from mathutils import Matrix

    side = str(o.get("side", "R"))
    part = str(o.get("part", ""))
    if not part:
        import finger_count as fc
        part = fc.pick_part("DEF-hand." + side, "arm_" + side)
    deg = float(o.get("deg", 30))
    m = bpy.data.objects.get(part)
    arm = next((x for x in bpy.data.objects if x.type == "ARMATURE"
                and ("DEF-hand." + side) in x.data.bones), None)
    if m is None or arm is None:
        print("HAND_FOLLOW SKIP 缺件或缺手骨")
        return 2
    V0 = hp.rest_co(m)
    finger = [b.name for b in arm.pose.bones if wc.is_finger(b.name, side)]
    if not finger:
        print("HAND_FOLLOW SKIP 没有指骨")
        return 2
    # 每节区域 = 该节骨主导的顶点（>0.25，且是该点最大指骨权重）
    segs = (".01", ".02", ".03")
    region = {s: [] for s in segs}
    for v in m.data.vertices:
        best, bw = None, 0.0
        for g in v.groups:
            nm = m.vertex_groups[g.group].name if g.group < len(m.vertex_groups) else ""
            if nm in finger and g.weight > bw:
                best, bw = nm, g.weight
        if best is None or bw <= 0.25:
            continue
        s = "." + best.split(".")[1] if len(best.split(".")) > 1 else ""
        if s in region:
            region[s].append(v.index)

    def clear():
        for b in arm.pose.bones:
            b.rotation_mode = "QUATERNION"
            b.matrix_basis = Matrix.Identity(4)

    def drive(seg, degrees):
        clear()
        for b in [x for x in arm.pose.bones if wc.is_finger(x.name, side)
                  and "." + x.name.split(".")[1] == seg]:
            hp.curl_bone(b, degrees)
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        me = m.evaluated_get(dg).to_mesh()
        P = np.array([m.matrix_world @ v.co for v in me.vertices], float)
        m.evaluated_get(dg).to_mesh_clear()
        return P

    def disp(P):
        d = np.linalg.norm(P - V0, axis=1)
        out = {}
        for s, idx in region.items():
            if idx:
                out[s] = (round(float(np.percentile(d[idx], 50)) * 1000, 2),
                          round(float(np.percentile(d[idx], 95)) * 1000, 2), len(idx))
        out["all"] = (round(float(np.percentile(d, 50)) * 1000, 2),
                      round(float(np.percentile(d, 95)) * 1000, 2), len(d))
        return out

    res = {"part": part, "side": side, "deg": deg, "regions": {s: len(v) for s, v in region.items()}}
    for tag, seg in (("down", ".03"), ("up", ".01"), ("self", ".02")):
        r = disp(drive(seg, deg))
        res[tag] = r
    cm = [float(np.linalg.norm(drive(".03", deg) - V0, axis=1).max()),
          float(np.linalg.norm(drive(".01", deg) - V0, axis=1).max())]
    a02 = res["down"].get(".02", (0.0, 0.0))[0]
    b02 = res["up"].get(".02", (0.0, 0.0))[0]
    # 抓握口径：三节同转 20°，看中节在正常屈曲里到底参与多少（比单节驱动更贴近验收）
    gdeg = float(o.get("grasp-deg", 20))
    clear()
    for b in [x for x in arm.pose.bones if wc.is_finger(x.name, side)]:
        hp.curl_bone(b, gdeg)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    me = m.evaluated_get(dg).to_mesh()
    PG = np.array([m.matrix_world @ v.co for v in me.vertices], float)
    m.evaluated_get(dg).to_mesh_clear()
    g = disp(PG)
    res["grasp"] = g
    res["grasp_ratio"] = round(ratio(g.get(".02", (0.0, 0.0))[0] / 1000.0,
                                     g.get(".03", (0.0, 0.0))[0] / 1000.0), 2)

    res["follow_down"] = round(ratio(a02 / 1000.0, cm[0]), 2)
    res["follow_up"] = round(ratio(b02 / 1000.0, cm[1]), 2)
    res["self_mm"] = res["self"].get(".02", (0.0, 0.0))[0]
    res["verdict"] = verdict(res["follow_up"], res["follow_down"], res["self_mm"])
    print("HAND_FOLLOW %s｜.01 %d点 .02 %d点 .03 %d点｜down .02=%.2fmm(跟随%.2f)｜"
          "up .02=%.2fmm(跟随%.2f)｜self=%.3fmm｜%s" % (
              part, len(region[".01"]), len(region[".02"]), len(region[".03"]),
              a02, res["follow_down"], b02, res["follow_up"], res["self_mm"], res["verdict"]))
    print("HAND_FOLLOW 抓握 %0.0f°/节｜.01 %.2fmm / .02 %.2fmm / .03 %.2fmm｜中节/末端 %.2f" % (
        gdeg, g.get(".01", (0.0, 0.0))[0], g.get(".02", (0.0, 0.0))[0],
        g.get(".03", (0.0, 0.0))[0], res["grasp_ratio"]))
    jp = o.get("json")
    if jp:
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    return 0 if res["verdict"].startswith("OK") else 1


if __name__ == "__main__":
    sys.exit(main() or 0)
