# -*- coding: utf-8 -*-
"""tools/glb/export_assert.py — 导出前断言：glTF 只带 LBS + JOINTS_0/WEIGHTS_0(VEC4)，所以「视口好看」不等于「引擎达标」。

    blender -b x.blend -P _rigcheck/export_assert.py -- --blend x.blend --tier mobile|pc|vrchat

三条断言（对应 glTF 2.0 §3.7.3 与 4-influence 截断）：
  A1 influence_count：每顶点有效影响（权重>1%）≤4（mobile 档目标 ≤2）
  A2 volume_off：不得开 Preserve Volume（双四元数不进 glTF，导出后塌陷原样复现）
  A3 rigid_hand：手部件必须 100% 单骨；袖口过渡带（y 0.32–0.385）不跨超过 2 根骨
退出码：0 OK / 1 FAIL
"""
# path bootstrap: repo root + script dir (moved into tools/glb)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import bpy, sys, json
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import write_json, SUSPECT_BONE_SHARE  # noqa: E402
from infrastructure.registry import limits as LIM  # noqa: E402
argv = _argv()
def kv(k, d=None): return argv[argv.index("--" + k) + 1] if ("--" + k) in argv else d

tier = kv("tier", "pc"); INFLUENCE_LIM = 2 if tier in ("mobile",) else 4
WAIVER = [x for x in (kv("waiver", "") or "").split(",") if x]
REASON = kv("reason", ""); TRIGGER = kv("trigger", "")
# 取「真正在形变的那副骨架」：绑了 Armature 修改器的那副。资产里可能同时躺着
# rigify metarig（控制骨）和 Refit_Rig（形变骨），按第 0 个取会对着不形变的骨架做断言。
_mod_arms = [m.object for o in bpy.data.objects if o.type == "MESH"
             for m in o.modifiers if m.type == "ARMATURE" and m.object]
if _mod_arms:
    arm = max(set(_mod_arms), key=_mod_arms.count)
else:
    arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]

bad = []
# A2 体积保持
dqs = [o.name for o in bpy.data.objects for m in getattr(o, "modifiers", [])
       if m.type == "ARMATURE" and getattr(m, "use_deform_preserve_volume", False)]
print("A2 volume_off｜PreserveVolume 开启件 %d" % len(dqs))
if dqs: bad.append("A2 %d 件开了 PreserveVolume（%s）" % (len(dqs), dqs[:3]))

# A1 影响数
mx = 0; over4 = 0; over2 = 0; tv = 0
for o in bpy.data.objects:
    if o.type != "MESH": continue
    for v in o.data.vertices:
        n = sum(1 for g in v.groups if g.weight > 0.01)
        mx = max(mx, n); tv += 1
        if n > 4: over4 += 1
        if n > 2: over2 += 1
print("A1 influence_count｜顶点 %d｜最大影响 %d｜>4 的 %d｜>2 的 %d（tier=%s 上限 %d）" % (tv, mx, over4, over2, tier, INFLUENCE_LIM))
if over4: bad.append("A1 %d 顶点影响 >4" % over4)
elif tier == "mobile" and over2: print("   NOTE mobile 档 %d 顶点 >2 影响" % over2)

# A3 手部件刚性 + 袖口过渡带
hand_ok, cuff_bad = 0, []
for side in ("L", "R"):
    for o in bpy.data.objects:
        if o.type != "MESH" or not o.name.startswith("arm_" + side): continue
        V = [v.co[:] for v in o.data.vertices]
        ymax = max(abs(c[1]) for c in V); ymin = min(abs(c[1]) for c in V)
        if ymin > 0.39:  # 纯手部件
            nb = [sum(1 for g in v.groups if g.weight > 0.01) for v in o.data.vertices]
            pure = sum(1 for v in o.data.vertices
                       for g in v.groups if g.weight > 0.99 and o.vertex_groups[g.group].name.startswith("DEF-hand"))
            print("A3 rigid_hand｜%s v=%d 最大影响 %d 单骨满权顶点 %d" % (o.name, len(V), max(nb), pure))
            if max(nb) > 1 or pure < len(V): bad.append("A3 %s 手部非单骨刚性" % o.name)
        else:
            band = [v for v, c in zip(o.data.vertices, V) if 0.32 <= abs(c[1]) < 0.385]
            badv = [v for v in band if sum(1 for g in v.groups if g.weight > 0.01) > 2]
            if badv: cuff_bad.append("%s:%d" % (o.name, len(badv)))
if cuff_bad: print("A3 cuff_band｜跨 >2 骨的袖口顶点：%s" % ", ".join(cuff_bad)); bad.append("A3 袖口过渡带跨骨过多")
else: print("A3 cuff_band｜袖口过渡带（y 0.32–0.385）无 >2 骨顶点")

# A4 骨长比例：单根骨超过 0.35H 视为与网格比例失配（G5 只在 bindgate 里 WARN，这里升级成硬断言）
# H 前置校验：全件 bbox（与 bindgate G5「身高」同口径），不许用单件 dimensions
zs = [(o.matrix_world @ v.co).z for o in bpy.data.objects if o.type == "MESH" for v in o.data.vertices]
H = (max(zs) - min(zs)) if zs else 0.0
print("A0 height｜H=%.3f m（来源 global_bbox/all_meshes，n=%d 点）" % (H, len(zs)))
if LIM.over("export_assert", "height_min", H) or LIM.over("export_assert", "height_max", H):
    print("VERDICT FAIL"); print("  FAIL A0 身高 %.3f 异常：bbox 可能漏件或单位不对，A4 会连坐误报" % H); sys.exit(1)
long_bones = []
# 肢体链白名单（显式配置，别散在代码里）：只查这些基名，pelvis/breast 等区域骨不查
LIMB = tuple(x for x in (kv("limb-chain") or "shoulder,upper_arm,upper_arm.001,forearm,forearm.001,hand,thigh,thigh.001,shin,shin.001,foot,toe").split(",") if x)
for b in arm.data.bones:
    base = b.name.replace("DEF-", "").split(".")[0]
    if base not in LIMB: continue
    L = (b.tail_local - b.head_local).length
    if H > 0 and L / H > SUSPECT_BONE_SHARE: long_bones.append((b.name, round(L / H, 2)))
print("A4 bone_span｜身高 %.3f m｜肢体链里超 0.35H 的骨 %d（%s）" % (H, len(long_bones), long_bones[:4]))
if long_bones:
    bad.append("A4 %d 根骨长 >0.35H（%s）" % (len(long_bones), [t[0] for t in long_bones]))

# A5 树性：骨架必须是单根连通树。glb_gate/bindgate 只看权重分布与边长，看不见「谁该跟谁一起动」；
# 根骨 >1 时，引擎里转躯干不会带手臂（实测 spine.006 Z30° 手臂仅动 10mm）。
# 只数「形变骨」的根：rigify 那类资产里还有 MCH/ORG/root 等控制骨，它们多根是设计如此。
# 判据用「形变骨的最顶层祖先」归并：非形变骨（rigify 的 ORG/MCH/root）只当连接件。
# 形变骨集中在 1 个顶层祖先 = 一棵树；分散在多个顶层祖先 = 引擎里各动各的。
def _top(b):
    p = b
    while p.parent is not None: p = p.parent
    return p.name
roots = sorted({_top(b) for b in arm.data.bones if b.use_deform})
_all_roots = [b.name for b in arm.data.bones if b.parent is None]
print("A5 skeleton_tree｜骨 %d（形变 %d）｜形变根 %d（%s）｜全骨根 %d"
      % (len(arm.data.bones), sum(1 for b in arm.data.bones if b.use_deform),
         len(roots), roots[:4], len(_all_roots)))
if len(roots) > 1: bad.append("A5 根骨 %d 条（%s）" % (len(roots), roots[:4]))

# A6 传导：驱动骨转 30°，目标件质心必须真的动。这是「骨架拓扑对不对」的行为侧证据。
# 先清 action / mute NLA，否则姿态被动画覆盖，读数全是同一帧。
if arm.animation_data:
    arm.animation_data.action = None
    for t in arm.animation_data.nla_tracks: t.mute = True
import mathutils
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
# skirt 不进 still：腰头布本来就该跟下段脊柱，跟着动不是串扰
# 两种判据：move=必须跟着动（≥0.02H）；still=必须不动（≤0.01H，抓「转脊柱把腿带走」这类串扰）
# 目标用语义名（arm/head/foot/hair/skirt）：优先按件名前缀聚合；单件资产回落到「按主导骨族取点子集」。
TRANS = [("DEF-spine.001", "move", ("arm", "head"), 0.02),
         ("DEF-spine.003", "move", ("arm", "head"), 0.02),
         ("DEF-spine.006", "move", ("arm",), 0.02),
         ("DEF-hips", "move", ("foot", "arm", "hair"), 0.02),
         ("DEF-thigh.L", "move", ("foot",), 0.02),
         ("DEF-spine.003", "still", ("foot",), 0.01),
         ("DEF-thigh.L", "still", ("head", "arm"), 0.01)]
dg = bpy.context.evaluated_depsgraph_get()
FAM_OBJ = {"arm": ("arm_",), "head": ("head_",), "foot": ("foot_",),
           "hair": ("hair_",), "skirt": ("skirt_", "cloth_")}
FAM_BONE = {"arm": ("upper_arm", "forearm", "hand", "shoulder"),
            "head": ("head", "neck", "spine.006"),
            "foot": ("foot", "toe", "heel"),
            "hair": ("hair",),
            "skirt": ("pelvis", "thigh", "skirt")}

def centroid(name):
    e = bpy.context.evaluated_depsgraph_get(); e.update()
    o = bpy.data.objects[name].evaluated_get(e); me = o.to_mesh()
    c = mathutils.Vector((0, 0, 0))
    for v in me.vertices: c += o.matrix_world @ v.co
    c /= max(1, len(me.vertices)); o.to_mesh_clear(); return c

def centroid_sem(sem):
    """语义件质心：件名优先；单件时按「顶点主导骨落在该族」筛点子集。返回 (质心, 来源描述)。"""
    objs = [o for o in bpy.data.objects if o.type == "MESH"
            and o.name.startswith(FAM_OBJ[sem])]
    if objs:
        e = bpy.context.evaluated_depsgraph_get(); e.update()
        parts = []; c = mathutils.Vector((0, 0, 0)); n = 0
        for o in objs:
            ev = o.evaluated_get(e); me = ev.to_mesh()
            pc = mathutils.Vector((0, 0, 0))
            for v in me.vertices: pc += ev.matrix_world @ v.co
            pc /= max(1, len(me.vertices)); parts.append(pc)
            for v in me.vertices: c += ev.matrix_world @ v.co; n += 1
            ev.to_mesh_clear()
        return c / max(1, n), "%s(%d 件)" % (sem, len(objs)), parts
    keys = FAM_BONE[sem]; c = mathutils.Vector((0, 0, 0)); n = 0
    e = bpy.context.evaluated_depsgraph_get(); e.update()
    for o in bpy.data.objects:
        if o.type != "MESH": continue
        gi = {g.index: g.name.replace("DEF-", "") for g in o.vertex_groups}
        ev = o.evaluated_get(e); me = ev.to_mesh()
        for i, v in enumerate(o.data.vertices):
            dom = max(v.groups, key=lambda g: g.weight, default=None)
            if dom is None or i >= len(me.vertices): continue
            full = gi.get(dom.group, ""); base = full.rsplit(".", 1)[0]
            if full in keys or base in keys or base.startswith(tuple(keys)):
                c += ev.matrix_world @ me.vertices[i].co; n += 1
        ev.to_mesh_clear()
    if n == 0: return None, "%s(无顶点)" % sem, []
    return c / n, "%s(骨族 %d 点)" % (sem, n), []

def reset_pose():
    for pb in arm.pose.bones:
        pb.rotation_mode = "XYZ"; pb.rotation_euler = (0, 0, 0)
        pb.location = (0, 0, 0); pb.scale = (1, 1, 1)
tr_bad = []
def find_bone(name):
    if name in arm.pose.bones: return name
    base = name.replace("DEF-", "")
    for b in arm.pose.bones:
        if b.name == base or b.name.endswith("." + base): return b.name
    if base == "hips":  # 单根骨架用根骨代替 hips
        roots_ = [b.name for b in arm.data.bones if b.parent is None]
        if len(roots_) == 1: return roots_[0]
    return None
a6_ran = 0
for drv, kind, sems, ratio in TRANS:
    rb = find_bone(drv)
    if rb is None:
        print("A6 transfer｜缺骨 %s，跳过（断言未覆盖这一条）" % drv); continue
    drv = rb
    reset_pose(); dg.update()
    rest = {s: centroid_sem(s) for s in sems}
    if any(v[0] is None for v in rest.values()):
        print("A6 transfer｜%s 目标族无顶点（%s），跳过" % (drv, sems)); continue
    arm.pose.bones[drv].rotation_mode = "XYZ"
    arm.pose.bones[drv].rotation_euler = (0, 0, 0.524)  # Z 30°
    dg.update()
    a6_ran += 1
    need = ratio * H
    def delta(sem):
        now_c, _, now_parts = centroid_sem(sem)
        old_c, _, old_parts = rest[sem]
        if now_parts and old_parts:
            return max((a - b).length for a, b in zip(now_parts, old_parts))
        return (now_c - old_c).length
    moved = {s: delta(s) for s in sems}
    src = ", ".join(rest[s][1] for s in sems)
    txt = " ".join("%s=%.0f" % (s, moved[s] * 1000) for s in sems)
    print("A6 transfer｜%s %s｜%s Z30° → %s（阈 %s %.0fmm｜%s）"
          % (drv, kind, drv, txt, "≥" if kind == "move" else "≤", need * 1000, src))
    for s in sems:
        if kind == "move" and moved[s] < need:
            tr_bad.append("%s→%s %.0fmm（应 ≥%.0f）" % (drv, s, moved[s] * 1000, need * 1000))
        if kind == "still" and moved[s] > need:
            tr_bad.append("%s→%s %.0fmm（应 ≤%.0f）" % (drv, s, moved[s] * 1000, need * 1000))
    reset_pose()
if a6_ran == 0: print("A6 transfer｜一条都没跑到：配置与本骨架不匹配（不可当通过）")
if tr_bad: bad.append("A6 传导异常（%s）" % "; ".join(tr_bad))

waived = [b for b in bad if any(b.split()[0] == w for w in WAIVER)]
hard = [b for b in bad if b not in waived]
for b in waived:
    print("  WAIVED", b)
if WAIVER and REASON: print("WAIVER｜scope=%s｜reason=%s｜trigger=%s" % (",".join(WAIVER), REASON, TRIGGER))
print("VERDICT " + ("FAIL" if hard else "OK"))
for b in hard: print("  FAIL", b)
j = kv("json")
if j: write_json(j, {'tier': tier, 'bad': bad, 'verdict': 'FAIL' if bad else 'OK', 'max_influence': mx, 'over4': over4, 'dqs': dqs, 'height': round(H, 3), 'waived': waived, 'waiver_reason': REASON, 'waiver_trigger': TRIGGER}, indent=1)
sys.exit(1 if hard else 0)
