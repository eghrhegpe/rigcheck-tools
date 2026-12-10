"""mat_scan：列出网格的材质槽/面数/顶点占比/骨权重，用于「壳/材质分段」决策。"""
import json
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0]
bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH']
out = {}
for m in ms:
    me = m.data
    mats = [s.material.name if s.material else "(none)" for s in m.material_slots]
    vmat = np.full(len(me.vertices), -1)
    for p in me.polygons:
        for v in p.vertices:
            vmat[v] = p.material_index
    z = np.array([(m.matrix_world @ v.co).z for v in me.vertices]) * 1000.0
    vg = {g.name: g.index for g in m.vertex_groups}
    def wsum(names):
        idx = {vg[n] for n in names if n in vg}
        s = np.zeros(len(me.vertices))
        for v in me.vertices:
            s[v.index] = sum(g.weight for g in v.groups if g.group in idx)
        return s
    leg = wsum([f"DEF-foot.{s}" for s in "LR"] + [f"DEF-shin.{s}" for s in "LR"])
    rows = []
    for i in range(max(len(mats), 1)):
        sel = vmat == i
        if sel.sum() == 0:
            continue
        rows.append({"mat": mats[i] if i < len(mats) else "?", "verts": int(sel.sum()),
                     "zmin": round(float(z[sel].min()), 1), "zmax": round(float(z[sel].max()), 1),
                     "leg_w_mean": round(float(leg[sel].mean()), 2)})
    out[m.name] = {"verts": len(me.vertices), "polys": len(me.polygons), "mats": mats, "slots": rows}
json.dump(out, open("/tmp/matscan.json","w"), ensure_ascii=False); print("MATSCAN ok")
