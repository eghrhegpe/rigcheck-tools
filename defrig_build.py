# -*- coding: utf-8 -*-
"""defrig_build.py — 按静态网格重建一条 DEF-only 手臂骨架（docs/1003 §十六之二）

    blender -b 01_parts.blend -P _rigcheck/defrig_build.py -- \
        [--sleeve-l cloth_top_03] [--sleeve-r cloth_top_04] [--out 04_defrig.blend] [--shot p.png]

为什么要有（2026-12-06）：
  丛雨私服的手臂链在 rigify 骨架里**整体外偏 40–60 mm**，锁骨 113 mm、手骨 199 mm，比例也不对；
  而 `DEF-*` 每根都挂 `Copy Transforms`/`Stretch To`，改 rest 是空操作，转 FK 还得先把
  `upper_arm_parent.R["IK_FK"]` 拨到 1。缝 rigify 的成本远高于收益，这批「静态 OBJ + 拆件绑定」
  的资产要的只是一条**跟着网格走**的 DEF 骨。

做法：
  1. 袖件（布壳）做**均匀拉普拉斯收缩** 25 次 → 壳的中轴；沿主轴排序 + 分段均值 → 12 点折线。
     这是「管状壳 → 中轴」最省事的一条，不需要射线奇偶（开口壳上不成立，见 `docs/776`）。
  2. 折线上按比例走弧长切点：锁骨 65 + 上臂 143 + 前臂 107 + 手 50（1 m 身高的量级）。
  3. 复制原骨架里**所有非手臂的 DEF 骨**（脊柱/腿/头/手指），只把左右臂链重建；
     旧骨架整条删掉，免得下游 `pick_armature()` 又按「骨最多」抓回 rigify。
  4. 网格的 ARMATURE modifier 改指新骨架，顶点组名字不变（权重原样保留，之后由 `--reheat` 重算）。

口径边界：
  - 袖壳不是手臂本体，中轴 ≈ 袖子的中轴；袖子比手臂粗时，骨会偏，但**在壳内**。
  - 手骨沿袖口中轴延长，实际手指方向可能不同，量 `CHAIN` 时 `DEF-hand.*` 会偏大。
  - 只重建手臂；脊柱/腿沿用原骨架，它们本来就是对的（芦花对照 19–40 mm）。
"""
import math
import os
import sys
from collections import defaultdict

import numpy as np

try:                                  # 纯函数要给 selftest 用（不带 bpy 也能跑）
    import bpy
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
except ModuleNotFoundError:           # pragma: no cover
    bpy = None
    Vector = None
    BVHTree = None

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from rigcheck_util import parse_kv_argv, write_json  # noqa: E402

DEFRIG_REV = 1
SHOULDER_MM = 65.0
UPPER_MM, FORE_MM, HAND_MM = 143.0, 107.0, 50.0
CONTRACT_ITERS = 25


def contract(points, edges, iters=CONTRACT_ITERS, keep=0.35):
    """均匀拉普拉斯收缩：管状壳往自己的中轴收。纯函数，测试直接喂两排点。"""
    V = np.array(points, dtype=float)
    for _ in range(iters):
        acc = np.zeros_like(V)
        cnt = np.zeros(len(V))
        for a, b in edges:
            acc[a] += V[b]; cnt[a] += 1
            acc[b] += V[a]; cnt[b] += 1
        avg = acc / np.maximum(cnt, 1)[:, None]
        V = V * keep + avg * (1.0 - keep)
    return V


def resample(V, k=12, orig=None):
    """收缩后的点云沿主轴排序、分段均值 → k 点折线。

    均匀拉普拉斯会**把两端一起往里缩**（实测袖件 200mm 缩到 171mm），
    所以给了 `orig` 时用原始点云的两端投影把首末点推回去，保住臂长。
    """
    c = V.mean(0)
    _, _, vt = np.linalg.svd(V - c)
    u = vt[0]
    P = V[np.argsort((V - c) @ u)]
    out = []
    for i in range(k):
        a = int(i * (len(P) - 1) / k)
        b = int((i + 1) * (len(P) - 1) / k) + 1
        out.append(P[a:b].mean(0))
    R = np.array(out)
    if orig is not None and len(orig) > 1:
        proj = (np.asarray(orig, dtype=float) - c) @ u
        t0, t1 = proj.min(), proj.max()
        R[0] = R[0] + u * (t0 - (R[0] - c) @ u)
        R[-1] = R[-1] + u * (t1 - (R[-1] - c) @ u)
    return R


def walk_path(path, lens):
    """沿折线按弧长切点；超出末端就沿最后一段方向延长。"""
    seg = np.linalg.norm(np.diff(path, axis=0), axis=1)
    cum = np.concatenate([[0.0], np.cumsum(seg)])

    def at(s):
        if s >= cum[-1]:
            d = path[-1] - path[-2]
            d = d / max(np.linalg.norm(d), 1e-9)
            return path[-1] + d * (s - cum[-1])
        i = max(0, min(int(np.searchsorted(cum, s) - 1), len(seg) - 1))
        t = (s - cum[i]) / max(seg[i], 1e-9)
        return path[i] + (path[i + 1] - path[i]) * t

    out = [path[0]]
    s = 0.0
    for L in lens:
        s += L
        out.append(at(s))
    return out


def _centerline(piece, k=12):
    ob = bpy.data.objects[piece]
    mw = ob.matrix_world
    V = np.array([(mw @ v.co)[:] for v in ob.data.vertices], dtype=float)
    E = [(e.vertices[0], e.vertices[1]) for e in ob.data.edges]
    return resample(contract(V, E), k, orig=V)


def _arm_names(side):
    return ["DEF-shoulder.%s" % side, "DEF-upper_arm.%s" % side, "DEF-upper_arm.%s.001" % side,
            "DEF-forearm.%s" % side, "DEF-forearm.%s.001" % side, "DEF-hand.%s" % side]


def _is_arm(name):
    return any(k in name for k in ("shoulder", "upper_arm", "forearm", "hand"))


def build(sleeve_l, sleeve_r):
    old = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
    paths = {"L": _centerline(sleeve_l), "R": _centerline(sleeve_r)}
    lens = [UPPER_MM / 2000.0, UPPER_MM / 2000.0, FORE_MM / 2000.0, FORE_MM / 2000.0,
            HAND_MM / 1000.0]

    nd = bpy.data.armatures.new("DEF_Rig")
    new = bpy.data.objects.new("DEF_Rig", nd)
    bpy.context.scene.collection.objects.link(new)
    bpy.context.view_layer.objects.active = new
    bpy.ops.object.mode_set(mode="EDIT")
    emap = {}
    for b in old.data.bones:
        if not b.name.startswith("DEF-") or _is_arm(b.name):
            continue
        nb = nd.edit_bones.new(b.name)
        nb.head = b.head_local
        nb.tail = b.tail_local
        nb.use_deform = b.use_deform
        emap[b.name] = nb
    for b in old.data.bones:
        if not b.name.startswith("DEF-") or _is_arm(b.name):
            continue
        if b.parent and b.parent.name in emap:
            emap[b.name].parent = emap[b.parent.name]
            emap[b.name].use_connect = b.use_connect
    chest = emap.get("DEF-spine.006") or emap.get("DEF-spine.005")
    spine_top = chest.tail.copy()

    rows = []
    for side in ("L", "R"):
        path = paths[side]
        st = np.array(spine_top)
        if np.linalg.norm(path[-1] - st) < np.linalg.norm(path[0] - st):
            path = path[::-1]
        j = walk_path(path, lens)
        sgn = 1 if side == "L" else -1
        sh_head = spine_top + Vector((0.012 * sgn, 0.0, 0.0))
        d = Vector(j[0]) - sh_head
        d = d / max(d.length, 1e-9)
        sh_tail = sh_head + d * (SHOULDER_MM / 1000.0)
        eb = nd.edit_bones.new("DEF-shoulder.%s" % side)
        eb.head, eb.tail, eb.use_deform, eb.parent = sh_head, sh_tail, True, chest
        prev = eb
        for name, (h, t), conn in (
                ("DEF-upper_arm.%s" % side, (Vector(j[0]), Vector(j[1])), False),
                ("DEF-upper_arm.%s.001" % side, (Vector(j[1]), Vector(j[2])), True),
                ("DEF-forearm.%s" % side, (Vector(j[2]), Vector(j[3])), True),
                ("DEF-forearm.%s.001" % side, (Vector(j[3]), Vector(j[4])), True),
                ("DEF-hand.%s" % side, (Vector(j[4]), Vector(j[5])), True)):
            nb = nd.edit_bones.new(name)
            nb.head, nb.tail = h, t
            nb.use_deform, nb.parent, nb.use_connect = True, prev, conn
            prev = nb
        rows.append({"side": side, "sleeve": sleeve_l if side == "L" else sleeve_r,
                     "joints": [[round(float(x), 4) for x in p] for p in j]})
    bpy.ops.object.mode_set(mode="OBJECT")

    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        for m in list(ob.modifiers):
            if m.type == "ARMATURE":
                ob.modifiers.remove(m)
        m = ob.modifiers.new("Armature", "ARMATURE")
        m.object = new
        ob.parent = new
        ob.matrix_parent_inverse = new.matrix_world.inverted()

    for ob in [o for o in bpy.data.objects if o.type == "ARMATURE" and o is not new]:
        bpy.data.objects.remove(ob, do_unlink=True)
    return new, rows


def _trees():
    out = []
    for o in [x for x in bpy.context.view_layer.objects if x is not None]:
        if o.type != "MESH" or o.name.startswith("hair"):
            continue
        mw = o.matrix_world
        out.append(BVHTree.FromPolygons([mw @ v.co for v in o.data.vertices],
                                        [tuple(p.vertices) for p in o.data.polygons]))
    return out


def _gap(arm, trees, names):
    meds = []
    for n in names:
        pb = arm.pose.bones[n]
        h, t = pb.head.copy(), pb.tail.copy()
        ds = []
        for k in range(1, 8):
            p = h + (t - h) * (k / 8.0)
            best = 9e9
            for tr in trees:
                loc, _nrm, _i, d = tr.find_nearest(p)
                if loc is not None and d < best:
                    best = d
            ds.append(best * 1000.0)
        meds.append(float(np.median(ds)))
        print("NEW %-22s 中位 %6.1fmm 长 %5.1fmm" % (n, meds[-1], (t - h).length * 1000))
    return float(np.median(meds))


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    sl = str(o.get("sleeve-l", "cloth_top_03"))
    sr = str(o.get("sleeve-r", "cloth_top_04"))
    for n in (sl, sr):
        if n not in bpy.data.objects:
            print("× 找不到袖件 %s" % n, file=sys.stderr)
            return 2
    arm, rows = build(sl, sr)
    trees = _trees()
    res = {"tool_rev": DEFRIG_REV, "shoulder_mm": SHOULDER_MM,
           "upper_mm": UPPER_MM, "fore_mm": FORE_MM, "hand_mm": HAND_MM, "sides": rows}
    for side in ("L", "R"):
        chain = _gap(arm, trees, _arm_names(side))
        res.setdefault("chain_mm", {})[side] = round(chain, 1)
        print("NEWCHAIN %s %.1fmm" % (side, chain))
    if o.get("out"):
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(str(o["out"])))
        print("SAVE %s" % o["out"])
    if o.get("json"):
        print("json → %s" % write_json(str(o["json"]), res, indent=1))
    if o.get("shot"):
        import importlib.util
        spec = importlib.util.spec_from_file_location("bi", os.path.join(HERE, "bone_inside.py"))
        bi = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bi)
        meshes = [x for x in bpy.context.view_layer.objects if x is not None and x.type == "MESH"]
        names = _arm_names("L") + _arm_names("R")
        print("SHOTS " + " ".join(bi._shoot(arm, meshes, names, os.path.abspath(str(o["shot"])),
                                           str(o.get("views", "front,side")))))
    return 0 if min(res["chain_mm"].values()) <= 60.0 else 3


if __name__ == "__main__":
    sys.exit(main())
