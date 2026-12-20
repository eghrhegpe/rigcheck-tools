"""批39：外展多少度才够——不重绑，只问「把这个姿势分开，皮-皮间隙能不能过 30mm」。

给 upper_arm 施加绕身体前后轴的旋转（左右各试一次取间隙大的方向），
在每一档角度上量：手骨主导顶点 vs 腿骨主导顶点 的最小皮-皮距离、30mm 内接触比例。
回答的是"从零搭骨架时，rest pose 要摆到多开"，不是"事后怎么修权重"。

用法：blender -b --factory-startup -P probe_b39_pose_sep.py -- <glb...> [--json out]
"""

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
import json
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

from core.geom import seg_dist
from core.owner import chain_family
from core.side import side_axis, side_of_english, side_of_name

CAP = 3000
STEPS = (0, 5, 10, 15, 20, 25, 30, 35, 40, 50)


def hand_leg_verts(ob, arm):
    """按几何归属（最近骨所属肢体族）分两组——不用权重，绑之前就能算。

    用权重会自我污染：脏件的"手顶点"里有一批其实长在髋上（越界顶点），
    它们不会随手臂外展离开，于是间隙曲线永远抬不起来（批39 首版的坑）。
    """
    segs = {}
    par = {}
    for b in arm.data.bones:
        par[b.name] = b.parent.name if b.parent else None
        if b.name.startswith(("DEF-", "mixamorig:", "Bone")):
            segs[b.name] = (np.array([b.head_local.x, b.head_local.y, b.head_local.z]) * 1000,
                            np.array([b.tail_local.x, b.tail_local.y, b.tail_local.z]) * 1000)
    if not segs:
        return None, None
    names = list(segs)
    fam = {n: chain_family(n, par) for n in names}
    mw = ob.matrix_world
    pts = np.array([[(mw @ v.co).x, (mw @ v.co).y, (mw @ v.co).z] for v in ob.data.vertices]) * 1000
    D = np.stack([seg_dist(pts, segs[n][0], segs[n][1]) for n in names], axis=1)
    nearest = np.argmin(D, axis=1)
    HAND_K = ("hand", "finger", "thumb", "index", "middle", "ring", "pinky", "forearm")
    LEG_K = ("upleg", "thigh", "femur", "shin", "calf")
    H, L = [], []
    for i, k in enumerate(nearest):
        n = names[k].lower()
        if any(x in n for x in HAND_K):
            H.append(i)
        elif any(x in n for x in LEG_K):
            L.append(i)
    if not H or not L:
        return None, None
    return H, L


def gap(ob, dg, H, L):
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    P = np.array([[(mw @ me.vertices[i].co).x, (mw @ me.vertices[i].co).y,
                   (mw @ me.vertices[i].co).z] for i in H + L]) * 1000.0
    ev.to_mesh_clear()
    A = P[:len(H)]
    B = P[len(H):]
    if len(A) > CAP:
        A = A[np.linspace(0, len(A) - 1, CAP).astype(int)]
    if len(B) > 20000:
        B = B[np.linspace(0, len(B) - 1, 20000).astype(int)]
    # 逐点最近距离取 p5：两块皮在缝合线上本来就相邻，min 恒为 0 没有信息量
    per = []
    for i in range(0, len(A), 1200):
        blk = A[i:i + 1200]
        d = np.sqrt(((blk[:, None, :] - B[None, :, :]) ** 2).sum(-1))
        per.append(d.min(axis=1))
    per = np.concatenate(per)
    touch30 = int((per < 30).sum())
    return round(float(np.percentile(per, 5)), 1), round(100.0 * touch30 / len(A), 1)


def abduct(arm, deg, sign, axis):
    rot = Matrix.Rotation(np.radians(deg) * sign, 4, axis)
    for pb in arm.pose.bones:
        low = pb.name.lower()
        if any(k in low for k in ("upper_arm", "upperarm")):
            M = pb.matrix.copy()
            piv = Matrix.Translation(M.translation)
            pb.matrix = piv @ rot @ piv.inverted() @ M
    bpy.context.view_layer.update()


def clean(arm):
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()


def run(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"], key=lambda o: len(o.data.bones))
    heads = {b.name: (b.head_local.x * 1000, b.head_local.y * 1000) for b in arm.data.bones}
    eng = len({side_of_name(n) for n in heads if side_of_name(n)}) < 2
    axis, mid, _ = side_axis(heads, eng)
    # 外展轴 = 身体前后轴（与左右轴垂直，水平面内）
    fwd = np.array([-axis[1], axis[0], 0.0])
    fwd /= np.linalg.norm(fwd) or 1.0
    rec = {"asset": os.path.basename(path), "fwd_axis": [round(float(x), 3) for x in fwd],
           "sweep": []}
    ob = max([o for o in bpy.data.objects if o.type == "MESH" and o.modifiers],
             key=lambda o: len(o.data.vertices))
    H, L = hand_leg_verts(ob, arm)
    if H is None:
        return dict(rec, skip="NO_HAND_LEG")
    dg = bpy.context.evaluated_depsgraph_get()
    g0, t0 = gap(ob, dg, H, L)
    rec["zero"] = {"deg": 0, "gap": g0, "touch30": t0}
    # 先定方向
    best_sign, best_gap = 1, g0
    for s in (1, -1):
        clean(arm)
        abduct(arm, 30, s, Vector(fwd))
        dg = bpy.context.evaluated_depsgraph_get()
        g, _ = gap(ob, dg, H, L)
        if g > best_gap:
            best_gap, best_sign = g, s
    rec["sign"] = best_sign
    for deg in STEPS:
        clean(arm)
        if deg:
            abduct(arm, deg, best_sign, Vector(fwd))
        dg = bpy.context.evaluated_depsgraph_get()
        g, t = gap(ob, dg, H, L)
        rec["sweep"].append({"deg": deg, "gap": g, "touch30": t})
    for row in rec["sweep"]:
        if row["gap"] >= 30.0:
            rec["need_deg"] = row["deg"]
            break
    rec["hand_verts"], rec["leg_verts"] = len(H), len(L)
    return rec


def main(argv):
    a = list(argv)
    paths, out = [], None
    while a:
        t = a.pop(0)
        if t == "--json":
            out = a.pop(0)
        elif t == "--list":
            paths += [l.strip() for l in open(a.pop(0)) if l.strip()]
        else:
            paths.append(t)
    here = os.path.dirname(os.path.abspath(__file__))
    res = []
    for p in paths:
        if not os.path.isabs(p) and not os.path.exists(p):
            for base in ("", os.path.dirname(here)):
                q = os.path.join(base, p)
                if os.path.exists(q):
                    p = q
                    break
        try:
            res.append(run(p))
        except Exception as e:
            res.append({"asset": os.path.basename(p), "skip": "ERROR", "err": str(e)[:200]})
    if out:
        write_json(out, res, indent=1)
    for r in res:
        sw = " ".join("%d:%s" % (x["deg"], x["gap"]) for x in r.get("sweep", []))
        print("SEP %s need=%s sign=%s touch0=%s  %s" % (
            r.get("asset", "")[:30], r.get("need_deg", "-"), r.get("sign", "-"),
            (r.get("zero") or {}).get("touch30", "-"), sw))


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
