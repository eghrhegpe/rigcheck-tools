"""裙片选点（四道闸）+ 同一选点下「原件权重 vs 整片绑 thigh」A/B 对比。

为什么需要 A/B：以前「原件 333 → 修后 173」跨了不同选点，不可比。
现在同一批顶点、同一套面索引、同一个姿态，只换权重，才是单变量。

选点四闸：
  G1 岛级几何：min z >= 0.25、max z <= zcap、高度 >= 0.15、rmax >= 0.115
  G2 环向覆盖：顶点按 atan2 分 36 bin，覆盖 >= 18 bin（180°）—— 挡头发窄条/腿环/鞋
  G3 主导骨白名单：top1 必须 ∈ {pelvis, thigh, spine}
  G4 人工指认（可选）：IDX=<file> 每行一个顶点索引，给了就跳过 G1–G3

用法：blender -b -P _rigcheck/skirt_ring_bind.py -- <glb> <zcap> <outdir> [TOPN] [IDX=file] [TAG=name]
"""
import bpy,sys,math,os,bmesh
from collections import Counter
from mathutils import Matrix,Vector
from mathutils.bvhtree import BVHTree

argv=sys.argv[sys.argv.index("--")+1:]
glb=argv[0]; zcap=float(argv[1]); outd=argv[2]
pos=[a for a in argv[3:] if not a.startswith(("IDX=","TAG=","EXPORT=","MODE="))]
TOPN=int(pos[0]) if pos else 8
expPath=next((a.split('=',1)[1] for a in argv if a.startswith('EXPORT=')),None)
forceMode=next((a.split('=',1)[1] for a in argv if a.startswith('MODE=')),None)
idxfile=next((a.split("=",1)[1] for a in argv if a.startswith("IDX=")),None)
tag=next((a.split("=",1)[1] for a in argv if a.startswith("TAG=")),os.path.basename(glb).split(".")[0])

ACCEPT=("DEF-pelvis","DEF-thigh","DEF-spine")
HM=float(os.environ.get("HM","0.15"))   # 岛最小高度（米）：短裙 13cm 会被 0.15 挡住
RMIN=float(os.environ.get("RMIN","0.115"))

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm=[o for o in bpy.data.objects if o.type=="ARMATURE"][0]
body=max([o for o in bpy.data.objects if o.type=="MESH" and len(o.data.vertices)>500],key=lambda o:len(o.data.vertices))
me=body.data; mw=body.matrix_world
gn={g.index:g.name for g in body.vertex_groups}
cx=sum((mw@v.co).x for v in me.vertices)/len(me.vertices)
cy=sum((mw@v.co).y for v in me.vertices)/len(me.vertices)
z=[(mw@v.co).z for v in me.vertices]
rr=[math.hypot((mw@v.co).x-cx,(mw@v.co).y-cy) for v in me.vertices]
top1=[None]*len(me.vertices)
for v in me.vertices:
    gs=list(v.groups)
    if gs:
        top1[v.index]=gn[max(gs,key=lambda g:g.weight).group]
wt=[sum(g.weight for g in v.groups if gn[g.group].startswith(("DEF-thigh","DEF-shin"))) for v in me.vertices]

if idxfile:
    sel={int(l) for l in open(idxfile) if l.strip()}
    print("SEL_IDX %d (manual)"%len(sel))
else:
    bm=bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
    seen=set(); comps=[]
    for v in bm.verts:
        if v.index in seen: continue
        seen.add(v.index); st=[v]; ids=[v.index]
        while st:
            c=st.pop()
            for e in c.link_edges:
                o=e.other_vert(c)
                if o.index not in seen:
                    seen.add(o.index); st.append(o); ids.append(o.index)
        comps.append(ids)
    bm.free()
    kept=[]
    for ids in comps:
        if len(ids)<40: continue
        zs=[z[i] for i in ids]
        if min(zs)<0.25 or max(zs)>zcap or (max(zs)-min(zs))<HM: continue
        if max(rr[i] for i in ids)<RMIN: continue
        kept.append(ids)
    if os.environ.get("DUMP"):
        for ids in sorted(kept,key=lambda t:-len(t))[:12]:
            bins=set()
            for i in ids:
                q=mw@me.vertices[i].co
                bins.add(int((math.atan2(q.y-cy,q.x-cx)+math.pi)/(2*math.pi)*36)%36)
            mix=Counter((top1[i] or "-").split(".")[0] for i in ids).most_common(3)
            print("ISL n=%d z %.2f-%.2f rmax %.3f bins=%d top1=%s"%(
                len(ids),min(z[i] for i in ids),max(z[i] for i in ids),
                max(rr[i] for i in ids),len(bins),dict(mix)))
        for ids in sorted(kept,key=lambda t:-len(t))[:12]:
            pass
    sel=set(); picked=[]
    for ids in sorted(kept,key=lambda t:-len(t))[:TOPN]:
        bins=set()
        for i in ids:
            p=mw@me.vertices[i].co
            bins.add(int((math.atan2(p.y-cy,p.x-cx)+math.pi)/(2*math.pi)*36)%36)
        if len(bins)<18:
            print("G2DROP n=%d bins=%d"%(len(ids),len(bins)))
            continue
        picked.append((len(ids),round(min(z[i] for i in ids),2),round(max(z[i] for i in ids),2),len(bins)))
        sel.update(ids)
    drop=0
    for i in list(sel):
        t=(top1[i] or "").split(".")[0]
        if t not in ACCEPT:
            sel.discard(i); drop+=1
    print("SEL_RING %d islands=%s g3drop=%d"%(len(sel),picked,drop))

if not sel:
    print("NO_SELECTION"); sys.exit()
_mix=Counter((top1[i] or "").split(".")[0] for i in sel)
print("SEL_STAT n=%d z %.3f-%.3f top1=%s"%(len(sel),min(z[i] for i in sel),max(z[i] for i in sel),dict(_mix.most_common(4))))

fs_idx=[];ft_idx=[]
for p in me.polygons:
    if all(i in sel for i in p.vertices):
        for k in range(1,len(p.vertices)-1):
            fs_idx.append((p.vertices[0],p.vertices[k],p.vertices[k+1]))
    if all(wt[i]>0.35 for i in p.vertices):
        for k in range(1,len(p.vertices)-1):
            ft_idx.append((p.vertices[0],p.vertices[k],p.vertices[k+1]))
print("FACES skirt=%d leg=%d"%(len(fs_idx),len(ft_idx)))

def setpose(deg):
    for pb in arm.pose.bones:
        pb.matrix_basis=Matrix.Identity(4)
        for c in pb.constraints: c.mute=True
    t=arm.pose.bones.get("DEF-thigh.L")
    if t:
        t.rotation_mode="XYZ"; t.rotation_euler=(math.radians(deg),0,0)
    bpy.context.view_layer.update()

def pairs(deg):
    setpose(deg)
    dg=bpy.context.evaluated_depsgraph_get(); ev=body.evaluated_get(dg)
    m=ev.to_mesh(); mw2=ev.matrix_world
    vs=[mw2@v.co.copy() for v in m.vertices]
    def tr(idx):
        V=[];T=[]
        for idxt in idx:
            b=len(V); V.extend([tuple(vs[i]) for i in idxt])
            for k in range(1,len(idxt)-1):
                T.append((b,b+k,b+k+1))
        return BVHTree.FromPolygons(V,T,all_triangles=True)
    n=len(tr(fs_idx).overlap(tr(ft_idx)))
    ev.to_mesh_clear()
    return n

a_rest=pairs(0); a_pose=pairs(60)
print("AB orig rest=%d pose=%d delta=%d"%(a_rest,a_pose,a_pose-a_rest))

tl=body.vertex_groups.get("DEF-thigh.L"); tg=body.vertex_groups.get("DEF-thigh.R")
gp=body.vertex_groups.get("DEF-pelvis.L") or body.vertex_groups.get("DEF-pelvis")
snap={i:[(g.group,g.weight) for g in me.vertices[i].groups] for i in sel}
def restore():
    for i,gs in snap.items():
        for grp in list(me.vertices[i].groups):
            body.vertex_groups[grp.group].remove([i])
        for gi,w in gs:
            body.vertex_groups[gi].add([i],w,"REPLACE")

def wipe(i):
    for grp in list(me.vertices[i].groups):
        body.vertex_groups[grp.group].remove([i])

def xw(i):
    # 按 x 平滑过渡：中心线 50/50，两侧各 100%
    x=(mw@me.vertices[i].co).x-cx
    half=0.10
    t=max(0.0,min(1.0,(x+half)/(2*half)))
    return t  # t=1 → L 侧

MODES=("SPLIT","BLEND","PELVIS","GRAD")
res={}
for mode in MODES:
    for i in sel:
        wipe(i)
        if mode=="SPLIT":
            g = tl if (mw@me.vertices[i].co).x>=cx else tg
            g.add([i],1.0,"REPLACE")
        elif mode=="BLEND":
            t=xw(i)
            if tl: tl.add([i],t,"ADD")
            if tg: tg.add([i],1.0-t,"ADD")
        elif mode=="PELVIS":
            if gp: gp.add([i],1.0,"REPLACE")
        elif mode=="GRAD":
            # 上段跟骨盆、下段跟腿，按 z 渐变
            zz=z[i]; lo=min(z[j] for j in sel); hi=max(z[j] for j in sel)
            t=1.0-max(0.0,min(1.0,(zz-lo)/max(1e-6,hi-lo)))   # 越低越跟腿
            tw=xw(i)
            if gp: gp.add([i],1.0-t,"ADD")
            if t>0:
                if tl: tl.add([i],t*tw,"ADD")
                if tg: tg.add([i],t*(1-tw),"ADD")
    r0=pairs(0); p0=pairs(60)
    res[mode]=(r0,p0,p0-r0)
    print("MODE %-7s rest=%-5d pose=%-5d delta=%d"%(mode,r0,p0,p0-r0))
    restore()

best=min(res.items(),key=lambda kv:kv[1][2])
print("AB SUMMARY %s sel=%d d_orig=%d best=%s d_best=%d %s"%(
    tag,len(sel),a_pose-a_rest,best[0],best[1][2],
    "BETTER" if best[1][2]<a_pose-a_rest else "WORSE"))
MODE=forceMode or best[0]
if forceMode: print("MODE_FORCED",MODE)
for i in sel:
    wipe(i)
    if MODE=="SPLIT":
        (tl if (mw@me.vertices[i].co).x>=cx else tg).add([i],1.0,"REPLACE")
    elif MODE=="BLEND":
        t=xw(i); tl.add([i],t,"ADD"); tg.add([i],1.0-t,"ADD")
    elif MODE=="PELVIS":
        gp.add([i],1.0,"REPLACE")
    else:
        zz=z[i]; lo=min(z[j] for j in sel); hi=max(z[j] for j in sel)
        t=1.0-max(0.0,min(1.0,(zz-lo)/max(1e-6,hi-lo))); tw=xw(i)
        gp.add([i],1.0-t,"ADD")
        if t>0: tl.add([i],t*tw,"ADD"); tg.add([i],t*(1-tw),"ADD")

open(os.path.join(outd,"sel_%s.txt"%tag),"w").write(" ".join(map(str,sorted(sel))))
print("SELDUMP",os.path.join(outd,"sel_%s.txt"%tag),"n=",len(sel))
if expPath:
    setpose(0)
    bpy.ops.export_scene.gltf(filepath=expPath, export_format="GLB", use_selection=False)
    print("EXPORT",expPath,"mode=",MODE)
scn=bpy.context.scene; scn.render.engine="BLENDER_WORKBENCH"
scn.display.shading.light="STUDIO"; scn.display.shading.color_type="SINGLE"
scn.display.shading.single_color=(0.80,0.79,0.77)
scn.render.resolution_x=760; scn.render.resolution_y=960
cam_d=bpy.data.cameras.new("C"); cam=bpy.data.objects.new("C",cam_d)
scn.collection.objects.link(cam); scn.camera=cam
cam_d.type="ORTHO"; cam_d.ortho_scale=1.12
xs=[(mw@v.co).x for v in me.vertices]; ys=[(mw@v.co).y for v in me.vertices]
mx=(min(xs)+max(xs))/2; my=(min(ys)+max(ys))/2
setpose(60)
cam.location=(mx+3,my,0.5)
cam.rotation_euler=(Vector((mx,my,0.5))-Vector(cam.location)).to_track_quat("-Z","Y").to_euler()
scn.render.filepath=os.path.join(outd,"ab_%s_bind.png"%tag)
bpy.ops.render.render(write_still=True)
print("SHOT",scn.render.filepath)
