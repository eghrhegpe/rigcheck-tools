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
zs = [(o.matrix_world @ v.co).z for o in bpy.data.objects if o.type == "MESH" for v in o.data.vertices]
H = (max(zs) - min(zs)) if zs else 1.0
long_bones = []
LIMB = ("shoulder", "upper_arm", "forearm", "hand", "thigh", "shin", "foot")
for b in arm.data.bones:
    base = b.name.replace("DEF-", "").split(".")[0]
    if base not in LIMB: continue
    L = (b.tail_local - b.head_local).length
    if H > 0 and L / H > 0.35: long_bones.append((b.name, round(L / H, 2)))
print("A4 bone_span｜身高 %.3f m｜肢体链里超 0.35H 的骨 %d（%s）" % (H, len(long_bones), long_bones[:4]))
if long_bones:
    bad.append("A4 %d 根骨长 >0.35H（%s）" % (len(long_bones), [t[0] for t in long_bones]))

print("VERDICT " + ("FAIL" if bad else "OK"))
for b in bad: print("  FAIL", b)
j = kv("json")
if j: json.dump({"tier": tier, "bad": bad, "verdict": "FAIL" if bad else "OK",
                 "max_influence": mx, "over4": over4, "dqs": dqs}, open(j, "w"), ensure_ascii=False, indent=1)
sys.exit(1 if bad else 0)
