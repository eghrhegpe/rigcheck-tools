"""按显式对象/骨名重建候选集——把写死的 tripo_part_* / L_Thigh 换成调用方给的名字。

只重建 lib 的 SKIRT_OBJS / LEG_OBJS / LEGNAMES / GRP / CAND，不改 lib 内部实现。
这是「边界层名字归一化」的第一小步：先能按名字跑，再谈语义角色映射。

miko 那件（.work/tripo_h35_miko_2026-12-08/card1_chain_skirt.blend）实测：
  skirt=cloth_long, legs=leg_L,leg_R, legbones=DEF-thigh.L,DEF-shin.L,...
  换名后 REST 4.47mm/12 点、左大腿抬 45° 19.47mm/114 点；不换名则 n_skirts=0 → NO_MEASURE。
"""


def apply(libmod, bpy, skirt_names, leg_names, legbones=None):
    """按名字重建 libmod 的候选集，返回 (chain_names, cand_counts)。"""
    libmod.SKIRT_OBJS = [bpy.data.objects[n] for n in skirt_names if n in bpy.data.objects]
    libmod.LEG_OBJS = [bpy.data.objects[n] for n in leg_names if n in bpy.data.objects]
    if legbones:
        libmod.LEGNAMES = [b for b in legbones if b]

    chain = libmod.CHAIN
    chain_names = {pb.name for pb in chain}
    grp = {}
    for ob in libmod.SKIRT_OBJS:
        gi = {g.index: g.name for g in ob.vertex_groups}
        mw = ob.matrix_world
        tbl = []
        for v in ob.data.vertices:
            best, bw = None, 0.0
            for g in v.groups:
                nm = gi[g.group]
                if nm in chain_names and g.weight > bw:
                    best, bw = nm, g.weight
            tbl.append((best, bw, (mw @ v.co).z))
        grp[ob.name] = tbl
    libmod.GRP = grp
    libmod.CAND = [
        (ob, [i for i, (b, w, z) in enumerate(grp[ob.name]) if b and z < 0.56 and w > 0.05])
        for ob in libmod.SKIRT_OBJS
    ]
    return [pb.name for pb in chain], [len(c) for _, c in libmod.CAND]
