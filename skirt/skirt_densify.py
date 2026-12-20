"""裙骨换手处定向细分（skirt_densify）。

背景（ADR-009 §二十.235）：裙骨的超 gate 红不是"权重过渡带不够宽"，而是**换手处没有顶点**——
两类缺口：
  P1 裙腰：hips 与 SKIRT-* 在 z=533.7 一条 30mm 边上整段换手（SKIRT-ROOT X+45° 85.22mm）；
  P2 裙内：裙腰 -0 层与 -2 层用 64mm 长边直连，跨过 -1 层（SKIRT-4-2 Z+45° 33.08mm）。
权重过渡带（把 SKIRT 权重乘 t 摊给 hips）实测把 85.22 放大到 85.41、超 gate 边 150→566，
因为带内同样没有顶点，摊薄只把撕裂换了位置。

判据与躯干 torso_densify 同源，只是"换手对"不同（共用 densify_core）：
  P1  s = ΣSKIRT-*/(ΣSKIRT-* + w_hips)，选 |Δs|>thr_p1 且 rest>min_edge_p1；
  P2  裙内相邻边，选 L1(两端权重向量)>thr_p2 且 rest>min_edge_p2。

用法：
  blender -b --factory-startup <in.blend> -P skirt_densify.py -- <out.blend> [opts]
opts:
  --thr-p1 0.10 --cuts-p1 2 --rounds-p1 2 --min-edge-p1 6
  --thr-p2 0.15 --cuts-p2 1 --rounds-p2 3 --min-edge-p2 3
  --no-p1 / --no-p2        只跑其中一段
打 `RESULT {...}` 供工具链与台账解析。
"""

import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

from tools.weight import weight_densify_core as DC  # 与 weight_torso_densify 共用选边/细分核


def _argv():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def main():
    argv = _argv()
    if not argv:
        print("用法: skirt_densify.py <out.blend> [--thr-p1 ...]")
        raise SystemExit(2)
    out = argv[0]
    opts = {
        "thr_p1": 0.10, "cuts_p1": 2, "rounds_p1": 2, "min_edge_p1": 6.0,
        "thr_p2": 0.15, "cuts_p2": 1, "rounds_p2": 3, "min_edge_p2": 3.0,
    }
    flags = {"no_p1": False, "no_p2": False}
    for i, a in enumerate(argv):
        if not a.startswith("--") or i + 1 >= len(argv):
            continue
        k = a[2:].replace("-", "_")
        if k in opts:
            opts[k] = type(opts[k])(argv[i + 1])
        elif k in flags:
            flags[k] = True

    obj = max((o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 1000),
              key=lambda o: len(o.data.vertices))
    me = obj.data
    SK = DC.resolve_groups(obj, "SKIRT-*")
    HI = DC.resolve_groups(obj, "DEF-hips")
    if not SK or not HI:
        print("skirt_densify: 找不到 SKIRT-* 或 DEF-hips 顶点组")
        raise SystemExit(2)

    v0, f0 = len(me.vertices), len(me.polygons)
    picked = {"p1": [], "p2": []}

    if not flags["no_p1"]:
        picked["p1"] = DC.subdivide(
            me,
            lambda bm, mesh: DC.pick_ratio_edges(bm, mesh, SK, HI, opts["thr_p1"], opts["min_edge_p1"]),
            cuts=opts["cuts_p1"], rounds=opts["rounds_p1"],
            log=lambda s: print("P1 " + s))

    if not flags["no_p2"]:
        picked["p2"] = DC.subdivide(
            me,
            lambda bm, mesh: DC.pick_l1_edges(bm, mesh, SK, opts["thr_p2"], opts["min_edge_p2"]),
            cuts=opts["cuts_p2"], rounds=opts["rounds_p2"],
            log=lambda s: print("P2 " + s))

    bpy.ops.wm.save_as_mainfile(filepath=bpy.path.abspath(out))
    print("RESULT " + json.dumps({
        "script": "skirt_densify", "out": out.rsplit("/", 1)[-1],
        "verts": [v0, len(me.vertices)], "faces": [f0, len(me.polygons)],
        "picked_p1": picked["p1"], "picked_p2": picked["p2"],
        **{k: v for k, v in opts.items()},
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
