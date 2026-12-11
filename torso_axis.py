"""torso_axis.py — 补躯干轴（hips/spine/neck）并把裙/领/腿按 z 分带绑上

现状（hair_w2.blend）：只有 chest + 两臂 + Head + 发链，hips/spine/neck 不存在，
衣裙（part 4）下摆、裙摆荷叶边（part 7）、腰饰（43/44/45/65/66/68/69/70）、腿（1/2）全无权重。
本脚本：

1. 建 `DEF-hips`(0.44–0.55H) `DEF-spine`(0.55–0.64H) `DEF-neck`(0.72–0.78H)，并把
   chest 挂到 spine、spine 挂到 hips、neck 挂到 chest、Head 挂到 neck、clavicle/upper_arm 挂到 chest。
2. 衣裙类部件按 z 分带：<0.50 hips / 0.50–0.58 hips→spine / 0.58–0.65 spine / 0.65–0.72 spine→chest；
   只在"原本无权重"的顶点上写，已有的肩带 chest 权重不动。
3. 部件内 6 次拉普拉斯平滑（允许组 = 四根轴骨 + chest），消掉分带接缝。
4. 腿（part 1/2）暂时刚性绑 hips —— 只为让本轮的"裙 vs 腿"测试有参照，腿骨另做。

用法:
  blender -b --factory-startup <src.blend> -P torso_axis.py -- <dst.blend>
"""
import os as _o
sys.path.insert(0, _o.path.dirname(_o.path.abspath(__file__)))  # blender 的 sys.path 不含脚本目录

import bpy
from core.geom import smoothstep as _ss  # 唯一实现（core/geom.py）
import sys
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
dst = argv[0]

rig = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
mesh = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
me = mesh.data
Mw = mesh.matrix_world
V = np.array([[*(Mw @ v.co)][:3] for v in me.vertices], dtype=np.float64)
n = len(V)
H = float(V[:, 2].max() - V[:, 2].min())
lo = float(V[:, 2].min())

part = None
for a in me.attributes:
    if a.name.startswith("part"):
        pa = a.data
        part = np.array([pa[i].value for i in range(len(V))])
        break

GARMENT = {4, 7, 43, 44, 45, 65, 66, 68, 69, 70}
LEGS = {1, 2}
CENTER = (0.0, 0.0)

# ① 骨
BONES = {
    "DEF-hips": (0.44, 0.55),
    "DEF-spine": (0.55, 0.64),
    "DEF-neck": (0.72, 0.78),
}
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
eb = rig.data.edit_bones
for nm, (z0, z1) in BONES.items():
    if nm in eb:
        eb.remove(eb[nm])
    b = eb.new(nm)
    b.head = (CENTER[0], CENTER[1], lo + z0 * H)
    b.tail = (CENTER[0], CENTER[1], lo + z1 * H)
    b.use_deform = True

def parent(child, par, connect=False):
    if child in eb and par in eb:
        eb[child].parent = eb[par]
        eb[child].use_connect = connect

parent("DEF-spine", "DEF-hips", True)
parent("DEF-chest", "DEF-spine", True)
parent("DEF-neck", "DEF-chest", True)
parent("Head", "DEF-neck", False)
for s in (".L", ".R"):
    parent("DEF-clavicle" + s, "DEF-chest", False)
    parent("DEF-upper_arm" + s, "DEF-clavicle" + s, False)
legend = [(b.name, b.parent.name if b.parent else None) for b in rig.data.edit_bones]
bpy.ops.object.mode_set(mode="OBJECT")
print("TA bones", [x for x in legend if x[0] in ("DEF-hips", "DEF-spine", "DEF-chest",
                                                "DEF-neck", "Head", "DEF-clavicle.L")])

# ② z 分带权重（只写原本无权重的顶点）
for nm in list(BONES) + ["DEF-chest"]:
    if nm not in mesh.vertex_groups:
        mesh.vertex_groups.new(name=nm)
GI = {g.name: g.index for g in mesh.vertex_groups}




def band(z):
    """z 用 0–1 的归一化高度。必须是 C1 连续的斜坡：
    分段线性的断点（0.50/0.58/0.65）会在裙褶处留下 0.17 权重/0.5mm 的台阶，
    弯腰 15° 时撕 13×（实测）。改成两段 smoothstep 叠乘。"""
    # 渐变必须只落在腰（0.58–0.66）的平滑段：裙子在 0.44–0.52 是硬褶，
    # 把梯度铺到褶上会在褶线两侧给出不同权重，弯腰就撕（实测 13×→8.3×）。
    s = _ss((z - 0.58) / 0.08)      # hips → spine，0.58–0.66
    u = _ss((z - 0.66) / 0.06)      # spine → chest，0.66–0.72
    return {"DEF-hips": (1 - s), "DEF-spine": s * (1 - u), "DEF-chest": s * u}


fixed = 0
for v in me.vertices:
    i = v.index
    if part is None or int(part[i]) not in GARMENT:
        continue
    if sum(g.weight for g in v.groups) > 0.01:
        continue
    zn = (V[i, 2] - lo) / H
    for nm, w in band(zn).items():
        mesh.vertex_groups[GI[nm]].add([i], w, "REPLACE")
    fixed += 1
bpy.context.view_layer.update()
print("TA garment_filled", fixed)

# ③ 部件内平滑（把 z 分带之间、以及和已有肩带 chest 之间的 1 环跳变抹掉）
NB = [[] for _ in range(n)]
for e in me.edges:
    a, b = e.vertices
    NB[a].append(b)
    NB[b].append(a)
allow = {GI[nm] for nm in ("DEF-hips", "DEF-spine", "DEF-chest", "DEF-neck")}
wmap = [{g.group: g.weight for g in v.groups if g.weight > 1e-4} for v in me.vertices]
for pid in GARMENT | LEGS:
    idxs = [i for i in range(n) if part is not None and int(part[i]) == pid]
    if not idxs:
        continue
    bs = set(idxs)
    for _ in range(6):
        new = {}
        for i in idxs:
            acc = {}
            cnt = 0
            for j in NB[i]:
                if j not in bs:
                    continue
                for gr, w in wmap[j].items():
                    if gr in allow:
                        acc[gr] = acc.get(gr, 0.0) + w
                cnt += 1
            if not cnt:
                continue
            cur = {gr: w for gr, w in wmap[i].items() if gr in allow}
            if not cur:
                continue
            merged = {}
            for gr in set(acc) | set(cur):
                merged[gr] = 0.5 * cur.get(gr, 0.0) + 0.5 * acc.get(gr, 0.0) / cnt
            t = sum(merged.values()) or 1.0
            new[i] = {gr: w / t for gr, w in merged.items() if w > 1e-4}
        for i, w in new.items():
            wmap[i] = w
    for i in idxs:
        if not wmap[i]:
            continue
        for gg in list(me.vertices[i].groups):
            mesh.vertex_groups[gg.group].remove([i])
        for gr, ww in wmap[i].items():
            mesh.vertex_groups[gr].add([i], ww, "REPLACE")
print("TA smoothed")

# ④ 腿刚性绑 hips（临时，腿骨下一轮做）
leg_fixed = 0
for v in me.vertices:
    i = v.index
    if part is None or int(part[i]) not in LEGS:
        continue
    if sum(g.weight for g in v.groups) > 0.01:
        continue
    mesh.vertex_groups[GI["DEF-hips"]].add([i], 1.0, "REPLACE")
    leg_fixed += 1
bpy.context.view_layer.update()
print("TA legs_rigid_to_hips", leg_fixed)

tot = np.zeros(n)
W = {}
for nm in ("DEF-hips", "DEF-spine", "DEF-chest", "DEF-neck", "Head"):
    w = np.zeros(n)
    if nm in GI:
        k = GI[nm]
        for v in me.vertices:
            for g in v.groups:
                if g.group == k:
                    w[v.index] = g.weight
    W[nm] = w
    if nm != "Head":
        tot += w
print("TA weight_sums", {k: round(float(v.sum()), 1) for k, v in W.items()})
print("TA verts_any", int((np.array([sum(g.weight for g in v.groups) for v in me.vertices]) > 0.01).sum()))

bpy.ops.wm.save_as_mainfile(filepath=dst)
print("TA SAVED", dst)
