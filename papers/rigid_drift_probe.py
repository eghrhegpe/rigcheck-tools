"""刚性错位探针：G6 看不见的"整件被搬到错骨头上"。

判据（不需要摆姿势）：
  每件取权重占比最高的骨 top，量 rest 下"件质心 → top 骨线段"距离 d_top，
  再量"件质心 → 全部 DEF 骨线段"的最近距离 d_min。
  ratio = d_top / max(d_min, 1mm)。ratio 大 ⇒ 这件被挂在了离自己很远的骨头上，
  动起来会整块飞走/跟着别人走，但**边长不变**（G6 的 p99.9 抓不到）。

输出每件一行 + 全件 ratio 的 p95 / max。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from proc_io import write_json  # noqa: E402
from rigcheck_util import seg_dist  # noqa: E402

import bpy, json, math
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
out = None
if "--out" in argv:
    out = argv[argv.index("--out") + 1]


arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
if arm is None:
    print("[drift] 无骨架"); sys.exit(1)

bones = []
for b in arm.data.bones:
    if not b.use_deform:
        continue
    a = arm.matrix_world @ b.head_local
    c = arm.matrix_world @ b.tail_local
    bones.append((b.name, a, c))

rows = []
for ob in bpy.data.objects:
    if ob.type != "MESH":
        continue
    me = ob.data
    if not me.vertices:
        continue
    M = ob.matrix_world
    centroid = sum((M @ v.co for v in me.vertices), Vector()) / len(me.vertices)
    tot = {}
    for v in me.vertices:
        for g in v.groups:
            n = ob.vertex_groups[g.group].name
            if g.weight > 0:
                tot[n] = tot.get(n, 0.0) + g.weight
    if not tot:
        rows.append((ob.name, 0, None, None, None, len(me.vertices)))
        continue
    top = max(tot.items(), key=lambda kv: kv[1])[0]
    share = tot[top] / sum(tot.values())
    dmap = {n: seg_dist(centroid, a, c) for n, a, c in bones}
    d_top = dmap.get(top)
    d_min = min(dmap.values())
    if d_top is None:
        rows.append((ob.name, share, top, None, None, len(me.vertices)))
        continue
    rows.append((ob.name, share, top, d_top, d_top / max(d_min, 0.001), len(me.vertices)))

bad = [r for r in rows if r[4] is not None]
bad.sort(key=lambda r: -r[4])
rs = sorted(r[4] for r in bad)
p95 = rs[int(len(rs) * 0.95)] if rs else 0.0
print(f"[drift] 件数 {len(rows)}｜ratio p95 {p95:.2f}｜max {rs[-1]:.2f}" if rs else "[drift] 无权重件")
for r in bad[:6]:
    print(f"  {r[0]:<22} share {r[1]:.2f} top {r[2]:<16} d_top {r[3]*1000:6.0f}mm ratio {r[4]:.2f}")

if out:
    write_json(out, {"pieces": [{"name": r[0], "share": r[1], "top": r[2],
                           "d_top": r[3], "ratio": r[4], "nv": r[5]} for r in rows],
               "ratio_p95": p95, "ratio_max": rs[-1] if rs else None}, indent=1, ensure_ascii=True)
