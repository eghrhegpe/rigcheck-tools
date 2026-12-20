"""颈部过渡带重建：把 head 件里「跨整条脊柱」的宽混合换成 004→005→006 的单链斜坡。

为什么（ADR §二十.26）：matsuri 头部顶点被自动权重摊到 spine.001–004 四根骨
（0.31/0.29/0.27/0.13），弯脊柱时这些「腰骨」跟着拽头皮，单骨 -70° 也拉出 3.5–5.2×。
不是硬断层（两端权重差中位 0.047、和均为 1.0），是混合跨得太远。

用法：
  blender -b A.blend --python neck_ramp.py -- --part head --out B.blend \
      --lo 0.60 --hi 0.76 --bones DEF-spine.004,DEF-spine.005,DEF-spine.006 --iters 2
"""
import sys, os

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.weight import group_name_map  # noqa: E402
from core.mesh_scan import mesh_edges  # noqa: E402
from rigcheck_util import parse_kv_argv


def ramp(t):
    """t=0 → 100% 低骨；t=1 → 100% 高骨；中途两段线性接力，最多 2 个影响。"""
    if t <= 0.5:
        return {0: 1.0 - 2.0 * t, 1: 2.0 * t}
    return {1: 2.0 - 2.0 * t, 2: 2.0 * t - 1.0}


def main():
    o = parse_kv_argv()
    part = str(o.get("part", "head"))
    lo, hi = float(o.get("lo", 0.60)), float(o.get("hi", 0.76))
    bones = [b.strip() for b in str(o.get("bones", "DEF-spine.004,DEF-spine.005,DEF-spine.006")).split(",")]
    iters = int(o.get("iters", 2))
    out = str(o.get("out", ""))
    ob = bpy.data.objects.get(part)
    if ob is None or not out:
        print("NECK_RAMP 需要 --part 与 --out", file=sys.stderr)
        return 2
    gname = group_name_map(ob)
    for b in bones:
        if b not in gname.values():
            print("NECK_RAMP 缺权重组 %s" % b, file=sys.stderr)
            return 2
    gi = {b: ob.vertex_groups[b] for b in bones}
    z = np.array([v.co.z for v in ob.data.vertices])
    n = len(z)
    # 纯脊柱链顶点（脊柱骨权重和 ≥0.95）；脸/下颌/眼眉的局部权重不碰
    spine_sum = np.zeros(n)
    for vi, v in enumerate(ob.data.vertices):
        spine_sum[vi] = sum(g.weight for g in v.groups
                            if gname.get(g.group, "").startswith("DEF-spine"))
    target = [vi for vi in range(n) if spine_sum[vi] >= 0.95 and lo - 0.02 <= z[vi] <= hi + 0.02]
    print("NECK_RAMP part=%s 目标顶点 %d / %d（脊柱链权重≥0.95，z %.2f–%.2f）"
          % (part, len(target), n, lo, hi))
    W = {vi: {b: 0.0 for b in bones} for vi in target}
    for vi in target:
        v = ob.data.vertices[vi]
        for g in v.groups:
            nm = gname.get(g.group, "")
            if nm in W[vi]:
                W[vi][nm] = g.weight
        for g in list(v.groups):
            nm = gname.get(g.group, "")
            if nm not in W[vi]:
                try:
                    ob.vertex_groups[nm].remove([vi])
                except RuntimeError:
                    pass
    for vi in target:
        t = min(max((z[vi] - lo) / max(hi - lo, 1e-6), 0.0), 1.0)
        W[vi] = {bones[i]: w for i, w in ramp(t).items() if w > 1e-4}
        for b, w in W[vi].items():
            gi[b].add([vi], w, "REPLACE")
    # 权重 Laplacian：只在目标顶点的一环内扩散，脸不动
    nb = {vi: [] for vi in range(n)}
    for a, b in mesh_edges(ob.data):
        a, b = int(a), int(b)
        nb[a].append(b)
        nb[b].append(a)
    tgt = set(target)
    for _ in range(max(0, iters)):
        new = {}
        for vi in target:
            acc = dict(W[vi])
            cnt = 1
            for x in nb[vi]:
                if x not in tgt:
                    continue
                for b in bones:
                    acc[b] = acc.get(b, 0.0) + W[x].get(b, 0.0)
                cnt += 1
            tot = sum(acc.values()) or 1.0
            new[vi] = {b: w / tot for b, w in acc.items() if w / tot > 1e-4}
        W.update(new)
        for vi in target:
            for b in bones:
                val = W[vi].get(b, 0.0)
                gi[b].add([vi], val, "REPLACE")
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("NECK_RAMP saved %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
