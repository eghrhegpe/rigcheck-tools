"""骨架映射体检：四层判据，回答"这份资产的骨骼映射到底正不正常"。

为什么不是"查骨名存在就完事"：骨名存在只证明能绑上，不证明绑对。
实测过的三种错法都过得了存在性检查——
  1) `hips` 落到 Rigify 的 `DEF-spine`（其实那是胸段起点）；
  2) `head` 落到 `DEF-spine.006`（头顶末端收尾骨，无子骨）；
  3) 骨架里同时有 `DEF-thigh.L` 与 `DEF-thigh.L.001` 两套，取第一个可能取到空转那条。

四层：
  L1 存在性 — 语义骨命中 0/直名/推演/多副本歧义
  L2 结构   — 父链顺序、末端收尾、脚骨朝向、腿链是否挂在 hips 下
  L3 比例   — 踝/膝/肩/臂长与总高，判 T-pose 还是 A-pose（都合法，只报告）
  L4 驱动   — 转过骨头，量权重区顶点动不动；映射对但权重不在，仍然废

用法::

    blender -b --factory-startup -P bone_map_check.py -- <glb|blend> <out.json>

退出码：0 = OK，2 = PARTIAL，1 = BAD（2026-12-19 起 PARTIAL 不再和 OK 同返 0）。
JSON 里 reasons 逐条写清哪一层、哪个骨、实测多少。

2026-12-19 修（审查 P1）：
  · 资产范围：不只看「第一个带 Armature Modifier 的网格」，而是 `mesh_children(arm)` 全部
    绑定到该骨架的网格（modifier 必须指向选中骨架）；
  · L4 驱动基线：原来拿静态 `me.vertices.co` 当基线，原有形变会被计入本次位移；现在比较
    动作前后两份**求值**快照（世界坐标）；骨长与位移同口径（世界坐标，mm）；
  · 不再把 animation_data 整块清掉（旧版直接清空，已有动画丢失）：临时保存 action / NLA 静音，测完还原；
  · 无绑定网格时明确报「驱动检测不可用」（PARTIAL），`check_zero_weights` 始终带 `fingers` 键。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, json, math


def _wseg(arm, b):
    """骨端世界坐标 → (mathutils.Vector, mathutils.Vector)；统一走 bone_geom.world_seg。"""
    h, t = _geom_world_seg(arm, b)
    return Vector(h), Vector(t)
from mathutils import Vector, Quaternion

from riglib import import_model, pick_armature, clear_pose, mesh_children
from core.scene_boot import pick_largest_armature
from proc_io import write_json  # noqa: E402
from bone_geom import world_seg as _geom_world_seg  # noqa: E402

# VRM 1.0 的 15 根核心骨（shoulder 是可选，单列）。每项：直名候选 / 推演候选。
CORE = {
    # Rigify 的 DEF 阶梯只有六段，要切出五根语义骨，唯一合法切法（2026-12-10 实测）：
    #   DEF-spine=髋 → .001=spine → .002=chest → .004=neck → .005=head（.003 是胸中段、.006 头顶收尾）
    # 所以 DEF 系五根全走推演；把 "DEF-spine" 同时当 hips 与 spine 的直名会让两根语义骨撞同一根骨。
    "hips":      (["DEF-hips", "hips", "J_Bip_C_Hips", "mixamorig:Hips", "Hips", "腰", "下半身", "センター"], ["DEF-spine"]),
    "spine":     (["spine", "J_Bip_C_Spine", "mixamorig:Spine", "Spine", "上半身"], ["DEF-spine.001"]),
    "chest":     (["DEF-chest", "chest", "J_Bip_C_Chest", "mixamorig:Spine1", "Spine1", "上半身2"],
                  ["DEF-spine.002", "DEF-spine.003"]),
    "neck":      (["DEF-neck", "neck", "J_Bip_C_Neck", "mixamorig:Neck", "Neck", "首"], ["DEF-spine.004"]),
    "head":      (["DEF-head", "head", "J_Bip_C_Head", "mixamorig:Head", "Head", "頭"], ["DEF-spine.005"]),
    "leftUpperArm":  (["DEF-upper_arm.L", "mixamorig:LeftArm", "J_Bip_L_UpperArm", "LeftArm", "腕.L", "左腕"], []),
    "leftLowerArm":  (["DEF-forearm.L", "mixamorig:LeftForeArm", "J_Bip_L_LowerArm", "LeftForeArm", "ひじ.L", "左ひじ"], []),
    "leftHand":      (["DEF-hand.L", "mixamorig:LeftHand", "J_Bip_L_Hand", "LeftHand", "手首.L", "左手首"], []),
    "rightUpperArm": (["DEF-upper_arm.R", "mixamorig:RightArm", "J_Bip_R_UpperArm", "RightArm", "腕.R", "右腕"], []),
    "rightLowerArm": (["DEF-forearm.R", "mixamorig:RightForeArm", "J_Bip_R_LowerArm", "RightForeArm", "ひじ.R", "右ひじ"], []),
    "rightHand":     (["DEF-hand.R", "mixamorig:RightHand", "J_Bip_R_Hand", "RightHand", "手首.R", "右手首"], []),
    "leftUpperLeg":  (["DEF-thigh.L", "mixamorig:LeftUpLeg", "J_Bip_L_UpperLeg", "LeftUpLeg", "足.L", "左足"], []),
    "leftLowerLeg":  (["DEF-shin.L", "mixamorig:LeftLeg", "J_Bip_L_LowerLeg", "LeftLeg", "ひざ.L", "左ひざ"], []),
    "leftFoot":      (["DEF-foot.L", "mixamorig:LeftFoot", "J_Bip_L_Foot", "LeftFoot", "足首.L", "左足首"], []),
    "rightUpperLeg": (["DEF-thigh.R", "mixamorig:RightUpLeg", "J_Bip_R_UpperLeg", "RightUpLeg", "足.R", "右足"], []),
    "rightLowerLeg": (["DEF-shin.R", "mixamorig:RightLeg", "J_Bip_R_LowerLeg", "RightLeg", "ひざ.R", "右ひざ"], []),
    "rightFoot":     (["DEF-foot.R", "mixamorig:RightFoot", "J_Bip_R_Foot", "RightFoot", "足首.R", "右足首"], []),
}
REQ_EXCLUDE = ("chest", "neck")
OPT = {
    "leftShoulder": ["DEF-shoulder.L", "mixamorig:LeftShoulder", "J_Bip_L_Shoulder", "肩.L", "左肩"],
    "rightShoulder": ["DEF-shoulder.R", "mixamorig:RightShoulder", "J_Bip_R_Shoulder", "肩.R", "右肩"],
    "leftToe": ["DEF-toe.L", "mixamorig:LeftToeBase", "J_Bip_L_ToeBase", "つま先.L", "左つま先"],
    "rightToe": ["DEF-toe.R", "mixamorig:RightToeBase", "J_Bip_R_ToeBase", "つま先.R", "右つま先"],
}

# L2 每根必需骨的"期望父"，用于判父链顺序。
EXPECT_PARENT = {
    "spine": "hips", "chest": "spine", "neck": "chest", "head": "neck",
    "leftUpperArm": "leftShoulder", "leftLowerArm": "leftUpperArm", "leftHand": "leftLowerArm",
    "rightUpperArm": "rightShoulder", "rightLowerArm": "rightUpperArm", "rightHand": "rightLowerArm",
    "leftLowerLeg": "leftUpperLeg", "leftFoot": "leftLowerLeg",
    "rightLowerLeg": "rightUpperLeg", "rightFoot": "rightLowerLeg",
}
DRIVE_BONES = ["leftUpperLeg", "rightUpperLeg", "leftUpperArm", "rightUpperArm", "head", "leftHand"]


def _find(arm, name):
    b = arm.data.bones.get(name)
    return b


def _dup_bases(arm):
    """同基名多副本：DEF-thigh.L 与 DEF-thigh.L.001 共存 → resolver 取第一个可能取错。"""
    bases = {}
    for b in arm.data.bones:
        n = b.name
        base = n
        for suf in (".001", ".002", ".003"):
            if n.endswith(suf):
                base = n[: -len(suf)]
        bases.setdefault(base, []).append(n)
    return {k: v for k, v in bases.items() if len(v) > 1}


def classify_dups(arm, dup):
    """同基名组里，若一个的父链上出现另一个 → 同链分段（Tripo 把骨拆主段+续段），合法；
    只有共享同一父的平行兄弟才算真歧义。"""
    seg, par = [], []
    for base, names in dup.items():
        nameset = set(names)
        related = False
        for n in names:
            p, depth = arm.data.bones[n].parent, 0
            while p and depth < 6:
                if p.name in nameset:
                    related = True
                    break
                p, depth = p.parent, depth + 1
        (seg if related else par).append({"base": base, "names": names})
    return seg, par


def resolve_all(arm):
    out = {}
    for sem, (direct, derived) in CORE.items():
        if sem in arm.data.bones:
            out[sem] = (sem, "direct")
            continue
        hit = next((d for d in direct if d in arm.data.bones), None)
        if hit:
            out[sem] = (hit, "direct")
            continue
        hit = next((d for d in derived if d in arm.data.bones), None)
        if hit:
            out[sem] = (hit, "derived")
    return out


WRAP_ROOT = ("操作中心", "全ての親", "センター", "Reference", "root", "Root")


def check_tree(arm):
    """L0：骨架必须是一棵树。多根 = Unity/VRM 的 Humanoid 直接不成立，
    骨名全中也没用——骨与骨之间没有父子关系，bind pose 无从对齐。
    """
    roots = [b.name for b in arm.data.bones if b.parent is None]
    # 容器骨不算并联根：MMD 的「操作中心」是 Y 轴上转身用的枢纽、「全ての親」是包一层，
    # 两者都 parent=None 但语义上只是 wrap（第二个样本 空「夏卉」516 骨实测踩到）。
    wrap = [r for r in roots if r in WRAP_ROOT]
    core = [r for r in roots if r not in WRAP_ROOT]
    probs = []
    if len(core) > 1:
        probs.append(f"根骨 {len(core)} 个（应 1 个）：{core[:10]}"
                     f"{' …' if len(core) > 10 else ''}")
    if wrap:
        info = {"wrap_root": wrap}
    return roots, probs


def check_structure(arm, res):
    """L2：父链顺序 / 末端收尾 / 脚骨朝向 / 腿链归 hips。"""
    probs = []
    for sem, expect in EXPECT_PARENT.items():
        if sem not in res:
            continue
        bone = arm.data.bones[res[sem][0]]
        got = bone.parent.name if bone.parent else None
        # shoulder 缺失时允许 upperArm 直接挂在 chest 下（合法瘦骨架）
        if expect == "leftShoulder" or expect == "rightShoulder":
            if res.get(expect) is None:
                if got in (res.get("chest", (None,))[0], res.get("spine", (None,))[0], None):
                    continue
        want = res.get(expect, (None,))[0]
        if want:
            p, ok, seen = bone, False, []
            for _ in range(4):
                p = p.parent
                if p is None:
                    break
                seen.append(p.name)
                if p.name == want:
                    ok = True
                    break
            if not ok:
                probs.append(f"父链 {sem}={res[sem][0]} 向上 4 步未见 {want}（见 {seen}）")
    # 末端收尾：某骨被解析成语义链中段却无子骨
    for sem in ("spine", "chest", "neck"):
        if sem in res:
            if not arm.data.bones[res[sem][0]].children:
                probs.append(f"{sem}={res[sem][0]} 是末端骨（无子骨），链条在此断了")
    # 脚骨朝向不用"垂直度"判（三件实测全是误报）：脚在 Tripo/VRoid/mixamo 三套里
    # 都是踝→脚底向下，toe 骨才水平前伸。靠谱的判据是 foot 的 tail 是否接上 toe 的 head。
    for side, foot_sem, toe_sem in (("L", "leftFoot", "leftToe"), ("R", "rightFoot", "rightToe")):
        if foot_sem not in res:
            continue
        fb = arm.data.bones[res[foot_sem][0]]
        tb_name = res.get(toe_sem, (None,))[0] or next(
            (c for c in OPT[toe_sem] if c in arm.data.bones), None)
        if tb_name is None:
            continue
        tb = arm.data.bones[tb_name]
        _, fb_t = _wseg(arm, fb)
        tb_h, tb_t = _wseg(arm, tb)
        gap = (tb_h - fb_t).length * 1000
        toe_len = (tb_t - tb_h).length * 1000
        if toe_len > 1 and gap > 0.8 * toe_len:
            probs.append(f"{res[foot_sem][0]} 的尾端离 {tb_name} 头 {gap:.1f}mm（toe 长 {toe_len:.1f}mm），脚链断开")
    # 腿链归 hips：thigh 的祖先里应出现 hips
    for side, sem in (("L", "leftUpperLeg"), ("R", "rightUpperLeg")):
        if sem in res and "hips" in res:
            p, depth, seen = arm.data.bones[res[sem][0]].parent, 0, []
            while p and depth < 6:
                seen.append(p.name)
                if p.name == res["hips"][0]:
                    break
                p, depth = p.parent, depth + 1
            if not seen:
                probs.append(f"{res[sem][0]} 无父（本身是根骨），腿链独立成树，不在 hips({res['hips'][0]}) 下")
            elif res["hips"][0] not in seen:
                probs.append(f"{res[sem][0]} 的 6 级父链里没有 hips({res['hips'][0]})：{seen}")
    return probs


def check_ratio(arm, res):
    """L3：几何比例 + T/A pose 判定（askew 只报告不判错）。"""
    out = {}
    hip_sem = "hips" if "hips" in res else ("spine" if "spine" in res else None)
    if "head" not in res or hip_sem is None:
        return out
    res = dict(res)
    res["hips"] = res[hip_sem]
    hb = arm.data.bones[res["head"][0]]
    hips = arm.data.bones[res["hips"][0]]
    head_z = _wseg(arm, hb)[0].z
    hips_z = _wseg(arm, hips)[0].z
    # 身高用骨骼可达最高点（头顶）到最低点（脚底/趾）
    zs = [_wseg(arm, b)[0].z for b in arm.data.bones]
    lo, hi = min(zs), max(zs)
    H = hi - lo
    out["height_mm"] = round(H * 1000, 1)
    out["hips_h_frac"] = round((hips_z - lo) / H, 3) if H else None
    if "leftFoot" in res:
        fb = arm.data.bones[res["leftFoot"][0]]
        out["ankle_h_frac"] = round((_wseg(arm, fb)[0].z - lo) / H, 3)
    if "leftLowerLeg" in res:
        kn = arm.data.bones[res["leftLowerLeg"][0]]
        out["knee_h_frac"] = round((_wseg(arm, kn)[0].z - lo) / H, 3)
    # 上臂与躯干竖直方向的夹角：~90 = T-pose，~40-60 = A-pose
    if "leftUpperArm" in res and "leftLowerArm" in res:
        ub = arm.data.bones[res["leftUpperArm"][0]]
        ub_h, ub_t = _wseg(arm, ub)
        v = ub_t - ub_h
        ang = math.degrees(v.angle(Vector((0, 0, -1)), 0)) if v.length else 0
        out["upper_arm_vs_down_deg"] = round(ang, 1)
        out["pose_guess"] = "T" if 75 <= ang <= 105 else ("A" if 25 <= ang < 75 else "?")
    return out


def _as_objs(objs):
    if objs is None:
        return []
    if isinstance(objs, (list, tuple, set)):
        return [o for o in objs if o is not None]
    return [objs]


def check_zero_weights(arm, objs):
    """空权重骨：骨架里有这根骨，但一个顶点都不归它 → 这根骨永远动不了网格。
    DEF 两件实测：手指骨 27 / 38 根全空（CharaKit 件连 .001 续段也有 4 根空）。

    2026-12-19：`objs` 可以是网格列表（统计所有绑定网格）；任何分支都返回带 `fingers`
    的完整字典（原来 obj=None 时缺 fingers，主流程直接 KeyError）。
    """
    objs = _as_objs(objs)
    res = {"n_zero": 0, "bones": [], "ringers": [], "fingers": 0, "no_vgroup": []}
    if not objs:
        return res
    used = set()            # 仍被任一绑定网格 ≥0.3 权重使用的组名
    vg_all = set()
    for obj in objs:
        vgname = {vg.index: vg.name for vg in obj.vertex_groups}
        vg_all.update(vgname.values())
        for v in obj.data.vertices:
            for g in v.groups:
                if g.weight >= 0.3:
                    used.add(vgname.get(g.group))
    zero, no_vg, fingers = [], [], 0
    for b in arm.data.bones:
        if b.name not in vg_all:
            no_vg.append(b.name)
            continue
        if b.name not in used:
            zero.append(b.name)
            if any(k in b.name for k in ("f_", "thumb", "palm")):
                fingers += 1
    return {"n_zero": len(zero) + len(no_vg), "bones": (zero + no_vg)[:40],
            "fingers": fingers, "no_vgroup": no_vg}


def _eval_world_co(obj, dg):
    """求值后网格的世界坐标顶点（mathutils.Vector 列表）。

    2026-12-19：驱动基线必须用**求值快照**（动作前 / 动作后各一份），不能拿静态
    `me.vertices.co` 当动作前——rest 姿态本身带形变时会被误算成本次位移。
    """
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        mw = ev.matrix_world
        return [mw @ v.co for v in me.vertices]
    finally:
        ev.to_mesh_clear()


def _suspend_animation(arm):
    """临时停用 action / NLA（不销毁），返回还原用的快照。"""
    ad = arm.animation_data
    if ad is None:
        return None
    saved = (ad, ad.action, [(t, t.mute) for t in ad.nla_tracks])
    ad.action = None
    for t, _m in saved[2]:
        t.mute = True
    return saved


def _restore_animation(saved):
    if saved is None:
        return
    ad, act, tracks = saved
    ad.action = act
    for t, m in tracks:
        t.mute = m


def check_drive(arm, res, objs):
    """L4：转骨头，量权重区顶点位移中位数。映射对但权重不在 = 摆不动。

    2026-12-19 修：
      · `objs` 为全部绑定网格（不再只看第一个）；
      · 基线 = 动作**前**的求值快照（世界坐标），不再是静态网格；
      · 位移（世界 mm）与骨长（世界 mm）同口径——原来骨长用局部尺度、位移用世界尺度；
      · 动画只临时静音并还原（原来把 animation_data 一连同 action/NLA 整块清空，直接把资产动画删了）。
    """
    out = {}
    objs = _as_objs(objs)
    if not objs:
        return out
    saved_anim = _suspend_animation(arm)
    try:
        boneset = {res[s][0] for s in DRIVE_BONES if s in res}
        # 每根骨在各网格里的权重区顶点 → [(obj_idx, vert_idx)]
        reg = {}
        for oi, o in enumerate(objs):
            vg_idx = {vg.name: vg.index for vg in o.vertex_groups}
            for bn in boneset:
                gi = vg_idx.get(bn)
                if gi is None:
                    continue
                for v in o.data.vertices:
                    for g in v.groups:
                        if g.group == gi and g.weight >= 0.3:
                            reg.setdefault(bn, []).append((oi, v.index))
                            break
        rest = [_eval_world_co(o, bpy.context.evaluated_depsgraph_get()) for o in objs]
        for sem in DRIVE_BONES:
            if sem not in res:
                continue
            bn = res[sem][0]
            vs = reg.get(bn, [])
            if not vs:
                out[sem] = {"bone": bn, "verts": 0}
                continue
            # 转法要实测选轴：骨局部 Y 未必指向 tail（mmd 骨常带 scale），固定用 euler Z 会
            # 转成「沿骨长自转」→ 位移近 0（实测 足.L 仅 0.17mm / 419mm）。先试绕 X，不够再试 Z。
            # 有 IK / DAMPED_TRACK 约束的骨直接转无效（被约束覆盖 → tail 0.00mm），要静音后再转。
            pb = arm.pose.bones[bn]
            muted = [(c, c.mute) for c in pb.constraints]
            for c, _ in muted:
                c.mute = True
            mode_bak = pb.rotation_mode
            q_bak = pb.rotation_quaternion.copy()
            loc_bak = pb.location.copy()
            scale_bak = pb.scale.copy()
            pb.rotation_mode = "QUATERNION"

            def _try(axis):
                pb.rotation_quaternion = q_bak @ Quaternion(axis, math.radians(15))
                bpy.context.view_layer.update()
                d = ((arm.matrix_world @ pb.tail) - t0).length * 1000
                pb.rotation_quaternion = q_bak
                bpy.context.view_layer.update()
                return d

            t0 = (arm.matrix_world @ pb.tail).copy()
            d_x = _try((1, 0, 0))
            d_z = _try((0, 0, 1))
            axis = (1, 0, 0) if d_x >= d_z else (0, 0, 1)
            tail_move = max(d_x, d_z)
            pb.rotation_quaternion = q_bak @ Quaternion(axis, math.radians(15))
            bpy.context.view_layer.update()
            after = [_eval_world_co(o, bpy.context.evaluated_depsgraph_get()) for o in objs]
            ds = sorted((after[oi][vi] - rest[oi][vi]).length for oi, vi in vs if vi < len(after[oi]))
            med = ds[len(ds) // 2] if ds else 0.0
            bb = arm.data.bones[bn]
            bb_h, bb_t = _wseg(arm, bb)
            blen = (bb_t - bb_h).length * 1000
            out[sem] = {"bone": bn, "verts": len(vs), "bone_len_mm": round(blen, 1),
                        "med_frac": round((med * 1000) / blen, 3) if blen else None,
                        "thr_mm": round(max(0.8, 0.08 * blen), 2),
                        "med_mm": round(med * 1000, 2),
                        "tail_move_mm": round(tail_move, 2),
                        "p90_mm": round(ds[int(len(ds) * 0.9)] * 1000, 2) if ds else 0.0}
            pb.rotation_quaternion = q_bak
            pb.rotation_mode = mode_bak
            pb.location = loc_bak
            pb.scale = scale_bak
            for c, m in muted:
                c.mute = m
            bpy.context.view_layer.update()
    finally:
        _restore_animation(saved_anim)
    return out


def main(argv=None):
    if argv is None:
        argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) < 2:
        print("用法：blender -b --factory-startup -P bone_map_check.py -- <glb|blend> <out.json>",
              file=sys.stderr)
        return 2
    src, out_path = argv[0], argv[1]
    import_model(src)
    # pick_armature 只认「有网格绑定的骨架」；无绑定网格时退回「骨最多的骨架」，
    # 让 L1/L2/L3 结构体检照常出报告、L4 明确标不可用（而不是 None.pose 崩）。
    arm = pick_armature() or pick_largest_armature(default=None)
    if arm is None:
        print("BONEMAP BAD 没有 ARMATURE 对象", file=sys.stderr)
        return 1
    # 2026-12-19：检查**全部**绑定到该骨架的网格（modifier 必须指向 arm）；原来只取第一个带
    # Armature Modifier 的网格，其余绑定件漏检、多骨架场景还可能错配。
    objs = sorted(mesh_children(arm), key=lambda o: len(o.data.vertices), reverse=True)
    obj = objs[0] if objs else None
    clear_pose(arm)
    bpy.context.view_layer.update()

    verbose_dups = True
    res = resolve_all(arm)
    miss = [s for s in CORE if s not in res and s not in REQ_EXCLUDE]
    miss_opt = [s for s in CORE if s not in res and s in REQ_EXCLUDE]
    derived = [s for s, (_, how) in res.items() if how == "derived"]
    dup = _dup_bases(arm)
    seg, par = classify_dups(arm, dup)
    dup_hit = sorted(b for g in par for b in g["names"] if b in {r[0] for r in res.values()})

    roots, tree_probs = check_tree(arm)
    struct = check_structure(arm, res)
    ratio = check_ratio(arm, res)
    drive = check_drive(arm, res, objs)
    zero = check_zero_weights(arm, objs)
    opt_hit = {k: next((c for c in v if c in arm.data.bones), None) for k, v in OPT.items()}

    reasons, verdict = [], "OK"
    if not objs:
        verdict = "PARTIAL"
        reasons.append("驱动检测不可用：没有绑定到该骨架的蒙皮网格（L4 未执行）")
    if miss:
        verdict = "BAD"
        reasons.append(f"缺 {len(miss)} 根必需骨：{miss}")
    if tree_probs:
        verdict = "BAD"
        reasons += tree_probs
    if struct:
        verdict = "BAD"
        reasons += struct
    if seg and verbose_dups:
        reasons.append(f"同链分段（合法，非歧义）：{len(seg)} 组 "
                       f"{[g['base'] for g in seg][:6]}")
    if dup_hit:
        verdict = "PARTIAL" if verdict != "BAD" else verdict
        reasons.append(f"同基名平行兄弟且被选中：{dup_hit}（可能取到空转链）")
    if derived:
        if verdict == "OK":
            verdict = "PARTIAL"
        reasons.append(f"靠推演命名（非直名）：{derived}")
    if zero["fingers"] >= 8:
        verdict = "PARTIAL" if verdict == "OK" else verdict
        reasons.append(f"空权重骨 {zero['n_zero']} 根，其中手指/掌 {zero['fingers']} 根——"
                       f"手指骨在骨架里但没权重，抓握动作做不了")
    pair = {}
    for sem, d in drive.items():
        if sem.endswith("UpperArm") or sem.endswith("UpperLeg"):
            side = "L" if sem.startswith("left") else "R"
            key = sem[4:] if sem.startswith("left") else sem[5:]
            pair.setdefault(key, {})[side] = d.get("verts", 0)
    for k, v in pair.items():
        if v.get("L") and v.get("R"):
            lo, hi = min(v["L"], v["R"]), max(v["L"], v["R"])
            if hi / max(lo, 1) > 2.5:
                reasons.append(f"{k} 左右权重顶点数 {v['L']} : {v['R']}（差 {hi/max(lo,1):.1f} 倍）"
                               f"，疑似单侧权重断链")
                verdict = "PARTIAL" if verdict == "OK" else verdict
    for sem, d in drive.items():
        if d.get("verts", 0) == 0:
            verdict = "BAD"
            reasons.append(f"驱动 {sem}={d.get('bone')}：权重区 0 顶点")
        elif d["med_mm"] < d["thr_mm"]:
            verdict = "BAD"
            reasons.append(f"驱动 {sem}={d.get('bone')}：转 15° 中位位移 {d['med_mm']}mm "
                           f"= 骨长 {d['bone_len_mm']}mm 的 {d['med_frac']:.1%}（门槛 {d['thr_mm']}mm / 8%）")
    r = ratio
    if r.get("ankle_h_frac") is not None and not (0.02 <= r["ankle_h_frac"] <= 0.10):
        reasons.append(f"踝高占比 {r['ankle_h_frac']} 出常（0.02–0.10）")
        verdict = "PARTIAL" if verdict == "OK" else verdict
    # hips_h_frac 只报数不判：身高 H 用骨骼 z 极差算，head 骨 head 在下颌不是头顶，
    # H 被系统性低估 → 占比系统性高估。硬判据只留膝/踝位。

    res_obj = {
        "file": os.path.basename(src), "armature": arm.name,
        "bones": len(arm.data.bones), "mesh": obj.name if obj else None,
        "meshes": [o.name for o in objs], "L4_available": bool(objs),
        "L1": {"hit": len([s for s in CORE if s in res and s not in REQ_EXCLUDE]), "of": 15,
               "hit_rec": len([s for s in CORE if s in res and s in REQ_EXCLUDE]), "of_rec": len(REQ_EXCLUDE),
               "miss": miss, "miss_rec": miss_opt,
               "derived": derived, "dup_bases": {k: v for k, v in dup.items() if len(v) > 1}},
        "L1_resolved": {k: {"bone": v[0], "how": v[1]} for k, v in res.items()},
        "L1_optional": opt_hit,
        "L0": {"roots": roots, "n_roots": len(roots)},
        "L4_zero_weight": zero,
        "L2": struct, "L3": ratio, "L4": drive,
        "verdict": verdict, "reasons": reasons,
    }
    write_json(out_path, res_obj, indent=1)
    print("BONEMAP", verdict, json.dumps({"L1": f"{res_obj['L1']['hit']}/15+{res_obj['L1']['hit_rec']}/{len(REQ_EXCLUDE)}", "L2": len(struct),
                                         "L4": len(drive)}, ensure_ascii=False))
    return 0 if verdict == "OK" else (2 if verdict == "PARTIAL" else 1)


if __name__ == "__main__":
    from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
    raise SystemExit(emit_rc(main()))
