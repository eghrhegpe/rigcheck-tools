# -*- coding: utf-8 -*-
"""bone_align_audit.py — 骨-网格对齐度体检（骨在不在肉里）

    blender -b asset.blend --python bone_align_audit.py -- [--json r.json] [--samples 7]

判据：
  沿每根 DEF 骨取 N 个采样点，找**最近表面点**（世界坐标 BVH，按壳分桶）：
    dist_mm  = 采样点到最近壳表面的距离（越小越贴近表面，理想 0.5–2 cm 量级）
    inside   = 采样点是否落在**任一闭合壳**内部（世界面法线 dot(normal, p - loc) < 0）

  第三轮（2026-12-19）多壳语义：之前 inside 只看「最近那个面的法线」——有内衬/双层的
  模型里，外皮与内衬之间的骨（明明在肉里）最近面是内衬的外侧，被记成 outside。
  现在按壳分开建 BVH：dist 仍取全壳最近表面，inside 取「被任一闭合壳包住」，
  与 bone_inside 的「闭合壳证明」同一口径；场景里没有闭合壳（只有面片）时才退回
  最近面法线启发式，并在 JSON 里写 inside_method 说明用的哪条。

2026-12-19 修（第一轮）：原来的 `> 0` 把内外判反了——正常朝外法线下，体内点的
(p - v) 与法线反向，点积为负。

2026-12-19 修（第二轮）：原实现找最近**顶点**（KDTree）。粗网格上顶点只落在球坐标的
经纬格点上，骨到表面的真实距离 150mm 会被报成 300–500mm（到最近球顶点的弦），
阈值 25mm 把几乎全部骨误标 bad；现在改 BVH 最近表面点，法线取该三角面的面法线
（世界空间，随骨架/网格同一刚体变换不变）。网格取绑到骨架的 mesh_children（排除
WGT- 权重显示体），不再「全场景取顶点最多那一个」。

仍只是**局部启发式**：翻面壳会把符号反过来（法线方向取决于面绕序）。判词只作诊断，
不能单凭它给「骨在体内/体外」下确定性结论（要看 bone_inside / bone_solid / bone_cover）。
"""
from __future__ import annotations

import json
import sys

import numpy as np
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
try:                      # 纯函数（inside_by_normal）要给 selftest 用，bpy 不在也能 import
    import bpy            # noqa: F401
    from mathutils import Vector
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
    Vector = None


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
    if not arms:
        print("NO_ARMATURE", file=sys.stderr)
        return 2
    arm = max(arms, key=lambda a: sum(1 for b in a.data.bones if b.name.startswith("DEF-")))

    from riglib import mesh_children
    from bone_geom import bvh_from_world, mesh_topology, world_seg

    def _usable(m):
        if m.type != "MESH" or m.name.startswith("WGT-"):
            return False
        try:
            if m.hide_get():
                return False
        except RuntimeError:
            pass
        return len(m.data.polygons) > 0

    meshes = [m for m in mesh_children(arm) if _usable(m)]
    if not meshes:            # 没绑到骨架（或绑了但没面）：退回场景里可见的非 WGT 网格
        meshes = [o for o in bpy.data.objects if _usable(o)]
    if not meshes:
        print("NO_MESH", file=sys.stderr)
        return 2
    # 按「壳」建 BVH：外壳决定遮包，内衬只贡献距离、不翻转 inside（见文件头第三轮说明）
    shells = []            # [(bvh, closed)]
    for m in meshes:
        topo = mesh_topology(m)                # 世界顶点 + 每壳面表 + 水密（bone_geom 唯一实现）
        for k, faces in topo["faces_by_shell"].items():
            if not faces:
                continue
            shells.append((bvh_from_world(topo["verts"], polys=faces),
                           bool(topo["closed"].get(k, False))))
    n_closed = sum(1 for _b, c in shells if c)
    method = "closed_shell_enclosure" if n_closed else "nearest_surface_normal"

    samples = max(2, int(samples))          # samples < 2 会让 i/(samples-1) 除零
    ts = [i / (samples - 1) for i in range(samples)]

    rows = {}
    for b in arm.data.bones:
        if not b.name.startswith("DEF-"):
            continue
        h, t = world_seg(arm, b)
        ds, ins = [], []
        for u in ts:
            p = h + (t - h) * u
            pv = Vector(p)
            best = None
            enclosed = False
            for bvh, closed in shells:
                loc, nrm, _idx, dist = bvh.find_nearest(pv)
                if loc is None or dist is None:
                    continue
                if best is None or dist < best[2]:
                    best = (loc, nrm, dist)
                if closed and inside_by_normal(pv, loc, nrm):
                    enclosed = True            # 落在任一闭合壳内 = 有皮包着
            if best is None:
                continue
            loc, nrm, dist = best
            ds.append(dist * 1000.0)
            ins.append(enclosed if n_closed else inside_by_normal(pv, loc, nrm))
        if not ds:
            continue
        rows[b.name] = {"dist_mean_mm": round(sum(ds) / len(ds), 1),
                        "dist_max_mm": round(max(ds), 1),
                        "inside_ratio": round(sum(ins) / len(ins), 2),
                        "len_mm": round(float(np.linalg.norm(t - h)) * 1000.0, 1)}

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
                                              "closed_shells": n_closed, "inside_method": method,
                                              "rows": rows, "bad": bad}, indent=1)
    return 0


if __name__ == "__main__":
    from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
    raise SystemExit(emit_rc(main() or 0))
