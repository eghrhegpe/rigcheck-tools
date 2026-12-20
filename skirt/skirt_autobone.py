"""无头调用 ColeHu/skirt_bone_generator：选裙片壳 -> 生成控制链 -> 建骨 -> 导出 GLB。

用法：blender -b -P _rigcheck/skirt_autobone.py -- \
  <in.glb> <out.glb> <chains> <levels> <bones_per_chain> <parent_bone> <zmin_cap> <zmax_cap> <rmin>

选点规则：按网格连通壳筛，要求 island 最低点 <= zmin_cap、最高点 <= zmax_cap、
高度 >= 0.10m、最大水平半径 >= rmin。这样能排除腿/袜（半径小）与上衣（不延伸到底部）。

坑（2026-12-10 实测）：
1. 单 mesh 多片裙不能按 z 矩形框选，否则腿和上衣一起进控制链，链长从 0.32 到 0.15 不等；
2. 纯自动的控制链首节落在 z≈0.99（躯干/头顶），直接用会连上身一起拽，必须做第二步微调；
3. 本调用里 smooth_bone_chains / top_blend_height 没有进产物（两次导出 md5 完全相同），
   要改权重只能走 UI，或生成后自己重刷权重。
"""
import tempfile
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy,sys,math,os
HMIN = float(os.environ.get("SKIRT_HMIN", "0.10"))
sys.path.insert(0,tempfile.gettempdir())
import skirt_bone_generator as addon
addon.register()
argv=sys.argv[sys.argv.index("--")+1:]
glb,outp=argv[0],argv[1]
chains=int(argv[2]); levels=int(argv[3]); nbones=int(argv[4]); pbone=argv[5]
zlo,zhi,rad=float(argv[6]),float(argv[7]),float(argv[8])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm=[o for o in bpy.data.objects if o.type=="ARMATURE"][0]
body=max([o for o in bpy.data.objects if o.type=="MESH" and len(o.data.vertices)>500], key=lambda o: len(o.data.vertices))
cx=sum((body.matrix_world@v.co).x for v in body.data.vertices)/len(body.data.vertices)
cy=sum((body.matrix_world@v.co).y for v in body.data.vertices)/len(body.data.vertices)
bpy.ops.object.select_all(action="DESELECT")
body.select_set(True); bpy.context.view_layer.objects.active=body
me=body.data
import bmesh
bm=bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
seen=set(); comps=[]
for v in bm.verts:
    if v.index in seen: continue
    seen.add(v.index); stack=[v]; ids=[v.index]
    while stack:
        cur=stack.pop()
        for e in cur.link_edges:
            o=e.other_vert(cur)
            if o.index not in seen:
                seen.add(o.index); stack.append(o); ids.append(o.index)
    comps.append(ids)
keep=set()
for ids in comps:
    zs=[];rs=[]
    for i in ids:
        w=body.matrix_world@me.vertices[i].co
        zs.append(w.z); rs.append(math.hypot(w.x-cx,w.y-cy))
    if min(zs)<=zlo and max(zs)<=zhi and (max(zs)-min(zs))>=HMIN and max(rs)>=rad:
        keep.update(ids)
cnt=0
for v in me.vertices:
    v.select = v.index in keep
    cnt += v.select
print("SEL",cnt,"of",len(me.vertices),"center",round(cx,3),round(cy,3))
bpy.ops.object.mode_set(mode="EDIT")
s=bpy.context.scene.auto_skirt_settings
s.target_armature=arm; s.parent_bone=pbone
for k,val in (("skirt_type","CLOSED"),("asym_control_chain_count",chains),("control_levels",levels),
              ("asym_default_bone_count",nbones),("closed_loop",True),("top_blend_to_parent",True),
              ("normalize_weights",True),("create_proxy_mesh",False),
              ("smooth_bone_chains",True),("top_blend_height",0.25)):
    try: setattr(s,k,val)
    except Exception as e: print("SETSKIP",k,e)
print("AFTER1",bpy.ops.auto_skirt.workflow_next())
print("AFTER2",bpy.ops.auto_skirt.workflow_next())
try: print("FINISH",bpy.ops.auto_skirt.finish_control_edit())
except Exception as e: print("FINISHFAIL",e)
try: print("BUILD",bpy.ops.auto_skirt.build())
except Exception as e: print("BUILDFAIL",e)
print("BONES",len(arm.data.bones),[b.name for b in arm.data.bones if not b.name.startswith("DEF")][:12])
print("VGROUPS",len(body.vertex_groups))
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.export_scene.gltf(filepath=outp, export_format="GLB", use_selection=False, export_animations=False, export_skins=True, export_yup=True)
print("WROTE",outp,os.path.getsize(outp))
