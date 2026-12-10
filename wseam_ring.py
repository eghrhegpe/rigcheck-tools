"""wseam_ring：按拓扑序给「1.00↔1.00 硬接」交界铺过渡带（不用 z）。
1) 找硬接边：两端各有一根 >=0.90 的主导骨且不是同一根
2) 按骨对聚类，只保留 seam 边数 >= MINP 的对（可 --pair 指定）
3) 多源 BFS（只在 X∪Y 顶点内传播）得到环距 d
4) d<=R 的顶点：t = 0.5 + 0.5*smoothstep(d/R)，按 (wX+wY) 守恒重分配
5) 归一化后落盘
用法：blender -b --factory-startup -P wseam_ring.py -- <blend> <R> <out.blend> [--minp N] [--pair X:Y,...]
"""
import bpy
import sys
import numpy as np

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import wnorm

a = sys.argv[sys.argv.index("--") + 1:]
SRC, R, OUT = a[0], int(a[1]), a[2]
MINP = 40
ONLY = None
if "--minp" in a:
    MINP = int(a[a.index("--minp") + 1])
if "--pair" in a:
    ONLY = set(tuple(p.split(":")) for p in a[a.index("--pair") + 1].split(","))

bpy.ops.wm.open_mainfile(filepath=SRC)
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
me = ob.data
names = [g.name for g in ob.vertex_groups]
N = len(me.vertices)
W = np.zeros((N, len(names)))
for i, v in enumerate(me.vertices):
    for g in v.groups:
        W[i, g.group] = g.weight

E = np.array([list(e.vertices) for e in me.edges])
amax = W.argmax(1)
wmax = W.max(1)
hard = (wmax[E[:, 0]] >= 0.90) & (wmax[E[:, 1]] >= 0.90) & (amax[E[:, 0]] != amax[E[:, 1]])

# 骨对聚类
pairs = {}
for i in np.where(hard)[0]:
    k = tuple(sorted((names[amax[E[i, 0]]], names[amax[E[i, 1]]])))
    pairs.setdefault(k, []).append(int(i))
sel = {k: v for k, v in pairs.items() if len(v) >= MINP and (ONLY is None or k in ONLY)}
print("WSEAM pairs_all %d pairs_sel %d | %s" % (
    len(pairs), len(sel), " ; ".join("%s|%s×%d" % (k[0], k[1], len(v)) for k, v in sorted(sel.items(), key=lambda kv: -len(kv[1]))[:6])))

# 踝带禁区：小腿带与脚区不改（避免把 band 读数推高）
arm = [m for m in ob.modifiers if m.type == 'ARMATURE'][0].object
zmm = np.array([v.co[2] for v in me.vertices]) * 1000
kn = {}
for sd in ("L", "R"):
    b = arm.data.bones.get("ORG-shin.%s" % sd) or arm.data.bones.get("DEF-shin.%s" % sd)
    kn[sd] = (arm.matrix_world @ b.head_local).z * 1000 if b else 1e9
NOBAND = "--noband" in a
protect = np.zeros(N, dtype=bool)
if NOBAND:
    for sd in ("L", "R"):
        gi_s = names.index("DEF-shin.%s" % sd) if "DEF-shin.%s" % sd in names else None
        gi_f = names.index("DEF-foot.%s" % sd) if "DEF-foot.%s" % sd in names else None
        if gi_s is None or gi_f is None:
            continue
        shf = W[:, gi_s] + W[:, gi_f]
        protect |= (shf > 0.5) & (zmm < kn[sd] - 30)

# 边级守卫：把 protect 向外扩 1 环，任何「跨守卫边」都不许发生（顶点级守卫挡不住）
if NOBAND and protect.any():
    _adj0 = [[] for _ in range(N)]
    for u, v in E:
        _adj0[u].append(int(v)); _adj0[v].append(int(u))
    ring = protect.copy()
    for v in np.where(protect)[0]:
        for w in _adj0[v]:
            ring[w] = True
    protect = ring

# 邻接表
adj = [[] for _ in range(N)]
for u, v in E:
    adj[u].append(int(v))
    adj[v].append(int(u))

log = []
for (na, nb), eidx in sel.items():
    ia, ib = names.index(na), names.index(nb)
    S = np.where(W[:, ia] >= 0.90)[0]
    T = np.where(W[:, ib] >= 0.90)[0]
    mask = np.zeros(N, dtype=bool)
    mask[S] = True
    mask[T] = True
    # 交界顶点 = 硬接边两端
    seeds = set()
    for i in eidx:
        seeds.add(int(E[i, 0]))
        seeds.add(int(E[i, 1]))
    if NOBAND:
        seeds = set(v for v in seeds if not protect[v])
        if not seeds:
            continue
    dist = {s: 0 for s in seeds}
    frontier = list(seeds)
    for d in range(1, R + 1):
        nxt = []
        for v in frontier:
            for w in adj[v]:
                if mask[w] and not protect[w] and w not in dist:
                    dist[w] = d
                    nxt.append(w)
        frontier = nxt
        if not frontier:
            break
    idx = np.array(list(dist.keys()), dtype=int)
    dd = np.array([dist[i] for i in idx], dtype=float)
    if idx.size == 0:
        continue
    s = W[idx, ia] + W[idx, ib]
    # 谁在这条边的哪一侧：靠 X 权重判，交界处各占一半
    side_x = W[idx, ia] >= W[idx, ib]
    t = 0.5 + 0.5 * (np.clip(dd / max(R, 1), 0, 1) ** 2 * (3 - 2 * np.clip(dd / max(R, 1), 0, 1)))
    wx = np.where(side_x, t, 1 - t) * s
    W[idx, ia] = wx
    W[idx, ib] = s - wx
    # X/Y 之外的其他权重按剩余比例保住（1 - s）
    rest = 1.0 - s
    oth = [j for j in range(len(names)) if j not in (ia, ib)]
    sub = W[idx][:, oth]
    rs = sub.sum(1)
    if (rest > 1e-6).any():
        W[np.ix_(idx, oth)] = sub * np.where(rs > 1e-9, rest / np.maximum(rs, 1e-9), 0.0)[:, None]
    log.append("%s|%s seeds%d n%d dmax%d" % (na.replace("DEF-", ""), nb.replace("DEF-", ""), len(seeds), idx.size, int(dd.max())))

# 写回
for i, v in enumerate(me.vertices):
    for j in range(len(names)):
        w = float(W[i, j])
        if w > 1e-5:
            ob.vertex_groups[j].add([i], w, 'REPLACE')
        else:
            ob.vertex_groups[j].remove([i])

st = wnorm.check(ob, tol=1.05)
print("WSEAM check max %.4f over %d | %s" % (st["max"], st["over_tol"], " ; ".join(log)))
if st["over_tol"] > 0:
    wnorm.enforce(ob, 1.05, 4, "seam")
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("WSEAM saved", OUT)
