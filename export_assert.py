# -*- coding: utf-8 -*-
"""export_assert.py — 导出前断言：glTF 只带 LBS + JOINTS_0/WEIGHTS_0(VEC4)，所以「视口好看」不等于「引擎达标」。

    blender -b x.blend -P _rigcheck/export_assert.py -- --blend x.blend --tier mobile|pc|vrchat

三条断言（对应 glTF 2.0 §3.7.3 与 4-influence 截断）：
  A1 influence_count：每顶点有效影响（权重>1%）≤4（mobile 档目标 ≤2）
  A2 volume_off：不得开 Preserve Volume（双四元数不进 glTF，导出后塌陷原样复现）
  A3 rigid_hand：手部件必须 100% 单骨；袖口过渡带（y 0.32–0.385）不跨超过 2 根骨
退出码：0 OK / 1 FAIL
"""
import bpy, sys, json
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def kv(k, d=None): return argv[argv.index("--" + k) + 1] if ("--" + k) in argv else d

tier = kv("tier", "pc"); LIM = 2 if tier in ("mobile",) else 4
WAIVER = [x for x in (kv("waiver", "") or "").split(",") if x]
REASON = kv("reason", ""); TRIGGER = kv("trigger", "")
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
print("A1 influence_count｜顶点 %d｜最大影响 %d｜>4 的 %d｜>2 的 %d（tier=%s 上限 %d）" % (tv, mx, over4, over2, tier, LIM))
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
if not (0.5 <= H <= 3.0):
    print("VERDICT FAIL"); print("  FAIL A0 身高 %.3f 异常：bbox 可能漏件或单位不对，A4 会连坐误报" % H); sys.exit(1)
long_bones = []
# 肢体链白名单（显式配置，别散在代码里）：只查这些基名，pelvis/breast 等区域骨不查
LIMB = tuple(x for x in (kv("limb-chain") or "shoulder,upper_arm,upper_arm.001,forearm,forearm.001,hand,thigh,thigh.001,shin,shin.001,foot,toe").split(",") if x)
for b in arm.data.bones:
    base = b.name.replace("DEF-", "").split(".")[0]
    if base not in LIMB: continue
    L = (b.tail_local - b.head_local).length
    if H > 0 and L / H > 0.35: long_bones.append((b.name, round(L / H, 2)))
print("A4 bone_span｜身高 %.3f m｜肢体链里超 0.35H 的骨 %d（%s）" % (H, len(long_bones), long_bones[:4]))
if long_bones:
    bad.append("A4 %d 根骨长 >0.35H（%s）" % (len(long_bones), [t[0] for t in long_bones]))

# A5 树性：骨架必须是单根连通树。glb_gate/bindgate 只看权重分布与边长，看不见「谁该跟谁一起动」；
# 根骨 >1 时，引擎里转躯干不会带手臂（实测 spine.006 Z30° 手臂仅动 10mm）。
roots = [b.name for b in arm.data.bones if b.parent is None]
print("A5 skeleton_tree｜骨 %d｜根骨 %d（%s）" % (len(arm.data.bones), len(roots), roots[:4]))
if len(roots) > 1: bad.append("A5 根骨 %d 条（%s）" % (len(roots), roots[:4]))

# A6 传导：驱动骨转 30°，目标件质心必须真的动。这是「骨架拓扑对不对」的行为侧证据。
# 先清 action / mute NLA，否则姿态被动画覆盖，读数全是同一帧。
if arm.animation_data:
    arm.animation_data.action = None
    for t in arm.animation_data.nla_tracks: t.mute = True
import mathutils
# 两种判据：move=必须跟着动（≥0.02H）；still=必须不动（≤0.01H，抓「转脊柱把腿带走」这类串扰）
TRANS = [("DEF-spine.001", "move", ("arm_L_02", "head_01"), 0.02),
         ("DEF-spine.003", "move", ("arm_L_02", "head_01"), 0.02),
         ("DEF-spine.006", "move", ("arm_L_02",), 0.02),
         ("DEF-hips", "move", ("foot_L_01", "arm_L_02", "hair_long_R_01"), 0.02),
         ("DEF-thigh.L", "move", ("foot_L_01",), 0.02),
         ("DEF-spine.003", "still", ("foot_L_01", "skirt_01"), 0.01),
         ("DEF-thigh.L", "still", ("head_01", "arm_L_02"), 0.01)]
dg = bpy.context.evaluated_depsgraph_get()
def centroid(name):
    e = bpy.context.evaluated_depsgraph_get(); e.update()
    o = bpy.data.objects[name].evaluated_get(e); me = o.to_mesh()
    c = mathutils.Vector((0, 0, 0))
    for v in me.vertices: c += o.matrix_world @ v.co
    c /= max(1, len(me.vertices)); o.to_mesh_clear(); return c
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
for drv, kind, tgts, ratio in TRANS:
    rb = find_bone(drv)
    if rb is None:
        print("A6 transfer｜缺骨 %s，跳过" % drv); continue
    drv = rb
    tgts = tuple(t for t in tgts if t in bpy.data.objects)
    if not tgts:
        print("A6 transfer｜%s 目标件不存在（单件资产不适用），跳过" % drv); continue
    reset_pose(); dg.update()
    rest = {n: centroid(n) for n in tgts}
    arm.pose.bones[drv].rotation_mode = "XYZ"
    arm.pose.bones[drv].rotation_euler = (0, 0, 0.524)  # Z 30°
    dg.update()
    moved = {n: (centroid(n) - rest[n]).length for n in tgts}
    need = ratio * H
    txt = " ".join("%s=%.0f" % (n, moved[n] * 1000) for n in tgts)
    print("A6 transfer｜%s %s｜%s Z30° → %s（阈 %s %.0fmm）"
          % (drv, kind, drv, txt, "≥" if kind == "move" else "≤", need * 1000))
    for n in tgts:
        if kind == "move" and moved[n] < need:
            tr_bad.append("%s→%s %.0fmm（应 ≥%.0f）" % (drv, n, moved[n] * 1000, need * 1000))
        if kind == "still" and moved[n] > need:
            tr_bad.append("%s→%s %.0fmm（应 ≤%.0f）" % (drv, n, moved[n] * 1000, need * 1000))
    reset_pose()
if tr_bad: bad.append("A6 传导异常（%s）" % "; ".join(tr_bad))

waived = [b for b in bad if any(b.split()[0] == w for w in WAIVER)]
hard = [b for b in bad if b not in waived]
for b in waived:
    print("  WAIVED", b)
if WAIVER and REASON: print("WAIVER｜scope=%s｜reason=%s｜trigger=%s" % (",".join(WAIVER), REASON, TRIGGER))
print("VERDICT " + ("FAIL" if hard else "OK"))
for b in hard: print("  FAIL", b)
j = kv("json")
if j: json.dump({"tier": tier, "bad": bad, "verdict": "FAIL" if bad else "OK",
                 "max_influence": mx, "over4": over4, "dqs": dqs, "height": round(H, 3),
                 "waived": waived, "waiver_reason": REASON, "waiver_trigger": TRIGGER}, open(j, "w"), ensure_ascii=False, indent=1)
sys.exit(1 if hard else 0)
