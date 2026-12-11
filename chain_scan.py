import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import bpy, sys, json, numpy as np
# CHAIN_COVERAGE 前置门扫描：逐件逐侧给出每根腿骨的分段覆盖与裁决
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import chain as CH
_a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if _a:
    bpy.ops.wm.open_mainfile(filepath=_a[0])
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
arm = [m for m in ob.modifiers if m.type == 'ARMATURE'][0].object
groups = {g.name: g.index for g in ob.vertex_groups}
W = np.zeros((len(ob.data.vertices), len(ob.vertex_groups)))
for i, v in enumerate(ob.data.vertices):
    for g in v.groups: W[i, g.group] = g.weight
bone_geo = {b.name: (b.head_local.z * 1000, b.tail_local.z * 1000) for b in arm.data.bones}
out = {"file": bpy.data.filepath.split("/")[-1], "sides": {}}
for side in ("L", "R"):
    res = {}
    for kind in ("thigh", "shin", "foot"):
        segs = CH.resolve(kind, side, bone_geo, groups)
        cov = CH.coverage(segs, W)
        v, why = CH.chain_verdict(cov)
        res[kind] = {"verdict": v, "why": why,
                     "segs": [{"n": r["name"].replace("DEF-", ""), "share": r["share"], "v": r["verts"]} for r in cov]}
    out["sides"][side] = res
print("CHAINSCAN " + json.dumps(out, ensure_ascii=False))
