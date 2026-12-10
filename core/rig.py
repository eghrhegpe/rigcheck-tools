"""骨架/网格访问与骨段可用性判据（A0 辅助、A1 主判）的单一实现。"""
import bpy
from mathutils import Vector
from core.geom import seg_dist, bone_A0

HAND_PRE = ("DEF-hand.",)
FING_PRE = "DEF-f_"
PALM_PRE = "DEF-palm."


def pick(rig_name=None, mesh_min=10000):
    """取骨架与主网格。骨架按名取（避免 Metarig 抢）；网格取顶点最多的。"""
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) >= mesh_min]
    if not arms or not meshes:
        return None, None
    if rig_name and rig_name in bpy.data.objects:
        rig = bpy.data.objects[rig_name]
    else:
        rig = max(arms, key=lambda r: len(r.data.bones))
    mesh = max(meshes, key=lambda m: len(m.data.vertices))
    return rig, mesh


def world_co(mesh):
    return [mesh.matrix_world @ v.co for v in mesh.data.vertices]


def bone_segs(rig, deform_only=True):
    mw = rig.matrix_world
    out = {}
    for b in rig.data.bones:
        if deform_only and not b.use_deform:
            continue
        out[b.name] = (mw @ b.head_local, mw @ b.tail_local)
    return out


def chain(side):
    return set(["DEF-hand." + side]) | set(
        b for b in () if False) | set()


def chain_names(names, side):
    return {n for n in names
            if n == "DEF-hand." + side or n.startswith(FING_PRE) or n.startswith(PALM_PRE)}


def ownership(co, segs, center, radius=0.45):
    """A1：最近骨归属计数（候选骨限定距 center 一定半径内，避免全骨扫描）。"""
    cand = {n: s for n, s in segs.items() if min((s[0] - center).length, (s[1] - center).length) < radius}
    own = {}
    for c in co:
        best, bn = 1e9, None
        for n, (a, b) in cand.items():
            d = seg_dist(c, a, b)
            if d < best:
                best, bn = d, n
        if bn:
            own[bn] = own.get(bn, 0) + 1
    return own, cand


def side_verdict(rig, co, side, own, segs):
    """单侧判定：A0（骨段是否贴网格）+ A1（手骨是否真的认领顶点）。左右独立，不合并。"""
    hn = "DEF-hand." + side
    if hn not in segs:
        return dict(side=side, ok=False, why="no_bone")
    h, t = segs[hn]
    a0 = bone_A0(co, h, t)
    a1_hand = own.get(hn, 0)
    a1_fing = sum(v for k, v in own.items() if k.startswith(FING_PRE) and k.endswith("." + side))
    a1_chain = a1_hand + a1_fing
    ok = (a1_hand > 0) and (a1_chain == 0 or a1_hand >= 0.5 * a1_fing)
    return dict(side=side, ok=ok, a0=a0, a1_hand=a1_hand, a1_fing=a1_fing,
                a1_chain=a1_chain, ratio=round(a1_hand / max(a1_fing, 1), 2))


def nearest_names(co, segs, center, radius=0.45):
    """逐顶点最近骨名（A1 归属向量）。返回 (names, cand_count)。"""
    cand = {n: s for n, s in segs.items() if min((s[0] - center).length, (s[1] - center).length) < radius}
    out = []
    for c in co:
        best, bn = 1e9, None
        for n, (a, b) in cand.items():
            d = seg_dist(c, a, b)
            if d < best:
                best, bn = d, n
        out.append(bn)
    return out, len(cand)
