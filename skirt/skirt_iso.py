"""只留裙层 + 画出裙骨，逐角度看裙子自己的变形（无身体遮挡）。"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, math, bmesh
from mathutils import Vector, Matrix
a = sys.argv[sys.argv.index("--") + 1:]
src, outdir, tag = a[0], a[1], a[2]
DEGS = [float(x) for x in a[3].split(",")]
LR = "Y"
import os
PIV = os.environ.get("PIV","hip")
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
o = max([x for x in bpy.data.objects if x.type=="MESH"], key=lambda x: len(x.data.vertices))
arm = next((x for x in bpy.data.objects if x.type=="ARMATURE"), None)
me=o.data; mw=o.matrix_world; co=[mw@v.co for v in me.vertices]; n=len(co)
cx=sum(c.x for c in co)/n; cy=sum(c.y for c in co)/n
bm=bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
seen=set(); isl=[]; f2i={}
for f in bm.faces:
    if f.index in seen: continue
    st=[f]; seen.add(f.index); fs=[f.index]
    while st:
        c=st.pop()
        for e in c.edges:
            for nf in e.link_faces:
                if nf.index not in seen: seen.add(nf.index); st.append(nf); fs.append(nf.index)
    k=len(isl); isl.append(sorted({vi for fi in fs for vi in me.polygons[fi].vertices}))
    for fi in fs: f2i[fi]=k
rmax=[max(math.hypot(co[i].x-cx,co[i].y-cy) for i in vs) for vs in isl]
zr=[(min(co[i].z for i in vs),max(co[i].z for i in vs)) for vs in isl]
main={k for k,vs in enumerate(isl) if len(vs)>=300 and rmax[k]>=0.12 and zr[k][0]>0.42 and zr[k][1]<0.67}
frag={k for k,vs in enumerate(isl) if len(vs)<300 and rmax[k]>=0.12 and zr[k][0]>0.42 and zr[k][1]<0.67}
keep = main|frag
bmesh.ops.delete(bm, geom=[f for f in bm.faces if f2i[f.index] not in keep], context="FACES")
bm.to_mesh(me); bm.free(); me.update()
print("KEEP islands=%d verts=%d" % (len(keep), len(me.vertices)))
# 材质：主裙灰白、碎面红
me.materials.clear()
m1=bpy.data.materials.new("k"); m1.diffuse_color=(0.78,0.80,0.84,1); me.materials.append(m1)
m2=bpy.data.materials.new("f"); m2.diffuse_color=(0.85,0.16,0.12,1); me.materials.append(m2)
for p in me.polygons: p.material_index = 1 if f2i.get(p.index) in frag else 0
# 骨骼可视化
hip = {}
for side in "LR":
    pb = arm.data.bones.get("DEF-skirt."+side) or arm.data.bones.get("DEF-thigh."+side)
    hip[side] = (arm.matrix_world @ pb.head_local).copy()
mb=bpy.data.materials.new("bone"); mb.diffuse_color=(0.95,0.55,0.05,1)
def stick(h, t, r=0.006, mat=None):
    bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=r, depth=(t-h).length)
    ob = bpy.context.object
    ob.rotation_mode="QUATERNION"; ob.rotation_quaternion=(t-h).to_track_quat("Z","Y")
    ob.location=(h+t)/2; ob.data.materials.append(mat or mb); return ob
for side in "LR":
    h=hip[side]; stick(h, h+Vector((0,0,-0.12))); stick(h, h+Vector((0, -0.09, 0)), r=0.004)
# 相机
zs=[co[i].z for k in keep for i in isl[k]]; zl,zh=min(zs),max(zs)
WAISTZ=zh
ctr=Vector((0,0,(zl+zh)/2-0.055))
cd=bpy.data.cameras.new("C"); cam=bpy.data.objects.new("C",cd); bpy.context.scene.collection.objects.link(cam)
cam.location=ctr+Vector((0,1.6,0.02)); cam.rotation_euler=(math.radians(88),0,math.radians(180))
cd.type="ORTHO"; cd.ortho_scale=(zh-zl)+0.30
sc=bpy.context.scene; sc.camera=cam; sc.render.engine="BLENDER_WORKBENCH"
sh=sc.display.shading; sh.light="STUDIO"; sh.color_type="MATERIAL"; sh.show_shadows=False
sh.show_cavity=True; sh.cavity_type="BOTH"; sh.curvature_ridge_factor=1.6; sh.curvature_valley_factor=1.6
sc.render.resolution_x=720; sc.render.resolution_y=820
sc.world=bpy.data.worlds.new("W"); sc.world.color=(0.92,0.92,0.94)
def setpose(deg):
    for pb in arm.pose.bones: pb.matrix_basis=Matrix.Identity(4)
    if deg:
        for side in "LR":
            pb=arm.pose.bones.get("DEF-skirt."+side)
            if not pb: continue
            Mw=arm.matrix_world@pb.matrix; hw=Mw.to_translation()
            if PIV=="waist": hw=Vector((hw.x, hw.y, WAISTZ))
            R=Matrix.Rotation(math.radians(deg),4,Vector((0,1,0)))
            pb.matrix=arm.matrix_world.inverted()@(Matrix.Translation(hw)@R@Matrix.Translation(-hw)@Mw)
    bpy.context.view_layer.update()
for d in DEGS:
    setpose(d); sc.render.filepath="%s/iso_%s%s_%02d.png"%(outdir,tag,PIV,int(d))
    bpy.ops.render.render(write_still=True); print("R",d)
