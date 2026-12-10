"""hair_spring.py — 给已建好发骨链的 blend 注入 VRM SpringBone 并导出 .vrm

    blender -b --factory-startup -P hair_spring.py -- <src.blend> <out.vrm>

状态（2026-12-11）：**导出链路已通**，物理表现读数只拿到一条。
  · 导出：armature 数据块的 `vrm_addon_extension.spring_bone1` 里两条链
    （hairB / hairF 各 3 joints），`export_scene.vrm` 出件，`spring_probe.py` 解析
    读回 `chainCount=2 jointCount=6`、参数逐项一致、humanoid 15/15。
  · 两个坑（都踩过）：
    1. joint 的骨名要写 `joint.node.bone_name`；只写 `joint.name` 时导出器
       在 `create_spring_bone_spring_dicts` 里按 `joint.node.bone_name` 过滤，
       会把整条链静默丢掉（读回 chainCount=0，不报错）。
    2. 节点必须放行非人形骨架：`human_bones.allow_non_humanoid_rig = True`，
       否则校验门直接 CANCELLED。
  · 未定：阶跃响应（stepMaxDisp / overshoot）在莲这件上恒 0.00mm，与 rig 不符，
    不能当"没有次级摆动"读；重力垂落 12.63mm 是真的（物理在跑）。
"""
import bpy, addon_utils, sys
a=sys.argv[sys.argv.index("--")+1:]
src,out=a[0],a[1]
addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=src)
arm=bpy.data.objects['Armature']
v1=arm.data.vrm_addon_extension.vrm1
hb=v1.humanoid.human_bones
hb.allow_non_humanoid_rig=True
sb=arm.data.vrm_addon_extension.spring_bone1
sb.springs.clear()
import os
CHAINS={}
for spec in (os.environ.get("HAIR_CHAINS") or "hairB:hairB_01,hairB_02,hairB_03;hairF:hairF_01,hairF_02,hairF_03").split(";"):
    if ":" in spec:
        k,v=spec.split(":",1); CHAINS[k]=[x for x in v.split(",") if x]
for cname,joints in CHAINS.items():
    sp=sb.springs.add(); sp.name=cname
    for i,bn in enumerate(joints):
        j=sp.joints.add(); j.name=bn
        j.node.bone_name=bn          # 导出读的是 joint.node.bone_name，不是 joint.name
        j.stiffness=1.4; j.drag_force=0.45; j.gravity_power=0.18
        j.gravity_dir=(0.0,0.0,-1.0); j.hit_radius=0.012
print("SPRINGS", [(s.name,[j.name for j in s.joints]) for s in sb.springs])
bpy.ops.object.select_all(action='SELECT')
bpy.context.view_layer.objects.active=arm
try:
    r=bpy.ops.export_scene.vrm(filepath=out, armature_object_name=arm.name)
except TypeError as e:
    print("ARGS fail",e); r=bpy.ops.export_scene.vrm(filepath=out)
print("EXPORT",r,out)
