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


# ---- MMD 语义段定义（head -> 下游子骨 head）----
# 依据 §二十.143：手臂链八根骨 head 全部 0.0mm 锚在网格顶点，tail 普遍飘走；
# head->tail 段对判定不稳定（同件 hand A1 可 1502->0）。MMD/PMX 骨架本身无 tail 语义。
def mmd_segs(rig, deform_only=True):
    """head -> 最远 deform 子骨 head；无子骨时退回 head->tail（并标记 fallback）。"""
    mw = rig.matrix_world
    out, fb = {}, set()
    for b in rig.data.bones:
        if deform_only and not b.use_deform:
            continue
        h = mw @ b.head_local
        best = None
        for c in b.children:
            if deform_only and not c.use_deform:
                continue
            ch = mw @ c.head_local
            d = (ch - h).length
            if d > 1e-6 and (best is None or d > best[0]):
                best = (d, ch)
        if best:
            out[b.name] = (h, best[1])
        else:
            out[b.name] = (h, mw @ b.tail_local)
            fb.add(b.name)
    return out, fb


def prev_head(rig, bone_name):
    """上游骨的 head（用于取前臂指向）；无父则 None。"""
    b = rig.data.bones.get(bone_name)
    while b is not None and b.parent is not None:
        b = b.parent
        if b.use_deform:
            return rig.matrix_world @ b.head_local
    return None


def dominants(o):
    """每个顶点的主导骨名（权重最大者；无权重为 ""）。

    唯一实现：anim 里 `dominants`/`dom_by_weight` 曾各写一遍。只读 `vertex_groups`，
    不做阈值判定——"低于 0.5 算不算失配"是判据层的事，不是这里。
    """
    gi = {g.index: g.name for g in o.vertex_groups}
    out = []
    for v in o.data.vertices:
        b, w = "", -1.0
        for g in v.groups:
            if g.weight > w:
                w, b = g.weight, gi.get(g.group, "")
        out.append(b)
    return out


def new_bone(eb, name, head, tail, parent=None):
    """建骨骼：head/tail 接受 Vector 或三元组（赋值给 bpy 属性时统一转 tuple）。

    全仓三份 `mk(nm, h, t, par)` 的骨架（rig_parts / rig_min_full / skirt_rig_min）原本逐字相同，
    `b = eb.new(); b.head = Vector(h); b.tail = Vector(t); b.parent = par`——
    差别只有一处：要不要 Vector 包一层。bpy 的 Vector 属性接受任何序列，包不包结果一致。
    """
    b = eb.new(name)
    b.head = tuple(head)
    b.tail = tuple(tail)
    b.parent = parent
    return b
