"""hair_bind.py — 给「join 过的单网格」按束建发骨链（hair_lock 的可移植版）。

和 hair_lock.py 的差别：那边写死了 Armature/tripo_part_0/Head 骨、按 y 分前后；
本文件按参数取对象、自动补 Head 骨、按 lateral 轴分左右、**只碰判定为头发的连通块**，
其它顶点（躯干/手臂/衣裙）一律不写入，避免把既有臂权重清掉。

用法:
  blender -b --factory-startup <src.blend> -P hair_bind.py -- <dst.blend> [--head-bone Head]

判定头发块：连通块竖直跨度 > 0.05H、顶点 > 20、质心在 0.55H 以上、横向跨度 < 0.18H。
"""
import bpy, sys, math
import numpy as np
from collections import defaultdict

argv = sys.argv[sys.argv.index("--") + 1:]
dst = argv[0]
head_name = argv[argv.index("--head-bone") + 1] if "--head-bone" in argv else "Head"

rig = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
mesh = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
me = mesh.data
Mw = mesh.matrix_world
V = np.array([[*(Mw @ v.co)][:3] for v in me.vertices], dtype=np.float64)
n = len(V)
up, lat, dep = 2, 1, 0
H = float(V[:, up].max() - V[:, up].min())
lo = float(V[:, up].min())

# ① 连通块
parent = list(range(n))
def find(x):
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x
for e in me.edges:
    ra, rb = find(e.vertices[0]), find(e.vertices[1])
    if ra != rb:
        parent[ra] = rb
comp = defaultdict(list)
for i in range(n):
    comp[find(i)].append(i)

# 预计算：每个顶点现有权重之和。只有"整块都没权重"的连通块才可能是头发
wsum = np.array([sum(g.weight for g in v.groups) for v in me.vertices])
hair_blocks = []
for root, idx in comp.items():
    P = V[idx]
    dv = P[:, up].max() - P[:, up].min()
    dl = P[:, lat].max() - P[:, lat].min()
    cz = P[:, up].mean()
    if not (len(idx) > 20 and dv > 0.05 * H and cz > lo + 0.66 * H and dl < 0.18 * H):
        continue
    if wsum[idx].max() > 0.01:      # 块内已有骨骼权重 → 是躯干/衣裙/袖，不是待绑头发
        continue
    hair_blocks.append((idx, float(np.median(P[:, lat])), float(np.median(P[:, dep]))))
print("HB blocks_total=%d hair_blocks=%d hair_verts=%d" % (len(comp), len(hair_blocks),
      sum(len(b[0]) for b in hair_blocks)))

# ② 分组：按 lateral 中位数分 L/R/C
groups = {"L": [], "R": [], "C": []}
for idx, my, mx in hair_blocks:
    key = "L" if my > 0.02 else ("R" if my < -0.02 else "C")
    groups[key].append(idx)
for k, v in groups.items():
    print("HB group %s blocks=%d verts=%d" % (k, len(v), sum(len(x) for x in v)))

# ③ Head 骨（缺就补，父级 chest/root），并给非发块的头部壳兜底
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
eb = rig.data.edit_bones
if head_name not in eb:
    h = eb.new(head_name)
    h.head = (0.0, 0.0, lo + 0.78 * H)
    h.tail = (0.0, 0.0, lo + 0.95 * H)
    par = eb.get("DEF-chest") or eb.get("neck") or eb.get("root")
    if par:
        h.parent = par
    h.use_deform = True
    print("HB created_head", head_name)
bpy.ops.object.mode_set(mode="OBJECT")


def ridge(verts_idx):
    P = V[verts_idx]
    zmax, zmin = P[:, up].max(), P[:, up].min()
    t = (zmax - P[:, up]) / max(1e-9, zmax - zmin)
    bins = np.linspace(0, 1, 7)
    pts = []
    for a, b in zip(bins[:-1], bins[1:]):
        m = (t >= a) & (t < b)
        if m.sum():
            pts.append(P[m].mean(axis=0))
    pts = np.array(pts)
    return pts, t, zmax, zmin


def pos_fn(pts):
    def pos(u):
        f = np.clip(u, 0, 1) * (len(pts) - 1)
        i = int(np.floor(f))
        j = min(i + 1, len(pts) - 1)
        return pts[i] * (1 - (f - i)) + pts[j] * (f - i)
    return pos


def arc_param(pts, P):
    seglen = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    cum = np.concatenate([[0], np.cumsum(seglen)])
    total = max(cum[-1], 1e-9)
    u = np.zeros(len(P)); best = np.full(len(P), 1e9)
    for k in range(len(pts) - 1):
        a0, a1 = pts[k], pts[k + 1]
        d = a1 - a0
        L2 = float(d @ d) or 1e-9
        tt = np.clip(((P - a0) @ d) / L2, 0, 1)
        proj = a0 + tt[:, None] * d
        dist = np.linalg.norm(P - proj, axis=1)
        uu = (cum[k] + tt * seglen[k]) / total
        m = dist < best
        best = np.where(m, dist, best)
        u = np.where(m, uu, u)
    return u


# 头区被 Tripo 切成一堆 <400 顶点的小块，脸和发丝无法靠连通块分开。
# 所以只用几何分界：zcut 以上一律 Head（脸/头壳刚性），以下才走发链弧长权重。
zcut = lo + 0.70 * H

anchor = [0.25, 0.56, 0.85]
seg = [(0.10, 0.40), (0.40, 0.72), (0.72, 0.98)]
for side, idxs in groups.items():
    if not idxs:
        continue
    allidx = np.concatenate(idxs)
    pts, _, _, _ = ridge(allidx)
    names = ["hair%s_%02d" % (side, i + 1) for i in range(3)]
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    eb = rig.data.edit_bones
    for nm in names:
        if nm in eb:
            eb.remove(eb[nm])
    prev = eb[head_name]
    pos = pos_fn(pts)
    for nm, (t0, t1) in zip(names, seg):
        b = eb.new(nm)
        b.head = tuple(pos(t0)); b.tail = tuple(pos(t1))
        b.parent = prev
        b.use_connect = (prev.name != head_name)
        b.use_deform = True
        prev = b
    bpy.ops.object.mode_set(mode="OBJECT")
    for nm in names:
        if nm not in mesh.vertex_groups:
            mesh.vertex_groups.new(name=nm)
    if head_name not in mesh.vertex_groups:
        mesh.vertex_groups.new(name=head_name)
    skipped = 0
    for blk in idxs:
        P = V[blk]
        uu = arc_param(pts, P)
        for i, ti in zip(blk, uu):
            # 脸/刘海/头顶一律刚性 Head：判据是"正面且横向在脸宽内"（脸 |y|max=0.075，
            # 侧发从 0.078 起），不再用 z 阈值——z 阈值会把整头头发都划成刚性（实测只覆盖 5.3%）。
            latv = abs(float(V[int(i), lat]))
            faceish = (latv <= 0.080 and float(V[int(i), dep]) > 0.0) \
                      or V[int(i), up] >= lo + 0.895 * H
            if faceish:
                for gg in list(me.vertices[int(i)].groups):
                    mesh.vertex_groups[gg.group].remove([int(i)])
                mesh.vertex_groups[head_name].add([int(i)], 1.0, "REPLACE")
                continue
            # 已有任何骨骼权重的顶点一律不动：躯干/衣裙/袖权重不能被发骨回收（实测会丢 118 点 chest 权重）
            if sum(g.weight for g in me.vertices[int(i)].groups) > 0.01:
                skipped += 1
                continue
            for gg in list(me.vertices[int(i)].groups):
                mesh.vertex_groups[gg.group].remove([int(i)])
            if ti < 0.16:
                w = {head_name: 1.0}
            else:
                w = {head_name: max(0.0, 1 - (ti - 0.16) / 0.16)}
                rest = 1 - w[head_name]
                k = int(np.searchsorted(anchor, ti))
                if k <= 0:
                    pair = [(names[0], 1.0)]
                elif k >= len(anchor):
                    pair = [(names[-1], 1.0)]
                else:
                    u = (ti - anchor[k - 1]) / (anchor[k] - anchor[k - 1])
                    pair = [(names[k - 1], 1 - u), (names[k], u)]
                for nm, ww in pair:
                    w[nm] = w.get(nm, 0.0) + rest * ww
            s = sum(w.values())
            for nm, ww in w.items():
                if ww > 1e-5:
                    mesh.vertex_groups[nm].add([int(i)], ww / s, "REPLACE")
    print("HB built %s %s ridge_pts=%d skipped_weighted=%d" % (side, names, len(pts), skipped))

# 头区兜底：Tripo 把脸/头壳切成小连通块，很多块既不在发链里也没有任何权重，
# 一转头就留在原地，把脸撕成碎片。凡 z>=zcut 且总权重≈0 的顶点一律 Head 1.0。
idx_head = {g.name: g.index for g in mesh.vertex_groups}.get(head_name)
idx_chest = {g.name: g.index for g in mesh.vertex_groups}.get("DEF-chest")
GARMENT = {4, 16}   # 衣裙领口/荷叶边属于躯干，跟着 Head 转会像围脖打架
part = None
for a in me.attributes:
    if a.name.startswith("part"):
        pa = a.data
        part = np.array([pa[i].value for i in range(len(V))])
        break
fixed = chest_fixed = 0
for v in me.vertices:
    i = v.index
    if V[i, up] < zcut:
        continue
    if sum(g.weight for g in v.groups) > 0.01:
        continue
    if part is not None and int(part[i]) in GARMENT and idx_chest is not None:
        mesh.vertex_groups[idx_chest].add([i], 1.0, "REPLACE"); chest_fixed += 1
    else:
        mesh.vertex_groups[idx_head].add([i], 1.0, "REPLACE"); fixed += 1
bpy.context.view_layer.update()
print("HB head_envelope_fixed", fixed, "chest_fixed", chest_fixed)

# 接缝兜底：任何阈值切割都会留下"上边有骨、下边没骨"的裂口。做法不是再挑阈值，
# 而是对每个连通块做多源 BFS：未赋权顶点继承最近的已赋权顶点权重，直到整块收敛。
NB = [[] for _ in range(len(me.vertices))]
for e in me.edges:
    a, b = e.vertices; NB[a].append(b); NB[b].append(a)
wc = [{g.group: g.weight for g in v.groups if g.weight > 1e-4} for v in me.vertices]
from collections import deque
src = [i for i, w in enumerate(wc) if w]
dist = {i: 0 for i in src}
dq = deque(src)
order = []
while dq:
    i = dq.popleft()
    for j in NB[i]:
        if j not in dist:
            dist[j] = dist[i] + 1
            dq.append(j); order.append((j, i))
for j, i in order:
    wc[j] = wc[i]
    for gr, ww in wc[j].items():
        mesh.vertex_groups[gr].add([j], ww, "REPLACE")
bpy.context.view_layer.update()
print("HB seam_fill", len(order), "still_empty", sum(1 for w in wc if not w))

# 仍有整岛无权重的小碎块（Tripo 拆出的游离发片），它们不跟头走就会在转头时悬空。
# 判定：整岛无权重 且 岛质心 z>=0.68H → 视为头/发碎块，整岛 Head 1.0。
par = list(range(len(me.vertices)))
def find(x):
    while par[x] != x:
        par[x] = par[par[x]]; x = par[x]
    return x
for e in me.edges:
    a, b = e.vertices; ra, rb = find(a), find(b)
    if ra != rb: par[ra] = rb
comp = {}
for i in range(len(me.vertices)):
    comp.setdefault(find(i), []).append(i)
idx_head = {g.name: g.index for g in mesh.vertex_groups}[head_name]
orphan_fixed = 0
for root, idxs in comp.items():
    if any(wc[i] for i in idxs):
        continue
    if float(V[idxs, up].mean()) < lo + 0.68 * H:
        continue
    for i in idxs:
        mesh.vertex_groups[idx_head].add([i], 1.0, "REPLACE")
    orphan_fixed += len(idxs)
bpy.context.view_layer.update()
print("HB orphan_head_islands", orphan_fixed)

bpy.ops.wm.save_as_mainfile(filepath=dst)
print("HB SAVED", dst)
