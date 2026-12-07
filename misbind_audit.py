"""misbind_audit.py — 找出「被分到远处的骨」的顶点：权重与几何位置不符

    blender -b asset.blend --python misbind_audit.py -- [--tol 0.08] [--out r.json [--quiet]]

对每个顶点取其主导骨，算顶点到该骨线段（rest 空间）的距离；
超过 tol（米）记为可疑，按骨汇总。一个资产挂多个网格时全部统计，不要只看一个。

R43-F7：`--out` 机读出口。此前唯一出口是 print，run.py 的 DIGEST 用
`("MISBOUND", "max_dist")` 子串抓摘要——改文案即静默断掉。文本通道照旧保留，
JSON 才是交付判据通道；`tool_rev` 随读数落盘。
"""
import json
import sys
from pathlib import Path

import bpy

import numpy as np


import os as _rcu_os, sys as _rcu_sys
_rcu_sys.path.insert(0, _rcu_os.path.dirname(_rcu_os.path.abspath(__file__)))
from weight_util import dominant, group_names  # noqa: E402

from rigcheck_util import write_json, parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）
from limb_geom import seg_dist  # noqa: E402
from riglib import mesh_children, pick_armature, rest_coords  # noqa: E402  （曾四处逐字重复，收敛 riglib）

MISBIND_AUDIT_REV = 1   # 判据版本（随 --out 读数固化，R43-F7）


def scan(arm=None, meshes=None, tol=0.1, bones=None, quiet=True):
    """主导骨与几何位置不符的顶点扫描（`bind_audit` 也调这里，别在别处再写一份）。

    `bones` 给名字集合时只统计这些骨（用于「肢端骨越区」只看 hand/f_*/upper_arm…，
    不误报长裙挂 thigh、长发挂 spine.006 这类合法远距）。
    返回 dict：meshes / bones / over_total / over_pct。
    """
    arm = arm or pick_armature()
    if arm is None:
        raise RuntimeError("NO_ARMATURE_WITH_MESH")
    meshes = meshes if meshes is not None else mesh_children(arm)
    if not quiet:
        print(f"BONES {len(arm.data.bones)}: " + ", ".join(b.name for b in arm.data.bones))
    segs = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in arm.data.bones}
    doc = {"tool_rev": MISBIND_AUDIT_REV, "tol_m": tol, "arm": arm.name,
           "n_bones": len(arm.data.bones), "meshes": []}

    bad, total, over_total = {}, 0, 0
    for ob in meshes:
        me = ob.data
        n = len(me.vertices)
        co = rest_coords(ob)
        names = group_names(ob)
        dom = dominant(names, me.vertices)

        mesh_over = 0
        for gi, name in enumerate(names):
            idx = np.nonzero(dom == gi)[0]
            if bones is not None and name not in bones:
                continue
            if len(idx) == 0 or name not in segs:
                continue
            h, t = segs[name]
            dist = seg_dist(co[idx], h, t)
            over = int((dist > tol).sum())
            mesh_over += over
            cur = bad.setdefault(name, [0, 0.0, 0])
            cur[0] += over
            cur[1] = max(cur[1], float(dist.max()) if len(dist) else 0.0)
            cur[2] += len(idx)
        total += n
        over_total += mesh_over
        if not quiet:
            print(f"  MESH {ob.name:<20} verts={n:>7} over={mesh_over:>6} "
                  f"({100.0 * mesh_over / max(1, n):.1f}%)")
        doc["meshes"].append({"name": ob.name, "verts": n, "over": mesh_over,
                             "over_pct": round(100.0 * mesh_over / max(1, n), 2)})

    doc["total_verts"] = total
    doc["over_total"] = over_total
    doc["over_pct"] = round(100.0 * over_total / max(1, total), 2)
    doc["bones"] = [{"name": name, "over": c, "dominant_verts": tot,
                     "max_dist_mm": round(mx * 1000.0, 1)}
                    for name, (c, mx, tot) in sorted(bad.items(), key=lambda kv: -kv[1][1])]
    if not quiet:
        print(f"MISBOUND tol={tol:.3f}m  total_over={over_total} / {total} "
              f"({100.0 * over_total / max(1, total):.2f}%)")
        for name, (c, mx, tot) in sorted(bad.items(), key=lambda kv: -kv[1][1])[:10]:
            print(f"  {name:<14} over={c:>6}/{tot:<6} max_dist={mx * 1000:7.1f}mm")
    return doc


def main():
    o = opts()
    tol = float(o.get("tol", 0.1))
    out = o.get("out")
    quiet = "quiet" in o
    try:
        doc = scan(tol=tol, quiet=quiet)
    except RuntimeError:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    if out:
        print(f"json → {write_json(out, doc, indent=1)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
