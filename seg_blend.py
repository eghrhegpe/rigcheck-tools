# 段间过渡注入：相邻骨段交界 z 带内按 smoothstep 混合两段权重，消除逐环硬切
# 用法: blender -b <src.blend> -P seg_blend.py -- <src> <side|both> <band_mm> <save|"">
import bpy, sys, numpy as np
a = sys.argv[sys.argv.index("--") + 1:]
SRC, SIDE, BAND, SAVE = a[0], a[1], float(a[2]), (a[3] if len(a) > 3 else "")
ORDER = ["thigh", "shin", "foot", "toe"]

ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
me = ob.data
arm = [m for m in ob.modifiers if m.type == 'ARMATURE'][0].object
gi = {g.name: g.index for g in ob.vertex_groups}
vgs = [ob.vertex_groups[i] for i in range(len(ob.vertex_groups))]
N = len(me.vertices)
co = np.array([v.co[:] for v in me.vertices]); z = co[:, 2] * 1000
W = np.zeros((N, len(vgs)))
for i, v in enumerate(me.vertices):
    for g in v.groups: W[i, g.group] = g.weight

def chain(side):
    s = []
    for k in ORDER:
        for suf in ["", ".001", ".002"]:
            n = "DEF-%s.%s%s" % (k, side, suf)
            if n in arm.data.bones:
                b = arm.data.bones[n]; s.append((n, b.head_local.z * 1000, b.tail_local.z * 1000))
    s.sort(key=lambda x: -max(x[1], x[2]))
    return s

log = []
sides = ["L", "R"] if SIDE == "both" else [SIDE]
for side in sides:
    segs = chain(side)
    for i in range(len(segs) - 1):
        na, nb = segs[i][0], segs[i + 1][0]
        bnd = 0.5 * (segs[i][2] + segs[i + 1][1])
        idx = np.where(np.abs(z - bnd) < BAND)[0]
        if idx.size == 0: continue
        ia, ib = gi[na], gi[nb]
        s = W[idx, ia] + W[idx, ib]
        keep = s > 0.5                                   # 只动由这两段主导的顶点
        idx, s = idx[keep], s[keep]
        if idx.size == 0: continue
        t = np.clip((z[idx] - (bnd - BAND)) / (2 * BAND), 0, 1)
        t = t * t * (3 - 2 * t)
        old_a = W[idx, ia].copy()
        W[idx, ia] = s * t
        W[idx, ib] = s * (1 - t)
        log.append((na, nb, round(bnd, 1), int(idx.size), round(float(np.abs(W[idx, ia] - old_a).max()), 3)))
        # 两段之外的其他骨：按剩余份额等比缩放，保证总权重不变
        rest = 1.0 - s
        if (rest > 1e-6).any():
            oth = [j for j in range(W.shape[1]) if j not in (ia, ib)]
            sub = W[idx][:, oth]
            rowsum = sub.sum(1)
            scale = np.where(rowsum > 1e-9, rest / np.maximum(rowsum, 1e-9), 0.0)
            W[np.ix_(idx, oth)] = sub * scale[:, None]

# 写回：MeshVertex.groups 的 weight 不可赋值，改用 bmesh 的 deform 层（快且可写）
import bmesh
bm = bmesh.new(); bm.from_mesh(me)
dl = bm.verts.layers.deform.verify()
bm.verts.ensure_lookup_table()
for i, bv in enumerate(bm.verts):
    dv = bv[dl]
    for j in range(W.shape[1]):
        w = float(W[i, j])
        if w > 1e-5: dv[j] = w
        elif j in dv: del dv[j]
bm.to_mesh(me); bm.free(); me.update()
print("SEG %s %s %s" % (ob.name, SIDE, log))
if SAVE: bpy.ops.wm.save_as_mainfile(filepath=SAVE)
