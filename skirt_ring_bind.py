import bpy,sys,math,os,bmesh
from collections import Counter
from mathutils import Matrix,Vector
from mathutils.bvhtree import BVHTree
argv=sys.argv[sys.argv.index("--")+1:]
glb=argv[0]; zcap=float(argv[1]); outd=argv[2]
bpy.ops.wm.read_factory_settings(use_empty=True); bpy.ops.import_scene.gltf(filepath=glb)
arm=[o for o in bpy.data.objects if o.type=="ARMATURE"][0]
body=max([o for o in bpy.data.objects if o.type=="MESH" and len(o.data.vertices)>500],key=lambda o:len(o.data.vertices))
me=body.data; mw=body.matrix_world; gn={g.index:g.name for g in body.vertex_groups}
cx=sum((mw@v.co).x for v in me.vertices)/len(me.vertices); cy=sum((mw@v.co).y for v in me.vertices)/len(me.vertices)
z=[(mw@v.co).z for v in me.vertices]
wt=[sum(g.weight for g in v.groups if gn[g.group].startswith(("DEF-thigh","DEF-shin"))) for v in me.vertices]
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
sel=set(); info=[]
for ids in comps:
    if len(ids)<40: continue
    zs=[z[i] for i in ids]
    if min(zs)<0.25 or max(zs)>zcap or (max(zs)-min(zs))<0.15: continue
    bins=set()
    rmax=0
    for i in ids:
        p=mw@me.vertices[i].co; a=math.atan2(p.y-cy,p.x-cx)
        bins.add(int((a+math.pi)/(2*math.pi)*36)%36)
        rmax=max(rmax,math.hypot(p.x-cx,p.y-cy))
    if rmax<0.115: continue
    if len(bins)<18: continue
    sel.update(ids); info.append((len(ids),round(min(zs),2),round(max(zs),2),len(bins),round(rmax,2)))
print("RING_SEL n=%d islands=%d %s"%(len(sel),len(info),info[:6]))
if not sel: sys.exit()
fs_idx=[];ft_idx=[]
for p in me.polygons:
    if all(i in sel for i in p.vertices):
        for k in range(1,len(p.vertices)-1): fs_idx.append((p.vertices[0],p.vertices[k],p.vertices[k+1]))
    if all(wt[i]>0.35 for i in p.vertices):
        for k in range(1,len(p.vertices)-1): ft_idx.append((p.vertices[0],p.vertices[k],p.vertices[k+1]))
def pairs(deg):
    for pb in arm.pose.bones:
        pb.matrix_basis=Matrix.Identity(4)
        for c in pb.constraints: c.mute=True
    t=arm.pose.bones.get("DEF-thigh.L")
    if t: t.rotation_mode="XYZ"; t.rotation_euler=(math.radians(deg),0,0)
    bpy.context.view_layer.update()
    dg=bpy.context.evaluated_depsgraph_get(); ev=body.evaluated_get(dg); m=ev.to_mesh(); mw2=ev.matrix_world
    vs=[mw2@v.co.copy() for v in m.vertices]
    def tr(idx):
        V=[];T=[]
        for idxt in idx:
            b=len(V); V.extend([tuple(vs[i]) for i in idxt])
            for k in range(1,len(idxt)-1): T.append((b,b+k,b+k+1))
        return BVHTree.FromPolygons(V,T,all_triangles=True)
    n=len(tr(fs_idx).overlap(tr(ft_idx))); ev.to_mesh_clear(); return n
r0=pairs(0)
tl=body.vertex_groups.get("DEF-thigh.L"); tr_=body.vertex_groups.get("DEF-thigh.R")
for i in sel:
    g=tl if (mw@me.vertices[i].co).x>=cx else tr_
    for grp in list(me.vertices[i].groups): body.vertex_groups[grp.group].remove([i])
    g.add([i],1.0,"REPLACE")
p60=pairs(60); print("RINGBIND sel=%d rest=%d pose=%d delta=%d"%(len(sel),r0,p60,p60-r0))
scn=bpy.context.scene; scn.render.engine="BLENDER_WORKBENCH"
scn.display.shading.light="STUDIO"; scn.display.shading.color_type="SINGLE"; scn.display.shading.single_color=(0.80,0.79,0.77)
scn.render.resolution_x=820; scn.render.resolution_y=1020
cam_d=bpy.data.cameras.new("C"); cam=bpy.data.objects.new("C",cam_d); scn.collection.objects.link(cam); scn.camera=cam
cam_d.type="ORTHO"; cam_d.ortho_scale=1.12
xs=[(mw@v.co).x for v in me.vertices]; ys=[(mw@v.co).y for v in me.vertices]
mx=(min(xs)+max(xs))/2; my=(min(ys)+max(ys))/2
tag=os.path.basename(glb).split(".")[0]
for view,pos in (("front",(mx,my-3,0.5)),("side",(mx+3,my,0.5))):
    cam.location=pos
    cam.rotation_euler=(Vector((mx,my,0.5))-Vector(pos)).to_track_quat("-Z","Y").to_euler()
    scn.render.filepath=os.path.join(outd,"ring_%s_%s.png"%(tag,view)); bpy.ops.render.render(write_still=True); print("SHOT",view)
