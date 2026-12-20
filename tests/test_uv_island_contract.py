# -*- coding: utf-8 -*-
"""test_uv_island_contract.py — UV 岛计数契约回归（rev5）。

钉住：
1) 不同独立壳 UV 坐标完全重合 → 2 个拓扑岛，但 1 个空间重叠连通区域；
2) 镜像 UV / 同壳共边但 UV 不连续 → 2 个拓扑岛；
3) 仅顶点接触且共享该顶点 UV → 不并岛（必须共享网格边）；
4) 逐岛平移/缩放（模拟 pack）不改变拓扑岛数与 packed 口径；
5) uv_peek JSON 同时输出 chart_count / uv_topo_island_count / packed_island_count /
   overlap_component_count；
6) 同岛自重叠不计入 overlap_component_count（与栅格重叠率口径不同）；
7) 两岛仅边界接触不计入重叠连通区域。
"""
import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from tools.uv import uv_peek  # noqa: E402


def write_obj(path, verts, uvs, faces):
    lines = [f"v {x} {y} {z}" for x, y, z in verts]
    lines += [f"vt {u} {v}" for u, v in uvs]
    lines += [f"f {' '.join(f'{vi}/{ti}' for vi, ti in f)}" for f in faces]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def parse_arrays(path):
    fv, fvt, vt, nv, _mtl, _tex = uv_peek.parse_uv(str(path))
    return fv, fvt, vt, nv


def t_coincident_shells_overlap():
    # 两块独立壳的四边面，3D 位置分开，UV 完全重合
    verts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
             (10, 0, 0), (11, 0, 0), (11, 1, 0), (10, 1, 0)]
    uvs = [(0, 0), (1, 0), (1, 1), (0, 1)]
    faces = [[(1, 1), (2, 2), (3, 3), (4, 4)],
             [(5, 1), (6, 2), (7, 3), (8, 4)]]
    with tempfile.TemporaryDirectory() as td:
        p = write_obj(Path(td) / "coincident.obj", verts, uvs, faces)
        fv, fvt, vt, nv = parse_arrays(p)
        assert uv_peek.uv_topo_island_labels(fv, fvt, vt, nv)[1] == 2
        assert uv_peek.overlap_component_count(fv, fvt, vt, nv) == 1


def t_mirror_and_uv_discontinuous_edge():
    # 两块四边面共享网格边（3D 连续），但共享边两侧 UV 不连续（镜像 UV 各占同一方块）→ 2 岛
    verts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
             (2, 0, 0), (2, 1, 0)]
    # 左面用 vt1-4；右面另用一套 vt5-8（共享边顶点2/3 的 UV 与左面不同 → 强制分岛）
    uvs = [(0, 0), (1, 0), (1, 1), (0, 1),
           (0, 0), (-1, 0), (-1, 1), (0, 1)]
    faces = [[(1, 1), (2, 2), (3, 3), (4, 4)],
             [(2, 5), (5, 6), (6, 7), (3, 8)]]
    with tempfile.TemporaryDirectory() as td:
        p = write_obj(Path(td) / "mirror.obj", verts, uvs, faces)
        fv, fvt, vt, nv = parse_arrays(p)
        assert uv_peek.uv_topo_island_labels(fv, fvt, vt, nv)[1] == 2


def t_vertex_touch_not_merged():
    # 两个三角形只共享顶点 0，且在该顶点使用同一 vt，但无共享网格边 → 仍 2 岛
    verts = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)]
    uvs = [(0, 0), (1, 0), (0, 1), (-1, 0), (0, -1)]
    faces = [[(1, 1), (2, 2), (3, 3)], [(1, 1), (4, 4), (5, 5)]]
    with tempfile.TemporaryDirectory() as td:
        p = write_obj(Path(td) / "vertex_touch.obj", verts, uvs, faces)
        fv, fvt, vt, nv = parse_arrays(p)
        assert uv_peek.uv_topo_island_labels(fv, fvt, vt, nv)[1] == 2


def t_pack_preserves_topo():
    # 两个岛（2 个四边面共边但 UV 不连续）；把第二岛平移/缩放模拟 pack，岛数不变
    verts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
             (2, 0, 0), (2, 1, 0)]
    uvs = [(0, 0), (1, 0), (1, 1), (0, 1),
           (1.1, 0), (2.1, 0), (2.1, 1), (1.1, 1)]
    faces = [[(1, 1), (2, 2), (3, 3), (4, 4)],
             [(2, 5), (5, 6), (6, 7), (3, 8)]]
    with tempfile.TemporaryDirectory() as td:
        p1 = write_obj(Path(td) / "pre.obj", verts, uvs, faces)
        fv, fvt, vt, nv = parse_arrays(p1)
        c1 = uv_peek.uv_topo_island_labels(fv, fvt, vt, nv)[1]
        # 对第二岛用的 vt（索引 5,6）做整体平移/缩放
        vt2 = list(vt)
        for idx in (4, 5, 6, 7):
            u, v = vt2[idx]
            vt2[idx] = (u * 0.5 + 0.25, v * 0.5 + 0.25)
        p2 = write_obj(Path(td) / "post.obj", verts, vt2, faces)
        fv2, fvt2, vt3, nv2 = parse_arrays(p2)
        c2 = uv_peek.uv_topo_island_labels(fv2, fvt2, vt3, nv2)[1]
        assert c1 == 2 and c2 == 2, (c1, c2)


def t_peek_json_contract_fields():
    verts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
             (10, 0, 0), (11, 0, 0), (11, 1, 0), (10, 1, 0)]
    uvs = [(0, 0), (1, 0), (1, 1), (0, 1)]
    faces = [[(1, 1), (2, 2), (3, 3), (4, 4)],
             [(5, 1), (6, 2), (7, 3), (8, 4)]]
    with tempfile.TemporaryDirectory() as td:
        p = write_obj(Path(td) / "contract.obj", verts, uvs, faces)
        jp = p.with_suffix(".json")
        with contextlib.redirect_stdout(io.StringIO()):
            uv_peek.main(str(p), json_out=str(jp))
        d = json.loads(jp.read_text(encoding="utf-8"))
        assert d["chart_count"] is None
        assert d["uv_topo_island_count"] == 2
        assert d["packed_island_count"] == 2
        assert d["overlap_component_count"] == 1
        assert d["island_contract_rev"] == 1
        assert d["tool_rev"] == uv_peek.UV_TOOL_REV


def t_same_island_self_overlap():
    # 同一拓扑岛内两三角 UV 自重叠（共享网格边且共享边 UV 连续，第三角落入对方内部）
    verts = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0.4, 0.4, 0.1)]
    uvs = [(0, 0), (1, 0), (0, 1), (0.5, 0.5)]
    faces = [[(1, 1), (2, 2), (3, 3)], [(2, 2), (3, 3), (4, 4)]]
    with tempfile.TemporaryDirectory() as td:
        p = write_obj(Path(td) / "self_overlap.obj", verts, uvs, faces)
        fv, fvt, vt, nv = parse_arrays(p)
        # 共享边 (2,3) 两侧 UV 一致 → 同一拓扑岛
        assert uv_peek.uv_topo_island_labels(fv, fvt, vt, nv)[1] == 1
        # 契约明确排除同岛内部重叠；与 1024 栅格重叠率并非同一口径
        assert uv_peek.overlap_component_count(fv, fvt, vt, nv) == 0


def t_boundary_touch_not_overlap():
    # 两个独立壳的 UV 方块仅共享边界 x=1，无正面积重叠 → 0 个重叠连通区域
    verts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
             (10, 0, 0), (11, 0, 0), (11, 1, 0), (10, 1, 0)]
    uvs = [(0, 0), (1, 0), (1, 1), (0, 1),
           (1, 0), (2, 0), (2, 1), (1, 1)]
    faces = [[(1, 1), (2, 2), (3, 3), (4, 4)],
             [(5, 5), (6, 6), (7, 7), (8, 8)]]
    with tempfile.TemporaryDirectory() as td:
        p = write_obj(Path(td) / "boundary_touch.obj", verts, uvs, faces)
        fv, fvt, vt, nv = parse_arrays(p)
        assert uv_peek.uv_topo_island_labels(fv, fvt, vt, nv)[1] == 2
        assert uv_peek.overlap_component_count(fv, fvt, vt, nv) == 0

def t_chart_shape_skipped_face_keeps_pos_aligned():
    # uv_peek 跳过首面时，chart_shape 必须同步过滤 pos；否则 ck 的顶点 id 错位，
    # 两个三角的共享对角线被误算成边界边，紧凑度从 0.785 掉到 0.43。
    from tools.uv import uv_chart_shape as CS
    verts = [(10, 10, 0), (11, 10, 0), (10, 11, 0),
             (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
    uvs = [(10, 10), (11, 10), (10, 11),
           (0, 0), (1, 0), (1, 1), (0, 1)]
    faces = [[(1, 1), (2, 2), (3, 3)],
             [(4, 4), (5, 5), (6, 6)],
             [(4, 4), (6, 6), (7, 7)]]
    with tempfile.TemporaryDirectory() as td:
        p = write_obj(Path(td) / "shape_skip.obj", verts, uvs, faces)
        old = CS.uv_peek.uv_island_labels
        CS.uv_peek.uv_island_labels = lambda *a, **k: ([None, [0], [0]], 1)
        try:
            r = CS.measure(str(p))
        finally:
            CS.uv_peek.uv_island_labels = old
        assert r["charts"] == 1, r
        assert abs(r["compactness_wmed"] - 0.785398) < 1e-3, r


def t_chart_shape_negative_obj_indices():
    # OBJ 负索引（-1=最后一个）不得被原样减 1 成 -2（Python 会读到倒数第二点）
    from tools.uv import uv_chart_shape as CS
    verts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
    uvs = [(0, 0), (1, 0), (1, 1), (0, 1)]
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "neg.obj"
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n"
                     "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
                     "f -4/-4 -3/-3 -2/-2\nf -4/-4 -2/-2 -1/-1\n")
        r = CS.measure(str(p))
        assert r["charts"] == 1, r
        assert abs(r["fill_wmed"] - 1.0) < 1e-6, r
        assert abs(r["compactness_wmed"] - 0.785398) < 1e-3, r


def t_island_stats_zero_area_has_no_ge_2pct_islands():
    # 所有 UV 面积=0 时 total=0，旧判据 area >= 0.02*0 会把每个岛都算成「≥2% 大岛」
    import json, subprocess, sys
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory() as td:
        obj = Path(td) / "zero_area.obj"
        with open(obj, "w", encoding="utf-8") as fh:
            fh.write("v 0 0 0\nv 1 0 0\nv 0 1 0\n"
                     "vt 0 0\nvt 0 0\nvt 0 0\n"
                     "f 1/1 2/2 3/3\n")
        out = Path(td) / "out.json"
        r = subprocess.run([sys.executable, str(root / "tools" / "uv" / "uv_island_stats.py"),
                            str(obj), "--json", str(out)],
                           cwd=str(root), capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        d = json.loads(out.read_text(encoding="utf-8"))
        assert d["uv_total_area"] == 0.0, d
        assert d["islands_welded"] == 1, d
        assert d["islands_ge_2pct"] == 0, d


def main():
    for fn in (t_coincident_shells_overlap, t_mirror_and_uv_discontinuous_edge,
               t_vertex_touch_not_merged, t_pack_preserves_topo,
               t_peek_json_contract_fields, t_same_island_self_overlap,
               t_boundary_touch_not_overlap, t_chart_shape_skipped_face_keeps_pos_aligned,
               t_chart_shape_negative_obj_indices,
               t_island_stats_zero_area_has_no_ge_2pct_islands):
        fn()
        print("PASS %s" % fn.__name__)
    print("10/10 PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
