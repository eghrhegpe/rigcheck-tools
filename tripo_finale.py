"""tripo_finale.py — Tripo 重做线 finale 通用管线（2026-11-29 收拢）

rtt_tripo.py 的超集: 重定向 + 贴图回接 + 清源 action + GLB 导出 + 保存 blend。
散落版: 碧蓝 finale_uni.py / 战舰少女 finale_su.py / 莲 rtt_lian.py+retexture.py。

  blender -b --factory-startup -P _rigcheck/tripo_finale.py -- \
      --fbx <动画源FBX> --blend <stageB.blend> --out-blend <final.blend> --out-glb <final.glb> \
      [--tex <4K.png|jpg>] [--normal <normal.png>] [--rig-name X_Rig] [--map <map.json>]

内置修复（docs/117 教训 1-4 + 118 坑5）:
  - 网格按顶点数选不按名（finale 曾删错网格只留 3.9k 碎块）; 删对象先收集后删（StructRNA）
  - 贴图单/双张可选（FBX 自带 jpg 只需 --tex; 烘焙版 --tex+--normal）
  - 重定向 MAP 缺省 UE→Rigify DEF 22 对, --map 可换
  - ACTIONS 导出前清非 _retarget action（117 教训1）; use_fake_user（教训2）
  - 先存 blend 再导 GLB（su_purge 不存盘导致 blend 里残留源 action 的返工）
"""
import bpy, sys, mathutils, json

ARGS = sys.argv[sys.argv.index("--") + 1:]


def kv(k, default=None):
    return ARGS[ARGS.index(k) + 1] if k in ARGS else default


FBX, BLENDB, OUTBLEND, OUTGLB = kv("--fbx"), kv("--blend"), kv("--out-blend"), kv("--out-glb")
TEX, TEXN = kv("--tex"), kv("--normal")
RIG_NAME = kv("--rig-name", "TRipo_Rig")
MAPJ = kv("--map")

MAP = json.load(open(MAPJ, encoding="utf-8")) if MAPJ else {
    "Waist": "DEF-spine", "Spine01": "DEF-spine.001", "Spine02": "DEF-spine.002",
    "Pelvis": "DEF-spine.003", "NeckTwist01": "DEF-spine.004", "Head": "DEF-spine.005",
    "L_Clavicle": "DEF-shoulder.L", "L_Upperarm": "DEF-upper_arm.L",
    "L_Forearm": "DEF-forearm.L", "L_Hand": "DEF-hand.L",
    "L_Thigh": "DEF-thigh.L", "L_Calf": "DEF-shin.L", "L_Foot": "DEF-foot.L",
    "L_ToeBase": "DEF-toe.L",
    "R_Clavicle": "DEF-shoulder.R", "R_Upperarm": "DEF-upper_arm.R",
    "R_Forearm": "DEF-forearm.R", "R_Hand": "DEF-hand.R",
    "R_Thigh": "DEF-thigh.R", "R_Calf": "DEF-shin.R", "R_Foot": "DEF-foot.R",
    "R_ToeBase": "DEF-toe.R",
}

bpy.ops.wm.open_mainfile(filepath=BLENDB)
tgt = bpy.data.objects[RIG_NAME]
meshes = [o for o in bpy.data.objects if o.type == 'MESH']
big = max(meshes, key=lambda o: len(o.data.vertices))
for o in [o for o in meshes if o is not big]:   # 先收集后删 (StructRNA)
    bpy.data.objects.remove(o)
mesh = big
mesh.name = "Body"
print("TGT", tgt.name, len(tgt.data.bones), "bones  MESH", mesh.name, len(mesh.data.vertices), "verts")

# 贴图
mt = bpy.data.materials.new("tripo_final")
mt.use_nodes = True
nt = mt.node_tree
bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
img = bpy.data.images.load(TEX)
td = nt.nodes.new("ShaderNodeTexImage")
td.image = img
nt.links.new(td.outputs['Color'], bsdf.inputs['Base Color'])
if TEXN:
    nimg = bpy.data.images.load(TEXN)
    nimg.colorspace_settings.name = 'Non-Color'
    tn = nt.nodes.new("ShaderNodeTexImage")
    tn.image = nimg
    nmn = nt.nodes.new("ShaderNodeNormalMap")
    nmn.inputs['Strength'].default_value = 0.6
    nt.links.new(tn.outputs['Color'], nmn.inputs['Color'])
    nt.links.new(nmn.outputs['Normal'], bsdf.inputs['Normal'])
mesh.data.materials.clear()
mesh.data.materials.append(mt)
print("[tex]", "diffuse+normal" if TEXN else "diffuse", "attached")

# 重定向 (rtt_tripo 同方法: 本地增量转移纯旋转, 先挂架再插键, fake_user)
before = set(bpy.data.actions)
bpy.ops.import_scene.fbx(filepath=FBX)
src = next(o for o in bpy.data.objects if o.type == "ARMATURE" and o.name != tgt.name)
new_acts = [a for a in bpy.data.actions if a not in before]
ad = src.animation_data
act_names = []
for src_act in new_acts:
    act_name = (src_act.name[:24].replace(' ', '_') or "act") + "_retarget"
    act_names.append(act_name)
    ad.action = src_act
    f0, f1 = (int(round(x)) for x in src_act.frame_range)
    new_act = bpy.data.actions.new(act_name)
    new_act.use_fake_user = True
    tgt.animation_data_create()
    tgt.animation_data.action = new_act
    for pb in tgt.pose.bones:
        pb.rotation_mode = "QUATERNION"
    pairs = []
    for sn, tn in MAP.items():
        spb, tpb = src.pose.bones.get(sn), tgt.pose.bones.get(tn)
        if spb and tpb:
            pairs.append((spb, tpb))
        else:
            print("MISS", sn, "->", tn)
    print(act_name, "pairs", len(pairs), "frames", f0, f1)
    for f in range(f0, f1 + 1):
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        for spb, tpb in pairs:
            rs = spb.bone.matrix_local.to_3x3().to_quaternion()
            ls = mathutils.Matrix.LocRotScale(spb.location, spb.rotation_quaternion, spb.scale).to_3x3().to_quaternion()
            d = ls @ rs.inverted()
            rt = tpb.bone.matrix_local.to_3x3().to_quaternion()
            tpb.rotation_quaternion = d @ rt
            tpb.keyframe_insert("rotation_quaternion", frame=f)

# 清导入物 (先收集后删)
doomed = [o for o in bpy.data.objects
          if (o.type == 'MESH' and o is not mesh) or (o.type == 'ARMATURE' and o is not tgt)]
for o in doomed:
    an = o.animation_data
    if an:
        an.action = None
        for t in list(an.nla_tracks):
            an.nla_tracks.remove(t)
    bpy.data.objects.remove(o)

# blend 里也清源 action (117 教训1), 先存盘再导 GLB
for a in [a for a in bpy.data.actions if not a.name.endswith("_retarget")]:
    bpy.data.actions.remove(a)
bpy.ops.wm.save_as_mainfile(filepath=OUTBLEND)
print("[saved]", OUTBLEND, "acts:", act_names)

bpy.ops.object.select_all(action='DESELECT')
tgt.select_set(True)
mesh.select_set(True)
bpy.context.view_layer.objects.active = tgt
bpy.ops.export_scene.gltf(filepath=OUTGLB, export_format="GLB", use_selection=True,
                          export_def_bones=True, export_apply=False,
                          export_animations=True, export_animation_mode="ACTIONS",
                          export_skins=True, export_yup=True)
print("[export]", OUTGLB)
