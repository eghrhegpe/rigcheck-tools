# -*- coding: utf-8 -*-
"""part_features.py — 导出每个件的「几何 + 权重」特征，供 part_roles 做语义判定

    blender -b x.blend --python _rigcheck/part_features.py -- --json out.json

只读不写。特征刻意选「与命名无关」的量：
  - bbox（世界坐标）、z 跨度占身高比、x 半宽占身高比
  - 主导骨质量前 5（权重和，不是顶点计数）
  - 是否跨中线（|x|min 与 xmax 关于 0 对称）
  - 顶点数、是否 <RIGID_MAX_VERTS（控件件）
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import json, sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import parse_kv_argv

def features_for(m, H, bones):
    n = len(m.data.vertices)
    if not n:
        return None
    P = np.array([(m.matrix_world @ v.co)[:] for v in m.data.vertices], dtype=float)
    idx = {g.index: g.name for g in m.vertex_groups}
    mass = {}
    for v in m.data.vertices:
        for gr in v.groups:
            nm = idx.get(gr.group)
            if nm in bones and gr.weight > 0:
                mass[nm] = mass.get(nm, 0.0) + float(gr.weight)
    top = sorted(mass.items(), key=lambda kv: -kv[1])[:5]
    tot = sum(mass.values()) or 1.0
    return {
        "name": m.name, "verts": n,
        "bbox": [round(float(P[:, 0].min()), 4), round(float(P[:, 0].max()), 4),
                 round(float(P[:, 1].min()), 4), round(float(P[:, 1].max()), 4),
                 round(float(P[:, 2].min()), 4), round(float(P[:, 2].max()), 4)],
        "zspan": round(float(P[:, 2].max() - P[:, 2].min()) / H, 4),
        "zhalf": round(float(P[:, 2].max() - P[:, 2].min()) / 2 / H, 4),
        "xspan": round(float(P[:, 0].max() - P[:, 0].min()) / H, 4),
        "crosses_mid": bool(P[:, 0].min() < -0.01 and P[:, 0].max() > 0.01),
        "side": ("L" if P[:, 0].mean() > 0 else "R"),
        "top_bones": [[nm, round(w / tot, 3)] for nm, w in top],
        "height": round(H, 4),
    }


def main(argv=None) -> int:
    """只在 `blender -b x.blend -P part_features.py -- --json out.json` 下跑。

    2026-12-12：这段原来在**模块级**——`breadth_ab` / `weight_rebind` 只要
    `import part_features` 就会当场跑一遍特征导出（写文件、还吃宿主脚本的 argv）。
    库函数 `features_for` 与脚本行为分开后，import 不再有副作用。
    """
    o = parse_kv_argv(argv)
    out = o.get("json")
    arm = max((x for x in bpy.data.objects if x.type == "ARMATURE"), key=lambda a: len(a.data.bones))
    bones = [b.name for b in arm.data.bones if b.use_deform]
    meshes = [x for x in bpy.context.scene.objects if x.type == "MESH" and x.data]

    allz = [(m.matrix_world @ v.co).z for m in meshes for v in m.data.vertices]
    H = (max(allz) - min(allz)) if allz else 1.0

    rows = []
    for m in meshes:
        f = features_for(m, H, bones)
        if f is None:
            continue
        rows.append(f)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print("FEATURES written", out, len(rows), "parts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
