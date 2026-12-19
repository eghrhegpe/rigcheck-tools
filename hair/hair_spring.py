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
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, addon_utils, os, sys
a=sys.argv[sys.argv.index("--")+1:]
src,out=a[0],a[1]
MIN_SPRING_VRM_BYTES = 1024

# ── 人形骨映射（2026-12-11）─────────────────────────────────────────────────
# 为什么必须显式建：`assign_vrm1_humanoid_human_bones_automatically` 在 Tripo 骨架上
# 会挑到扭骨/锁骨 —— 实测 head→NeckTwist01、left_upper_arm→L_Clavicle、
# left_foot→L_CalfTwist01。映射错了，导出件里 humanoid 是**悬空的代理节点**
# （名字全小写 head/spine），蒙皮骨一根都没接上，驱动 bone 时网格纹丝不动。
_SEMANTIC = [
    ("hips",            [r"^Hip$", r"^Hips$", r"^Pelvis$", r"^DEF-hips$"]),
    ("spine",           [r"^Spine0*1$", r"^Spine$", r"^Waist$", r"^DEF-spine$"]),
    ("chest",           [r"^Spine0*2$", r"^Chest$", r"^DEF-chest$"]),
    ("neck",            [r"^Neck(?!Twist)", r"^DEF-neck$"]),
    ("head",            [r"^Head$", r"^head$"]),
    ("left_upper_arm",  [r"^L_Upperarm$", r"^L_UpperArm$", r"^DEF-upper_arm\.L$"]),
    ("left_lower_arm",  [r"^L_Forearm$", r"^L_LowerArm$", r"^DEF-forearm\.L$"]),
    ("left_hand",       [r"^L_Hand$", r"^DEF-hand\.L$"]),
    ("right_upper_arm", [r"^R_Upperarm$", r"^R_UpperArm$", r"^DEF-upper_arm\.R$"]),
    ("right_lower_arm", [r"^R_Forearm$", r"^R_LowerArm$", r"^DEF-forearm\.R$"]),
    ("right_hand",      [r"^R_Hand$", r"^DEF-hand\.R$"]),
    ("left_upper_leg",  [r"^L_Thigh$", r"^L_UpperLeg$", r"^DEF-thigh\.L$"]),
    ("left_lower_leg",  [r"^L_Calf$", r"^L_LowerLeg$", r"^DEF-shin\.L$"]),
    ("left_foot",       [r"^L_Foot$", r"^DEF-foot\.L$"]),
    ("right_upper_leg", [r"^R_Thigh$", r"^R_UpperLeg$", r"^DEF-thigh\.R$"]),
    ("right_lower_leg", [r"^R_Calf$", r"^R_LowerLeg$", r"^DEF-shin\.R$"]),
    ("right_foot",      [r"^R_Foot$", r"^DEF-foot\.R$"]),
]


def map_humanoid(arm):
    """按语义名把 humanoid 骨指向真实骨；扭骨一律不作候选（TWIST_RE 判据单源）。"""
    import os as _os
    import re as _re
    import sys as _sys
    _d = _os.path.dirname(_os.path.abspath(__file__))
    if _d not in _sys.path:
        _sys.path.insert(0, _d)
    from rigcheck_util import is_twist_bone
    hb = arm.data.vrm_addon_extension.vrm1.humanoid.human_bones
    bones = [b.name for b in arm.data.bones if not is_twist_bone(b.name)
             and b.name not in ("neutral_bone", "Root")]
    rows = []
    for sem, pats in _SEMANTIC:
        prop = getattr(hb, sem, None)
        if prop is None:
            continue
        hit = ""
        for pat in pats:
            for bn in bones:
                if _re.match(pat, bn):
                    hit = bn
                    break
            if hit:
                break
        prop.node.bone_name = hit
        rows.append((sem, hit or "—"))
    print("HUMANOID " + "  ".join("%s=%s" % (k, v) for k, v in rows))
    missing = [k for k, v in rows if v == "—"]
    if missing:
        print("HUMANOID_MISSING %s（这些骨导出后仍会是悬空代理节点）" % ", ".join(missing))
    return rows


addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=src)
arm=[o for o in bpy.data.objects if o.type=='ARMATURE'][0]
print('SPRING arm',arm.name)
v1=arm.data.vrm_addon_extension.vrm1
hb=v1.humanoid.human_bones
hb.allow_non_humanoid_rig=True
if os.environ.get("ADD_NECK","0")=="1" and "Neck" not in arm.data.bones:
    # 补 neck 占位骨：Head 与 Spine02 之间。只为填 humanoid 空格，
    # 不改权重（发根 u<0.10 仍全 Head，Neck 无顶点 = 纯传力骨）。
    head_b=arm.data.bones["Head"]; sp_b=arm.data.bones["Spine02"]
    bpy.context.view_layer.objects.active=arm
    bpy.ops.object.mode_set(mode='EDIT')
    eb=arm.data.edit_bones.new("Neck")
    eb.head=sp_b.tail_local if hasattr(sp_b,"tail_local") else sp_b.tail
    eb.tail=head_b.head_local if hasattr(head_b,"head_local") else head_b.head
    eb.parent=arm.data.edit_bones[sp_b.name]
    eb.use_connect=False
    arm.data.edit_bones[head_b.name].parent=eb
    arm.data.edit_bones[head_b.name].use_connect=False
    bpy.ops.object.mode_set(mode='OBJECT')
    print("NECK_ADDED %s" % (tuple(round(x,4) for x in eb.head),))
map_humanoid(arm)
sb=arm.data.vrm_addon_extension.spring_bone1
sb.springs.clear()
CHAINS={}
_spec=os.environ.get("HAIR_CHAINS")
if _spec:
    for spec in _spec.split(";"):
        if ":" in spec:
            k,v=spec.split(":",1); CHAINS[k]=[x for x in v.split(",") if x]
else:
    # 自动按 `hair<side>_<nn>` 归链并按编号排序——段数会变（3/4/5），写死名字会在换段数时静默漏骨
    import re as _re
    for b in arm.data.bones:
        m=_re.match(r"^(hair[A-Za-z]+)_(\d+)$", b.name)
        if m: CHAINS.setdefault(m.group(1), []).append((int(m.group(2)), b.name))
    CHAINS={k:[n for _i,n in sorted(v)] for k,v in CHAINS.items()}
# ── 裙链（2026-12-11）：SKIRT-<i>-<seg> 归链，SKIRT-ROOT 只作父骨不进球 ──
import re as _re2
_sk={}
for b in arm.data.bones:
    m=_re2.match(r"^SKIRT[-_]?(\d+)[-_](\d+)$", b.name)
    if m: _sk.setdefault(int(m.group(1)), []).append((int(m.group(2)), b.name))
for i in sorted(_sk):
    CHAINS["SKIRT_%02d" % i]=[n for _s,n in sorted(_sk[i])]
if _sk:
    print("SKIRT_CHAINS %d 条 × %s 节" % (len(_sk), sorted({len(v) for v in _sk.values()})))

for cname,joints in CHAINS.items():
    sp=sb.springs.add(); sp.name=cname
    if hasattr(sp,"vrm_name"): sp.vrm_name=cname
    for i,bn in enumerate(joints):
        j=sp.joints.add(); j.name=bn
        j.node.bone_name=bn          # 导出读的是 joint.node.bone_name，不是 joint.name
        import os as _o
        if cname.startswith("SKIRT"):
            st,dr,gr = [float(x) for x in (_o.environ.get("SKIRT_SPRING") or "0.8,0.5,0.10").split(",")]
            j.hit_radius=float(_o.environ.get("SKIRT_HIT") or "0.020")
        else:
            st,dr,gr = [float(x) for x in (_o.environ.get("HAIR_SPRING") or "1.4,0.45,0.18").split(",")]
            j.hit_radius=0.012
        j.stiffness=st; j.drag_force=dr; j.gravity_power=gr
        j.gravity_dir=(0.0,0.0,-1.0)
if os.environ.get("COLLIDERS","0")=="1":
    # 身体碰撞体：头一个球 + 脊柱两段胶囊（骨本地 Y 沿骨向上，故向下 = -Y）。
    # 只防骨链扎进躯干；网格级穿模还得看实测（collider 推的是骨，不是顶点）。
    sb.colliders.clear(); sb.collider_groups.clear()
    import uuid as _uuid
    def _coll(name, bone, rad, tail=None):
        c=sb.colliders.add(); c.name=name; c.node.bone_name=bone
        c.uuid=str(_uuid.uuid4())     # 空 uuid 会被导出器 `if not collider.uuid: continue` 直接丢
        if tail is None:
            c.shape_type="Sphere"; c.shape.sphere.radius=rad; c.shape.sphere.offset=(0.0,0.0,0.0)
        else:
            c.shape_type="Capsule"; c.shape.capsule.radius=rad
            c.shape.capsule.offset=(0.0,0.0,0.0); c.shape.capsule.tail=tail
        return c
    rh,rc,rw = [float(x) for x in (os.environ.get("COL_R") or "0.085,0.075,0.070").split(",")]
    head_c=_coll("coll_head","Head",rh)
    chest_c=_coll("coll_chest","Spine02",rc,(0.0,-0.16,0.0))
    waist_c=_coll("coll_waist","Spine01",rw,(0.0,-0.12,0.0))
    extra=[head_c,chest_c,waist_c]
    if os.environ.get("SKIRT_COL","0")=="1":
        sr=float(os.environ.get("SKIRT_COL_R") or "0.055")
        tl=float(os.environ.get("SKIRT_COL_TAIL") or "0.20")
        for bn,nm in (("L_Thigh","coll_thighL"),("R_Thigh","coll_thighR")):
            if bn in arm.data.bones:
                extra.append(_coll(nm,bn,sr,(0.0,tl,0.0)))   # 局部 +Y 才是顺着腿往下（角色 Y-up，-Y 指上）
        if os.environ.get("SKIRT_COL_CALF","0")=="1":
            cr=float(os.environ.get("SKIRT_COL_CALF_R") or "%.3f"%(sr*0.85))
            for bn,nm in (("L_Calf","coll_calfL"),("R_Calf","coll_calfR")):
                if bn in arm.data.bones:
                    extra.append(_coll(nm,bn,cr,(0.0,0.38,0.0)))
            print("SKIRT_COLLIDERS calf r=%.3f" % cr)
        print("SKIRT_COLLIDERS thigh r=%.3f tail=%.3f" % (sr, tl))
    grp=sb.collider_groups.add(); grp.name="body"; grp.uuid=str(_uuid.uuid4())
    for c in extra:
        ref=grp.colliders.add(); ref.collider_uuid=c.uuid; ref.name=c.name
    for sp in sb.springs:
        cg=sp.collider_groups.add(); cg.collider_group_uuid=grp.uuid; cg.name=grp.name
    print("COLLIDERS %d in group %s；springs 已挂 %d" % (len(sb.colliders), grp.name, len(sb.springs)))
print("SPRINGS", [(s.name,[j.name for j in s.joints]) for s in sb.springs])
bpy.ops.object.select_all(action='SELECT')
bpy.context.view_layer.objects.active=arm
try:
    r=bpy.ops.export_scene.vrm(filepath=out, armature_object_name=arm.name)
except TypeError as e:
    print("ARGS fail",e); r=bpy.ops.export_scene.vrm(filepath=out)
print("EXPORT",r,out)
# 导出后验收（审查 P1）：返回 CANCELLED 或文件缺失/空时以非零退出，避免假成功。
if "FINISHED" not in str(r):
    print("EXPORT_FAIL operator returned %s" % r); sys.exit(1)
if not os.path.isfile(out) or os.path.getsize(out) < MIN_SPRING_VRM_BYTES:
    print("EXPORT_FAIL missing or undersized output %s" % out); sys.exit(1)
if os.environ.get("SAVE_BLEND","0")=="1":
    # 存回 blend：Blender 侧要跑物理（spring_bone1.enable_animation）必须先有链，
    # 而这些链只在这个脚本里注入、原来只进 .vrm，blend 一直是 0 条（实测 SPRINGS 0）。
    bp=os.path.splitext(out)[0]+"_spring.blend"
    bpy.ops.wm.save_as_mainfile(filepath=bp)
    print("SAVED_BLEND", bp)
