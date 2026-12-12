"""裙片选点 + 整片绑 thigh + 穿模读数 + 渲染 QA（一步到位，不建骨）。

选点三闸：
1. 岛级：z 带、最小高度、最大半径（防腿环/小饰品）；
2. 岛排序：先按顶点数取前 6，再按 z 中心升序取前 N（裙摆重心最低的那几个）；
3. 顶点级主导骨黑名单：top1 属于 head/hair/neck/hand/arm/foot/toe/calf 的直接踢出。

用法：blender -b -P _rigcheck/skirt_thighbind.py -- <glb> <zcap> <topn> <outdir>
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os, sys
from core.skirt_bvh import bvh_tris
from core.weight import LEG_FACE_W, leg_face_weight   # 唯一实现：炸三角+建树（原 9 处 `def tr` 各写一遍）
import bpy,sys,math,os,bmesh
from collections import Counter
from mathutils import Matrix,Vector
from mathutils.bvhtree import BVHTree

argv=sys.argv[sys.argv.index("--")+1:]
glb=argv[0]; zcap=float(argv[1]); TOPN=int(argv[2]); outd=argv[3]
BLACK=("DEF-head","DEF-hair","DEF-neck","DEF-hand","DEF-palm","DEF-forearm",
       "DEF-upper_arm","DEF-thumb","DEF-foot","DEF-toe","DEF-calf","DEF-shin")
ACCEPT=("DEF-pelvis","DEF-thigh","DEF-spine","DEF-breast")

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm=[o for o in bpy.data.objects if o.type=="ARMATURE"][0]
body=max([o for o in bpy.data.objects if o.type=="MESH" and len(o.data.vertices)>500],key=lambda o:len(o.data.vertices))
me=body.data; mw=body.matrix_world; gn={g.index:g.name for g in body.vertex_groups}
cx=sum((mw@v.co).x for v in me.vertices)/len(me.vertices)
cy=sum((mw@v.co).y for v in me.vertices)/len(me.vertices)
z=[(mw@v.co).z for v in me.vertices]
r=[math.hypot((mw@v.co).x-cx,(mw@v.co).y-cy) for v in me.vertices]
top1=[None]*len(me.vertices)
for v in me.vertices:
    gs=list(v.groups)
    if gs: top1[v.index]=gn[max(gs,key=lambda g:g.weight).group]
wt = leg_face_weight(me, gn)

bm=bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
seen=set(); comps=[]
for v in bm.verts:
    if v.index in seen: continue
    seen.add(v.index); st=[v]; ids=[v.index]
    while st:
        c=st.pop()
        for e in c.link_edges:
            o=e.other_vert(c)
            if o.index not in seen: seen.add(o.index); st.append(o); ids.append(o.index)
    comps.append(ids)
cand=[]
for ids in comps:
    if len(ids)<60: continue
    zs=[z[i] for i in ids]
    if min(zs)<0.30 or max(zs)>zcap or (max(zs)-min(zs))<0.08: continue
    if max(r[i] for i in ids)<0.115: continue
    cand.append(ids)
print("CAND n=%d sizes=%s"%(len(cand),sorted([len(c) for c in cand],reverse=True)[:6]))
cand.sort(key=lambda ids:-len(ids))
cand=cand[:6]
cand.sort(key=lambda ids:sum(z[i] for i in ids)/len(ids))
sel=set()
for ids in cand[:TOPN]: sel.update(ids)
drop=0
for i in list(sel):
    t=(top1[i] or "").split(".")[0]
    if t in BLACK or t not in ACCEPT:
        sel.discard(i); drop+=1
print("SEL n=%d (dropped %d by dominant-bone gate)"%(len(sel),drop))
keepz=[z[i] for i in sel]
_mix=Counter((top1[i] or "").split(".")[0] for i in sel)
print("SEL_Z %.3f-%.3f top1=%s" % (min(keepz), max(keepz), dict(_mix.most_common(4))))

fs_idx=[];ft_idx=[]
for p in me.polygons:
    if all(i in sel for i in p.vertices):
        for k in range(1,len(p.vertices)-1): fs_idx.append((p.vertices[0],p.vertices[k],p.vertices[k+1]))
    if all(wt[i] > LEG_FACE_W for i in p.vertices):
        for k in range(1,len(p.vertices)-1): ft_idx.append((p.vertices[0],p.vertices[k],p.vertices[k+1]))
print("FACES skirt=%d leg=%d"%(len(fs_idx),len(ft_idx)))

def pairs(deg):
    for pb in arm.pose.bones:
        pb.matrix_basis=Matrix.Identity(4)
        for c in pb.constraints: c.mute=True
    t=arm.pose.bones.get("DEF-thigh.L")
    if t: t.rotation_mode="XYZ"; t.rotation_euler=(math.radians(deg),0,0)
    bpy.context.view_layer.update()
    dg=bpy.context.evaluated_depsgraph_get(); ev=body.evaluated_get(dg); m=ev.to_mesh(); mw2=ev.matrix_world
    vs=[mw2@v.co.copy() for v in m.vertices]
    tr=lambda idx: bvh_tris(vs,idx)   # 唯一实现：core.skirt_bvh.bvh_tris
    n=len(tr(fs_idx).overlap(tr(ft_idx))); ev.to_mesh_clear(); return n

r0=pairs(0)
tl=body.vertex_groups.get("DEF-thigh.L"); tr_=body.vertex_groups.get("DEF-thigh.R")
for i in sel:
    g=tl if (mw@me.vertices[i].co).x>=cx else tr_
    if not g: continue
    for grp in list(me.vertices[i].groups): body.vertex_groups[grp.group].remove([i])
    g.add([i],1.0,"REPLACE")
p60=pairs(60)
print("THIGHBIND sel=%d rest=%d pose60=%d delta=%d"%(len(sel),r0,p60,p60-r0))

scn=bpy.context.scene; scn.render.engine="BLENDER_WORKBENCH"
scn.display.shading.light="STUDIO"; scn.display.shading.color_type="SINGLE"
scn.display.shading.single_color=(0.80,0.79,0.77)
scn.render.resolution_x=820; scn.render.resolution_y=1020
cam_d=bpy.data.cameras.new("C"); cam=bpy.data.objects.new("C",cam_d)
scn.collection.objects.link(cam); scn.camera=cam
cam_d.type="ORTHO"; cam_d.ortho_scale=1.12
xs=[(mw@v.co).x for v in me.vertices]; ys=[(mw@v.co).y for v in me.vertices]
mx=(min(xs)+max(xs))/2; my=(min(ys)+max(ys))/2
tag=os.path.basename(glb).split(".")[0]
for view,pos in (("front",(mx,my-3,0.5)),("side",(mx+3,my,0.5))):
    cam.location=pos
    cam.rotation_euler=(Vector((mx,my,0.5))-Vector(pos)).to_track_quat("-Z","Y").to_euler()
    scn.render.filepath=os.path.join(outd,"%s_%s.png"%(tag,view))
    bpy.ops.render.render(write_still=True)
    print("SHOT",scn.render.filepath)
