#!/usr/bin/env python
"""long_shell_chain.py — 下垂长壳自动手术（docs/173/174 方法的工具化，2026-12-01 独角兽裙摆验证）

从已 generate 的 Rigify 骨架 + 单网格 blend 里，自动完成：
  1. 找「一端固定、整体下垂」的独立长壳（连通块判据：壳内顶点主导骨被多根下肢/躯干骨分食）
  2. 建 2 级 DEF- 链骨（docs/601 四连坑：DEF- 前缀 + use_deform=True + 父骨挂 DEF-*）
  3. 清壳上全部旧权重 + 按世界 z smoothstep 分层
  4. 逐壳验收：抬相邻骨该壳位移应=0（GLB 侧再验，本脚本只出 .blend）

跑法（blender 5.2 --factory-startup）：
  blender -b --factory-startup -P _rigcheck/long_shell_chain.py -- \
      --blend stageB.blend --out stageC.blend \
      [--zmin 0.25 --zmax 0.85 --min-verts 200 --report report.json]

判据与死路（先读）：
  - 只对「独立壳」成立；焊合壳（跨关节连体）别用，会撕壳根 → docs/176
  - max_mm 对「骨末端刚体摆动」无区分度（脚/手位移大但边长不变），验收成对读 peak+gt_edge
  - **只对「大下垂壳」成立**（2026-12-01 独角兽袖口实测）：30~80v 小飘带壳（z-span<0.12）
    别套本工具——--multi-min 1 放行后 +5,341 超线边（12649→17990），净亏；小壳撕裂
    ≤50mm 量级时直接写 known_limits 更划算。放宽 --min-span/--multi-min 前先算这笔账。
"""
import bpy, sys, json
import numpy as np
from collections import defaultdict
from mathutils import Vector

ARGS = sys.argv[sys.argv.index("--") + 1:]
def kv(k, d=None):
    return ARGS[ARGS.index(k)+1] if k in ARGS else d
BLEND_IN = kv("--blend"); BLEND_OUT = kv("--out")
ZMIN = float(kv("--zmin", "0.25")); ZMAX = float(kv("--zmax", "0.85"))
MINSPAN = float(kv("--min-span", "0.12"))
MIN_V = int(kv("--min-verts", "200")); REPORT = kv("--report")
DROP = kv("--drop", "")  # comma bones to exclude from "hostile" bone set (e.g. foot)

bpy.ops.wm.open_mainfile(filepath=BLEND_IN)
arm = next(o for o in bpy.data.objects if o.type=="ARMATURE" and any("Rig" in o.name or "rig" in o.name for _ in [0]) or o.type=="ARMATURE")
mesh = max((o for o in bpy.data.objects if o.type=="MESH" and not o.name.startswith(("WGT-","VIS-"))),
           key=lambda o: len(o.data.vertices))
me = mesh.data; n = len(me.vertices)
assert all(abs(mesh.matrix_world[i][j] - (1.0 if i==j else 0.0)) < 1e-9 for i in range(4) for j in range(4)), "matrix_world 非 identity（docs/174 坑）"

# ---- 连通壳 ----
parent = list(range(n))
def find(a):
    while parent[a]!=a: parent[a]=parent[parent[a]]; a=parent[a]
    return a
def union(a,b):
    ra,rb=find(a),find(b)
    if ra!=rb: parent[rb]=ra
for e in me.edges: union(e.vertices[0], e.vertices[1])
groups = defaultdict(list)
for i in range(n): groups[find(i)].append(i)

co = np.empty(n*3, dtype=np.float32); me.vertices.foreach_get("co", co); co=co.reshape(n,3)
gnames = [g.name for g in mesh.vertex_groups]
Wg = np.zeros((n, len(gnames)), dtype=np.float32)
for v in me.vertices:
    for g in v.groups: Wg[v.index, g.group] = g.weight
dom = Wg.argmax(1)

# ---- 候选壳：z 区间内、被 >=2 根非裙骨分食（=被最近骨切过）----
hostile_pref = ("DEF-thigh","DEF-shin","DEF-foot","DEF-pelvis","DEF-spine","DEF-breast")
def is_hostile(nm): return nm.startswith(hostile_pref)
cands = []
for root, idxs in groups.items():
    if len(idxs) < MIN_V: continue
    p = co[idxs]; zlo, zhi = p[:,2].min(), p[:,2].max()
    if not (zlo > ZMIN and zhi < ZMAX and zhi-zlo > MINSPAN): continue
    domn = defaultdict(int)
    for i in idxs: domn[gnames[dom[i]]] += 1
    hostiles = {k for k in domn if is_hostile(k)}
    MULTI_MIN = int(kv("--multi-min", "2"))
    if len(hostiles) >= MULTI_MIN:
        cands.append(dict(idxs=sorted(idxs), zlo=float(zlo), zhi=float(zhi),
                          verts=len(idxs), bones=sorted(hostiles)))
print("[long_shell] candidates=%d" % len(cands))

# ---- 手术 ----
bpy.context.view_layer.objects.active = arm
for o in bpy.data.objects: o.select_set(False)
arm.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones
chain_no = 0
info = []
for c in cands:
    chain_no += 1
    zlo, zhi = c["zlo"], c["zhi"]
    n1, n2 = "shell%02d_01" % chain_no, "shell%02d_02" % chain_no
    anchor = eb["DEF-spine"]
    apex, z1, tail = zhi+0.02, zlo+(zhi-zlo)*0.45, zlo-0.05
    b1 = eb.new(n1); b1.head=(0,0,apex); b1.tail=(0,0,z1); b1.use_deform=True; b1.parent=anchor
    b2 = eb.new(n2); b2.head=(0,0,z1); b2.tail=(0,0,tail); b2.use_deform=True; b2.parent=b1; b2.use_connect=True
    c["bones"] = [n1, n2]
    info.append(c)
bpy.ops.object.mode_set(mode="OBJECT")

for ci, c in enumerate(info, 1):
    n1, n2 = c["bones"]
    g1 = mesh.vertex_groups.get(n1) or mesh.vertex_groups.new(name=n1)
    g2 = mesh.vertex_groups.get(n2) or mesh.vertex_groups.new(name=n2)
    zlo, zhi = c["zlo"], c["zhi"]
    zB = zhi-(zhi-zlo)*0.2; zC = zlo+(zhi-zlo)*0.45; zD = zlo+0.02
    def sstep(a,b,z):
        t = max(0.0, min(1.0, (z-a)/(b-a)))
        return t*t*(3-2*t)
    for i in c["idxs"]:
        v = me.vertices[i]; z = v.co.z
        for g in list(v.groups):
            try: mesh.vertex_groups[g.group].remove([i])
            except Exception: pass
        w2 = sstep(zC+0.02, zD, z); w1 = 1.0-w2
        if w1>1e-4: g1.add([i], w1, "REPLACE")
        if w2>1e-4: g2.add([i], w2, "REPLACE")
    print("[chain %02d] verts=%d z=%.3f..%.3f bones=%s" % (ci, c["verts"], zlo, zhi, n1+","+n2))

bpy.ops.wm.save_as_mainfile(filepath=BLEND_OUT)
print("[saved]", BLEND_OUT)
if REPORT:
    json.dump(dict(blend=BLEND_OUT, chains=info), open(REPORT,"w",encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("[report]", REPORT)
