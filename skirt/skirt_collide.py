"""裙-腿碰撞探针：BVH overlap 统计穿模面对，顺便看裙骨权重覆盖范围。

用法：blender -b -P _rigcheck/skirt_collide.py -- <glb> <thigh_deg> [follow_deg] [island zcap] [legs=<cache.json>]
口径：
  腿面集合 legfaces 可用 legs= 缓存（原件生成、接管件复用），保证分母跨版本不变；
  rest 与 pose 各测一次，delta = pose - rest 才是"抬腿新增的穿模"，
  静息本身就相交的资产不能用绝对 pairs 跨版本比较。
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os, sys
from rigcheck_util import write_json, read_json  # noqa: E402
from core.skirt_bvh import collide
from core.weight import LEG_FACE_W   # 唯一实现：evaluated 世界坐标 + 两组面集求交
import bpy,sys,math,json,os
from mathutils import Matrix
from mathutils.bvhtree import BVHTree
argv=sys.argv[sys.argv.index("--")+1:]
glb=argv[0]; ang=float(argv[1])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm=[o for o in bpy.data.objects if o.type=="ARMATURE"][0]
body=max([o for o in bpy.data.objects if o.type=="MESH" and len(o.data.vertices)>500],key=lambda o:len(o.data.vertices))
me=body.data
gi={g.name:g.index for g in body.vertex_groups}
sk=[i for n,i in gi.items() if n.startswith("AutoSkirt")]
th=[i for n,i in gi.items() if n.startswith("DEF-thigh") or n.startswith("DEF-shin")]
ws=[];wt=[];z=[]
for v in me.vertices:
    s=sum(g.weight for g in v.groups if g.group in sk)
    t=sum(g.weight for g in v.groups if g.group in th)
    ws.append(s); wt.append(t); z.append((body.matrix_world@v.co).z)
cov=[i for i in range(len(ws)) if ws[i]>0.05]
print("COVER n=%d zmin=%.3f zmax=%.3f"%(len(cov),(min(z[i] for i in cov) if cov else -1.0),(max(z[i] for i in cov) if cov else -1.0)))

# ---- 面集合（基于 rest 拓扑，权重阈值只用于定义集合，不参与测量）----
mode_island = "island" in argv
if mode_island:
    cx=sum((body.matrix_world@v.co).x for v in me.vertices)/len(me.vertices)
    cy=sum((body.matrix_world@v.co).y for v in me.vertices)/len(me.vertices)
    import bmesh as _bm
    bb=_bm.new(); bb.from_mesh(me); bb.verts.ensure_lookup_table()
    seen=set(); keepI=set()
    zc=float(argv[argv.index("island")+1]) if len(argv)>argv.index("island")+1 else 0.60
    for v in bb.verts:
        if v.index in seen: continue
        seen.add(v.index); st=[v]; ids=[v.index]
        while st:
            c=st.pop()
            for e in c.link_edges:
                o2=e.other_vert(c)
                if o2.index not in seen: seen.add(o2.index); st.append(o2); ids.append(o2.index)
        zs_=[z[i] for i in ids]
        rs_=[math.hypot((body.matrix_world@me.vertices[i].co).x-cx,(body.matrix_world@me.vertices[i].co).y-cy) for i in ids]
        if len(ids)>=60 and min(zs_)>=0.30 and max(zs_)<=zc and (max(zs_)-min(zs_))>=0.08 and max(rs_)>=0.115:
            keepI.update(ids)
    fs=[p for p in me.polygons if all(i in keepI for i in p.vertices)]
else:
    fs=[p for p in me.polygons if all(ws[i]>0.15 for i in p.vertices)]
legcache = next((a.split("=",1)[1] for a in argv if a.startswith("legs=")), None)
if legcache and os.path.exists(legcache):
    blob=read_json(legcache)
    if isinstance(blob,list): blob={"n":0,"idx":blob}
    idx=set(blob["idx"])
    if blob["n"] and blob["n"]!=len(me.vertices):
        # 顶点数变了：按坐标哈希重映射，避免分母静默漂移
        key={}
        for v in me.vertices:
            k=(round(v.co.x,4),round(v.co.y,4),round(v.co.z,4))
            key.setdefault(k,v.index)
        miss=0; newidx=set()
        for kc in blob.get("co",[]):
            j=key.get((round(kc[0],4),round(kc[1],4),round(kc[2],4)))
            if j is None: miss+=1
            else: newidx.add(j)
        print("LEGSET remap n %d->%d mapped=%d miss=%d"%(blob["n"],len(me.vertices),len(newidx),miss))
        idx=newidx
    ft=[p for p in me.polygons if all(i in idx for i in p.vertices)]
    print("LEGSET loaded %s faces=%d"%(legcache,len(ft)))
else:
    ft=[p for p in me.polygons if all(wt[i] > LEG_FACE_W for i in p.vertices)]
    if legcache:
        idx=sorted({i for p in ft for i in p.vertices})
        co=[[round(me.vertices[i].co.x,4),round(me.vertices[i].co.y,4),round(me.vertices[i].co.z,4)] for i in idx]
        write_json(legcache, {"n":len(me.vertices),"idx":idx,"co":co})
        print("LEGSET saved %s faces=%d verts=%d"%(legcache,len(ft),len(idx)))
fs_idx=[];ft_idx=[]
fs_owner=[];ft_owner=[]
_legname={}
for n,i in gi.items():
    if n.startswith(("DEF-thigh","DEF-shin")): _legname[i]=n
for pi,p in enumerate(fs):
    for k in range(1,len(p.vertices)-1):
        fs_idx.append((p.vertices[0],p.vertices[k],p.vertices[k+1])); fs_owner.append(pi)
for pi,p in enumerate(ft):
    for k in range(1,len(p.vertices)-1):
        ft_idx.append((p.vertices[0],p.vertices[k],p.vertices[k+1])); ft_owner.append(pi)
def domleg(poly_index):
    p=ft[poly_index]; best=(None,-1.0)
    for vi in p.vertices:
        for g in me.vertices[vi].groups:
            if g.group in _legname and g.weight>best[1]: best=(_legname[g.group],g.weight)
    return best[0] or "none"

# ---- 测量：同一套面索引，只换顶点坐标 ----
def build():
    out = set(collide(body, fs_idx, ft_idx))   # 唯一实现：core.skirt_bvh.collide（取 evaluated 世界坐标 → 两组面集求交）
    return out

if arm.animation_data: arm.animation_data_clear()
for pb in arm.pose.bones:
    pb.matrix_basis=Matrix.Identity(4)
    for c in pb.constraints: c.mute=True
bpy.context.view_layer.update()
set_rest=build(); pairs_rest=len(set_rest)

pb=arm.pose.bones["DEF-thigh.L"]
if not os.environ.get("SKIRT_ONLY"):
    pb.rotation_mode="XYZ"; pb.rotation_euler=(math.radians(ang),0,0)
fdeg=float(argv[2]) if len(argv)>2 else 0.0
automap=("automap" in argv)
if automap:
    cbx=sum((body.matrix_world@v.co).x for v in me.vertices)/len(me.vertices)
    cby=sum((body.matrix_world@v.co).y for v in me.vertices)/len(me.vertices)
    side=next((a.split("=",1)[1] for a in argv if a.startswith("side=")),"L")
    tban=arm.data.bones.get("DEF-thigh."+side)
    th_ang=0.0
    if tban:
        lt=arm.matrix_world@tban.head_local
        th_ang=math.atan2(lt.y-cby,lt.x-cbx)
    mapped=[]
    for b in arm.data.bones:
        if not (b.name.startswith("AutoSkirt") and b.name.endswith("R00")): continue
        h=arm.matrix_world@b.head_local
        a=math.atan2(h.y-cby,h.x-cbx)
        w=max(0.0,math.cos(a-th_ang))
        if w<0.10: w=0.10  # 未驱动扇区停在原位会把裙摆按住，给底线跟随
        q=arm.pose.bones.get(b.name)
        if not q: continue
        LR=float(os.environ.get("SKIRT_FOLLOW","0.7"))
        q.rotation_mode="XYZ"; q.rotation_euler=(math.radians(LR*ang*w),0,0)
        mapped.append((b.name,round(w,2),round(LR*ang*w,1)))
    print("AUTOMAP|side=%s|thigh_ang=%.0f|chains=%s"%(side,math.degrees(th_ang),
          ", ".join("%s w=%.2f deg=%.1f"%m for m in mapped)))
elif fdeg:
    for nm in ("AutoSkirt_C00_R00","AutoSkirt_C01_R00","AutoSkirt_C07_R00"):
        q=arm.pose.bones.get(nm)
        if q:
            q.rotation_mode="XYZ"; q.rotation_euler=(math.radians(fdeg),0,0)
bpy.context.view_layer.update()
set_pose=build(); pairs_pose=len(set_pose)
print("COLLIDE skirtfaces=%d legfaces=%d rest=%d pose=%d delta=%d"%(
    len(fs),len(ft),pairs_rest,pairs_pose,pairs_pose-pairs_rest))
new=[q for q in set_pose if q not in set_rest]
if new:
    zb={};bb={}
    for ti,tj in new:
        ps=fs_idx[ti]; zm=sum(z[vi] for vi in ps)/3.0
        kb="%.2f"%(math.floor(zm*10)/10.0); zb[kb]=zb.get(kb,0)+1
        nm=domleg(ft_owner[tj]); bb[nm]=bb.get(nm,0)+1
    top=", ".join("%s n=%d"%(k,v) for k,v in sorted(zb.items(),key=lambda t:-t[1])[:4])
    print("DELTA_Z %s"%top)
    print("DELTA_BONE %s"%", ".join("%s n=%d"%(k,v) for k,v in sorted(bb.items(),key=lambda t:-t[1])[:4]))
    sk_w=sum(1 for ti,_ in new if all(ws[vi]>0.05 for vi in fs_idx[ti]))
    print("DELTA_SKWEIGHT covered=%d/%d"%(sk_w,len(new)))
