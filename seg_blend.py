# 段间过渡注入（环线级）：只在骨段交界处 1–2 圈环线上把两段权重做过渡，不动上下死区
# 用法: blender -b <src.blend> -P seg_blend.py -- <src> <side|both> <rings> <save|""> [--core 半径mm]
import bpy, sys, bmesh, numpy as np
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import chain as CH

a = sys.argv[sys.argv.index("--") + 1:]
SRC, SIDE, RINGS, SAVE = a[0], a[1], int(float(a[2])), (a[3] if len(a) > 3 else "")
CORE = 0.0
if "--core" in a:
    CORE = float(a[a.index("--core") + 1])

ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
me = ob.data
arm = [m for m in ob.modifiers if m.type == 'ARMATURE'][0].object
groups = {g.name: g.index for g in ob.vertex_groups}
N = len(me.vertices)
co = np.array([v.co[:] for v in me.vertices]); z = co[:, 2] * 1000
W = np.zeros((N, len(ob.vertex_groups)))
for i, v in enumerate(me.vertices):
    for g in v.groups: W[i, g.group] = g.weight

bone_geo = {b.name: (b.head_local.z * 1000, b.tail_local.z * 1000) for b in arm.data.bones}

# 环线间距：所有边的 z 向跨度的中位数（mm）
bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
dz = np.array([abs(bm.verts[e.verts[0].index].co[2] - bm.verts[e.verts[1].index].co[2]) * 1000 for e in bm.edges])
SPACING = float(np.median(dz[dz > 0.05])) if (dz > 0.05).any() else 2.0
bm.free()

# 连通域（逐壳定位翻转面：同一条骨段交界在不同壳上位置不同，茉子鞋壳在 z34、裤壳在 z73）
bmc = bmesh.new(); bmc.from_mesh(me); bmc.verts.ensure_lookup_table()
COMP = [-1] * N
for i in range(N):
    if COMP[i] >= 0: continue
    st = [i]; COMP[i] = i
    while st:
        v = st.pop()
        for e in bmc.verts[v].link_edges:
            w = e.other_vert(bmc.verts[v]).index
            if COMP[w] < 0: COMP[w] = i; st.append(w)
bmc.free(); COMP = np.array(COMP)

core = None
if CORE > 0:
    bm0 = bmesh.new(); bm0.from_mesh(me); bm0.verts.ensure_lookup_table()
    comp = [-1] * N
    for i in range(N):
        if comp[i] >= 0: continue
        st = [i]; comp[i] = i
        while st:
            v = st.pop()
            for e in bm0.verts[v].link_edges:
                w = e.other_vert(bm0.verts[v]).index
                if comp[w] < 0: comp[w] = i; st.append(w)
    bm0.free(); comp = np.array(comp)
    segs_all = []
    for s in ("L", "R"):
        for seg in CH.full_chain(s, bone_geo, groups):
            b = arm.data.bones[seg["name"]]
            segs_all.append((np.array(b.head_local[:]) * 1000, np.array(b.tail_local[:]) * 1000))
    d = np.full(N, 1e9)
    for hv, tv in segs_all:
        sg = tv - hv
        u = np.clip(((co * 1000 - hv) @ sg) / max(sg @ sg, 1e-9), 0, 1)
        d = np.minimum(d, np.linalg.norm(co * 1000 - (hv + u[:, None] * sg), axis=1))
    core = np.zeros(N, dtype=bool)
    for cid in np.unique(comp):
        m = comp == cid
        if (d[m] <= CORE).mean() >= 0.40: core |= m

log = []
for side in (["L", "R"] if SIDE == "both" else [SIDE]):
    ch = CH.full_chain(side, bone_geo, groups)
    for i in range(len(ch) - 1):
        A, B = ch[i], ch[i + 1]
        # 过渡带必须落在「权重场上 A/B 主导翻转」的位置，而不是骨关节位置：
        # 实测茉子 shin.001|foot 的骨骼交界在 z73，但真实权重翻转在 z34，差 39mm。
        ia0, ib0 = A["gi"], B["gi"]
        joint = 0.5 * (A["bot"] + B["top"])
        bnds = {None: joint}
        if ia0 is not None and ib0 is not None:
            live = (W[:, ia0] + W[:, ib0]) > 0.5
            for cid in np.unique(COMP[live]):
                sel = live & (COMP == cid)
                if sel.sum() < 20: continue
                zz, dd = z[sel], (W[sel, ia0] - W[sel, ib0])
                if zz.max() - zz.min() < 4 * SPACING: continue
                edges = np.linspace(zz.min(), zz.max(), 25)
                cs, ms = [], []
                for k in range(len(edges) - 1):
                    s2 = (zz >= edges[k]) & (zz < edges[k + 1])
                    if s2.sum() >= 2:
                        cs.append(0.5 * (edges[k] + edges[k + 1])); ms.append(dd[s2].mean())
                for k in range(len(ms) - 1):
                    if ms[k] > 0 >= ms[k + 1]:
                        f = ms[k] / max(ms[k] - ms[k + 1], 1e-9)
                        bnds[int(cid)] = cs[k] + f * (cs[k + 1] - cs[k])
                        break
        half = RINGS * SPACING
        near = np.zeros(N, dtype=bool)
        for cid, bz in bnds.items():
            sel = (COMP == cid) if cid is not None else np.ones(N, dtype=bool)
            near |= sel & (np.abs(z - bz) <= half)
        idx = np.where(near)[0]
        if idx.size == 0: continue
        ia, ib = A["gi"], B["gi"]
        if ia is None or ib is None: continue
        s = W[idx, ia] + W[idx, ib]
        keep = s > 0.5
        if core is not None: keep &= core[idx]
        idx, s = idx[keep], s[keep]
        if idx.size == 0: continue
        bzv = np.array([bnds.get(int(COMP[i]), joint) for i in idx])
        t = np.clip((z[idx] - (bzv - half)) / (2 * half), 0, 1)
        t = t * t * (3 - 2 * t)
        old = W[idx, ia].copy()
        W[idx, ia] = s * t
        W[idx, ib] = s * (1 - t)
        rest = 1.0 - s
        oth = [j for j in range(W.shape[1]) if j not in (ia, ib)]
        sub = W[idx][:, oth]
        rs = sub.sum(1)
        if (rest > 1e-6).any():
            W[np.ix_(idx, oth)] = sub * np.where(rs > 1e-9, rest / np.maximum(rs, 1e-9), 0.0)[:, None]
        flips = sorted(set(round(v) for k, v in bnds.items() if k is not None))
        log.append("%s|%s joint%.0f flips%s n%d dw%.2f" % (A["name"].replace("DEF-", ""), B["name"].replace("DEF-", ""),
                                                           joint, flips[:4], idx.size, float(np.abs(W[idx, ia] - old).max())))

bm = bmesh.new(); bm.from_mesh(me); dl = bm.verts.layers.deform.verify(); bm.verts.ensure_lookup_table()
for i, bv in enumerate(bm.verts):
    dv = bv[dl]
    for j in range(W.shape[1]):
        w = float(W[i, j])
        if w > 1e-5: dv[j] = w
        elif j in dv: del dv[j]
bm.to_mesh(me); bm.free(); me.update()
print("SEG spacing %.2fmm rings %d | %s" % (SPACING, RINGS, " ; ".join(log)))
if SAVE: bpy.ops.wm.save_as_mainfile(filepath=SAVE)
