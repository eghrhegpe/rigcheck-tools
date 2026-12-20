"""weight_audit.py — 权重分布体检（无头 Blender）

    blender -b asset.blend --python weight_audit.py [-- --out r.json [--quiet]]

回答：权重是「硬分段」还是「平滑过渡」？
  - 每顶点影响骨数直方图（1 / 2 / 3 / 4 / >4）
  - 单骨 100% 顶点占比
  - 世界包围盒 / 场景单位 / 物体缩放（确认 mm 换算对不对）
  - 每根骨影响的最大权重和顶点数

R43-F7：`--out` 机读出口。此前的唯一出口是 print，run.py 的 DIGEST 靠
`("MESH ", "influences_per_vertex", …)` 这类**子串**抓摘要——改一句文案就静默断掉。
文本通道照旧保留（verbose 时仍是人看的逐行），JSON 才是交付判据通道。
`tool_rev` 随读数落盘：判据（单骨判定用的 1e-6 权重下限 / 直方图分箱）一改，
旧 JSON 的结论要能被认成过期。
"""
import json
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _rcu_os
import sys
from pathlib import Path

import bpy
from mathutils import Vector

from rigcheck_util import write_json, parse_kv_argv  # noqa: E402  （R9-F2：CLI 解析唯一实现）

WEIGHT_AUDIT_REV = 1   # 判据版本（随 --out 读数固化，R43-F7）
MIN_WEIGHT = 1e-6      # 计入影响骨的权重下限


def main():
    o = parse_kv_argv()
    out = o.get("out")
    quiet = "quiet" in o
    doc = {"tool_rev": WEIGHT_AUDIT_REV, "min_weight": MIN_WEIGHT, "meshes": []}
    if not quiet:
        print(f"UNITS scale_length={bpy.context.scene.unit_settings.scale_length} "
              f"system={bpy.context.scene.unit_settings.system}")
    recs = []
    for ob in [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 1000]:
        ws = [ob.matrix_world @ v.co for v in ob.data.vertices]
        mn = Vector((min(p.x for p in ws), min(p.y for p in ws), min(p.z for p in ws)))
        mx = Vector((max(p.x for p in ws), max(p.y for p in ws), max(p.z for p in ws)))
        size = mx - mn
        if not quiet:
            print(f"MESH {ob.name} verts={len(ob.data.vertices)} scale={tuple(round(s, 4) for s in ob.scale)} "
                  f"loc={tuple(round(s, 4) for s in ob.location)}")
            print(f"  world_bbox min={tuple(round(s, 4) for s in mn)} max={tuple(round(s, 4) for s in mx)} "
                  f"size={tuple(round(s, 4) for s in size)}")
        hist = {}
        single = 0
        bone_max = {}
        for v in ob.data.vertices:
            gs = [(ob.vertex_groups[g.group].name, g.weight) for g in v.groups if g.weight > MIN_WEIGHT]
            n = len(gs)
            hist[n] = hist.get(n, 0) + 1
            if n == 1:
                single += 1
            for name, w in gs:
                cur = bone_max.get(name, 0.0)
                if w > cur:
                    bone_max[name] = w
        total = len(ob.data.vertices)
        if not quiet:
            print("  influences_per_vertex: " + ", ".join(f"{k}骨={v}({v * 100.0 / total:.1f}%)" for k, v in sorted(hist.items())))
            print(f"  单骨100%占比 {single * 100.0 / total:.1f}%  ({single}/{total})")
            print("  per_bone_max_weight: " + ", ".join(f"{k}:{w:.3f}" for k, w in
                  sorted(bone_max.items(), key=lambda kv: -kv[1])[:20]))
        recs.append({
            "name": ob.name,
            "verts": total,
            "influences_per_vertex": {str(k): v for k, v in sorted(hist.items())},
            "single_bone_pct": round(100.0 * single / max(1, total), 2),
            "world_bbox": {"min": list(mn), "max": list(mx), "size": list(size)},
            "per_bone_max_weight": {k: round(w, 4) for k, w in
                                    sorted(bone_max.items(), key=lambda kv: -kv[1])[:20]},
        })
    doc["meshes"] = recs
    if out:
        print(f"json → {write_json(out, doc, indent=1)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
