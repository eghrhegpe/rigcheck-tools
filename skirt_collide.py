"""裙-腿碰撞探针：BVH overlap 统计穿模面对，顺便看裙骨权重覆盖范围。

用法：blender -b -P _rigcheck/skirt_collide.py -- <glb> <thigh_deg> [follow_deg]
  follow_deg：同时把前侧三条链（C00/C01/C07 的 R00）转这个角度，模拟"裙随腿"。

判据：pairs 就是穿模面对数，比"边长红线"直接——红线只说明网格拉伸，
穿模在红线里可能只被算成几条。2026-12-10 实测（茉子制服）：
抬腿60° 不跟随 537 对；前侧跟随 +30° 降到 276 对；-30° 反而涨到 1691 对，
方向错就雪上加霜，所以跟随角度必须按扇区定，不能统一取反。
"""
import bpy,sys,math
from mathutils import Matrix
from mathutils.bvhtree import BVHTree
argv=sys.argv[sys.argv.index("--")+1:]
glb=argv[0]; ang=float(argv[1])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm=[o for o in bpy.data.objects if o.type=="ARMATURE"][0]
body=max([o for o in bpy.data.objects if o.type=="MESH" and len(o.data.vertices)>500],key=lambda o:len(o.data.vertices))
gi={g.name:g.index for g in body.vertex_groups}
sk=[i for n,i in gi.items() if n.startswith("AutoSkirt")]
th=[i for n,i in gi.items() if n.startswith("DEF-thigh") or n.startswith("DEF-shin")]
ws=[];wt=[];z=[]
for v in body.data.vertices:
    s=sum(g.weight for g in v.groups if g.group in sk)
    t=sum(g.weight for g in v.groups if g.group in th)
    ws.append(s); wt.append(t); z.append((body.matrix_world@v.co).z)
cov=[i for i in range(len(ws)) if ws[i]>0.05]
print("COVER n=%d zmin=%.3f zmax=%.3f"%(len(cov),(min(z[i] for i in cov) if cov else -1.0),(max(z[i] for i in cov) if cov else -1.0)))
below=[i for i in cov if z[i]<0.45]; mix=[i for i in cov if wt[i]>0.05]
print("BELOW045 n=%d  MIX_THIGH n=%d  (share %.1f%%)"%(len(below),len(mix),100.0*len(mix)/max(1,len(cov))))
zs=sorted(z)
for lo in (0.30,0.40,0.45,0.50,0.55,0.60,0.65,0.70,0.75,0.80):
    n=sum(1 for i in cov if lo<=z[i]<lo+0.05)
    if n: print("ZBAND %.2f n=%d"%(lo,n))
if arm.animation_data: arm.animation_data_clear()
for pb in arm.pose.bones:
    pb.matrix_basis=Matrix.Identity(4)
    for c in pb.constraints: c.mute=True
bpy.context.view_layer.update()
pb=arm.pose.bones["DEF-thigh.L"]
pb.rotation_mode="XYZ"; pb.rotation_euler=(math.radians(ang),0,0)
fdeg=float(argv[2]) if len(argv)>2 else 0.0
automap = (len(argv)>3 and argv[3]=="automap")
if automap:
    cbx=sum((body.matrix_world@v.co).x for v in body.data.vertices)/len(body.data.vertices)
    cby=sum((body.matrix_world@v.co).y for v in body.data.vertices)/len(body.data.vertices)
    side=argv[4] if len(argv)>4 else "L"
    tban=arm.data.bones.get("DEF-thigh."+side)
    th_ang=0.0
    if tban:
        lt=arm.matrix_world@tban.head_local
        th_ang=math.atan2(lt.y-cby, lt.x-cbx)
    mapped=[]
    for b in arm.data.bones:
        if not (b.name.startswith("AutoSkirt") and b.name.endswith("R00")): continue
        h=arm.matrix_world@b.head_local
        a=math.atan2(h.y-cby, h.x-cbx)
        w=max(0.0, math.cos(a-th_ang))
        if w<0.10: continue
        q=arm.pose.bones.get(b.name)
        if not q: continue
        q.rotation_mode="XYZ"; q.rotation_euler=(math.radians(0.7*ang*w),0,0)
        mapped.append((b.name, round(w,2), round(0.7*ang*w,1)))
    print("AUTOMAP|side=%s|thigh_ang=%.0f|chains=%s"%(side, math.degrees(th_ang),
          ", ".join("%s w=%.2f deg=%.1f"%m for m in mapped)))
elif fdeg:
    for nm in ("AutoSkirt_C00_R00","AutoSkirt_C01_R00","AutoSkirt_C07_R00"):
        q=arm.pose.bones.get(nm)
        if q:
            q.rotation_mode="XYZ"; q.rotation_euler=(math.radians(fdeg),0,0)
bpy.context.view_layer.update()
dg=bpy.context.evaluated_depsgraph_get()
ev=body.evaluated_get(dg); m=ev.to_mesh(); mw=ev.matrix_world
vs=[mw@v.co.copy() for v in m.vertices]
def faces(cond):
    out=[]
    for p in m.polygons:
        ok=all(cond[p.vertices[0]],) and True
        out.append(p)
    return out
mode_island = "island" in argv
if mode_island:
    cx=sum((body.matrix_world@v.co).x for v in body.data.vertices)/len(body.data.vertices)
    cy=sum((body.matrix_world@v.co).y for v in body.data.vertices)/len(body.data.vertices)
    import bmesh as _bm
    bb=_bm.new(); bb.from_mesh(body.data); bb.verts.ensure_lookup_table()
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
        zs_=[z[i] for i in ids]; rs_=[math.hypot((body.matrix_world@body.data.vertices[i].co).x-cx,(body.matrix_world@body.data.vertices[i].co).y-cy) for i in ids]
        if len(ids)>=60 and min(zs_)>=0.30 and max(zs_)<=zc and (max(zs_)-min(zs_))>=0.08 and max(rs_)>=0.115:
            keepI.update(ids)
    fs=[p for p in m.polygons if all(i in keepI for i in p.vertices)]
else:
    fs=[p for p in m.polygons if all(ws[i]>0.15 for i in p.vertices)]
ft=[p for p in m.polygons if all(wt[i]>0.35 for i in p.vertices)]
def tree(polys):
    verts=[];idx=[]
    for p in polys:
        base=len(verts)
        verts.extend([tuple(vs[i]) for i in p.vertices])
        for k in range(1,len(p.vertices)-1):
            idx.append((base,base+k,base+k+1))
    return BVHTree.FromPolygons(verts,idx,all_triangles=True)
a=tree(fs); b=tree(ft)
ov=a.overlap(b)
print("COLLIDE skirtfaces=%d legfaces=%d pairs=%d"%(len(fs),len(ft),len(ov)))
