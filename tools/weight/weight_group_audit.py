# -*- coding: utf-8 -*-
"""weight_group_audit.py — 顶点组↔骨骼对账 + 孤儿组清理 + 影响数复检。

为什么存在（2026-12-09）：XF_Tools 的 Merge Bone Weights 在删骨后**不删同名顶点组**
（实测 DEF-spine.003 合并进 004 后，003 组仍留 3201 个顶点）。引擎按「有同名骨」认组，
孤立组不参与形变，但数据留着：日后重建同名骨会复活旧权重，权重和/影响数统计也会被它污染。
本工具只做三件事：对账、按名单清孤儿组、按形变骨口径复检影响数与权重和。

用法（blender_file runner）：
    blender -b x.blend --python weight_group_audit.py -- \
        [--mesh NAME] [--arm NAME] [--drop-orphans] [--json OUT] [--save-blend OUT] [--limit 4]

口径：
- 「孤儿组」= 名字在 rig.data.bones 里找不到的顶点组（严格；非形变骨另列 nondeform）。
- 「影响数」只数形变骨（use_deform=True）且权重 >1e-4 的组——glTF `export_def_bones=True` 同口径。
- 「权重和」也只数形变骨，避免孤儿组把和抬到 1 以上（实测 0.948→0.967 就是这么来的）。
- 默认 dry-run：只打印，加 --drop-orphans 才真删；--save-blend 才落盘。
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
import bpy  # noqa: E402


def parse_args():
    rest = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="weight_group_audit.py")
    ap.add_argument("--mesh", default=None, help="主蒙皮网格名（默认顶点最多）")
    ap.add_argument("--arm", default=None, help="骨架名（默认 DEF- 骨最多）")
    ap.add_argument("--drop-orphans", action="store_true", help="删除名字在骨骼里找不到的顶点组")
    ap.add_argument("--limit", type=int, default=4, help="每顶点影响数上限（pc=4，mobile=2）")
    ap.add_argument("--json", default=None, help="读数写 JSON")
    ap.add_argument("--save-blend", default=None, help="清理后另存 blend（默认不落盘）")
    return ap.parse_args(rest)


def pick_arm(name):
    bones = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if name:
        return bpy.data.objects[name]
    return max(bones, key=lambda o: sum(1 for b in o.data.bones if b.name.startswith("DEF-")))


def pick_mesh(name):
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    if name:
        return bpy.data.objects[name]
    return max(meshes, key=lambda o: len(o.data.vertices))


def audit(mesh, rig, limit):
    groups = list(mesh.vertex_groups)
    bone_names = {b.name for b in rig.data.bones}
    deform = {b.name for b in rig.data.bones if b.use_deform}

    verts_of = {g.index: 0 for g in groups}
    mass_of = {g.index: 0.0 for g in groups}
    infl = []
    sums = []
    zero = 0
    gname = {g.index: g.name for g in groups}

    for v in mesh.data.vertices:
        valid = 0
        s = 0.0
        for e in v.groups:
            if e.weight <= 1e-4:
                continue
            name = gname.get(e.group)
            if name is None:
                continue
            verts_of[e.group] += 1
            mass_of[e.group] += e.weight
            if name in deform:
                valid += 1
                s += e.weight
        infl.append(valid)
        sums.append(s)
        if valid == 0:
            zero += 1

    orphan = [g for g in groups if g.name not in bone_names]
    nondeform = [g for g in groups if g.name in bone_names and g.name not in deform]
    orphan_rows = sorted(
        ({"name": g.name, "verts": verts_of[g.index], "mass": round(mass_of[g.index], 3)}
         for g in orphan),
        key=lambda r: (-r["verts"], r["name"]),
    )
    over = sum(1 for x in infl if x > limit)
    report = {
        "mesh": mesh.name, "arm": rig.name,
        "verts": len(mesh.data.vertices),
        "groups_total": len(groups),
        "groups_matched": len(groups) - len(orphan),
        "orphan_count": len(orphan),
        "orphans": orphan_rows,
        "nondeform_groups": sorted(g.name for g in nondeform),
        "influence": {
            "limit": limit,
            "max": max(infl) if infl else 0,
            "over_limit": over,
            "p99": int(statistics.quantiles(infl, n=100)[98]) if infl else 0,
        },
        "weight_sum": {
            "median": round(statistics.median(sums), 4) if sums else 0,
            "min": round(min(sums), 4) if sums else 0,
            "max": round(max(sums), 4) if sums else 0,
            "zero_weight_verts": zero,
        },
        "verdict": "PASS" if (not orphan and over == 0 and zero == 0) else "WARN",
    }
    return report, orphan


def drop_orphan_groups(mesh, orphans):
    for g in orphans:
        mesh.vertex_groups.remove(g)
    return len(orphans)


def main():
    args = parse_args()
    rig = pick_arm(args.arm)
    mesh = pick_mesh(args.mesh)
    before, orphans = audit(mesh, rig, args.limit)
    print("WEIGHT_AUDIT|mesh=%s|arm=%s|groups=%d|orphans=%d|infl_max=%d|over=%d|sum_med=%.4f|zero=%d|%s" % (
        before["mesh"], before["arm"], before["groups_total"], before["orphan_count"],
        before["influence"]["max"], before["influence"]["over_limit"],
        before["weight_sum"]["median"], before["weight_sum"]["zero_weight_verts"], before["verdict"]))
    for row in before["orphans"][:20]:
        print("  孤组 %s｜%d 顶点｜权重质量 %.3f" % (row["name"], row["verts"], row["mass"]))
    if before["nondeform_groups"]:
        print("  非形变骨组（默认不动）：%s" % ", ".join(before["nondeform_groups"]))

    dropped = 0
    if args.drop_orphans and orphans:
        dropped = drop_orphan_groups(mesh, orphans)
        after, left = audit(mesh, rig, args.limit)
        print("DROP_ORPHANS|%d|after_groups=%d|orphans=%d|infl_max=%d|sum_med=%.4f|%s" % (
            dropped, after["groups_total"], after["orphan_count"],
            after["influence"]["max"], after["weight_sum"]["median"], after["verdict"]))
        report = {"before": before, "dropped": dropped, "after": after}
    else:
        report = {"before": before, "dropped": 0}

    if args.save_blend:
        bpy.ops.wm.save_as_mainfile(filepath=args.save_blend)
        print("SAVED|%s" % args.save_blend)
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(args.json), report, indent=1)
        print("JSON|%s" % args.json)


if __name__ == "__main__":
    main()
