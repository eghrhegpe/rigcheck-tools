#!/usr/bin/env python3
"""render_ortho_views.py — 四向正交视图渲染（量尺子的取景器）。

为什么单抽一件：所有像素尺（`eye_ruler` 的虹膜宽/眼距、`head_ratio --png` 的剖面、贴图验收）
都要求"取景可复算"——同一件换一次取景，px 读数就不可比。这支把取景规则钉死：

- 包围盒用 **p1–p99**，不用 min/max（min/max 会被游离顶点/薄片撑开，本仓踩过：head bbox
  被 169 px 的腕端复制片从 262mm 撑到 380mm）；
- `--focus head` 取顶部 0.11×H 为中心、正交宽 max(0.26×H, 0.5×水平跨度)；
- 四向固定 `ny/py/nx/px`，**不猜朝向**：人形 glb 的臂展轴与朝向轴在不同管线里会互换，
  猜错就是拿侧影当正影（本仓踩过：把侧影当正影，量出一堆对不上的比例）；
- `FORCETEX=...` 换图集、`NOTEX=1` 出剪影、`FLIPV=1` 翻 V（图集是不是这一对的，先验再判）。

用法（走 blender）：
  blender -b --factory-startup --python render_ortho_views.py -- <src.glb|obj|blend> <out前缀> [分辨率=640] [head|none]
  产物 <前缀>_{ny,py,nx,px}.png；stdout 一行 RV 带 ortho / mm/px / p1-p99 bbox，供下游换算。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
import bpy, sys, math, os
import numpy as np
a=_argv()
SRC, OUTPRE = a[0], a[1]
RES=int(a[2]); FOCUS=a[3] if len(a)>3 else "head"
bpy.ops.wm.read_factory_settings(use_empty=True)
if SRC.lower().endswith((".glb",".gltf")): bpy.ops.import_scene.gltf(filepath=SRC)
elif SRC.lower().endswith(".blend"): bpy.ops.wm.open_mainfile(filepath=SRC)
else: bpy.ops.wm.obj_import(filepath=SRC)
ms=[x for x in bpy.context.scene.objects if x.type=='MESH']
P=[]
for o in ms:
    for v in o.data.vertices:
        P.append(tuple(o.matrix_world @ v.co))
P=np.array(P)
lo=np.percentile(P,1,axis=0); hi=np.percentile(P,99,axis=0)
print("RV p1",lo.round(3),"p99",hi.round(3),"n",len(P))
ez=hi[2]-lo[2]
cz = hi[2]-0.11*ez if FOCUS=="head" else (lo[2]+hi[2])/2
ortho = max(0.26*ez, 0.5*(hi[0]-lo[0]), 0.5*(hi[1]-lo[1])) if FOCUS=="head" else max(hi[i]-lo[i] for i in range(3))*1.05
m=bpy.data.materials.new("flat"); m.use_nodes=True; nt=m.node_tree; nt.nodes.clear()
em=nt.nodes.new("ShaderNodeEmission"); ou=nt.nodes.new("ShaderNodeOutputMaterial")
nt.links.new(em.outputs["Emission"], ou.inputs["Surface"])
img=None
if os.environ.get("FORCETEX"): img=bpy.data.images.load(os.environ["FORCETEX"])
elif len(bpy.data.images): img=bpy.data.images[0]
if img:
    t=nt.nodes.new("ShaderNodeTexImage"); t.image=img
    if os.environ.get("FLIPV"):
        mp=nt.nodes.new("ShaderNodeMapping"); mp.inputs["Scale"].default_value=(1,-1,1); mp.inputs["Location"].default_value=(0,1,0)
        tc=nt.nodes.new("ShaderNodeTexCoord")
        nt.links.new(tc.outputs["UV"], mp.inputs["Vector"]); nt.links.new(mp.outputs["Vector"], t.inputs["Vector"])
    nt.links.new(t.outputs["Color"], em.inputs["Color"])
    print("RV tex", img.name, tuple(img.size))
for o in ms: o.data.materials.clear(); o.data.materials.append(m)
sc=bpy.context.scene; sc.render.engine='CYCLES'; sc.cycles.samples=8; sc.cycles.device='CPU'
sc.render.resolution_x=RES; sc.render.resolution_y=RES
sc.render.film_transparent=True; sc.render.image_settings.file_format='PNG'; sc.render.image_settings.color_mode='RGBA'
cam_d=bpy.data.cameras.new("c"); cam_d.type='ORTHO'; cam_d.ortho_scale=ortho
cam=bpy.data.objects.new("c",cam_d); sc.collection.objects.link(cam); sc.camera=cam
D=max(hi[i]-lo[i] for i in range(3))*3
views={"ny":(( (lo[0]+hi[0])/2, lo[1]-D, cz),(math.radians(90),0,0)),
       "py":(((lo[0]+hi[0])/2, hi[1]+D, cz),(math.radians(90),0,math.radians(180))),
       "nx":((lo[0]-D, (lo[1]+hi[1])/2, cz),(math.radians(90),0,math.radians(-90))),
       "px":((hi[0]+D, (lo[1]+hi[1])/2, cz),(math.radians(90),0,math.radians(90)))}
for k,(loc,rot) in views.items():
    cam.location=loc; cam.rotation_euler=rot
    sc.render.filepath="%s_%s.png"%(OUTPRE,k); bpy.ops.render.render(write_still=True)
print("RV ortho=%.4f cz=%.3f mm/px=%.4f"%(ortho,cz,ortho/RES*1000))
