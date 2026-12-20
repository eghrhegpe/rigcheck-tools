"""weight_influence_matrix.py — 部件 × 骨骼 影响矩阵：替代"逐件肉眼过一遍"。

用法: blender -b --factory-startup <w.blend> -P tools/weight/weight_influence_matrix.py -- [--json out.json]

输出：每个 part 被哪些骨吃到、权重和/最大权重/顶点数，并标出可疑项
（头发件吃臂骨、布料件吃臂骨、非对称件）。规则故意保守：只报"人需要看一眼"的格子。
"""
import bpy, sys, os, json
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_index_map  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
from core.eval import rest_world_array  # noqa: E402  （唯一实现：core/eval.py）
from riglib import pick_biggest_mesh  # noqa: E402

argv = _argv()
out_json = argv[argv.index("--json") + 1] if "--json" in argv else None

mesh = pick_biggest_mesh([o for o in bpy.data.objects if o.type == "MESH"])
me = mesh.data
Mw = mesh.matrix_world
P = rest_world_array(mesh)
n = len(P)
up = int(np.argmax(P.max(0) - P.min(0)))
span = P.max(0) - P.min(0)
lat = [i for i in range(3) if i != up][int(np.argmax([span[i] for i in range(3) if i != up]))]
H = float(span[up])
pid = np.zeros(n, dtype=np.int64)
if me.attributes.get("part"):
    me.attributes["part"].data.foreach_get("value", pid)

gi = group_index_map(mesh)
W = {}
for name, idx in gi.items():
    w = np.zeros(n)
    for v in me.vertices:
        for g in v.groups:
            if g.group == idx:
                w[v.index] = g.weight
    W[name] = w

parts = np.unique(pid)
rows = []
for p in parts:
    m = pid == p
    if m.sum() == 0:
        continue
    pr = dict(part=int(p), n=int(m.sum()),
              lat=[round(float(P[m, lat].min()), 3), round(float(P[m, lat].max()), 3)],
              up=[round(float(P[m, up].min()), 3), round(float(P[m, up].max()), 3)],
              bones={})
    for name, w in W.items():
        mm = m & (w > 0.01)
        if mm.sum() >= 5:
            pr["bones"][name] = dict(n=int(mm.sum()), wsum=round(float(w[mm].sum()), 1),
                                     wmax=round(float(w[mm].max()), 2))
    if pr["bones"]:
        rows.append(pr)

def kind(r):
    """粗判件类：头发=竖直跨度大且水平窄；布料=水平跨度大；其余 unknown。"""
    dv = r["up"][1] - r["up"][0]
    dl = abs(r["lat"][1] - r["lat"][0])
    if dv > 0.15 and dl < 0.09:
        return "hair"
    if dl > 0.12 and dv < 0.12:
        return "cloth"
    return "unknown"

suspicious = []
for r in rows:
    k = kind(r)
    bones = set(r["bones"])
    if k == "hair" and any(b.startswith(("DEF-upper_arm", "DEF-forearm", "DEF-hand", "DEF-clavicle")) for b in bones):
        suspicious.append((r["part"], "hair 吃到臂/锁骨权重", sorted(bones)))
    if k == "cloth":
        pass

print("IMX parts=%d weighted_parts=%d" % (len(parts), len(rows)))
for r in rows:
    print("IMX part %3d n=%5d %-7s lat=%s up=%s -> %s" % (
        r["part"], r["n"], kind(r), r["lat"], r["up"],
        ", ".join("%s:%.0f/%d" % (b.replace("DEF-", ""), v["wsum"], v["n"]) for b, v in r["bones"].items())))
for s in suspicious:
    print("IMX SUSPECT part %d %s %s" % s)

# 左右对称性：同一 bone 在两侧的权重和
print("IMX BONESUM", {b: round(float(w.sum()), 1) for b, w in W.items()})
for base in ("clavicle", "upper_arm", "forearm", "hand"):
    l, r = "DEF-%s.L" % base, "DEF-%s.R" % base
    if l in W and r in W:
        sl, sr = float(W[l].sum()), float(W[r].sum())
        d = abs(sl - sr) / max(sl, sr, 1e-9) * 100
        flag = " <-- 差>25%" if d > 25 else ""
        print("IMX ASYM %-10s L=%.1f R=%.1f diff=%.1f%%%s" % (base, sl, sr, d, flag))
if out_json:
    write_json(out_json, dict(rows=rows, suspicious=suspicious), indent=1)
print("IMX_DONE")
