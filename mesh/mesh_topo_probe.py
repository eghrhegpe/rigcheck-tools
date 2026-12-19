import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import bpy, bmesh, sys, json, numpy as np
from core.eval import rest_world_array  # noqa: E402
from core.scene_boot import pick_largest_skinned_mesh  # noqa: E402
SRC=''
# 文件已由 -b 打开
ob=pick_largest_skinned_mesh()
me=ob.data
bm=bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
# 连通块
comps=[]; seen=set()
for v in bm.verts:
    if v.index in seen: continue
    stack=[v]; comp=[]
    seen.add(v.index)
    while stack:
        x=stack.pop(); comp.append(x.index)
        for e in x.link_edges:
            o=e.other_vert(x)
            if o.index not in seen: seen.add(o.index); stack.append(o)
    comps.append(comp)
comps.sort(key=len,reverse=True)
print("COMPS",len(comps),"sizes_top8",[len(c) for c in comps[:8]],"singletons",sum(1 for c in comps if len(c)==1))
cid={}
for i,c in enumerate(comps):
    for vi in c: cid[vi]=i
nonman=[e for e in bm.edges if not e.is_manifold]
print("NONMANIFOLD edges",len(nonman),"boundary",sum(1 for e in bm.edges if e.is_boundary))
names=[g.name for g in ob.vertex_groups]
co=rest_world_array(ob)*1000
top=[names[max(v.groups,key=lambda g:g.weight).group] if v.groups else "" for v in me.vertices]
# 跨侧边（thigh.L vs thigh.R）与 L/R 桥
L=lambda s: s.endswith(".L") or s.endswith(".L.001") or ".L." in s
R=lambda s: s.endswith(".R") or s.endswith(".R.001") or ".R." in s
cross=[]; arm_skirt=[]
for e in bm.edges:
    a,b=e.verts[0].index,e.verts[1].index
    ta,tb=top[a],top[b]
    if (L(ta) and R(tb)) or (R(ta) and L(tb)):
        if ("thigh" in ta or "shin" in ta or "pelvis" in ta) and ("thigh" in tb or "shin" in tb or "pelvis" in tb):
            cross.append((e.index,a,b,cid[a],cid[b]))
    if ("forearm" in ta and ("thigh" in tb or "pelvis" in tb or "shin" in tb)) or ("forearm" in tb and ("thigh" in ta or "pelvis" in ta or "shin" in ta)):
        arm_skirt.append((e.index,a,b,cid[a],cid[b]))
print("CROSSLEG edges",len(cross),"same_comp",sum(1 for x in cross if x[3]==x[4]),"comps",sorted(set((x[3],x[4]) for x in cross))[:6])
print("ARMSKIRT edges",len(arm_skirt),"same_comp",sum(1 for x in arm_skirt if x[3]==x[4]),"comps",sorted(set((x[3],x[4]) for x in arm_skirt))[:6])
# 峰值顶点所在壳
for vi in (1391,1400):
    print("VERT %d comp=%d compsize=%d z=%.0f top=%s"%(vi,cid[vi],len(comps[cid[vi]]),co[vi,2],top[vi]))
bm.free()
