"""bone_extent.py — 每根骨「实际占了哪块空间」：顶点数 + 包围盒(mm) + 离骨轴均值

    blender -b asset.blend -P bone_extent.py -- [--tol 0.08]

硬分段资产最该先看这张表：如果 upper_arm.L 的包围盒横跨整个躯干，
那问题就不是「几个点绑错」，而是整块领地错位。
"""
import sys

import bpy
import numpy as np


def opts():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    kv = {}
    for i in range(0, len(a) - 1, 2):
        kv[a[i].lstrip("-")] = a[i + 1]
    return kv


def mesh_children(arm):
    return [ob for ob in bpy.data.objects if ob.type == "MESH"
            and any(m.type == "ARMATURE" and getattr(m, "object", None) == arm for m in ob.modifiers)]


def main():
    o = opts()
    tol = float(o.get("tol", 0.08))
    arms = [a for a in bpy.data.objects if a.type == "ARMATURE" and mesh_children(a)]
    arms.sort(key=lambda a: len([b for b in a.data.bones if b.use_deform]), reverse=True)
    arm = arms[0]
    segs = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in arm.data.bones}

    print(f"{'bone':<14}{'verts':>8}{'far>%dmm' % int(tol * 1000):>10}"
          f"{'mean_d':>8}{'max_d':>8}   bbox mm (x / y / z)")
    for ob in mesh_children(arm):
        me = ob.data
        n = len(me.vertices)
        co = np.empty(n * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        names = [g.name for g in ob.vertex_groups]
        # 只认骨架里真有的骨名：莲的 Head/Top 上还挂着 SEL_Hair / SEL_Sleeve_L 这类
        # 「选区记录」组（权重也是 1.0），不排除的话它们会抢走主导权，
        # 距离列算出来是「到原点几米」的假数。
        bone_names = set(segs)
        dom = np.full(n, -1, dtype=np.int32)
        for v in me.vertices:
            best, bw = -1, 0.0
            for g in v.groups:
                if g.weight > bw and names[g.group] in bone_names:
                    best, bw = g.group, g.weight
            dom[v.index] = best
        print(f"\nMESH {ob.name} verts={n}")
        for gi, name in enumerate(names):
            idx = np.nonzero(dom == gi)[0]
            if len(idx) == 0:
                continue
            h, t = segs.get(name, (np.zeros(3), np.zeros(3)))
            d = t - h
            L2 = float(d @ d) or 1e-9
            p = co[idx] - h
            u = np.clip((p @ d) / L2, 0.0, 1.0)
            dist = np.linalg.norm(p - u[:, None] * d, axis=1)
            lo, hi = co[idx].min(0) * 1000, co[idx].max(0) * 1000
            print(f"{name:<14}{len(idx):>8}{int((dist > tol).sum()):>10}"
                  f"{dist.mean() * 1000:>8.0f}{dist.max() * 1000:>8.0f}   "
                  f"x[{lo[0]:>5.0f},{hi[0]:>5.0f}] y[{lo[1]:>5.0f},{hi[1]:>5.0f}] z[{lo[2]:>5.0f},{hi[2]:>5.0f}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
