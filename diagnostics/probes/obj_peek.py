"""diagnostics/probes/obj_peek.py — 不开 Blender 读 OBJ：面数/四边形占比/连通块/边界边/UV/材质

    python _rigcheck\\diagnostics/probes/obj_peek.py x.obj [y.obj ...] [--json out.json]

为什么单写一个：智能网格（quad remesh）的卖点是「四边形 + 面数可控」，这两条决定了
能不能进预算闸门。Blender 导入一次要十几秒，这里纯 Python 读文本，一个文件 2–3 秒。

读得懂的就这些字段，读不懂的不猜：v/vt/vn/f、面片边数直方图、包围盒、连通块数、
边界边（只用一次）与非流形边（用超过两次）、是否有 UV、引用的 mtllib。
"""
# path bootstrap: repo root + script dir (layered migration)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
from rigcheck_util import repo_rel  # noqa: E402
from mesh import mesh_topology    # noqa: E402


def peek(path, topo=None):
    """OBJ 读数；topo 传 mesh_topology.Topology 时直接消费，避免二次建拓扑。"""
    if topo is None:
        topo = mesh_topology.build(path)
    arity = topo.arity
    return {
        "file": repo_rel(path),
        "mb": topo.mb,
        "verts": topo.nv, "uv": topo.nvt, "normals": topo.nvn,
        "faces": sum(arity.values()),
        "arity": {str(k): v for k, v in sorted(arity.items())},
        "quads_pct": round(100.0 * arity.get(4, 0) / max(1, sum(arity.values())), 1),
        "tri_equiv": mesh_topology.tri_equiv(arity),
        "bbox_m": topo.bbox_m,
        # OBJ 的上轴不规范：这里只报三轴跨度，别把它当身高用
        "size_m": topo.size_m,
        "height_m": topo.height_m,
        "flip_edges": topo.flip_edges,
        "neg_vol_comps": topo.neg_vol_comps,
        "sheet_comps": topo.sheet_comps,
        "components": topo.components,
        "comp_top": topo.comp_top,
        "comp_lt_100": topo.comp_lt_100,
        "dup_verts": topo.dup_verts,
        "weld_verts": topo.weld_nv,
        "weld_components": topo.weld_components,
        "weld_largest_pct": topo.weld_largest_pct,
        "weld_boundary_edges": topo.weld_boundary_edges,
        "weld_nonmanifold_edges": topo.weld_nonmanifold_edges,
        "largest_comp_pct": topo.largest_comp_pct,
        "boundary_edges": topo.boundary_edges,
        "nonmanifold_edges": topo.nonmanifold_edges,
        "mtllib": topo.mtllib,
    }


def tri_only(path):
    """只要「三角面等效」计数时的快速路径（R15，docgen `_source_tri` 专用）。

    tri_equiv 只依赖 face 行的顶点度分布：这里对 f 行做与 load_obj_faces **同一 tokenize**
    （`line.split()[1:]` 的逐行长度 → arity），折算公式逐字照抄 peek 的那行。
    跳过 v 坐标解析、焊接映射、连通块/UV/边界/焊接模拟——实测 4MB 件 peek 1.1s → 0.2s。
    口径不变的前提是「不重算」而是「少算」：arity 与 face 行一一对应，与 peek 全量结果位级一致。
    """
    arity = defaultdict(int)
    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("f "):
                arity[len(line.split()) - 1] += 1
    return arity.get(3, 0) + 2 * arity.get(4, 0) + sum((k - 2) * n for k, n in arity.items() if k > 4)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = None
    if "--json" in sys.argv:
        out = sys.argv[sys.argv.index("--json") + 1]
        args = [a for a in args if a != out]
    rows = []
    for p in args:
        r = peek(p)
        rows.append(r)
        a = r["arity"]
        print(f"{os.path.basename(p):34s} v={r['verts']:7d} f={r['faces']:7d} "
              f"tri={a.get('3', 0):6d} quad={a.get('4', 0):6d} ngon={sum(v for k, v in a.items() if int(k) > 4):4d} "
              f"quad%={r['quads_pct']:5.1f} tri≈{r['tri_equiv']:7d} size={r['size_m']}m "
              f"comp={r['components']:3d} bnd={r['boundary_edges']:5d} nm={r['nonmanifold_edges']:4d} "
              f"uv={r['uv']} mtl={'Y' if r['mtllib'] else '-'}")
        print(f"{'':34s}   最大块 {r['largest_comp_pct']}%，前几块 {r['comp_top'][:5]}，"
              f"<100 点的小块 {r['comp_lt_100']} 个，重合顶点 {r['dup_verts']}，"
              f"绕向冲突边 {r['flip_edges']}，体积为负的块 {r['neg_vol_comps']}，"
              f"零体积薄片块 {r['sheet_comps']}")
        print(f"{'':34s}   焊 0.1mm 后：顶点 {r['weld_verts']}，连通块 {r['weld_components']}"
              f"（最大块 {r['weld_largest_pct']}%），边界边 {r['weld_boundary_edges']}，"
              f"非流形边 {r['weld_nonmanifold_edges']}")

    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        write_json(out, rows, indent=1)
        print(f"json → {out}")
    return 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
