# -*- coding: utf-8 -*-
"""core/part_features.py — 导出每个件的「几何 + 权重」特征，供 part_roles 做语义判定

    blender -b x.blend --python _rigcheck/part_features.py -- --json out.json

只读不写。特征刻意选「与命名无关」的量：
  - bbox（世界坐标）、z 跨度占身高比、x 半宽占身高比
  - 主导骨质量前 5（权重和，不是顶点计数）
  - 是否跨中线（|x|min 与 xmax 关于 0 对称）
  - 顶点数、是否 <RIGID_MAX_VERTS（控件件）
"""
from __future__ import annotations

import sys
from pathlib import Path

try:  # Blender 宿主；纯 Python 单测可先 stub bpy 再导入本模块
    import bpy  # noqa: F401
except Exception:  # noqa: BLE001
    bpy = None
import numpy as np

from proc_io import write_json  # noqa: E402
from rigcheck_util import parse_kv_argv
from core.scene_boot import pick_largest_armature  # noqa: E402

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
    xmin, xmax = float(P[:, 0].min()), float(P[:, 0].max())
    xw = xmax - xmin
    # 跨中线的"中线两侧各有多宽"必须**相对**：绝对 0.01 会让 1:100 缩放的同一件
    # 一个判 False 一个判 True（实测 0.001 尺度的躯干判 False，part_roles 就会
    # 按质心把它分到单侧）。2% 的 x 跨度约等于"两侧各有一个可见成分"。
    eps = 0.02 * xw if xw > 0 else 0.0
    zs = (float(P[:, 2].max()) - float(P[:, 2].min()))
    return {
        "name": m.name, "verts": n,
        "bbox": [round(float(P[:, 0].min()), 4), round(float(P[:, 0].max()), 4),
                 round(float(P[:, 1].min()), 4), round(float(P[:, 1].max()), 4),
                 round(float(P[:, 2].min()), 4), round(float(P[:, 2].max()), 4)],
        "zspan": round(zs / H, 4) if H > 0 else 0.0,
        "zhalf": round(zs / 2 / H, 4) if H > 0 else 0.0,
        "xspan": round(xw / H, 4) if H > 0 else 0.0,
        "crosses_mid": bool(xmin < -eps and xmax > eps),
        # side 用 bbox 中心而不是顶点均值：单侧件被顶点密度带偏时（95% 顶点挤在内侧），
        # 均值会跨过 0 给出反侧；bbox 中心只反映几何外形。跨中线件仍给 L/R，由 part_roles 归一。
        "side": ("L" if (xmin + xmax) / 2 > 0 else "R"),
        "top_bones": [[nm, round(w / tot, 3)] for nm, w in top],
        "height": round(H, 4),
    }


def features_map(meshes, bones):
    """mesh 列表 → {件名: 特征}（H 取全体高度，与 part_features.main 同口径）。"""
    allz = [(m.matrix_world @ v.co).z for m in meshes for v in m.data.vertices]
    H = (max(allz) - min(allz)) if allz else 1.0
    out = {}
    for m in meshes:
        f = features_for(m, H, bones)
        if f:
            out[m.name] = f
    return out


def role_classes(meshes, bones):
    """按几何 role 给出闸门用的形变桶。

    返回 (类映射, 差异清单, role 映射)：
      类映射   {件名: skin/hair/cloth/control}（按 role 判，判不出回落按名）
      差异清单 与「按件名分类」口径不同的件（core.partclass.diff 的几何版）
      role 映射 {件名: propose() 结果}
    """
    from core import part_roles as pr

    feats = features_map(meshes, bones)
    roles = {n: pr.propose(f) for n, f in feats.items()}
    names = list(feats)
    cls = pr.classify_parts(names, roles, use_roles=True)
    diff = pr.classify_diff(names, roles)
    return cls, diff, roles


def enable_role_classification(meshes, arm, *, tag="AUDIT"):
    """按几何 role 重分类、写入 core.partclass 唯一覆盖态，并打印差异清单。"""
    from core import partclass as pc

    bones = [b.name for b in arm.data.bones if b.use_deform]
    cls, diff, roles = role_classes(meshes, bones)
    pc.set_role_classes(cls)
    print("%s ROLECLASS 按几何 role 分类 %d 件，差异 %d 件"
          % (tag, len(cls), len(diff)))
    for d in diff:
        print("%s ROLECLASS %-24s role=%-14s conf=%-4s 按名=%-6s 按role=%s"
              % (tag, d["name"], d["role"], d["conf"], d["by_name"], d["by_role"]))
    return diff


def main(argv=None) -> int:
    """只在 `blender -b x.blend -P part_features.py -- --json out.json` 下跑。

    2026-12-12：这段原来在**模块级**——`breadth_ab` / `weight_rebind` 只要
    `import part_features` 就会当场跑一遍特征导出（写文件、还吃宿主脚本的 argv）。
    库函数 `features_for` 与脚本行为分开后，import 不再有副作用。
    """
    o = parse_kv_argv(argv)
    out = o.get("json")
    arm = pick_largest_armature()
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
        write_json(Path(out), rows, indent=1)
        print("FEATURES written", out, len(rows), "parts")
    return 0
