import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, json, numpy as np
ORDER = ["thigh", "shin", "foot", "toe"]

def body():
    ms = [o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)]
    return max(ms, key=lambda o: len(o.data.vertices))

def chain(arm, side):
    segs = []
    for k in ORDER:
        for suf in ["", ".001", ".002"]:
            n = "DEF-%s.%s%s" % (k, side, suf)
            if n in arm.data.bones:
                b = arm.data.bones[n]
                segs.append((k + (suf or ""), n, b.head_local.z * 1000, b.tail_local.z * 1000))
    segs.sort(key=lambda x: -max(x[2], x[3]))
    return segs

ob = body(); arm = [m for m in ob.modifiers if m.type == 'ARMATURE'][0].object
names = [g.name for g in ob.vertex_groups]; idx = {n: i for i, n in enumerate(names)}
N = len(ob.data.vertices)
W = np.zeros((N, len(names)), dtype=np.float32)
co = np.zeros((N, 3))
for i, v in enumerate(ob.data.vertices):
    co[i] = v.co[:]
    for g in v.groups: W[i, g.group] = g.weight
z = co[:, 2] * 1000
out = {"file": bpy.data.filepath.split("/")[-1], "verts": N, "groups": len(names), "sides": {}}
for side in ("L", "R"):
    segs = chain(arm, side)
    rows = []
    for i in range(len(segs) - 1):
        na, nb = segs[i][1], segs[i + 1][1]
        za, zb = segs[i][3], segs[i + 1][2]
        bnd = 0.5 * (za + zb)
        wa = W[:, idx[na]] if na in idx else np.zeros(N)
        wb = W[:, idx[nb]] if nb in idx else np.zeros(N)
        band = np.abs(z - bnd) < 10
        nb_band = int(band.sum())
        if nb_band == 0:
            rows.append(dict(pair=na + "|" + nb, bnd=round(bnd, 1), n=0, blend=0.0, gap=None, absent=True)); continue
        live = (wa + wb) > 0.5          # 只统计真正由这两段驱动的顶点
        both = (np.minimum(wa, wb) > 0.08)[band & live]
        rows.append(dict(pair=na + "|" + nb, bnd=round(bnd, 1), n=nb_band,
                         blend=round(float(both.mean()) * 100, 1) if (band & live).sum() else 0.0,
                         live=int((band & live).sum()),
                         gap=round(float(max(wa.sum(), 1e-6) / max(wb.sum(), 1e-6)), 2) if min(wa.sum(), wb.sum()) > 0 else None,
                         absent=bool(min(wa.sum(), wb.sum()) <= 0)))
    legs = z > 0; legs &= z < 300
    mx = W[legs].max(1) if legs.sum() else np.zeros(1)
    out["sides"][side] = dict(segs=[s[1] for s in segs], rows=rows,
                              single_pct=round(float((mx >= 0.95).mean()) * 100, 1))
print("CHAINJSON " + json.dumps(out, ensure_ascii=False))
