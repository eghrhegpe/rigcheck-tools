"""hair_bind2.py — 每束独立发骨链（hair_bind.py 的继任者）

背景：hair_bind.py 按 L/R/C 三簇共用一条链（簇内 ridge 取均值），静止/转头都没问题，
但一旦摆动，离 ridge 远的发束会绕错误的轴转 → 撕成片（实测 chain 弯 30° 时发丝横穿脸）。
本文件改为**每个发块各建一条链**，顶点用自己那一束的弧长参数上权重，摆动的枢轴就是它自己。

用法:
  blender -b --factory-startup <src.blend> -P hair_bind2.py -- <dst.blend> \
      [--min-verts 40] [--min-span 0.055] [--head-bone Head]

判据（与 hair_bind.py 一致的部分）：连通块、整块无权重、竖直跨度、质心高度、横向跨度。
脸/刘海（dep>0 且 |lat|<=0.080）与头顶（z>=0.895H）一律 Head 1.0。
"""
import bpy, sys
import numpy as np
from collections import defaultdict, deque

argv = sys.argv[sys.argv.index("--") + 1:]
dst = argv[0]
def opt(name, dflt, cast=float):
    return cast(argv[argv.index(name) + 1]) if name in argv else dflt
head_name = opt("--head-bone", "Head", str)
min_verts = opt("--min-verts", 40, int)
min_span = opt("--min-span", 0.055, float)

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

wsum = np.array([sum(g.weight for g in v.groups) for v in me.vertices])
blocks = []
for root, idx in comp.items():
    P = V[idx]
    dv = P[:, up].max() - P[:, up].min()
    dl = P[:, lat].max() - P[:, lat].min()
    if not (len(idx) >= min_verts and dv > min_span * H and dl < 0.18 * H
            and P[:, up].mean() > lo + 0.66 * H):
        continue
    if wsum[idx].max() > 0.01:
        continue
    blocks.append(idx)
blocks.sort(key=len, reverse=True)
print("HB2 undetected_blocks=%d"

      % len(comp), "chains=%d verts=%d" % (len(blocks), sum(len(b) for b in blocks)))

# ② Head 骨（缺就补）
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
    print("HB2 created_head", head_name)
bpy.ops.object.mode_set(mode="OBJECT")
if head_name not in mesh.vertex_groups:
    mesh.vertex_groups.new(name=head_name)

FACE_LAT = 0.080
CROWN = 0.895


def ridge(P):
    """沿 z 从顶到底取 6 个横截面均值点。"""
    zmax, zmin = P[:, up].max(), P[:, up].min()
    t = (zmax - P[:, up]) / max(1e-9, zmax - zmin)
    pts = []
    for a, b in zip(np.linspace(0, 1, 7)[:-1], np.linspace(0, 1, 7)[1:]):
        m = (t >= a) & (t < b)
        if m.sum():
            pts.append(P[m].mean(axis=0))
    return np.array(pts)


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


def pos_at(pts, u):
    f = np.clip(u, 0, 1) * (len(pts) - 1)
    i = int(np.floor(f)); j = min(i + 1, len(pts) - 1)
    return pts[i] * (1 - (f - i)) + pts[j] * (f - i)


chain_rows = []
for bid, idx in enumerate(blocks):
    P = V[idx]
    span = P[:, up].max() - P[:, up].min()
    nseg = 2 if span < 0.12 * H else 3
    pts = ridge(P)
    names = ["h%d_%d" % (bid, k + 1) for k in range(nseg)]
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    ebx = rig.data.edit_bones
    for nm in names:
        if nm in ebx:
            ebx.remove(ebx[nm])
    prev = ebx[head_name]
    for k, nm in enumerate(names):
        t0 = 0.06 + (0.94 - 0.06) * k / nseg
        t1 = 0.06 + (0.94 - 0.06) * (k + 1) / nseg
        b = ebx.new(nm)
        b.head = tuple(pos_at(pts, t0)); b.tail = tuple(pos_at(pts, t1))
        b.parent = prev
        b.use_connect = (prev.name != head_name)
        b.use_deform = True
        prev = b
    bpy.ops.object.mode_set(mode="OBJECT")
    for nm in names:
        if nm not in mesh.vertex_groups:
            mesh.vertex_groups.new(name=nm)

    uu = arc_param(pts, P)
    centers = [0.06 + (0.94 - 0.06) * (k + 0.5) / nseg for k in range(nseg)]
    width = (0.94 - 0.06) / nseg
    moved = 0
    for i, ti in zip(idx, uu):
        i = int(i)
        # 脸的边界必须是渐变，不能是 |lat|<=0.080 的一刀切：
        # 实测硬边界会在同一束内部留下 "Head 1.0 / 链 1.0" 相邻顶点，弯 25° 撕 14.8×。
        latv = abs(float(V[i, lat]))
        front = float(V[i, dep]) > 0.0
        face_f = float(np.clip((0.082 - latv) / 0.024, 0.0, 1.0)) if front else 0.0
        crown_f = float(np.clip((V[i, up] - (lo + 0.875 * H)) / (0.025 * H), 0.0, 1.0))
        head_extra = max(face_f, crown_f)
        if head_extra >= 0.999:
            w = {head_name: 1.0}
        else:
            wh = float(np.clip(1.0 - (ti - 0.14) / 0.16, 0.0, 1.0))
            wh = head_extra + (1.0 - head_extra) * wh
            w = {head_name: wh}
            basis = {}
            for nm, c in zip(names, centers):
                b = max(0.0, 1.0 - abs(ti - c) / width)
                if b > 0:
                    basis[nm] = b
            if not basis:
                basis = {names[-1]: 1.0}
            sb = sum(basis.values())
            for nm, b in basis.items():
                w[nm] = w.get(nm, 0.0) + (1.0 - wh) * b / sb
            moved += 1
        for gg in list(me.vertices[i].groups):
            mesh.vertex_groups[gg.group].remove([i])
        s = sum(w.values())
        for nm, ww in w.items():
            if ww > 1e-5:
                mesh.vertex_groups[nm].add([i], ww / s, "REPLACE")
    chain_rows.append((bid, nseg, len(idx), round(float(span / H), 3), moved))

print("HB2 chains_built %d" % len(chain_rows))

# ②b 块内权重平滑：块内若仍存在 "Head 1.0 / 链 1.0" 相邻顶点，弯链时必撕。
# 只在本块顶点的边上做 3 次拉普拉斯平滑，再按脸/顶判据把纯刚性区钉回 Head 1.0。
NB0 = [[] for _ in range(n)]
for e in me.edges:
    a, b = e.vertices
    NB0[a].append(b); NB0[b].append(a)
FREEZE = set()
for a in me.attributes:
    pass
wmap = [{g.group: g.weight for g in v.groups if g.weight > 1e-4} for v in me.vertices]
idx_by_name = {g.name: g.index for g in mesh.vertex_groups}
for bid, idx in enumerate(blocks):
    bs = set(int(i) for i in idx)
    names = ["h%d_%d" % (bid, k + 1) for k in range(3)]
    names = [nm for nm in names if nm in idx_by_name]
    allow = {idx_by_name[nm] for nm in names} | {idx_by_name[head_name]}
    for _ in range(6):
        new = {}
        for i in bs:
            acc = {}
            cnt = 0
            for j in NB0[i]:
                if j not in bs:
                    continue
                for gr, w in wmap[j].items():
                    if gr in allow:
                        acc[gr] = acc.get(gr, 0.0) + w
                cnt += 1
            if not cnt:
                continue
            cur = {gr: w for gr, w in wmap[i].items() if gr in allow}
            merged = {}
            for gr in set(acc) | set(cur):
                merged[gr] = 0.5 * cur.get(gr, 0.0) + 0.5 * acc.get(gr, 0.0) / cnt
            t = sum(merged.values()) or 1.0
            new[i] = {gr: w / t for gr, w in merged.items() if w > 1e-4}
        for i, w in new.items():
            wmap[i] = w
    if bid == 0:
        smp = next(iter(bs))
        print("HB2 dbg block0 allow=%d groups before=%d after=%d" % (
            len(allow), len(wmap[smp]), len(new.get(smp, {}))))
    for i in bs:
        for gg in list(me.vertices[i].groups):
            mesh.vertex_groups[gg.group].remove([i])
        for gr, ww in wmap[i].items():
            mesh.vertex_groups[gr].add([i], ww, "REPLACE")
bpy.context.view_layer.update()
print("HB2 block_smooth done")

# ③ 头区兜底：z>=0.70H 且无权重 → Head；衣裙/领口 → chest
WI = {g.name: g.index for g in mesh.vertex_groups}
idx_head = WI[head_name]; idx_chest = WI.get("DEF-chest")
GARMENT = {4, 16}
part = None
for a in me.attributes:
    if a.name.startswith("part"):
        pa = a.data
        part = np.array([pa[i].value for i in range(len(V))])
        break
fixed = chest_fixed = 0
zcut = lo + 0.70 * H
for v in me.vertices:
    i = v.index
    if V[i, up] < zcut or sum(g.weight for g in v.groups) > 0.01:
        continue
    if part is not None and int(part[i]) in GARMENT and idx_chest is not None:
        mesh.vertex_groups[idx_chest].add([i], 1.0, "REPLACE"); chest_fixed += 1
    else:
        mesh.vertex_groups[idx_head].add([i], 1.0, "REPLACE"); fixed += 1
bpy.context.view_layer.update()
print("HB2 head_envelope_fixed", fixed, "chest_fixed", chest_fixed)

# ④ 接缝兜底：多源 BFS，未赋权顶点继承最近已赋权顶点
NB = [[] for _ in range(n)]
for e in me.edges:
    a, b = e.vertices
    NB[a].append(b); NB[b].append(a)
wc = [{g.group: g.weight for g in v.groups if g.weight > 1e-4} for v in me.vertices]
src = [i for i, w in enumerate(wc) if w]
dist = {i: 0 for i in src}
dq = deque(src); order = []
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
print("HB2 seam_fill", len(order), "still_empty", sum(1 for w in wc if not w))

# ⑤ 整岛无权重且质心在头区 → Head
par = list(range(n))
def find2(x):
    while par[x] != x:
        par[x] = par[par[x]]; x = par[x]
    return x
for e in me.edges:
    a, b = e.vertices; ra, rb = find2(a), find2(b)
    if ra != rb: par[ra] = rb
comp2 = defaultdict(list)
for i in range(n):
    comp2[find2(i)].append(i)
orphan = 0
for root, idxs in comp2.items():
    if any(wc[i] for i in idxs):
        continue
    if float(V[idxs, up].mean()) < lo + 0.68 * H:
        continue
    for i in idxs:
        mesh.vertex_groups[idx_head].add([i], 1.0, "REPLACE")
    orphan += len(idxs)
bpy.context.view_layer.update()
print("HB2 orphan_head_islands", orphan)

bpy.ops.wm.save_as_mainfile(filepath=dst)
print("HB2 SAVED", dst)
