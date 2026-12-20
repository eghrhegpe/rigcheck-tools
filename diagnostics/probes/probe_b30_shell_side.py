"""批30：单壳件的「几何侧 vs 权重侧」普查（core/side 唯一实现）。

批29 量出 23 件有骨资产里 21 件是单壳，跨侧判据（要 `_L/_R` 分侧件）对它们不可判。
本批换尺：不看件名，看**顶点自己的 x 与中轴的关系**，和它权重的主侧比。
中轴 = 两脚加权质心中点（core.side.mid_from_feet），不假设 x=0。

输出每件：tier（A 名字可判 / B 仅英文侧 / C 无侧骨）、顶点数、对侧顶点数、占比、
强对侧顶点数（强度 ≥0.5）。`--list` 一行一个路径，`--json` 落盘。
"""

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
import json
import os
import sys

import bpy
import numpy as np

from core.side import (bilateral_share, geo_side_2d, judge_side, side_axis,
                       side_of_english, side_of_name, wrong_side)

STRONG = 0.5
ONE_SIDED = 0.90
EPS_MM = 5.0      # 中轴缝合带半宽：带内的顶点本来就该混权，不判侧   # 单侧占比 ≥ 0.90 才拿它判侧；否则是横跨两侧的件，判不了


def tier_of(bones):
    sided = [b for b in bones if side_of_name(b)]
    if sum(1 for b in sided if side_of_name(b) == "L") and sum(1 for b in sided if side_of_name(b) == "R"):
        return "A", len(sided)
    eng = [b for b in bones if side_of_english(b)]
    if sum(1 for b in eng if side_of_english(b) == "L") and sum(1 for b in eng if side_of_english(b) == "R"):
        return "B", len(eng)
    return "C", len(sided)


def census(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        return {"asset": os.path.basename(path), "path": path, "skip": "NO_RIG"}
    arm = max(arms, key=lambda o: len(o.data.bones))
    bones = [b.name for b in arm.data.bones]
    tier, nsided = tier_of(bones)
    eng = tier == "B"
    rec = {"asset": os.path.basename(path), "path": path, "tier": tier,
           "bones": len(bones), "sided_bones": nsided, "meshes": []}
    if tier == "C":
        rec["skip"] = "NO_SIDED_BONE"
        return rec
    heads = {b.name: (float(b.head_local.x) * 1000.0, float(b.head_local.y) * 1000.0)
             for b in arm.data.bones}
    axis, mid_xy, pairs = side_axis(heads, eng)
    if axis is None:
        rec.update(skip="NO_AXIS")
        return rec
    src = "pairs%d" % pairs
    rec.update(axis=[round(float(v), 3) for v in axis],
               mid_xy=[round(float(v), 1) for v in mid_xy], axis_src=src)
    for ob in [o for o in bpy.data.objects if o.type == "MESH"
               and any(m.type == "ARMATURE" for m in o.modifiers)]:
        names = [g.name for g in ob.vertex_groups]
        if not names:
            continue
        W = np.zeros((len(ob.data.vertices), len(names)))
        for i, v in enumerate(ob.data.vertices):
            for g in v.groups:
                W[i, g.group] = g.weight
        mw = ob.matrix_world
        pts = np.array([[(mw @ v.co).x * 1000.0, (mw @ v.co).y * 1000.0]
                        for v in ob.data.vertices])
        geo = geo_side_2d(pts, mid_xy, axis, EPS_MM)
        shL, shR = bilateral_share(geo)
        dom, strength, judged = judge_side(W, names, STRONG, eng)
        bad = wrong_side(dom, geo)
        one = max(shL, shR) >= ONE_SIDED
        cls = "BILATERAL" if not one else ("ONE_SIDED" if judged.any() else "NO_SIDE_W")
        rec["meshes"].append({
            "mesh": ob.name, "verts": int(len(pts)), "cls": cls,
            "shareL": round(shL, 3), "shareR": round(shR, 3),
            "judged": int(judged.sum()),
            "wrong_v": int(bad.sum()),          # 逐顶点口径（不设单侧件门槛）
            "wrong": int(bad.sum()) if one else None,
            "wrong_strong": int((bad & (strength >= STRONG)).sum()) if one else None,
        })
    if rec["meshes"]:
        one = [m for m in rec["meshes"] if m["wrong"] is not None]
        rec["meshes_total"] = len(rec["meshes"])
        rec["meshes_one_sided"] = len(one)
        rec["verts"] = sum(m["verts"] for m in one)
        rec["wrong"] = sum(m["wrong"] for m in one)
        rec["wrong_pct"] = round(100.0 * rec["wrong"] / max(1, rec["verts"]), 2)
        rec["wrong_strong"] = sum(m["wrong_strong"] for m in one)
        rec["judged_v"] = sum(m["judged"] for m in rec["meshes"])
        rec["wrong_v"] = sum(m["wrong_v"] for m in rec["meshes"])
        rec["wrong_v_pct"] = round(100.0 * rec["wrong_v"] / max(1, rec["verts"] + sum(
            m["verts"] for m in rec["meshes"] if m["wrong"] is None)), 2)
        if one:
            rec["worst"] = max(one, key=lambda m: m["wrong"])
    return rec


def main(argv):
    a = list(argv)
    paths = []
    out = None
    while a:
        k = a.pop(0)
        if k == "--list":
            paths += [l.strip() for l in open(a.pop(0)) if l.strip()]
        elif k == "--json":
            out = a.pop(0)
        elif k == "--eps":
            global EPS_MM
            EPS_MM = float(a.pop(0))
        else:
            paths.append(k)
    res = []
    here = os.path.dirname(os.path.abspath(__file__))
    for p in paths:
        if not os.path.isabs(p):
            for base in ("", os.path.dirname(here)):
                q = os.path.join(base, p)
                if os.path.exists(q):
                    p = q
                    break
        try:
            res.append(census(p))
        except Exception as e:
            res.append({"asset": os.path.basename(p), "path": p, "skip": "ERROR", "err": str(e)[:160]})
    if out:
        with open(out, "w") as f:
            json.dump({"strong": STRONG, "assets": res}, f, ensure_ascii=False, indent=1)
    print("SHELLSIDE " + json.dumps(res, ensure_ascii=False)[:400])


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
