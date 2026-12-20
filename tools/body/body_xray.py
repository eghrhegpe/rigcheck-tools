"""去掉衣裙 + x 光透视，把骨柱画进体块里看位置。用法：
  blender -b --factory-startup -P body_xray.py -- <blend> <outdir>
默认机位：髋正视/髋50°/大腿侧视/全身20°。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, numpy as np, math, sys, json, os
from mathutils import Vector, Matrix
a=sys.argv[sys.argv.index("--")+1:]
bpy.ops.wm.open_mainfile(filepath=a[0]); outdir=a[1]
arm=next(o for o in bpy.data.objects if o.type=='ARMATURE')
mesh=max([o for o in bpy.data.objects if o.type=='MESH'],key=lambda m:len(m.data.vertices))
me=mesh.data
# 1) 复制一份去掉衣裙（只留身体），方便看骨与体的关系
pv=np.array([d.value for d in me.attributes["part"].data]) if me.attributes.get("part") else np.zeros(len(me.vertices),int)
GAR={4,7,43,44,45,65,66,68,69,70}
body=mesh.copy(); body.data=me.copy(); bpy.context.scene.collection.objects.link(body)
bm=bpy.data.meshes.new_from_object(body.evaluated_get(bpy.context.evaluated_depsgraph_get()))
# 删掉衣裙面
bm=body.data
import bmesh
b=bmesh.new(); b.from_mesh(bm)
b.faces.ensure_lookup_table()
kill=[f for f in b.faces if int(pv[f.verts[0].index]) in GAR]
bmesh.ops.delete(b, geom=kill, context='FACES')
b.to_mesh(bm); b.free()
body.modifiers.clear(); mesh.hide_render=True
# 2) 用圆柱画骨
cols={"leg":(1.0,0.45,0.1,1),"torso":(0.2,0.6,1.0,1),"arm":(0.3,1.0,0.4,1),"head":(1,0.3,0.9,1)}
def grp(n):
    if any(k in n for k in ("thigh","shin","foot","toe")): return "leg"
    if any(k in n for k in ("upper_arm","forearm","hand","clavicle","shoulder")): return "arm"
    if "Head" in n or "neck" in n or "hair" in n: return "head"
    return "torso"
def rod(p,q,r,color,name):
    p=Vector(p); q=Vector(q); d=q-p; L=d.length
    if L<1e-4: return
    bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=r, depth=L, location=(p+q)/2)
    o=bpy.context.object; o.name=name
    o.rotation_mode='QUATERNION'; o.rotation_quaternion=d.to_track_quat('Z','Y')
    o.color=color
def ball(p,r,color,name):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=12,ring_count=8,radius=r,location=Vector(p))
    o=bpy.context.object; o.name=name; o.color=color
M=arm.matrix_world
for bn in ("DEF-hips","DEF-spine","DEF-chest","DEF-neck","Head","DEF-thigh.L","DEF-thigh.R","DEF-shin.L","DEF-shin.R",
           "DEF-foot.L","DEF-foot.R","DEF-upper_arm.L","DEF-upper_arm.R","DEF-forearm.L","DEF-forearm.R",
           "DEF-hand.L","DEF-hand.R","DEF-clavicle.L","DEF-clavicle.R"):
    b=arm.data.bones.get(bn)
    if not b: continue
    rod(M@b.head_local, M@b.tail_local, 0.004 if "hand" in bn else 0.007, cols[grp(bn)], "rod_"+bn)
    ball(M@b.head_local, 0.008, cols[grp(bn)], "j_"+bn)
ball(M@arm.data.bones["DEF-thigh.L"].head_local, 0.011, (1,1,0,1), "hipjoint_L")
ball(M@arm.data.bones["DEF-thigh.R"].head_local, 0.011, (1,1,0,1), "hipjoint_R")
ball(M@arm.data.bones["DEF-shin.L"].head_local, 0.010, (1,1,0,1), "knee_L")
ball(M@arm.data.bones["DEF-shin.R"].head_local, 0.010, (1,1,0,1), "knee_R")
arm.hide_render=True
sc=bpy.context.scene; sc.render.engine='BLENDER_WORKBENCH'
sh=sc.display.shading; sh.light='FLAT'; sh.color_type='OBJECT'; sh.show_shadows=False
sh.show_xray=True; sh.xray_alpha=0.28
sc.render.resolution_x=560; sc.render.resolution_y=760; sc.render.film_transparent=False
cam=bpy.data.objects.get("C") or bpy.data.objects.new("C", bpy.data.cameras.new("C"))
if cam.name not in sc.collection.objects: sc.collection.objects.link(cam)
cam.data.type='ORTHO'; sc.camera=cam
os.makedirs(outdir,exist_ok=True)
views={"thighside":(90,(0,0.045,0.36),0.30),"hipfront":(0,(0,0,0.47),0.32),"hipsq":(50,(0,0,0.47),0.32),"full":(20,(0,0,0.52),1.02)}
for nm,(ang,tgt,osc) in views.items():
    t=Vector(tgt); th=math.radians(ang)
    cam.location=t+Vector((math.cos(th)*1.2, math.sin(th)*1.2, 0.02))
    cam.rotation_euler=(t-cam.location).to_track_quat('-Z','Y').to_euler()
    cam.data.ortho_scale=osc
    sc.render.filepath=os.path.join(outdir,nm+".png"); bpy.ops.render.render(write_still=True)
print("VIZ",outdir)
