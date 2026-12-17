# -*- coding: utf-8 -*-
"""cloth_bake / cloth_bake_ssd 共用：把 SKIRT-* 骨链按 seg 段切分并线性重分配轴向权重。"""
from __future__ import annotations


def split_chains(arm, ob, seg, *, keep_connect=True, guard=False, print_weights=False):
    """替换每条 SKIRT-* 链为 seg 节骨，权重按骨轴线性三角核重分配到新骨组。

    cloth_bake: keep_connect=True, guard=True（seg<=1 直接返回原骨名）
    cloth_bake_ssd: keep_connect=False（断开给平移自由度；seg=1 也会重命名为 -0 节）
    """
    from mathutils import Vector
    import bpy
    old = [b for b in arm.data.bones if b.name.startswith("SKIRT-") and b.name != "SKIRT-ROOT"]
    if guard and seg <= 1:
        return [b.name for b in old]
    rest = {b.name: (Vector(b.head_local), Vector(b.tail_local)) for b in old}
    parent_of = {b.name: (b.parent.name if b.parent else None) for b in old}
    conn = {b.name: b.use_connect for b in old}
    for o in bpy.context.view_layer.objects:
        o.select_set(o is arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    made = []
    for b in old:
        h, t = rest[b.name]
        d = t - h
        prev = None
        for i in range(seg):
            nm = "%s-%d" % (b.name, i)
            nb = eb.new(nm)
            nb.head = h + d * (i / seg)
            nb.tail = h + d * ((i + 1) / seg)
            nb.align_roll(b.tail_local - b.head_local)
            if i == 0:
                nb.parent = eb[parent_of[b.name]] if parent_of[b.name] in eb else None
                nb.use_connect = conn[b.name] if keep_connect else False
            else:
                nb.parent = prev
                nb.use_connect = keep_connect
            prev = nb
            made.append(nm)
    for b in old:
        eb.remove(eb[b.name])
    bpy.ops.object.mode_set(mode="OBJECT")
    gnames = {g.index: g.name for g in ob.vertex_groups}
    W = {}
    for v in ob.data.vertices:
        p = v.co.copy()
        for g in v.groups:
            gn = gnames.get(g.group)
            if gn not in rest or g.weight <= 0:
                continue
            h, t = rest[gn]
            ax = t - h
            u = max(0.0, min(1.0, (p - h).dot(ax) / max(ax.length_squared, 1e-12)))
            for i in range(seg):
                lo, hi = i / seg, (i + 1) / seg
                c, span = (lo + hi) / 2.0, (hi - lo) / 2.0
                w = max(0.0, 1.0 - abs(u - c) / span)
                if w > 1e-4:
                    W.setdefault("%s-%d" % (gn, i), []).append((v.index, g.weight * w))
    for gn in rest:
        if gn in ob.vertex_groups:
            ob.vertex_groups.remove(ob.vertex_groups[gn])
    for nm, pairs in W.items():
        vg2 = ob.vertex_groups.get(nm) or ob.vertex_groups.new(name=nm)
        for vi, w in pairs:
            vg2.add([vi], w, "ADD")
    if print_weights:
        print("SPLIT", len(old), "→", len(made), "骨；权重组", len(W))
    else:
        print("SPLIT", len(old), "→", len(made))
    return made
