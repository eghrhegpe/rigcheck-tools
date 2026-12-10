"""裁到每顶点 ≤N 个权重（默认 4）：实时端只解析 4 个，离线必须先按同一规则裁（2026-12-10 四十一轮）

用法: ... -- <in.blend> <out.blend> [--max 4] [--floor 1e-4]

为什么：`weight_influence_audit` 在 `rinze_u4` 上量到 **3,991 顶点超过 4 个影响**（最多 7 个，
`skin_肌_08` 495 个、`cloth_top_Gis_01` 2,479 个）。Blender 里 8 权重全用，导出到只读 4 权重的
运行时会被实现各自裁断——"离线绿、运行态不一致"正是这么来的。裁在离线，判词就要面对同一组数。

口径：保 top-N（按权重），其余丢弃后重新归一化（和为 1）。裁完必须重跑抬臂/前抬/跨件——
裁重了形变会掉，裁轻了等于没裁。
"""
import sys

import bpy

sys.path.insert(0, '/home/user/dev/AI-3d-model-library/_rigcheck')
from weight_ops import objects_by_prefix, vertex_weights, apply_weights  # noqa: E402


def main(argv):
    src, out = argv[0], argv[1]
    o = {"max": 4, "floor": 1e-4}
    i = 2
    while i < len(argv):
        if argv[i] == "--max":
            o["max"] = int(argv[i + 1])
            i += 2
            continue
        if argv[i] == "--floor":
            o["floor"] = float(argv[i + 1])
            i += 2
            continue
        i += 1
    bpy.ops.wm.open_mainfile(filepath=src)
    parts = objects_by_prefix(bpy.data.objects, [''], 'weight_prune4:全部网格')
    tot = 0
    for p in parts:
        W = vertex_weights(p)
        n = 0
        for i2, w in enumerate(W):
            live = {b: v for b, v in w.items() if v > o["floor"]}
            if len(live) <= o["max"]:
                continue
            keep = dict(sorted(live.items(), key=lambda kv: -kv[1])[:o["max"]])
            s = sum(keep.values()) or 1.0
            W[i2] = {b: v / s for b, v in keep.items()}
            n += 1
        if n:
            apply_weights(p, W)
            tot += n
            print("WP4 %-22s pruned=%d" % (p.name, n))
    print("WP4 total pruned=%d max=%d" % (tot, o["max"]))
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("WP4 saved")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:]))
