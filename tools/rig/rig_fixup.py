"""公共绑定修复工具（从 马庭芦花 .work/stageA|stageB 提取, 2026-11-28）.

两段都是实跑验证过的代码, 但目前只服务过一个资产 —— 第二个资产复用时先对读数。
用法见 docs/601-luhua_rig_2026-11-28.md §可复用工具抽取清单。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bmesh


def clean_degenerate_geometry(me, area_eps=1e-9, len_eps=1e-9):
    """删零面积面 + 零长度边, 再算一遍返回删了什么.

    背景: 8 个零面积面就足以让 bone heat 整体求解失败 → 全部顶点零权重
    (报 "Bone Heat Weighting: failed to find solution")。heat 之前必调。
    参数是 bpy.types.Mesh (网格数据), 调用方自己负责 remove_doubles/法线。
    """
    bm = bmesh.new()
    bm.from_mesh(me)
    kill_f = [f for f in bm.faces if f.calc_area() < area_eps]
    bmesh.ops.delete(bm, geom=kill_f, context='FACES_ONLY')
    kill_e = [e for e in bm.edges if e.calc_length() < len_eps]
    bmesh.ops.delete(bm, geom=kill_e, context='EDGES')
    out = {"zero_area_faces": len(kill_f), "zero_len_edges": len(kill_e)}
    bm.to_mesh(me)
    bm.free()
    return out


def zero_weight_fill_by_nearest(obj, rig, eps=0.001):
    """零权重顶点按最近 DEF 骨 head 配重 1.0, 返回补了几个.

    背景: check_bind 判 no-weights 的来源; 不补的话 GLB 导出这些顶点落 neutral_bone,
    转它全身乱动。
    """
    import numpy as np
    mesh = obj.data
    vco = np.array([[v.co.x, v.co.y, v.co.z] for v in mesh.vertices])
    wsum = np.zeros(len(mesh.vertices))
    names = {g.index: g.name for g in mesh.vertex_groups}
    for v in mesh.vertices:
        wsum[v.index] = sum(gg.weight for gg in v.groups if gg.group in names)
    zero_vi = np.where(wsum <= eps)[0]
    bones = [b for b in rig.data.bones if b.use_deform and b.name.startswith("DEF-")]
    if not len(zero_vi) or not bones:
        return 0
    heads = np.array([b.head_local for b in bones])
    gmap = {}
    for i, b in enumerate(bones):
        g = mesh.vertex_groups.get(b.name) or mesh.vertex_groups.new(name=b.name)
        gmap[i] = g
    for vi in zero_vi:
        j = int(np.argmin(np.linalg.norm(heads - vco[vi], axis=1)))
        gmap[j].add([int(vi)], 1.0, 'REPLACE')
    return int(len(zero_vi))


def drop_empty_deform_bones(rig, mesh, protected_prefixes=("DEF-",)):
    """删零权重形变骨, 但保留所有有权重骨的祖先链, 返回删除名单.

    背景: 直接删会把子链变成孤儿 —— GLB 里链骨变根关节, 转头马尾不跟。
    必须在 EDIT 模式外先算好名单再进 EDIT 删。
    """
    wcount = {g.name: 0 for g in mesh.vertex_groups}
    for v in mesh.vertices:
        for gg in v.groups:
            name = mesh.vertex_groups[gg.group].name
            if gg.weight > 0.001:
                wcount[name] = wcount.get(name, 0) + 1
    weighted = {b.name for b in rig.data.bones
                if b.use_deform and wcount.get(b.name, 0) > 0}
    drop = [b.name for b in rig.data.bones
            if b.use_deform and wcount.get(b.name, 0) == 0]
    # 祖先保护 (EDIT 模式下执行)
    bpy = __import__('bpy')
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    parent_of = {b.name: b.parent.name if b.parent else None
                 for b in rig.data.edit_bones}

    def ancestors(n):
        out = []
        while n and n in parent_of:
            n = parent_of[n]
            if n:
                out.append(n)
        return out

    keep = set()
    for n in weighted:
        keep.update(ancestors(n))
    drop = [n for n in drop if n not in keep]
    for n in drop:
        eb = rig.data.edit_bones.get(n)
        if eb:
            rig.data.edit_bones.remove(eb)
    bpy.ops.object.mode_set(mode='OBJECT')
    for n in drop:
        g = mesh.vertex_groups.get(n)
        if g:
            mesh.vertex_groups.remove(g)
    return drop


def fixup_chain_bones_for_glb(rig, mesh, chain_prefixes):
    """二级链骨 GLB 导出整形: DEF- 前缀 + use_deform + 父骨 ORG-*→DEF-*.

    背景: export_def_bones=True 按 use_deform 标志过滤 —— raw_copy 链骨不继承 deform
    会被丢(顶点落 neutral_bone); 父骨 ORG-* 非形变也被过滤, 链变根关节(转头马尾不跟)。
    返回 (改名数, 重挂父数)。
    """
    n_ren = 0
    for b in list(rig.data.bones):
        if b.name.startswith(tuple(chain_prefixes)) and not b.name.startswith("DEF-"):
            old = b.name
            rig.data.bones[old].name = "DEF-" + old
            rig.data.bones["DEF-" + old].use_deform = True
            if old in mesh.vertex_groups:
                mesh.vertex_groups[old].name = "DEF-" + old
            n_ren += 1
    import bpy
    bpy.ops.object.mode_set(mode='EDIT')
    n_rep = 0
    pref = tuple("DEF-" + p for p in chain_prefixes)
    for b in rig.data.edit_bones:
        if b.name.startswith(pref) and b.parent and b.parent.name.startswith("ORG-"):
            d = rig.data.edit_bones.get(b.parent.name.replace("ORG-", "DEF-", 1))
            if d:
                b.parent = d
                n_rep += 1
    bpy.ops.object.mode_set(mode='OBJECT')
    return n_ren, n_rep
