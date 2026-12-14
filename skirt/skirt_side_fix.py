"""skirt_side_fix.py — B08 侧映射修复（交换肢体网格的 L/R 顶点组归属）+ 单骨隔离验证

    # ① 只诊断，不写盘
    blender -b --factory-startup -P skirt/skirt_side_fix.py -- <blend> --dry-run --out side_report.json
    # ② 修：写到新文件，绝不覆盖源资产
    blender -b --factory-startup -P skirt/skirt_side_fix.py -- <blend> --out fixed.blend --report r.json

判据（为什么是「换组」而不是「改骨名」）：
    · 布片 cloth_long 的 thigh 权重落在**同名骨所在的那一侧**（空间正确）；
    · 四肢网格（leg/arm/hand/foot）的权重落在**同名骨的对侧**（镜像正确、空间错误）。
    两套口径不同源，所以缺陷在四肢的组归属，不在骨名。改骨名会把布片一起推翻，
    而且会让历史上所有以骨名为键的读数失去物理可复现性（旧读数仍是「那根骨」，新名字指另一个位置）。
    因此：保留骨名与层级，交换四肢网格的 L/R 组归属，并把「骨名侧 ≠ 解剖侧」写进约定。

交换规则（数据驱动，不按名字猜）：
    对一个网格上的每个 (base.L, base.R) 组对，统计权重质量落在「同名骨侧」还是「对侧」；
    对侧质量 > 同侧质量 × 2 才交换（避免把躯干类双片衣物误换）。
    DEF-breast 不参与（躯干衣物左右可混合，且与 B08 无关），只在报告里列出。

修完必须过（--verify 段，不通过 rc=1）：
    · 每个肢体网格的主导 thigh/arm/foot 组所对应的骨，x 符号与网格质心 x 符号一致；
    · 交叉质量 = 0（对侧骨权重总和 < 1e-6）；
    · 单骨隔离：把一侧 thigh 摆 20°，另一侧腿件质心位移 < 0.5mm。
"""
import argparse
import json
import os
import sys

SIDED_BASES = ("DEF-thigh", "DEF-shin", "DEF-foot", "DEF-toe",
               "DEF-upper_arm", "DEF-forearm", "DEF-hand", "DEF-shoulder")
SKIP_BASES = ("DEF-breast",)
MIDLINE_TOL_M = 0.015   # |骨 x| < 15mm 视为中线骨（shoulder/pelvis/breast 都在 x=0），侧别无定义，不参与交换
SWAP_RATIO = 2.0
ISOLATION_TOL_MM = 0.5
ISOLATION_ANGLE_DEG = 20.0


def _bone_x(arm):
    return {b.name: (arm.matrix_world @ b.matrix_local).to_translation().x for b in arm.data.bones}


def _mesh_stats(o, bx):
    """→ {group: {"agree": mass, "wrong": mass}}，只统计 SIDED_BASES 里的组。"""
    gname = {vg.index: vg.name for vg in o.vertex_groups}
    out = {}
    for vg in o.vertex_groups:
        n = vg.name
        if not n.endswith((".L", ".R")):
            continue
        base = n.rsplit(".", 1)[0]
        if base not in SIDED_BASES or n not in bx:
            continue
        if abs(bx[n]) < MIDLINE_TOL_M:      # 中线骨：左右同名同位置，侧别无定义
            continue
        agree = wrong = 0.0
        for v in o.data.vertices:
            for g in v.groups:
                if gname.get(g.group) != n:
                    continue
                x = (o.matrix_world @ v.co).x
                if (x > 0) == (bx[n] > 0):
                    agree += g.weight
                else:
                    wrong += g.weight
        out[n] = {"agree": round(agree, 2), "wrong": round(wrong, 2), "bone_x": round(bx[n], 4)}
    return out


def _centroid_x(o):
    vs = o.data.vertices
    return sum((o.matrix_world @ v.co).x for v in vs) / max(len(vs), 1)


def probe(objs, bx):
    rep = {}
    for o in objs:
        st = _mesh_stats(o, bx)
        bases = {}
        for n, d in st.items():
            base, side = n.rsplit(".", 1)
            bases.setdefault(base, {})[side] = d
        decisions = {}
        for base, sides in bases.items():
            agree = sum(d["agree"] for d in sides.values())
            wrong = sum(d["wrong"] for d in sides.values())
            decisions[base] = {"agree_side_mass": round(agree, 2), "wrong_side_mass": round(wrong, 2),
                               "swap": wrong > agree * SWAP_RATIO}
        rep[o.name] = {"centroid_x": round(_centroid_x(o), 4), "groups": st, "decisions": decisions}
    return rep


def apply_swaps(objs, rep):
    """按 decisions 交换组名；先改临时名，避免 L↔R 互相覆盖。"""
    log = []
    for o in objs:
        for base, d in rep[o.name]["decisions"].items():
            if not d["swap"]:
                continue
            gl, gr = base + ".L", base + ".R"
            has_l = gl in o.vertex_groups
            has_r = gr in o.vertex_groups
            if not (has_l or has_r):
                continue
            if has_l and has_r:
                o.vertex_groups[gl].name = "__tmp__" + gl
                o.vertex_groups[gr].name = gl
                o.vertex_groups["__tmp__" + gl].name = gr
                log.append({"mesh": o.name, "base": base, "action": "swap"})
            elif has_l:
                if gr not in o.vertex_groups:
                    o.vertex_groups[gl].name = gr
                    log.append({"mesh": o.name, "base": base, "action": "L->R"})
            else:
                if gl not in o.vertex_groups:
                    o.vertex_groups[gr].name = gl
                    log.append({"mesh": o.name, "base": base, "action": "R->L"})
    return log


def _is_single_sided(o):
    return abs(_centroid_x(o)) > 0.03


def drop_cross(objs, bx):
    """单侧件上删掉对侧骨权重并重新归一 —— 交换组名只能改「主归属」，
    残留的对侧小权重（leg_R 里 8.8%）不会自己消失。包裹件不动。

    两遍：先算出每个顶点要删什么、剩下怎么归一，再统一落盘。
    一边遍历 v.groups 一边 remove/add 会让读数错乱（实测 leg_R 权重和误差 0.41）。
    """
    dropped = {}
    for o in objs:
        if not _is_single_sided(o):
            continue
        gname = {vg.index: vg.name for vg in o.vertex_groups}
        plan, mass = [], 0.0
        for v in o.data.vertices:
            x = (o.matrix_world @ v.co).x
            kill, keep = [], []
            for g in v.groups:
                n = gname.get(g.group, "")
                if n.endswith((".L", ".R")) and n in bx and abs(bx[n]) >= MIDLINE_TOL_M \
                        and (x > 0) != (bx[n] > 0):
                    kill.append(g.group)
                    mass += g.weight
                elif g.weight > 0:
                    keep.append((g.group, g.weight))
            if not kill:
                continue
            s = sum(w for _, w in keep)
            if s <= 1e-9:
                continue
            plan.append((v.index, kill, [(gi, w / s) for gi, w in keep]))
        for vi, kill, keep in plan:
            for gi in kill:
                o.vertex_groups[gi].remove([vi])
            for gi, w in keep:
                o.vertex_groups[gi].add([vi], w, "REPLACE")
        if mass:
            dropped[o.name] = round(mass, 2)
    return dropped


def verify(arm, objs, bx):
    """三件事：主导组侧、交叉质量、单骨隔离。

    单侧件（|质心 x| > 30mm 的肢体网格）要求交叉质量 = 0；
    包裹件（cloth_long 跨两侧）只报交叉占比，判 SKIP —— 衣服本身就是绕一圈的，
    前后中线附近被两条腿同时驱动是结构而非缺陷。
    """
    import bpy
    from mathutils import Quaternion

    # 1) 主导组侧
    dom_ok, dom_bad = [], []
    for o in objs:
        st = _mesh_stats(o, bx)
        if not st:
            continue
        cx = _centroid_x(o)
        for n, d in st.items():
            if d["agree"] >= 1.0 and abs(cx) > 0.03:
                (dom_ok if (cx > 0) == (bx[n] > 0) else dom_bad).append("%s:%s" % (o.name, n))
    # 2) 交叉质量
    cross = {o.name: round(sum(d["wrong"] for d in _mesh_stats(o, bx).values()), 3) for o in objs}
    mixed = {o.name: not _is_single_sided(o) for o in objs}

    # 3) 单骨隔离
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
            out[o.name] = [sum(p.x for p in vs) / len(vs), sum(p.y for p in vs) / len(vs),
                           sum(p.z for p in vs) / len(vs)]
            ev.to_mesh_clear()
        return out

    res = {}
    for bone in ("DEF-thigh.L", "DEF-thigh.R"):
        for pb in arm.pose.bones:
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        base = cents()
        arm.pose.bones[bone].rotation_quaternion = Quaternion((0.0, -1.0, 0.0),
                                                             ISOLATION_ANGLE_DEG * 3.141592653589793 / 180)
        now = cents()
        moves = {n: round(((now[n][0] - base[n][0]) ** 2 + (now[n][1] - base[n][1]) ** 2
                           + (now[n][2] - base[n][2]) ** 2) ** 0.5 * 1000, 2) for n in base}
        res[bone] = moves
    for pb in arm.pose.bones:
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)

    legs = [n for n in res["DEF-thigh.L"] if n.startswith("leg")]
    iso_ok = True
    detail = {}
    for bone, other in (("DEF-thigh.L", "DEF-thigh.R"), ("DEF-thigh.R", "DEF-thigh.L")):
        moved = max(legs, key=lambda n: res[bone][n])
        rest = min(legs, key=lambda n: res[bone][n])
        detail[bone] = {"moved_mesh": moved, "moved_mm": res[bone][moved],
                        "idle_mesh": rest, "idle_mm": res[bone][rest]}
        iso_ok = iso_ok and res[bone][rest] < ISOLATION_TOL_MM
    bad_cross = {k: v for k, v in cross.items() if v >= 1e-6 and not mixed[k]}
    return {"dominant_side_ok": len(dom_ok), "dominant_side_bad": dom_bad,
            "cross_mass": cross, "garment_mixed_skip": sorted([k for k, v in mixed.items() if v]),
            "bad_cross": bad_cross, "isolation": detail, "isolation_ok": iso_ok,
            "pass": (not dom_bad) and (not bad_cross) and iso_ok}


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
    bx = _bone_x(arm)

    before = probe(objs, bx)
    report = {"asset": os.path.basename(a.blend), "mode": "dry-run" if a.dry_run else "apply",
              "before": before, "swaps": [], "after": None, "verify": None}
    if not a.dry_run:
        report["swaps"] = apply_swaps(objs, before)
        report["dropped_cross_mass"] = drop_cross(objs, bx)
        report["after"] = probe(objs, bx)
        report["verify"] = verify(arm, objs, bx)
    if a.report:
        open(a.report, "w", encoding="utf-8").write(json.dumps(report, ensure_ascii=False, indent=1))
    if a.out and not a.dry_run:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.out))
        report["saved"] = os.path.abspath(a.out)
    print("SIDEFIX %s" % json.dumps({
        "swaps": len(report["swaps"]), "meshes": sorted({s["mesh"] for s in report["swaps"]}),
        "verify": (report["verify"] or {}).get("pass"),
        "cross_mass": (report["verify"] or {}).get("cross_mass"),
        "dropped": report.get("dropped_cross_mass"),
        "isolation": (report["verify"] or {}).get("isolation")}, ensure_ascii=False))
    return 0 if (a.dry_run or (report["verify"] or {}).get("pass")) else 1


if __name__ == "__main__":
    sys.exit(main())