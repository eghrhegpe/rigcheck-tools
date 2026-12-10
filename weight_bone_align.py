"""权重—骨架对应性体检：每个顶点组里 w>=0.5 的顶点，到本骨骨段的距离分布。

**报告用，不作判据。** 2026-12-10 标定失败：MMD 商用参照 `barb` 也被判出 49 个
"p50>40mm" 的组（最大 316mm），因为裙摆/头发/头这类大片几何本来就离所属骨很远。
把它当门禁会误伤全部正常件；它只能用来「同一件改前改后对比」，或看极端离群组。

用法： blender -b --factory-startup --python weight_bone_align.py -- <blend> [min_n] [p50_mm]
输出：每组一行，末行 SUMMARY
"""
import sys
import bpy
import numpy as np

args = sys.argv[sys.argv.index("--") + 1:]
path = args[0]
MIN_N = int(args[1]) if len(args) > 1 else 20
P50_LIMIT = float(args[2]) if len(args) > 2 else 40.0

bpy.ops.wm.open_mainfile(filepath=path)
rig = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
mesh = max([o for o in bpy.data.objects if o.type == 'MESH'
            and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)],
           key=lambda o: len(o.data.vertices))
mw = np.array(mesh.matrix_world)
V = (mw[:3, :3] @ np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float).T).T + mw[:3, 3]
gn = [g.name for g in mesh.vertex_groups]

rows = []
empty = []
for gi, nm in enumerate(gn):
    if nm not in rig.data.bones:
        continue
    b = rig.data.bones[nm]
    a = np.array(rig.matrix_world @ b.head_local)
    t = np.array(rig.matrix_world @ b.tail_local)
    ab = t - a
    idx = [i for i, v in enumerate(mesh.data.vertices)
           if any(g.group == gi and g.weight >= 0.5 for g in v.groups)]
    if not idx:
        empty.append(nm)
        continue
    if len(idx) < MIN_N:
        continue
    P = V[idx]
    tt = np.clip(((P - a) @ ab) / max(ab @ ab, 1e-9), 0, 1)
    d = np.linalg.norm(P - (a + tt[:, None] * ab), axis=1) * 1000
    rows.append((nm, len(idx), float(np.median(d)), float(np.percentile(d, 95)), float(d.max())))

rows.sort(key=lambda r: -r[2])
bad = [r for r in rows if r[2] > P50_LIMIT]
print("ALIGNREPORT %s mesh=%s verts=%d bones=%d groups=%d"
      % (path.split('/')[-1], mesh.name, len(mesh.data.vertices), len(rig.data.bones), len(gn)))
print("  有 w>=0.5 顶点且 n>=%d 的组: %d ; p50 > %.0fmm 的组: %d ; 完全空的组: %d"
      % (MIN_N, len(rows), P50_LIMIT, len(bad), len(empty)))
for r in rows[:12]:
    flag = "BAD " if r[2] > P50_LIMIT else "ok  "
    print("  %s%-22s n=%-5d dist p50=%.1f p95=%.1f max=%.1f mm" % (flag, r[0], r[1], r[2], r[3], r[4]))
print("  EMPTY(无 w>=0.5 顶点): %s%s" % (", ".join(empty[:12]), " ..." if len(empty) > 12 else ""))
print("SUMMARY bad=%d rows=%d empty=%d total=%d" % (len(bad), len(rows), len(empty), len(gn)))
