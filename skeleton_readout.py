# -*- coding: utf-8 -*-
"""skeleton_readout.py — 骨骼读数：把 rest 骨树与逐件权重摘要落成可 diff 的 JSON。

.blend 是二进制，改一根骨和改十根骨在 git 眼里都是「文件变了」。这份 sidecar 只记
结构：蒙皮骨的 rest 头尾/朝向、每件绑到哪些骨、权重占比、左右镜像偏差、保存态是否
停在 pose 上。只收「被网格绑定的骨架 + 形变骨」，Rigify 控制骨只留计数，
所以重新生成 Rigify 不会刷新这份读数，diff 只反映真改动。

    blender -b x.blend --python skeleton_readout.py -- --out x.skel.json
"""

import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -P 不把脚本目录放进 sys.path
import hashlib
import json
import os
import sys

import bpy
from core.weight import group_name_map  # noqa: E402
from riglib import sha256_file

READOUT_REV = 2
DIGITS = 4               # 0.1mm 量化
WEIGHT_MIN_RATIO = 0.01  # 占比低于 1% 的组不记，避免零点抖成噪声


def q(v):
    x = round(float(v), DIGITS)
    return 0.0 if x == 0 else x  # -0.0 和 0.0 是同一个数，别让它进 diff


def sha16(path):
    return sha256_file(path, 16)   # 唯一实现：riglib.sha256_file


def quat_of(mat):
    _loc, rot, _scale = mat.decompose()
    return [q(rot.w), q(rot.x), q(rot.y), q(rot.z)]


def bound_arms(meshes):
    """只认网格真正挂着的骨架；Metarig 这类构建残留只记名字。"""
    hit = {}
    for o in meshes:
        for m in o.modifiers:
            if m.type == "ARMATURE" and m.object is not None:
                hit.setdefault(m.object.name, m.object)
    return list(hit.values())


def deform_names(arm, groups):
    return {b.name for b in arm.data.bones if b.use_deform or b.name in groups}


def rest_joints(keep, arm):
    out = []
    for b in arm.data.bones:
        if b.name not in keep:
            continue
        out.append({
            "name": b.name,
            "parent": b.parent.name if b.parent and b.parent.name in keep else None,
            "head": [q(b.head_local[i]) for i in range(3)],
            "tail": [q(b.tail_local[i]) for i in range(3)],
            "len": q(b.length),
            "quat": quat_of(b.matrix_local),
        })
    return out


def pose_drift(arm, keep):
    """保存态偏离 rest 的形变骨：不影响 rest 读数，但会让截图对不上。"""
    hit = []
    for pb in arm.pose.bones:
        if pb.name not in keep:
            continue
        m = pb.matrix_basis
        moved = (abs(m[0][3]) > 1e-4 or abs(m[1][3]) > 1e-4 or abs(m[2][3]) > 1e-4)
        turned = abs(m.to_quaternion().angle) > 1e-4
        if moved or turned:
            hit.append(pb.name)
    return hit


def mirror_delta(a, b):
    """同名 .L/.R：x 取反后比头与尾，任一轴超标即不对称。"""
    dx = abs(a["head"][0] + b["head"][0])
    dy = abs(a["head"][1] - b["head"][1])
    dz = abs(a["head"][2] - b["head"][2])
    tx = abs(a["tail"][0] + b["tail"][0])
    ty = abs(a["tail"][1] - b["tail"][1])
    tz = abs(a["tail"][2] - b["tail"][2])
    return max(dx, dy, dz, tx, ty, tz)


def symmetry(joints):
    """左右镜像基线：只报对数与最大偏差，逐骨坐标在 joints 里已可 diff。"""
    by_name = {j["name"]: j for j in joints}
    pairs, worst = 0, 0.0
    for n, j in by_name.items():
        if not n.endswith(".L"):
            continue
        twin = by_name.get(n[:-2] + ".R")
        if not twin:
            continue
        pairs += 1
        worst = max(worst, mirror_delta(j, twin) * 1000.0)
    return {"pairs": pairs, "max_delta_mm": round(worst, 1)}


def part_readout(obj):
    me = obj.data
    names = group_name_map(obj)
    total = {}
    for v in me.vertices:
        for ge in v.groups:
            if ge.group in names:
                total[names[ge.group]] = total.get(names[ge.group], 0.0) + ge.weight
    grand = sum(total.values()) or 1.0
    unweighted = sum(1 for v in me.vertices if not any(ge.group in names for ge in v.groups))
    bones = [{"g": g, "w": round(w / grand, 3)}
             for g, w in total.items() if w / grand >= WEIGHT_MIN_RATIO]
    bones.sort(key=lambda b: (-b["w"], b["g"]))
    return ({"part": obj.name, "verts": len(me.vertices), "unweighted": unweighted,
             "groups": len(total), "bones": bones}, set(total))


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    src = a.blend or bpy.data.filepath
    if src and os.path.exists(src):
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(src))

    meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons)]
    arms = bound_arms(meshes)
    groups = {g.name for o in meshes for g in o.vertex_groups}
    keep = set()
    for arm in arms:
        keep |= deform_names(arm, groups)

    joints = []
    for arm in arms:
        joints.extend(rest_joints(keep, arm))
    joints.sort(key=lambda j: j["name"])
    posed = sorted(set(sum((pose_drift(arm, keep) for arm in arms), [])))

    rows = [part_readout(o) for o in meshes]
    parts = sorted((r[0] for r in rows), key=lambda p: p["part"])
    used = set().union(*[r[1] for r in rows]) if rows else set()
    totals = sum(len(x.data.bones) for x in arms)

    doc = {
        "readout_rev": READOUT_REV,
        "blend": os.path.basename(src) if src else "",
        "sha16": sha16(src) if src and os.path.exists(src) else "",
        "armatures": [x.name for x in arms],
        "other_armatures": sorted(o.name for o in bpy.data.objects
                                  if o.type == "ARMATURE" and o.name not in {x.name for x in arms}),
        "joints": joints,
        "symmetry": symmetry(joints),
        "parts": parts,
        "counts": {
            "joints_read": len(joints),
            "bones_total": totals,
            "bones_unused": sorted(keep - used),
            "groups_without_bone": sorted(used - keep),
            "unweighted_verts": sum(p["unweighted"] for p in parts),
        },
        "pose_saved_off_rest": posed[:8],
    }
    out = a.out or (os.path.splitext(src)[0] + ".skel.json" if src else "skel.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    sym = doc["symmetry"]
    print(f"SKEL {doc['blend']} joints={len(joints)}/{totals} L/R={sym['pairs']} "
          f"sym={sym['max_delta_mm']}mm parts={len(parts)} "
          f"unused={len(doc['counts']['bones_unused'])} "
          f"unw={doc['counts']['unweighted_verts']} → {out}")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])
