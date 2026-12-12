"""part_gap.py — 件间最小距离体检：抓「悬浮/脱离」这类纯深度错误

    blender -b x.blend -P _rigcheck/part_gap.py -- [--tol 20] [--json r.json] [--top 10]

为什么有（2026-12-07）：`view_selfcheck` 的 C0–C6 只吃图，实测把蝴蝶结沿 Y 平移 30mm
（front 剪影完全不变）后仍然 PASS——正交剪影无法表达深度偏移：视觉外壳回投影是恒等的。
本工具从 **3D 顶点** 直接量：每个件到「其它所有件」的最小距离，超过 tol 就是脱离。

口径：距离是顶点到最近面的距离（世界空间，米→mm）；只报不做语义判断。
已知豁免：`--ignore` 可传件名前缀（如头发、眼球这类本来就悬在头皮外的件）。
"""
import argparse
import json
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree


def parse():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tol", type=float, default=20.0, help="判定脱离的距离阈值（mm），默认 20")
    ap.add_argument("--json", default="")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--ignore", default="", help="逗号分隔的件名前缀，命中即跳过")
    ap.add_argument("--class-tol", default="",
                    help='按件名前缀放宽阈值："SkirtBow=18,Teacher=15"（未命中用 --tol）')
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    return ap.parse_args(argv)


def main():
    a = parse()
    objs = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 0]
    # 默认跳过 Rigify 控件件（WGT-*：骨形可视化网格，本就在骨骼旁边、不是交付件）
    ign = ["WGT-"] + [s for s in a.ignore.split(",") if s]
    ctol = []
    for part in a.class_tol.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            ctol.append((k.strip(), float(v)))

    def tol_for(name):
        for pre, v in ctol:
            if name.startswith(pre):
                return v
        return a.tol

    def tree_of(o):
        vs = [o.matrix_world @ v.co for v in o.data.vertices]
        ps = [p.vertices[:] for p in o.data.polygons]
        return BVHTree.FromPolygons(vs, ps, all_triangles=False)

    trees = {o.name: tree_of(o) for o in objs}
    out, fails = {}, []
    for o in objs:
        if any(o.name.startswith(s) for s in ign):
            continue
        if len(objs) == 1:
            break
        best = 1e9
        for v in o.data.vertices:
            co = o.matrix_world @ v.co
            for nm, t in trees.items():
                if nm == o.name:
                    continue
                loc, nor, idx, d = t.find_nearest(co)
                if d is not None and d < best:
                    best = d
        if best >= 1e8:
            continue
        out[o.name] = round(best * 1000, 1)
        if best * 1000 > tol_for(o.name):
            fails.append((o.name, out[o.name]))

    fails.sort(key=lambda t: -t[1])
    print("PART_GAP tol=%.1fmm（分类阈值 %s）件数=%d 脱离=%d"
          % (a.tol, a.class_tol or "-", len(out), len(fails)))
    if not out:
        print("  SKIP 单件资产（跳过 WGT 控件件后只剩 ≤1 个件）：件间距离无意义，先拆件再跑")
        raise SystemExit(0)
    for nm, g in fails[:a.top]:
        print("  FAIL %-28s 最近件距 %.1fmm" % (nm, g))
    worst = sorted(out.items(), key=lambda t: -t[1])[:3]
    print("  最远三件:", ", ".join("%s %.1fmm" % t for t in worst))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"tol_mm": a.tol, "class_tol": a.class_tol, "gaps_mm": out, "fails": fails}, f, ensure_ascii=False, indent=1)
    raise SystemExit(1 if fails else 0)


if __name__ == "__main__":
    main()
