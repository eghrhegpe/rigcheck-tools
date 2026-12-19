#!/usr/bin/env python
"""tools/geometry/long_shell_chain.py — 下垂长壳自动手术（docs/173/174 方法的工具化，2026-12-01 独角兽裙摆验证）

从已 generate 的 Rigify 骨架 + 单网格 blend 里，自动完成：
  1. 找「一端固定、整体下垂」的独立长壳（连通块判据：壳内顶点主导骨被多根下肢/躯干骨分食）
  2. 建 2 级 DEF- 链骨（docs/601 四连坑：DEF- 前缀 + use_deform=True + 父骨挂 DEF-*）
  3. 清壳上全部旧权重 + 按世界 z smoothstep 分层
  4. 逐壳验收：抬相邻骨该壳位移应=0（GLB 侧再验，本脚本只出 .blend）

跑法（blender 5.2 --factory-startup）：
  blender -b --factory-startup -P _rigcheck/long_shell_chain.py -- \
      --blend stageB.blend --out stageC.blend \
      [--zmin 0.25 --zmax 0.85 --min-verts 200 --report report.json]
      [--anchor DEF-spine.006] [--prefix DEF-shell] [--scan-all]

--anchor 挂点（2026-12-02 忍者服 v4 实测后加）：默认 DEF-spine（=胸/腰根部）。
  长发/马尾的链骨应挂**头骨** DEF-spine.006，否则转头时头发跟着躯干转、
  肩一动就带走。改挂点只改驱动源，不改 rest 形态（docs/174 §三）。
--prefix 骨名前缀：默认 DEF-shell。**必须是 DEF-**——rig_fixup.py 的补权与
  空骨清理按 DEF- 前缀筛骨（rig_fixup.py:42），无前缀骨会被漏掉。
--list-candidates 发现模式（2026-12-02 忍者服 v4 实测后加）：**只列候选不手术**，
  忽略 z 窗口把全部独立壳按「被≥2 根 hostile 骨分食」列出来。
  为什么不做成"自动全选"：实测该判据对腿（4843v，z=0.01..0.61）和
  躯干（6433v，z=0.26..0.96）同样命中——它们**本来就该**被 spine/breast 主导，
  对它们做链骨手术 = 把腿拆成链条，比不做更糟。**z 窗口是用来排除这类
  "本就该属于该骨的大壳"的，不能靠自动启发式替代人判。**
  正确用法：先 --list-candidates 看全表 → 挑出真长壳的 z 带 → 用
  --zmin/--zmax 精确圈定再跑。

判据与死路（先读）：
  - 只对「独立壳」成立；焊合壳（跨关节连体）别用，会撕壳根 → docs/176
  - max_mm 对「骨末端刚体摆动」无区分度（脚/手位移大但边长不变），验收成对读 peak+gt_edge
  - **只对「大下垂壳」成立**（2026-12-01 独角兽袖口实测）：30~80v 小飘带壳（z-span<0.12）
    别套本工具——--multi-min 1 放行后 +5,341 超线边（12649→17990），净亏；小壳撕裂
    ≤50mm 量级时直接写 known_limits 更划算。放宽 --min-span/--multi-min 前先算这笔账。
"""
# path bootstrap: repo root + script dir (moved into tools/geometry)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from core import topo
from core.mesh_scan import mesh_edges  # noqa: E402
from core.weight import ensure_group  # noqa: E402
import bpy, sys, json
import numpy as np
from rigcheck_util import write_json  # noqa: E402
from collections import defaultdict
from mathutils import Vector
from core.scene_boot import pick_largest_armature  # noqa: E402

ARGS = _argv()
def kv(k, d=None):
    return ARGS[ARGS.index(k)+1] if k in ARGS else d
BLEND_IN = kv("--blend"); BLEND_OUT = kv("--out")
ZMIN = float(kv("--zmin", "0.25")); ZMAX = float(kv("--zmax", "0.85"))
MINSPAN = float(kv("--min-span", "0.12"))
MIN_V = int(kv("--min-verts", "200")); REPORT = kv("--report")
DROP = kv("--drop", "")  # comma bones to exclude from "hostile" bone set (e.g. foot)
ANCHOR = kv("--anchor", "DEF-spine")   # 链骨挂点；长发挂头骨 DEF-spine.006
PREFIX = kv("--prefix", "DEF-shell")   # 骨名前缀；必须 DEF-（rig_fixup 只认 DEF-）
LIST_ONLY = "--list-candidates" in ARGS   # 发现模式：只列候选不手术
IGNORE_Z = LIST_ONLY                       # 发现模式忽略 z 窗口

bpy.ops.wm.open_mainfile(filepath=BLEND_IN)
mesh = max((o for o in bpy.data.objects if o.type=="MESH" and not o.name.startswith(("WGT-","VIS-"))),
           key=lambda o: len(o.data.vertices))
# 骨架认网格的 ARMATURE 修改器引用，不认对象列表第一个——stageB blend 里
# metarig 与生成件并存（tripo_stageb 不删 metarig），旧写法 next() 恒取第一个
# 会选中 metarig，建 DEF- 骨时 KeyError（2026-12-02 忍者服 v4 实测）
_ref = next((m.object for m in mesh.modifiers if m.type == "ARMATURE" and m.object), None)
if _ref is not None:
    arm = _ref
else:
    arm = pick_largest_armature()
print("[long_shell] arm=%s mesh=%s" % (arm.name, mesh.name))
me = mesh.data; n = len(me.vertices)
assert all(abs(mesh.matrix_world[i][j] - (1.0 if i==j else 0.0)) < 1e-9 for i in range(4) for j in range(4)), "matrix_world 非 identity（docs/174 坑）"

# ---- 连通壳 ----
uf = topo.UnionFind(n)
for a, b in mesh_edges(me): uf.union(int(a), int(b))
groups = defaultdict(list)
for i in range(n): groups[uf.find(i)].append(i)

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
    # 发现模式忽略 z 窗口；手术模式仍受 z 窗口约束（排除"本就该属于该骨的大壳"）
    if not IGNORE_Z and not (zlo > ZMIN and zhi < ZMAX): continue
    if zhi-zlo <= MINSPAN: continue
    domn = defaultdict(int)
    for i in idxs: domn[gnames[dom[i]]] += 1
    hostiles = {k for k in domn if is_hostile(k)}
    MULTI_MIN = int(kv("--multi-min", "2"))
    if len(hostiles) >= MULTI_MIN:
        cands.append(dict(idxs=sorted(idxs), zlo=float(zlo), zhi=float(zhi),
                          verts=len(idxs), bones=sorted(hostiles)))
print("[long_shell] candidates=%d (list_only=%s z=[%.3f,%.3f] min_span=%.3f)"
      % (len(cands), LIST_ONLY, ZMIN, ZMAX, MINSPAN))
for c in sorted(cands, key=lambda c: -c["verts"]):
    print("  cand verts=%d z=%.3f..%.3f hostile=%s"
          % (c["verts"], c["zlo"], c["zhi"], ",".join(c["bones"])))

if LIST_ONLY:
    print("[long_shell] 发现模式：不手术。挑出真长壳的 z 带后用 --zmin/--zmax 精确圈定。")
    sys.exit(0)

if not cands:
    print("[long_shell] WARN 0 候选：z 窗口 [%.3f,%.3f] 可能切掉了高位长壳（如头发 z≈0.98）。"
          " 先跑 --list-candidates 看全表。" % (ZMIN, ZMAX))
    print("[long_shell] 不写输出（避免下游把没做手术的 blend 当成做过）")
    sys.exit(3)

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
    n1, n2 = "%s%02d_01" % (PREFIX, chain_no), "%s%02d_02" % (PREFIX, chain_no)
    # 挂点：长发/马尾应挂头骨（DEF-spine.006），挂 DEF-spine 会跟躯干转
    anchor = eb.get(ANCHOR)
    if anchor is None:
        cand = [b.name for b in eb if b.name.startswith("DEF-spine")]
        anchor = eb.get(sorted(cand)[-1]) if cand else None
    if anchor is None:
        print("[long_shell] WARN 找不到挂点骨 %s，跳过链 %02d" % (ANCHOR, chain_no)); continue
    apex, z1, tail = zhi+0.02, zlo+(zhi-zlo)*0.45, zlo-0.05
    b1 = eb.new(n1); b1.head=(0,0,apex); b1.tail=(0,0,z1); b1.use_deform=True; b1.parent=anchor
    b2 = eb.new(n2); b2.head=(0,0,z1); b2.tail=(0,0,tail); b2.use_deform=True; b2.parent=b1; b2.use_connect=True
    c["bones"] = [n1, n2]; c["anchor"] = anchor.name
    info.append(c)
    print("[chain %02d] anchor=%s bones=%s,%s" % (chain_no, anchor.name, n1, n2))
bpy.ops.object.mode_set(mode="OBJECT")

for ci, c in enumerate(info, 1):
    n1, n2 = c["bones"]
    g1 = ensure_group(mesh, n1)
    g2 = ensure_group(mesh, n2)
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
    write_json(REPORT, dict(blend=BLEND_OUT, chains=info), indent=1)
    print("[report]", REPORT)
