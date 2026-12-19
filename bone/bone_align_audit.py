# -*- coding: utf-8 -*-
"""bone_align_audit.py — 骨-网格对齐度体检（骨在不在肉里）

    blender -b asset.blend --python bone_align_audit.py -- [--json r.json] [--samples 7]

判据：
  沿每根 DEF 骨取 N 个采样点，找最近网格顶点：
    dist_mm  = 采样点到最近顶点距离（越小越贴近表面，理想 0.5–2 cm 量级）
    inside   = 最近顶点法线是否背离采样点（dot(normal, p - v) < 0 → 骨在体内侧）

2026-12-19 修：原来的 `> 0` 把内外判反了——正常朝外法线下，体内点的 (p - v) 与法线反向，
点积为负。现在 `inside_by_normal` 按 `< 0` 判，且法线用逆转置矩阵变换（非均匀缩放下
直接乘 3x3 会歪）。

仍只是**局部启发式**：最近顶点不是最近三角面、翻面壳会把符号反过来。判词只作诊断，
不能单凭它给「骨在体内/体外」下确定性结论（要看 bone_inside / bone_solid / bone_cover）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
try:                      # 纯函数（inside_by_normal）要给 selftest 用，bpy 不在也能 import
    import bpy            # noqa: F401
    from mathutils import kdtree
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
    kdtree = None


def inside_by_normal(p, co, normal):
    """朝外法线下：采样点 p 在表面顶点 co 的内侧 ⇔ (p-co)·n < 0（dot==0 算外侧）。"""
    return float((p - co).dot(normal)) < 0.0


def _args():
    from core.cli import spec   # 本地导入：脚本自举顺序不受影响
    o = spec(defaults={'json': '', 'samples': 7}, options={'json': 'json', 'samples': 'samples'}, casts={'samples': int})
    return o["json"], o["samples"]


def main() -> int:
    json_out, samples = _args()
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    arm = max(arms, key=lambda a: sum(1 for b in a.data.bones if b.name.startswith("DEF-")))
    body = max([o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 500
                and not o.name.startswith("WGT-")], key=lambda o: len(o.data.vertices))
    mw = body.matrix_world
    verts = [mw @ v.co for v in body.data.vertices]
    # 法线按逆转置变换（非均匀缩放/带切变时直接乘 3x3 会把法线转歪）
    nm = mw.to_3x3().inverted().transposed()
    normals = [(nm @ v.normal).normalized() for v in body.data.vertices]
    kd = kdtree.KDTree(len(verts))
    for i, v in enumerate(verts):
        kd.insert(v, i)
    kd.balance()

    rows = {}
    for b in arm.data.bones:
        if not b.name.startswith("DEF-"):
            continue
        h = arm.matrix_world @ b.head_local
        t = arm.matrix_world @ b.tail_local
        ds, ins = [], []
        for i in range(samples):
            p = h + (t - h) * (i / (samples - 1))
            co_, idx, dist = kd.find(p)
            ds.append(dist * 1000)
            ins.append(inside_by_normal(p, co_, normals[idx]))
        rows[b.name] = {"dist_mean_mm": round(sum(ds) / len(ds), 1),
                        "dist_max_mm": round(max(ds), 1),
                        "inside_ratio": round(sum(ins) / len(ins), 2),
                        "len_mm": round((t - h).length * 1000, 1)}

    key_bones = [k for k in rows if any(tag in k for tag in
                ("shoulder", "upper_arm", "forearm", "hand", "thigh", "shin", "spine.002"))]
    print("ALIGN", Path(bpy.data.filepath).name)
    for k in sorted(key_bones):
        r = rows[k]
        print("  %-20s len=%5.1f dist=%5.1f/%5.1f inside=%.2f" %
              (k, r["len_mm"], r["dist_mean_mm"], r["dist_max_mm"], r["inside_ratio"]))
    bad = [k for k, r in rows.items() if r["inside_ratio"] < 0.6 or r["dist_mean_mm"] > 25]
    print("BAD_BONES %d %s" % (len(bad), sorted(bad)[:12]))
    if json_out:
        write_json(Path(json_out), {"asset": Path(bpy.data.filepath).name,
                                              "rows": rows, "bad": bad}, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
