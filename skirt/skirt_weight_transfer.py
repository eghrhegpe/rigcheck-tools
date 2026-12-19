# AI生成
"""skirt_weight_transfer.py — 把已烘好的簇骨运动"借"给没参与解算的那层裙布

背景：part_4（白色短裙本体）从来没进过布料解算，它的 74 处 / 23.7mm 在六种绑定下逐位相同。
直接给它再跑一遍布料不行——它只放开腰下 51mm 一条边，边一放就整条往下滑（实测 340mm），
说明它是带内衬的封闭壳，不能当单层布烤。

改用最省的办法：簇骨已经在动，把同一批簇骨的权重按距离投到 part_4 的裙段上，
让白裙跟着荷叶边走；上身权重一律不动。

    blender -b --factory-startup -P skirt_weight_transfer.py -- <cluster.blend> <out.blend> zcut=0.55 infl=4
"""
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
src, out = argv[0], argv[1]


from core.cli import opt_auto  # noqa: E402  （name=value 解析唯一实现）
def arg(name, default):
    return opt_auto(argv, name, default)   # 唯一实现：core/cli.py（按字面量转 int/float）


ZCUT, INFL = arg("zcut", 0.55), int(arg("infl", 4))
# --- 单位契约：允许用身高比例给阈值，并在身高跑偏时显式失败（而不是静默算错）---
from tools.gate.units_contract import Landmarks, check_height  # noqa: E402

_L = Landmarks.from_scene()
_ok, _code, _msg = check_height(_L.height, expect=float(arg("expect", 0.0)) or None)
print("UNIT %s 身高=%.4f 腰口=%.3f(frac %.3f)" % (_code, _L.height, _L.z(0.667), 0.667))
if not _ok:
    print("UNIT_GUARD: " + _msg)
    sys.exit(2)          # 显式 2：run.py 只把 rc≥2 当失败

if arg("zcut_frac", 0.0):
    ZCUT = _L.z(float(arg("zcut_frac")))
SMOOTH, ALPHA, POW = int(arg("smooth", 0)), float(arg("alpha", 1.0)), float(arg("pow", 2.0))
ZLO, ZHI = float(arg("zlo", 0.49)), float(arg("zhi", 0.58))   # 借骨强度沿高度羽化，硬切会在 0.55 处撕出一条折痕
bpy.ops.wm.open_mainfile(filepath=src)
arm = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"][0]
names = sorted([b.name for b in arm.data.bones if b.name.startswith("CLS")])
if not names:
    print("没有 CLS_* 簇骨，先跑 cloth_bake_cluster.py")
    sys.exit(2)
segs = [(np.array(arm.data.bones[n].head_local[:]), np.array(arm.data.bones[n].tail_local[:])) for n in names]


def seg_dist(p, h, t):
    ax = t - h
    u = max(0.0, min(1.0, float(np.dot(p - h, ax) / max(ax @ ax, 1e-12))))
    return float(np.linalg.norm(p - (h + ax * u)))


SRC = bpy.data.objects["tripo_part_4"]
gname = {g.index: g.name for g in SRC.vertex_groups}
keep = {v.index: [(gname[g.group], g.weight) for g in v.groups if g.weight > 1e-4] for v in SRC.data.vertices}
tgt = [v.index for v in SRC.data.vertices if v.co.z < ZHI]


def feather(z):
    if ZHI <= ZLO:
        return 1.0
    return float(min(1.0, max(0.0, (ZHI - z) / (ZHI - ZLO))))
print("part_4 借骨顶点=%d / %d（z<%.2f）  簇骨=%d" % (len(tgt), len(SRC.data.vertices), ZCUT, len(names)))

for g in list(SRC.vertex_groups):
    SRC.vertex_groups.remove(g)
G = {}
for n in names:
    G[n] = SRC.vertex_groups.new(name=n)


def getg(n):
    if n not in G:
        G[n] = SRC.vertex_groups.new(name=n)
    return G[n]


tset = set(tgt)
# 先算原始（硬边）权重，再在网格上做几轮邻域平滑：
# 不平滑的话每个顶点各自认最近的骨，白裙会被拽出一块块折面（45°/90° 都试过，肉眼可见）。
W = {}
for vi in tgt:
    p = np.array(SRC.data.vertices[vi].co[:])
    ds = sorted(((seg_dist(p, h, t), n) for (h, t), n in zip(segs, names)))[:INFL]
    w = np.array([1.0 / max(d ** POW, 1e-8) for d, _n in ds])
    w /= w.sum()
    W[vi] = {n: float(x) for (_d, n), x in zip(ds, w) if x > 1e-5}

if SMOOTH > 0:
    adj = {vi: [] for vi in tgt}
    for e in SRC.data.edges:
        a, b = e.vertices
        if a in tset and b in tset:
            adj[a].append(b)
            adj[b].append(a)
    for _ in range(SMOOTH):
        NW = {}
        for vi in tgt:
            acc = dict(W[vi])
            nb = adj[vi]
            if nb:
                lam = 0.5 / len(nb)
                for u in nb:
                    for n, x in W[u].items():
                        acc[n] = acc.get(n, 0.0) + lam * x
                tot = sum(acc.values())
                acc = {n: x / tot for n, x in acc.items() if x / tot > 1e-4}
            NW[vi] = acc
        W = NW
    print("权重平滑 %d 轮，平均影响骨数=%.2f" % (SMOOTH, np.mean([len(W[v]) for v in tgt])))

for vi, v in enumerate(SRC.data.vertices):
    if vi in tset:
        a = ALPHA * feather(v.co.z)
        src_w = {n: a * x for n, x in W[vi].items()}
        if a < 1.0:
            for n, ww in keep[vi]:
                src_w[n] = src_w.get(n, 0.0) + (1 - a) * ww
        tot = sum(src_w.values()) or 1.0
        for n, ww in src_w.items():
            if ww / tot > 1e-4:
                getg(n).add([vi], float(ww / tot), "ADD")
    else:
        for n, ww in keep[vi]:
            getg(n).add([vi], ww, "ADD")

os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=out)
print("TRANSFERED", out)
