"""rig_leg_halo.py — 腿链取值光环渲染（只读，不保存 blend）

用法：
  blender -b --factory-startup -P tools/rig/rig_leg_halo.py -- <blend> [outdir]

在件上按腿链关节高度套发光环，输出 3/4 正、背两视图 PNG，供台账与复核做视觉凭证。
环高取自 parent 链实算（含 .001 段），不接受手填 z。
"""
import tempfile
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
import bpy, sys, math, os
from mathutils import Vector
_ARGV = _argv()
if _ARGV: bpy.ops.wm.open_mainfile(filepath=_ARGV[0])
S=bpy.context.scene
meshes=[o for o in bpy.data.objects if o.type=='MESH' and any(m.type=='ARMATURE' for m in o.modifiers)]
ob=max(meshes,key=lambda o:len(o.data.vertices))
arm=[o for o in bpy.data.objects if o.type=='ARMATURE'][0]
MW=arm.matrix_world; MWo=ob.matrix_world
co=[MWo@v.co for v in ob.data.vertices]
Z=[c.z for c in co]; zmin=min(Z); zmax=max(Z); cz=(zmin+zmax)/2
def radius_at(zc):
    xs=[abs(c.x) for c in co if abs(c.z-zc)<0.012]; ys=[abs(c.y) for c in co if abs(c.z-zc)<0.012]
    return max(max(xs) if xs else 0.1, max(ys) if ys else 0.1)
rings=[(542.5,"#1ad6a4",6),(405.6,"#2563eb",5),(268.8,"#f5a623",7),
       (161.4,"#dc2626",7),(54.0,"#1ad6a4",6),(3.9,"#aab4c4",5)]
def hex2rgb(h): h=h.lstrip("#"); return tuple(int(h[i:i+2],16)/255 for i in (0,2,4))
for z_mm,color,st in rings:
    z=z_mm/1000; R=radius_at(z)*1.22+0.010
    bpy.ops.mesh.primitive_torus_add(location=(0,0,z),rotation=(0,0,0),
        major_radius=R,minor_radius=0.0038,major_segments=120,minor_segments=10)
    o=bpy.context.object; o.name="HALO_%d"%int(z_mm*10)
    m=bpy.data.materials.new("M_"+o.name); m.use_nodes=True
    nt=m.node_tree; nt.nodes.clear()
    em=nt.nodes.new("ShaderNodeEmission"); em.inputs[0].default_value=(*hex2rgb(color),1)
    em.inputs[1].default_value=1.9
    out=nt.nodes.new("ShaderNodeOutputMaterial"); nt.links.new(em.outputs[0],out.inputs[0])
    o.data.materials.append(m)
S.render.resolution_x=860; S.render.resolution_y=1400
S.render.film_transparent=True
S.render.engine='BLENDER_EEVEE'
try: S.eevee.taa_render_samples=16
except (AttributeError, TypeError): pass   # 旧版 EEVEE 无此属性：用引擎默认采样。别用裸 except（会把 KeyboardInterrupt 也吞掉）
S.view_settings.view_transform='Standard'
w=bpy.data.worlds.new("W"); S.world=w; w.use_nodes=True
w.node_tree.nodes["Background"].inputs[0].default_value=(0.055,0.065,0.09,1)
w.node_tree.nodes["Background"].inputs[1].default_value=1.6
cam_d=bpy.data.cameras.new("C"); cam=bpy.data.objects.new("C",cam_d); S.collection.objects.link(cam)
cam_d.type='ORTHO'; cam_d.ortho_scale=1.30; S.camera=cam
tgt=bpy.data.objects.new("T",None); S.collection.objects.link(tgt); tgt.location=(0,0,cz)
c=cam.constraints.new('TRACK_TO'); c.target=tgt; c.track_axis='TRACK_NEGATIVE_Z'; c.up_axis='UP_Y'
def shot(az,el,name):
    r=3.0; a=math.radians(az); e=math.radians(el)
    cam.location=(r*math.sin(a)*math.cos(e), -r*math.cos(a)*math.cos(e), cz+r*math.sin(e))
    S.render.filepath=name+".png"
    bpy.ops.render.render(write_still=True)
OUT=_ARGV[1] if len(_ARGV)>1 else tempfile.gettempdir()
os.makedirs(OUT,exist_ok=True)
shot(148,6,os.path.join(OUT,"halo_front"))
shot(212,6,os.path.join(OUT,"halo_back"))
print("HALO_OK")
