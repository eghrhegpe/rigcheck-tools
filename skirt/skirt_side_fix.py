"""skirt_side_fix.py — B08 侧映射修复：侧别分类 → 组交换 → 交叉残差清理 → 可逆性审计

    blender -b --factory-startup -P skirt/skirt_side_fix.py -- <blend> --dry-run --report r.json
    blender -b --factory-startup -P skirt/skirt_side_fix.py -- <blend> --out fixed.blend --report r.json

侧别是四态，不是两态（评审要求）：
    LEFT / RIGHT / MIDLINE / UNKNOWN
    · MIDLINE：|骨 x| < 15mm（shoulder / pelvis / breast 都在 x=0）——**不得进入交换**
    · UNKNOWN：骨表里查不到——同样不得进入交换
    · 朝向 +Y（趾尖与头部都在 +Y 侧，已实测）⇒ 解剖左 = −X

判定链（每层都留证据）：
    ① 骨侧 / 网格侧（anatomical_side）
    ② 主归属是否一致（primary_side_mapping）
    ③ 交换（只对「单侧件 + 两侧骨都在 + 对侧质量 > 同侧 × 2」）
    ④ 交叉残差清理（交换只改主归属，小权重不会自己消失；两遍执行）
    ⑤ 单骨隔离（摆一侧，另一侧位移 ≈ 0）
    ⑥ 可逆性（快照 → 交换 → 逆交换 → 逐顶点逐组名比较，误差必须 0，且正向必须真改动过）

SKIP 必须带原因码：
    WRAPPED_GARMENT_MULTI_SIDE_DRIVE   包裹件（cloth_long 绕一圈，中线附近两腿同时驱动）
    MIDLINE_BONE_NO_SIDE               中线骨，侧别无定义
    BONE_ABSENT                        网格上没有成对的同名组
"""
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from proc_io import write_json  # noqa: E402
import argparse
import json
import os
import sys

SIDED_BASES = ("DEF-thigh", "DEF-shin", "DEF-foot", "DEF-toe",
               "DEF-upper_arm", "DEF-forearm", "DEF-hand", "DEF-shoulder")
SKIP_BASES = ("DEF-breast",)
MIDLINE_TOL_M = 0.015
# 顶点侧别带：|x| < 20mm 的顶点不按 x 判侧（内腿贴中线），计为 ambiguous 而不是 cross
MIDLINE_VERTEX_TOL_M = 0.02
SWAP_RATIO = 2.0
ISOLATION_TOL_MM = 0.5
ISOLATION_ANGLE_DEG = 20.0
REVERSIBLE_TOL = 1e-9

LEFT, RIGHT, MIDLINE, UNKNOWN = "left", "right", "midline", "unknown"


def anatomical_side(x, tol=MIDLINE_TOL_M):
    """朝向 +Y 时解剖左 = −X；|x| < tol 判中线。"""
    if x is None:
        return UNKNOWN
    if abs(x) < tol:
        return MIDLINE
    return LEFT if x < 0 else RIGHT


def bone_side_table(arm):
    tbl = {}
    for b in arm.data.bones:
        x = (arm.matrix_world @ b.matrix_local).to_translation().x
        tbl[b.name] = {"x": round(x, 4), "side": anatomical_side(x)}
    return tbl


def _centroid(o):
    vs = o.data.vertices
    n = max(len(vs), 1)
    return tuple(sum((o.matrix_world @ v.co)[i] for v in vs) / n for i in range(3))


def mesh_side(o):
    return anatomical_side(_centroid(o)[0])


def group_mass(o, bside):
    """→ {组名: {agree, wrong, side, bone_x}}。

    侧别按**网格**判，不按顶点判：腿件本来就贴着中线，其内侧顶点会越过 x=0，
    若按顶点 x 判侧，会把同一条腿的内侧判成「跨侧」（实测 47.8 全是这种假阳性）。
    所以：单侧件整件算一侧，只有「骨侧 ≠ 网格侧」的组才算交叉质量。
    """
    mside = mesh_side(o)
    if mside in (MIDLINE, UNKNOWN):
        return {}
    gname = {vg.index: vg.name for vg in o.vertex_groups}
    out = {}
    for vg in o.vertex_groups:
        n = vg.name
        if not n.endswith((".L", ".R")):
            continue
        base = n.rsplit(".", 1)[0]
        info = bside.get(n)
        if base not in SIDED_BASES or not info or info["side"] in (MIDLINE, UNKNOWN):
            continue
        m = 0.0
        for v in o.data.vertices:
            for g in v.groups:
                if gname.get(g.group) == n:
                    m += g.weight
        same = (info["side"] == mside)
        out[n] = {"agree": round(m if same else 0.0, 2), "wrong": round(0.0 if same else m, 2),
                  "side": info["side"], "bone_x": info["x"]}
    return out


def sided_mass_any(o, bside):
    """某件上所有「有侧别骨」组的权重总和（不看对错），用于识别包裹件。"""
    gname = {vg.index: vg.name for vg in o.vertex_groups}
    tot = 0.0
    for v in o.data.vertices:
        for g in v.groups:
            n = gname.get(g.group, "")
            base = n.rsplit(".", 1)[0] if n.endswith((".L", ".R")) else ""
            if base in SIDED_BASES and (bside.get(n) or {}).get("side") in (LEFT, RIGHT):
                tot += g.weight
    return tot


def probe(objs, bside):
    rep = {}
    for o in objs:
        gm = group_mass(o, bside)
        bybase = {}
        for n, d in gm.items():
            base, s = n.rsplit(".", 1)
            bybase.setdefault(base, {})[s] = d
        decisions, skips = {}, {}
        for base, sides in bybase.items():
            if base in SKIP_BASES:
                skips[base] = "MIDLINE_BONE_NO_SIDE"
                continue
            if len(sides) < 2:
                # 单侧同名组是常见形态（leg_L 只有 thigh.L）：照样按质量判，
                # 只要质量落在对侧就必须改名，不能因为「没有成对」就跳过。
                pass
            agree = sum(d["agree"] for d in sides.values())
            wrong = sum(d["wrong"] for d in sides.values())
            decisions[base] = {"agree_side_mass": round(agree, 2),
                               "wrong_side_mass": round(wrong, 2),
                               "swap": wrong > agree * SWAP_RATIO}
        rep[o.name] = {"centroid": [round(v, 4) for v in _centroid(o)],
                       "mesh_side": mesh_side(o), "groups": gm,
                       "decisions": decisions, "skips": skips}
    return rep


def _snapshot(objs):
    """逐顶点逐**组名**快照——用名字而非组索引，交换出错才看得出来。"""
    snap = {}
    for o in objs:
        gname = {vg.index: vg.name for vg in o.vertex_groups}
        rows = []
        for v in o.data.vertices:
            rows.append({gname.get(g.group, "?"): round(g.weight, 9)
                         for g in v.groups if g.weight > 0})
        snap[o.name] = rows
    return snap


def _compare(a, b):
    bad, worst = 0, 0.0
    for name, rows in a.items():
        other = b.get(name, [])
        for i, row in enumerate(rows):
            o2 = other[i] if i < len(other) else {}
            for k in set(row) | set(o2):
                d = abs(row.get(k, 0.0) - o2.get(k, 0.0))
                if d > REVERSIBLE_TOL:
                    bad += 1
                    worst = max(worst, d)
    return bad, worst


def swap_pairs(objs, rep):
    import bpy  # 显式：本模块顶层不 import bpy，保证 gate/测试侧可纯 py 使用
    log = []
    for o in objs:
        for base, d in rep[o.name]["decisions"].items():
            if not d["swap"]:
                continue
            gl, gr = base + ".L", base + ".R"
            has_l, has_r = gl in o.vertex_groups, gr in o.vertex_groups
            if has_l and has_r:
                o.vertex_groups[gl].name = "__tmp__" + gl
                o.vertex_groups[gr].name = gl
                o.vertex_groups["__tmp__" + gl].name = gr
                log.append({"mesh": o.name, "base": base, "action": "swap"})
            elif has_l:
                o.vertex_groups[gl].name = gr
                log.append({"mesh": o.name, "base": base, "action": "L->R"})
            elif has_r:
                o.vertex_groups[gr].name = gl
                log.append({"mesh": o.name, "base": base, "action": "R->L"})
    return log


def undo(objs, log):
    """逆交换：swap 再做一次即还原；单向改名反向改回。"""
    import bpy
    for item in reversed(log):
        o = bpy.data.objects[item["mesh"]]
        base, act = item["base"], item["action"]
        gl, gr = base + ".L", base + ".R"
        if act == "swap":
            o.vertex_groups[gl].name = "__tmp__" + gl
            o.vertex_groups[gr].name = gl
            o.vertex_groups["__tmp__" + gl].name = gr
        elif act == "L->R":
            o.vertex_groups[gr].name = gl
        elif act == "R->L":
            o.vertex_groups[gl].name = gr


def drop_cross(objs, bside):
    """单侧件清掉「骨侧 ≠ 网格侧」的整组权重并逐点归一。

    两遍执行：边遍历 v.groups 边 remove 会让读数错乱（实测权重和误差 0.41）。
    """
    dropped = {}
    for o in objs:
        mside = mesh_side(o)
        if mside in (MIDLINE, UNKNOWN):
            continue
        dead = {vg.index for vg in o.vertex_groups
                if vg.name.endswith((".L", ".R"))
                and (bside.get(vg.name) or {}).get("side") in (LEFT, RIGHT)
                and bside[vg.name]["side"] != mside}
        if not dead:
            continue
        gname = {vg.index: vg.name for vg in o.vertex_groups}
        plan, mass = [], 0.0
        for v in o.data.vertices:
            kill = [g.group for g in v.groups if g.group in dead]
            if not kill:
                continue
            keep = [(g.group, g.weight) for g in v.groups if g.group not in dead and g.weight > 0]
            s_keep = sum(w for _, w in keep)
            for g in v.groups:
                if g.group in dead:
                    mass += g.weight
            if s_keep <= 1e-9:
                continue                      # 全是对侧权重：交给上游，不在这里清零
            plan.append((v.index, kill, [(gi, w / s_keep) for gi, w in keep]))
        for vi, kill, keep in plan:
            for gi in kill:
                o.vertex_groups[gi].remove([vi])
            for gi, w in keep:
                o.vertex_groups[gi].add([vi], w, "REPLACE")
        if mass:
            dropped[o.name] = round(mass, 2)
    return dropped


def isolation(arm, objs):
    import bpy
    from mathutils import Quaternion

    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
    dg = bpy.context.evaluated_depsgraph_get()

    def cents():
        dg.update()
        out = {}
        for o in objs:
            ev = o.evaluated_get(dg)
            me = ev.to_mesh()
            vs = [ev.matrix_world @ v.co for v in me.vertices]
            out[o.name] = [sum(p[i] for p in vs) / len(vs) for i in range(3)]
            ev.to_mesh_clear()
        return out

    legs = [o.name for o in objs if o.name.startswith("leg")]
    res = {}
    for bone in ("DEF-thigh.L", "DEF-thigh.R"):
        for pb in arm.pose.bones:
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        base = cents()
        arm.pose.bones[bone].rotation_quaternion = Quaternion(
            (0.0, -1.0, 0.0), ISOLATION_ANGLE_DEG * 3.141592653589793 / 180)
        now = cents()
        moved = {n: round(sum((now[n][i] - base[n][i]) ** 2 for i in range(3)) ** 0.5 * 1000, 2)
                 for n in base}
        top = max(legs, key=lambda n: moved[n])
        low = min(legs, key=lambda n: moved[n])
        res[bone] = {"moved_mesh": top, "moved_mm": moved[top],
                     "idle_mesh": low, "idle_mm": moved[low]}
    for pb in arm.pose.bones:
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
    return res


def verify(arm, objs, bside):
    import bpy

    dom_bad, residual, skips = [], {}, []
    mapping = {}
    for o in objs:
        gm = group_mass(o, bside)
        if not gm:
            continue
        mside = mesh_side(o)
        wrong = round(sum(d["wrong"] for d in gm.values()), 3)
        residual[o.name] = wrong
        mapping[o.name] = {"mesh_side": mside,
                           "dominant": {n: d["side"] for n, d in gm.items()
                                        if d["agree"] >= d["wrong"]}}
        for n, d in gm.items():
            if d["agree"] >= 1.0 and mside in (LEFT, RIGHT) and d["side"] != mside:
                dom_bad.append("%s:%s" % (o.name, n))
        if wrong > 1e-6:
            skips.append({"mesh": o.name,
                          "skip_reason": "WRAPPED_GARMENT_MULTI_SIDE_DRIVE"
                          if mside in (MIDLINE, UNKNOWN) else None,
                          "cross_mass": wrong})
    for o in objs:
        if mesh_side(o) in (MIDLINE, UNKNOWN):
            m = sided_mass_any(o, bside)
            if m > 1e-6:
                skips.append({"mesh": o.name, "skip_reason": "WRAPPED_GARMENT_MULTI_SIDE_DRIVE",
                              "sided_mass": round(m, 2),
                              "why": "跨两侧的包裹件，中线附近被两条腿同时驱动；不按 x 判侧、不交换"})
    iso = isolation(arm, objs)
    iso_ok = all(v["idle_mm"] < ISOLATION_TOL_MM for v in iso.values())
    single_bad = {k: v for k, v in residual.items()
                  if v >= 1e-6 and mesh_side(bpy.data.objects[k]) in (LEFT, RIGHT)}
    return {"primary_side_mapping": mapping,
            "cross_side_residual_after": residual,
            "dominant_side_violations": dom_bad,
            "garment_or_midline_skips": [s for s in skips if s.get("skip_reason")],
            "single_bone_isolation": iso,
            "isolation_ok": iso_ok,
            "pass": (not dom_bad) and iso_ok and (not single_bad)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--out")
    ap.add_argument("--report")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])

    import bpy
    bpy.ops.wm.open_mainfile(filepath=a.blend)
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    objs = [o for o in bpy.data.objects if o.type == "MESH"]
    bside = bone_side_table(arm)

    before = probe(objs, bside)
    midline = sorted([n for n, v in bside.items() if v["side"] == MIDLINE and n.endswith((".L", ".R"))])
    unknown = sorted([n for n, v in bside.items() if v["side"] == UNKNOWN])

    report = {"asset": os.path.basename(a.blend), "mode": "dry-run" if a.dry_run else "apply",
              "bone_side_table": bside, "midline_excluded": midline, "unknown_bones": unknown,
              "before": before, "swaps": [], "dropped_cross_mass": {},
              "reversibility": None, "cross_side_residual_before": {}, "after": None,
              "verify": None, "saved": None}

    for o in objs:
        gm = group_mass(o, bside)
        if gm:
            report["cross_side_residual_before"][o.name] = round(sum(d["wrong"] for d in gm.values()), 3)

    if not a.dry_run:
        snap0 = _snapshot(objs)
        log = swap_pairs(objs, before)
        snap1 = _snapshot(objs)
        undo(objs, log)
        snap2 = _snapshot(objs)
        bad, worst = _compare(snap0, snap2)
        fwd_bad, _ = _compare(snap0, snap1)
        report["reversibility"] = {
            "entries_compared": sum(len(r) for r in snap0.values()),
            "mismatch_count": bad, "max_abs_diff": worst,
            "forward_changed_entries": fwd_bad,
            "pass": bad == 0 and fwd_bad > 0,
            "note": "快照→交换→逆交换→逐顶点逐组名比较；误差必须 0，且正向必须真的改过东西",
        }
        # 可逆性测试把改动撤回去了，这里必须重新施加，否则后面验的是原样资产
        log = swap_pairs(objs, before)
        report["swaps"] = log
        report["dropped_cross_mass"] = drop_cross(objs, bside)
        report["after"] = probe(objs, bside)
        report["verify"] = verify(arm, objs, bside)

    if a.out and not a.dry_run:
        report["saved"] = os.path.abspath(a.out)
        bpy.ops.wm.save_as_mainfile(filepath=report["saved"])
    if a.report:
        write_json(a.report, report, indent=1)

    v = report["verify"] or {}
    print("SIDEFIX %s" % json.dumps({
        "swaps": len(report["swaps"]),
        "reversible": (report["reversibility"] or {}).get("pass"),
        "reversibility_entries": (report["reversibility"] or {}).get("entries_compared"),
        "verify": v.get("pass"),
        "cross_after": v.get("cross_side_residual_after"),
        "midline_excluded": len(midline),
        "isolation": v.get("single_bone_isolation")}, ensure_ascii=False))
    return 0 if (a.dry_run or (v.get("pass") and (report["reversibility"] or {}).get("pass"))) else 1


if __name__ == "__main__":
    sys.exit(main())