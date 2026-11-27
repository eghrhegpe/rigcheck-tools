"""binding_sanity.py — 权重到底是不是「就近分骨」：骨架几何 + 主导骨 vs 最近骨的对照表

    blender -b asset.blend -P binding_sanity.py -- [--sample 30000]

判断一个硬分段资产该怎么修，先要知道它是「就近分错了几处」还是「整体对不上」：
如果绝大多数顶点的主导骨都不是空间上最近的骨，那任何「改几个点」的方案都只是补丁。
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
    sample = int(o.get("sample", 30000))
    arms = [a for a in bpy.data.objects if a.type == "ARMATURE" and mesh_children(a)]
    arms.sort(key=lambda a: len([b for b in a.data.bones if b.use_deform]), reverse=True)
    arm = arms[0]

    print("BONES (head → tail, mm):")
    for b in arm.data.bones:
        h, t = np.array(b.head_local) * 1000, np.array(b.tail_local) * 1000
        print(f"  {b.name:<14} {np.round(h).astype(int)} → {np.round(t).astype(int)}  "
              f"len={np.linalg.norm(t - h):.0f}mm parent={b.parent.name if b.parent else '-'}")

    segs = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in arm.data.bones}
    for ob in mesh_children(arm):
        me = ob.data
        n = len(me.vertices)
        co = np.empty(n * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        names = [g.name for g in ob.vertex_groups]
        dom = np.full(n, -1, dtype=np.int32)
        for v in me.vertices:
            best, bw = -1, 0.0
            for g in v.groups:
                if g.weight > bw:
                    best, bw = g.group, g.weight
            dom[v.index] = best

        print(f"\nMESH {ob.name} verts={n} groups={len(names)}")

        # 距离矩阵（17 × n），算每个顶点最近的骨
        D = np.empty((len(names), n), dtype=np.float32)
        for gi, name in enumerate(names):
            h, t = segs[name]
            d = t - h
            L2 = float(d @ d) or 1e-9
            p = co - h
            u = np.clip((p @ d) / L2, 0.0, 1.0)
            D[gi] = np.linalg.norm(p - u[:, None] * d, axis=1)
        near = D.argmin(0)

        same = int((dom == near).sum())
        print(f"  主导骨 == 最近骨: {same} / {n} ({100.0 * same / n:.1f}%)")

        step = max(1, n // sample)
        ss = np.arange(0, n, step)
        pairs = {}
        for i in ss:
            if dom[i] < 0:
                continue
            k = (names[dom[i]], names[near[i]])
            pairs[k] = pairs.get(k, 0) + 1
        print("  抽样对照（主导骨 ← 空间最近骨）次数前 15:")
        for (a, b), c in sorted(pairs.items(), key=lambda kv: -kv[1])[:15]:
            mark = "" if a == b else "   ≠"
            print(f"    {a:<14} ← {b:<14} {c:>6}{mark}")

        print("  几个基准点:")
        probes = {
            "胸口正面中心": (0.00, -0.12, 0.05),
            "左袖": (0.16, -0.05, 0.05),
            "后发下摆": (-0.12, 0.30, -0.20),
            "左手": (0.13, 0.00, -0.18),
            "右脚": (-0.07, 0.19, -0.45),
        }
        for label, p in probes.items():
            p = np.array(p)
            d = np.linalg.norm(co - p, axis=1)
            i = int(d.argmin())
            top = sorted(((names[g.group], g.weight) for g in me.vertices[i].groups),
                         key=lambda x: -x[1])[:3]
            print(f"    {label:<10} 最近顶点#{i:<7} co={np.round(co[i] * 1000).astype(int)}mm "
                  f"dom={names[dom[i]]:<12} near={names[near[i]]:<12} "
                  f"w=" + ", ".join(f"{k}:{v:.2f}" for k, v in top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
