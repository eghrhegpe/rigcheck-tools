# -*- coding: utf-8 -*-
"""bone_align_audit.py — 骨-网格对齐度体检（骨在不在肉里）

    blender -b asset.blend --python bone_align_audit.py -- [--json r.json] [--samples 7]

判据：
  沿每根 DEF 骨取 N 个采样点，找最近网格顶点：
    dist_mm  = 采样点到最近顶点距离（越小越贴近表面，理想 0.5–2 cm 量级）
    inside   = 最近顶点法线是否朝向采样点（dot(normal, p - v) > 0 → 骨在体内侧）
  一根骨多数采样点 outside（inside=False 且 dist 大）说明骨头跑到皮外，摆 pose 必崩。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
from mathutils import kdtree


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
    normals = [(mw.to_3x3() @ v.normal).normalized() for v in body.data.vertices]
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
            ins.append((p - co_).normalized().dot(normals[idx]) > 0)
        rows[b.name] = {"dist_mean_mm": round(sum(ds) / len(ds), 1),
                        "dist_max_mm": round(max(ds), 1),
                        "inside_ratio": round(sum(ins) / len(ins), 2),
                        "len_mm": round(b.length * 1000, 1)}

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
        Path(json_out).write_text(json.dumps({"asset": Path(bpy.data.filepath).name,
                                              "rows": rows, "bad": bad}, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
