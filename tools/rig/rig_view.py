"""可视绑定视图：补占位结构骨 + 骨骼穿模显示 + 权重示意图。

用法: blender -b --factory-startup -P rig_view.py -- <w.blend> <out.blend> <wpdir>
占位骨 use_deform=False，不产生权重、不改变任何 gate 读数。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy,sys,os,math
import numpy as np
from core.eval import rest_world_array  # noqa: E402  （唯一实现：core/eval.py）
from mathutils import Vector
argv=sys.argv[sys.argv.index("--")+1:]
src,outblend,outdir=argv[0],argv[1],argv[2]
os.makedirs(outdir,exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=src)
rig=[o for o in bpy.data.objects if o.type=="ARMATURE"][0]
mesh=[o for o in bpy.data.objects if o.type=="MESH"][0]
me=mesh.data;Mw=mesh.matrix_world
P=rest_world_array(mesh)
zmin,zmax=float(P[:,2].min()),float(P[:,2].max())
H=zmax-zmin
rig.show_in_front=True
rig.data.display_type="OCTAHEDRAL"
rig.data.show_names=False
bpy.context.view_layer.objects.active=rig
bpy.ops.object.mode_set(mode="EDIT")
eb=rig.data.edit_bones
def add(name,h,t,parent=None,deform=False):
    if name in eb: return
    b=eb.new(name); b.head=Vector(h); b.tail=Vector(t); b.use_deform=deform
    if parent and parent in eb: b.parent=eb[parent]; b.use_connect=False
    return b
# 占位结构骨（不参与变形，只为可视与后续扩展）
add("root",(0,0,zmin),(0,0,zmin+0.06*H))
add("hips",(0,0,zmin+0.42*H),(0,0,zmin+0.46*H),parent="root")
add("spine",(0,0,zmin+0.30*H),(0,0,zmin+0.46*H),parent="hips")
add("neck",(0,0,zmin+0.64*H),(0,0,zmin+0.78*H),parent="DEF-chest")
add("head",(0,0,zmin+0.78*H),(0,0,zmin+0.95*H),parent="neck")
if "DEF-chest" in eb and "spine" in eb:
    eb["DEF-chest"].parent=eb["spine"]; eb["DEF-chest"].use_connect=False
bpy.ops.object.mode_set(mode="OBJECT")
print("MKV bones",[b.name for b in rig.data.bones])
bpy.ops.wm.save_as_mainfile(filepath=outblend)
print("MKV saved",outblend)

# 权重视图（顶点色，蓝-白-红）
def weight_paint(gname,fname,
                 ramp=((0.0,(0.16,0.30,0.62)),(0.5,(0.95,0.95,0.95)),(1.0,(0.80,0.10,0.10)))):
    gi={g.name:g.index for g in mesh.vertex_groups}
    w=np.zeros(len(me.vertices))
    if gname in gi:
        idx=gi[gname]
        for i,v in enumerate(me.vertices):
            for g in v.groups:
                if g.group==idx: w[i]=g.weight
    cols=np.array([ (0.16,0.30,0.62) ]*len(w),dtype=np.float32)
    lo=w<=1e-6
    mid=(w>1e-6)&(w<0.5)
    hi=w>=0.5
    cols[mid]=(0.55,0.75,0.95); cols[hi]=(0.80,0.10,0.10)
    ca=me.color_attributes.get("wpaint") or me.color_attributes.new(name="wpaint",type="FLOAT_COLOR",domain="POINT")
    data=[]
    for i in range(len(w)):
        data += [float(cols[i][0]),float(cols[i][1]),float(cols[i][2]),1.0]
    ca.data.foreach_set("color",data)
    sc=bpy.context.scene
    sc.render.engine="BLENDER_WORKBENCH"; sc.display.shading.light="STUDIO"
    sc.display.shading.color_type="VERTEX"; sc.render.resolution_x,sc.render.resolution_y=760,760
    cam=bpy.data.objects.get("WPCAM")
    if not cam:
        cd=bpy.data.cameras.new("WPCAM"); cd.type="ORTHO"
        cam=bpy.data.objects.new("WPCAM",cd); sc.collection.objects.link(cam)
    sc.camera=cam
    cx=(float(P[:,0].max())+float(P[:,0].min()))/2
    cy=(float(P[:,1].max())+float(P[:,1].min()))/2
    cam.location=Vector((cx+2.0,cy,zmin+H/2)); cam.rotation_mode="QUATERNION"
    cam.rotation_quaternion=Vector((1,0,0)).to_track_quat("Z","Y")
    cam.data.ortho_scale=max(float(P[:,2].ptp()) if hasattr(P[:,2],'ptp') else np.ptp(P[:,2]),1.0)*1.1
    sc.render.filepath=os.path.join(outdir,fname)
    bpy.ops.render.render(write_still=True)
    print("MKV wpaint",gname,"nonzero",int((w>1e-6).sum()),"->",fname)
for g in ("DEF-upper_arm.L","DEF-upper_arm.R","DEF-chest"):
    weight_paint(g,"wp_%s.png"%g.replace(".","_"))
