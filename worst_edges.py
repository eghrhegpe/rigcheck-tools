"""worst_edges.py — 定位形变最坏的边到底在哪、两端绑了什么骨

    blender -b asset.blend --python worst_edges.py -- --bone chest --axis X --deg 15 --top 8
"""
import sys

import bpy
import numpy as np
from mathutils import Matrix

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from riglib import edge_lengths  # noqa: E402  （探针边长规范实现）


def args():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    kv = {}
    for i in range(0, len(a) - 1, 2):
        kv[a[i].lstrip("-")] = a[i + 1]
    return kv.get("bone", "chest"), kv.get("axis", "X"), float(kv.get("deg", 15)), int(kv.get("top", 8))


def main():
    bone_name, axis, deg, top = args()
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    ob = next(o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 1000)
    me = ob.data
    nv, ne = len(me.vertices), len(me.edges)

    co = np.empty(nv * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    ed = np.empty(ne * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", ed)
    ed = ed.reshape(-1, 2)
    base_len = edge_lengths(co, ed)

    names = [g.name for g in ob.vertex_groups]
    dom = np.full(nv, -1, dtype=np.int32)
    wmax = np.zeros(nv, dtype=np.float64)
    for v in me.vertices:
        best, bw = -1, 0.0
        for g in v.groups:
            if g.weight > bw:
                best, bw = g.group, g.weight
        dom[v.index] = best
        wmax[v.index] = bw

    dg = bpy.context.evaluated_depsgraph_get()
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
        pb.rotation_mode = "XYZ"
    bpy.context.view_layer.update()
    rest = np.array([ob.matrix_world @ v.co for v in ob.evaluated_get(dg).data.vertices])

    pb = arm.pose.bones[bone_name]
    e = [0.0, 0.0, 0.0]
    e["XYZ".index(axis)] = np.deg2rad(deg)
    pb.rotation_euler = e
    bpy.context.view_layer.update()
    dg.update()
    posed = np.array([ob.matrix_world @ v.co for v in ob.evaluated_get(dg).data.vertices])

    new_len = edge_lengths(posed, ed)
    delta = (new_len - base_len) * 1000.0
    order = np.argsort(-delta)[:top]
    print(f"BONE {bone_name} {axis}{deg:+g}°  rest_height_z={rest[:, 2].min():.3f}..{rest[:, 2].max():.3f}")
    print(f"EDGES total={ne}  >9mm={(delta > 9).sum()} ({100.0 * (delta > 9).sum() / ne:.2f}%)")
    for i in order:
        a, b = ed[i]
        pa, pb_ = rest[a], rest[b]
        print(f"  d={delta[i]:8.2f}mm len {base_len[i] * 1000:6.2f}→{new_len[i] * 1000:8.2f}mm  "
              f"mid=({(pa[0] + pb_[0]) / 2:+.3f},{(pa[1] + pb_[1]) / 2:+.3f},{(pa[2] + pb_[2]) / 2:+.3f})  "
              f"gA={names[dom[a]] if dom[a] >= 0 else None}({wmax[a]:.2f}) gB={names[dom[b]] if dom[b] >= 0 else None}({wmax[b]:.2f})")
    # 按主导骨对统计超线边
    over = delta > 9
    pairs = {}
    for i in np.nonzero(over)[0]:
        ka = names[dom[ed[i, 0]]] if dom[ed[i, 0]] >= 0 else None
        kb = names[dom[ed[i, 1]]] if dom[ed[i, 1]] >= 0 else None
        key = tuple(sorted([str(ka), str(kb)]))
        pairs[key] = pairs.get(key, 0) + 1
    print("OVER_LIMIT_BY_BONE_PAIR")
    for k, v in sorted(pairs.items(), key=lambda kv: -kv[1])[:10]:
        print(f"  {k[0]} | {k[1]}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
