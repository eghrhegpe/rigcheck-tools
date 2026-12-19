# -*- coding: utf-8 -*-
"""pose_deform_extreme_probe.py — 极限姿态下的形变体检（Blender 入口，只读）。

为什么要它：glb_gate 只能证明权重**数据**合法（权重和为 1、无孤儿点、影响数 ≤4），
不能证明**形变**好看。单影响（rigid）绑定在静止姿态下和 4 影响完全一样，一弯膝就差
两个数量级——这个探针就是量那个差值。

做法：导入 glb → 把指定骨绕局部 X 旋转 N 度 → 取 evaluated mesh → 比较每条边
「变形后长度 / 静止长度」。跨主骨的边（两端顶部权重骨不同）单独统计：它们被拉爆，
就是撕裂/硬折的位置。

判据参考（2026-12-09 实测，DEF-shin.L 60°）：
  matsuri_tripo_animated（max_influences=1）：p99 4.6，max 166.9，>2x 边 1015 条
  fangnai_sym_animated（max_influences=4）：p99 1.26，max 10.4，>2x 边 69 条

用法（必须走 Blender，bpy 只在 Blender 内可用）：
  blender -b --factory-startup -P pose/pose_deform_extreme_probe.py -- <glb> <bone> <deg> [--json out]

退出码：0 = 测完（不管好坏）；2 = 参数/导入失败。判据留给调用方，本探针只出读数。
"""
from __future__ import annotations

import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from core.eval import evald  # noqa: E402
from core.mesh_scan import mesh_edges  # noqa: E402
from riglib import pick_biggest_mesh  # noqa: E402


def _args():
    raw = _argv()
    json_out = ""
    if "--json" in raw:
        i = raw.index("--json")
        json_out = raw[i + 1] if i + 1 < len(raw) else ""
        raw = raw[:i] + raw[i + 2:]
    min_mm = 0.0
    if "--min-mm" in raw:
        i = raw.index("--min-mm")
        min_mm = float(raw[i + 1])
        raw = raw[:i] + raw[i + 2:]
    if len(raw) < 3:
        print("用法: blender -b -P pose/pose_deform_extreme_probe.py -- <glb> <bone> <deg> [--json out]")
        raise SystemExit(2)
    return raw[0], raw[1], float(raw[2]), json_out, min_mm


def main() -> int:
    import bpy

    glb, bone_name, deg, json_out, min_mm = _args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=glb)
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        print("NO_ARMATURE")
        return 2
    body = pick_biggest_mesh([o for o in bpy.data.objects if o.type == "MESH"])
    if bone_name not in arms[0].pose.bones:
        print(f"NO_BONE {bone_name}")
        return 2
    pb = arms[0].pose.bones[bone_name]
    pb.rotation_mode = "XYZ"
    pb.rotation_euler = (math.radians(deg), 0.0, 0.0)
    bpy.context.view_layer.update()

    mw = body.matrix_world.copy()
    rest = [mw @ v.co for v in body.data.vertices]
    dom = []
    for v in body.data.vertices:
        best, bw = None, -1.0
        for g in v.groups:
            if g.weight > bw:
                bw, best = g.weight, g.group
        dom.append(best)

    posed = evald(body)
    ratios, seam, short = [], [], 0
    floor = max(1e-9, min_mm / 1000.0)
    for a, b in mesh_edges(body.data):
        a, b = int(a), int(b)
        r0 = (rest[a] - rest[b]).length
        if r0 < 1e-9:
            continue
        if r0 < floor:
            short += 1
            continue
        r = (posed[a] - posed[b]).length / r0
        ratios.append(r)
        if dom[a] != dom[b] and (r > 2 or r < 0.3):
            seam.append(r)

    s = sorted(ratios)

    def q(p):
        return round(s[min(len(s) - 1, int(p * (len(s) - 1)))], 3) if s else 0

    res = {"asset": bpy.path.basename(glb), "bone": bone_name, "deg": deg,
           "verts": len(body.data.vertices), "edges": len(ratios),
           "p50": q(.5), "p95": q(.95), "p99": q(.99),
           "max": round(s[-1], 2) if s else 0,
           "n_gt2": sum(1 for r in ratios if r > 2),
           "n_gt5": sum(1 for r in ratios if r > 5),
           "n_gt10": sum(1 for r in ratios if r > 10),
           "n_lt03": sum(1 for r in ratios if r < 0.3),
           "min_edge_mm": min_mm, "short_edges_skipped": short,
           "seam_edges": len(seam),
           "seam_max": round(max(seam), 2) if seam else 0,
           "vgroups": len(body.vertex_groups)}
    print("DEFORM " + json.dumps(res, ensure_ascii=False))
    if json_out:
        from pathlib import Path
        write_json(Path(json_out), res, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
