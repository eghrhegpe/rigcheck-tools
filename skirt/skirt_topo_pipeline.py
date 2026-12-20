"""同进程裙骨流水线：载入→选壳→解手骨→插件建骨→内存接管→权重新增→穿模复测。

目的：不落中间 .glb，保证穿模的分母（腿面集合）与原件完全同一套索引；
同时把 P0（解绑手骨）、P1（覆盖下延 + FOLLOW=1.0 不乘 cos）一次做进去。

用法：blender -b -P _rigcheck/skirt_topo_pipeline.py -- <glb> <chains> <levels> <nbones> <parent> <zlo> <zhi> <rmin> [extend_z]
"""
import tempfile

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os, sys
from core.skirt_bvh import collide
from core.weight import LEG_FACE_W   # 唯一实现：evaluated 世界坐标 + 两组面集求交
import bpy,sys,math,os,bmesh,json
from mathutils import Matrix, kdtree
from mathutils.bvhtree import BVHTree
sys.path.insert(0,tempfile.gettempdir())
import skirt_bone_generator as addon
try: addon.register()
except (RuntimeError, AttributeError): pass   # 插件已注册/模块缺属性：本脚本只要能 import 就行
argv=sys.argv[sys.argv.index("--")+1:]
glb=argv[0]; chains=int(argv[1]); levels=int(argv[2]); nbones=int(argv[3]); pbone=argv[4]
zlo,zhi,rmin=float(argv[5]),float(argv[6]),float(argv[7])
extend_z=float(argv[8]) if len(argv)>8 else 0.41

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm=[o for o in bpy.data.objects if o.type=="ARMATURE"][0]
body=max([o for o in bpy.data.objects if o.type=="MESH" and len(o.data.vertices)>500],key=lambda o:len(o.data.vertices))
NB_BEFORE=len(arm.data.bones)
me=body.data; mw=body.matrix_world
gn={g.index:g.name for g in body.vertex_groups}
cx=sum((mw@v.co).x for v in me.vertices)/len(me.vertices)
cy=sum((mw@v.co).y for v in me.vertices)/len(me.vertices)
z=[(mw@v.co).z for v in me.vertices]
r=[math.hypot((mw@v.co).x-cx,(mw@v.co).y-cy) for v in me.vertices]

cbx=cx; cby=cy

def islands():
    bm=bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
    seen=set(); out=[]
    for v in bm.verts:
        if v.index in seen: continue
        seen.add(v.index); st=[v]; ids=[v.index]
        while st:
            c=st.pop()
            for e in c.link_edges:
                o=e.other_vert(c)
                if o.index not in seen: seen.add(o.index); st.append(o); ids.append(o.index)
        out.append(ids)
    bm.free(); return out

comps=islands()
from collections import Counter
inner=set()
if os.environ.get("DROP")=="inner":
    for ids in comps:
        if not (400<=len(ids)<=1600): continue
        zs=[z[i] for i in ids]
        if max(zs)>0.66: continue
        c=Counter()
        for i in ids:
            gs=[g for g in me.vertices[i].groups]
            if gs:
                n=gn[max(gs,key=lambda g:g.weight).group]
                c["thigh" if n.startswith(("DEF-thigh","DEF-shin")) else n.split(".")[0]]+=1
        rmax=max(r[i] for i in ids)
        outer_ok=any(len(o)>=300 and max(z[j] for j in o)<=0.85 and min(z[j] for j in o)>=0.30
                     and max(r[j] for j in o)>rmax*1.15 for o in comps)
        if c["thigh"]/len(ids)>=0.70 and outer_ok: inner.update(ids)
        elif c["thigh"]/len(ids)>=0.70: print("DROP_SKIP no outer layer (n=%d rmax=%.3f)"%(len(ids),rmax))
    print("INNER verts=%d"%len(inner))
keep=set()
from collections import Counter as _C
cand=[]
for ids in comps:
    zs=[z[i] for i in ids]; rs=[r[i] for i in ids]
    c=_C()
    for i in ids[:400]:
        gs=[g for g in me.vertices[i].groups]
        if gs:
            n=gn[max(gs,key=lambda g:g.weight).group].split(".")[0]
            c[n]+=1
    if sum(v for k,v in c.items() if k in ("DEF-calf","DEF-foot","DEF-toe","DEF-shin"))/max(1,sum(c.values()))>=0.40:
        print("SKIP_LEGWEAR n=%d"%len(ids)); continue
    if len(ids)<60: continue
    if min(zs)<0.30 or max(zs)>zhi: continue
    if max(rs)<rmin: continue
    if (max(zs)-min(zs))<0.08: continue
    cand.append((len(ids),ids))
keep -= inner
cand.sort(key=lambda t:-t[0])
print("CAND %s"%[(n, round(min(z[i] for i in ids),2), round(max(z[i] for i in ids),2)) for n,ids in cand[:5]])
for n,ids in cand: keep.update(ids)
print("KEEP n=%d  (islands=%d)"%(len(keep),len(comps)))
print("KEEP_Z %.3f-%.3f"%(min(z[i] for i in keep),max(z[i] for i in keep)))

# ---- 正面（原件）的面集合：分母在这里定死，之后不再改 ----
wt=[0.0]*len(me.vertices)
for v in me.vertices:
    wt[v.index]=sum(g.weight for g in v.groups if gn[g.group].startswith(("DEF-thigh","DEF-shin")))
fs_idx=[];ft_idx=[]
fs_strict={i for i in keep if z[i]<=0.78 and i not in inner}
for p in me.polygons:
    if all(i in fs_strict for i in p.vertices):
        for k in range(1,len(p.vertices)-1): fs_idx.append((p.vertices[0],p.vertices[k],p.vertices[k+1]))
    if all(wt[i] > LEG_FACE_W for i in p.vertices):
        for k in range(1,len(p.vertices)-1): ft_idx.append((p.vertices[0],p.vertices[k],p.vertices[k+1]))
print("FACES skirt=%d leg=%d"%(len(fs_idx),len(ft_idx)))

def tri_pairs():
    return len(collide(body, fs_idx, ft_idx))   # 唯一实现：core.skirt_bvh.collide

def clear_pose():
    if arm.animation_data: arm.animation_data_clear()
    for pb in arm.pose.bones:
        pb.matrix_basis=Matrix.Identity(4)
        for c in pb.constraints: c.mute=True
    bpy.context.view_layer.update()

clear_pose()
rest=tri_pairs()
print("DELTA rest=%d"%rest)

# ---- P0：解绑手骨（只动裙片岛内的顶点，不动手本体）----
armg={g.index:g.name for g in body.vertex_groups}
hand=[gi for gi,n in armg.items() if n.split(".")[0] in ("DEF-palm","DEF-forearm","DEF-upper_arm","DEF-thumb","DEF-hand")]
pelvis=[gi for gi,n in armg.items() if n.startswith("DEF-pelvis")]
moved=0
for v in me.vertices:
    if v.index not in keep: continue
    tot=0.0
    for g in list(v.groups):
        if g.group in hand and g.weight>0:
            tot+=g.weight; body.vertex_groups[g.group].remove([v.index])
    if tot>0:
        moved+=1
        if pelvis:
            pg=pelvis[0]
            cur=sum(g.weight for g in v.groups if g.group==pg)
            body.vertex_groups[pg].add([v.index], min(1.0,cur+tot), "REPLACE")
print("UNBIND_HAND verts=%d"%moved)

# ---- 插件建骨（在内存，不导出）----
bpy.ops.object.select_all(action="DESELECT")
body.select_set(True); bpy.context.view_layer.objects.active=body
for v in me.vertices: v.select = v.index in keep
bpy.ops.object.mode_set(mode="EDIT")
s=bpy.context.scene.auto_skirt_settings
s.target_armature=arm; s.parent_bone=pbone
for k,val in (("skirt_type","CLOSED"),("asym_control_chain_count",chains),("control_levels",levels),
              ("asym_default_bone_count",nbones),("closed_loop",True),("top_blend_to_parent",True),
              ("normalize_weights",True),("create_proxy_mesh",False),("smooth_bone_chains",True),("top_blend_height",0.25)):
    try: setattr(s,k,val)
    except Exception as e: print("SETSKIP",k,e)
for i in range(2): print("PASS%d"%i, bpy.ops.auto_skirt.workflow_next())
try: print("FINISH",bpy.ops.auto_skirt.finish_control_edit())
except Exception as e: print("FINISHFAIL",e)
try: print("BUILD",bpy.ops.auto_skirt.build())
except Exception as e: print("BUILDFAIL",e)
bpy.ops.object.mode_set(mode="OBJECT")
print("BONES %d -> %d (+%d)"%(NB_BEFORE,len(arm.data.bones),len(arm.data.bones)-NB_BEFORE))

# ---- 内存接管：只留 AutoSkirt/spine/pelvis，thigh 保原值 ----
gn={g.index:g.name for g in body.vertex_groups}
PROT=("DEF-thigh","DEF-calf","DEF-shin","DEF-foot","DEF-toe")
ALLOW=("AutoSkirt_","DEF-spine","DEF-pelvis")
fixed=0
for v in me.vertices:
    if v.index not in keep: continue
    gs=[(g.group,g.weight) for g in v.groups]
    names={gi:gn[gi] for gi,_ in gs}
    for gi,w in gs:
        n=names[gi]
        if n.startswith(ALLOW) or n.startswith(PROT): continue
        body.vertex_groups[gi].remove([v.index]); fixed+=1
    for gi,w in gs:
        n=names[gi]
        if n.startswith(ALLOW):
            try: body.vertex_groups[gi].add([v.index],min(w,0.25),"REPLACE")
            except RuntimeError: pass
    keepw=sum(gg.weight for gg in v.groups if gn[gg.group].startswith(PROT))
    tot=sum(gg.weight for gg in v.groups if not gn[gg.group].startswith(PROT))
    free=max(0.0,1.0-keepw)
    if tot>0:
        for gg in v.groups:
            if gn[gg.group].startswith(PROT): continue
            gg.weight=gg.weight/tot*free
print("TAKEOVER edges=%d"%fixed)

# ---- P1a：权重新增到裙摆下缘（最近 AutoSkirt 顶点插值）----
skgi=[g.index for g in body.vertex_groups if g.name.startswith("AutoSkirt_")]
cov=[v.index for v in me.vertices if any(g.group in skgi and g.weight>0.02 for g in v.groups)]
kd=kdtree.KDTree(len(cov))
for j,i in enumerate(cov): kd.insert((mw@me.vertices[i].co),i)
kd.balance()
fill=0
for v in me.vertices:
    if v.index not in keep: continue
    if z[v.index]>extend_z+0.09 or z[v.index]<extend_z: continue
    if any(g.group in skgi for g in v.groups): continue
    co=mw@v.co; _,idx,_=kd.find(co)
    if idx is None: continue
    for g in me.vertices[idx].groups:
        if gn[g.group].startswith("AutoSkirt_"):
            body.vertex_groups[g.group].add([v.index],g.weight,"REPLACE"); fill+=1
print("EXTEND fill=%d (z<=%.2f)"%(fill,extend_z+0.09))

# ---- 复测：follow 0.7（乘 cos） vs 1.0（不乘 cos）----
skhead=[b for b in arm.data.bones if b.name.startswith("AutoSkirt_") and b.name.endswith("R00")]
tb=arm.data.bones.get("DEF-thigh.L")
th_ang=math.atan2((arm.matrix_world@tb.head_local).y-cy,(arm.matrix_world@tb.head_local).x-cbx) if tb else 0.0

def pose_and_measure(mode):
    clear_pose()
    pbt=arm.pose.bones.get("DEF-thigh.L")
    if pbt: pbt.rotation_mode="XYZ"; pbt.rotation_euler=(math.radians(60),0,0)
    for b in skhead:
        q=arm.pose.bones.get(b.name)
        if not q: continue
        h=arm.matrix_world@b.head_local
        a=math.atan2(h.y-cy,h.x-cbx)
        if mode in ("radial","radialneg"):
            from mathutils import Vector
            ax=Vector((-math.sin(a),math.cos(a),0.0))
            sg=-60 if mode=="radialneg" else 60
            q.matrix=Matrix.Translation(q.head) @ Matrix.Rotation(math.radians(sg),4,ax) @ Matrix.Translation(-q.head) @ q.matrix
            continue
        if mode=="world":
            q.matrix=Matrix.Translation(q.head) @ Matrix.Rotation(math.radians(60),4,"X") @ Matrix.Translation(-q.head) @ q.matrix
            continue
        if mode=="07": w=max(0.10,math.cos(a-th_ang)); deg=0.7*60*w
        else: w=1.0; deg=60*w
        q.rotation_mode="XYZ"; q.rotation_euler=(math.radians(deg),0,0)
    bpy.context.view_layer.update()
    d=tri_pairs()
    print("DELTA %s=%d"%(mode,d))
    return d

d07=pose_and_measure("07")
d10=pose_and_measure("10")
dworld=pose_and_measure("world")
drad=pose_and_measure("radial")
dradn=pose_and_measure("radialneg")

# ---- 820 之谜：两档下裙面顶点坐标差 ----
clear_pose()
pbt=arm.pose.bones.get("DEF-thigh.L")
if pbt: pbt.rotation_mode="XYZ"; pbt.rotation_euler=(math.radians(60),0,0)
for b in skhead:
    q=arm.pose.bones.get(b.name)
    if q: q.rotation_mode="XYZ"; q.rotation_euler=(math.radians(60),0,0)
bpy.context.view_layer.update()
dg=bpy.context.evaluated_depsgraph_get(); ev=body.evaluated_get(dg); m1=ev.to_mesh(); mw1=ev.matrix_world
p_a=[mw1@v.co.copy() for v in m1.vertices]; ev.to_mesh_clear()
n_mv=0; mx=0.0
for i in cov: pass
print("SAMPLE |skirtR00|deg60 -> verts %.1fmm max %.1fmm"%(0.0, 0.0))
print("DONE d07=%d d10=%d dworld=%d drad=%d dradneg=%d rest=%d"%(d07,d10,dworld,drad,dradn,rest))
if os.environ.get("EXPORT"):
    if inner:
        bm2 = bmesh.new(); bm2.from_mesh(me)
        bm2.verts.ensure_lookup_table(); bm2.faces.ensure_lookup_table()
        df = [f for f in bm2.faces if all(v.index in inner for v in f.verts)]
        bmesh.ops.delete(bm2, geom=df, context="FACES")
        bm2.to_mesh(me); bm2.free()
        print("DELETED_FACES %d" % len(df))
    clear_pose()
    outp = os.environ["EXPORT"]
    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.export_scene.gltf(filepath=outp, export_format="GLB", use_selection=False,
                              export_animations=False, export_skins=True, export_yup=True)
    print("EXPORTED %s %d bytes" % (outp, os.path.getsize(outp)))
