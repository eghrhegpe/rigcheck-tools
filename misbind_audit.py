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
from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）
from riglib import mesh_children  # noqa: E402  （曾四处逐字重复，收敛 riglib）

MISBIND_AUDIT_REV = 1   # 判据版本（随 --out 读数固化，R43-F7）


def main():
    o = opts()
    tol = float(o.get("tol", 0.1))
    out = o.get("out")
    quiet = "quiet" in o
    doc = {"tool_rev": MISBIND_AUDIT_REV, "tol_m": tol, "meshes": []}
    arms = [a for a in bpy.data.objects if a.type == "ARMATURE" and mesh_children(a)]
    if not arms:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    arms.sort(key=lambda a: len([b for b in a.data.bones if b.use_deform]), reverse=True)
    arm = arms[0]
    segs = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in arm.data.bones}
    if not quiet:
        print(f"BONES {len(arm.data.bones)}: " + ", ".join(b.name for b in arm.data.bones))
    doc["arm"] = arm.name
    doc["n_bones"] = len(arm.data.bones)

    bad, total, over_total = {}, 0, 0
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

        mesh_over = 0
        for gi, name in enumerate(names):
            idx = np.nonzero(dom == gi)[0]
            if len(idx) == 0 or name not in segs:
                continue
            h, t = segs[name]
            d = t - h
            L2 = float(d @ d) or 1e-9
            p = co[idx] - h
            u = np.clip((p @ d) / L2, 0.0, 1.0)
            dist = np.linalg.norm(p - u[:, None] * d, axis=1)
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
    if out:
        p = Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"json → {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
