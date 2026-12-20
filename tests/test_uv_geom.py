# -*- coding: utf-8 -*-
"""test_uv_geom.py — UV 几何/IO 单一真源与去重回归。"""
import os
import sys
from pathlib import Path

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_geom
from tools.uv import uv_local_rewrap as rw
from tools.uv import uv_obj_io
from tools.uv import uv_reuse_metrics as rm
from tools.uv import uv_transfer_surface as ts

_FIXTURE = """# fixture
mtllib a.mtl
o obj1
v 0 0 0
v 1 0 0
v 0 1 0
v 1 1 0
v 2 0 0
vt 0.0 0.0
vt 1.0 0.0
vt 0.0 1.0
vt 1.0 1.0
f 1/1 2/2 3/3
f 2/2 4/4 3/3 5/1
f -3/-3 -2/-2 -1/-1
f 1/1 2 3/3
"""


def test_geom_area_formulas():
    uv = np.array([[[0, 0], [1, 0], [0, 1]],
                   [[0, 0], [2, 0], [3, 1]]], float)
    assert np.allclose(uv_geom.signed_area2(uv), [0.5, 1.0])
    assert np.allclose(uv_geom.abs_area2(uv), [0.5, 1.0])
    assert uv_geom.tri_area2(0, 0, 1, 0, 0, 1) == 1.0
    assert np.allclose(uv_geom.polygon_signed_area([[0, 0], [1, 0], [1, 1], [0, 1]]), 1.0)
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    F = np.array([[0, 1, 2]], int)
    assert np.allclose(uv_geom.face_areas3(V, F), [0.5])


def test_face_areas_accept_empty_tables_without_touching_positions():
    P = np.zeros((0, 3), dtype=np.float32)
    for F in ([], np.empty(0, dtype=int), np.empty((0, 3), dtype=int)):
        assert uv_geom.face_areas3(P, F).shape == (0,)


def test_area_and_chart_aliases_point_to_single_source():
    assert rw._signed_area is uv_geom.signed_area2
    assert ts._signed_area is uv_geom.signed_area2
    assert ts._weld is uv_geom.weld_faces_by_position
    assert rm._weld is uv_geom.weld_faces_by_position
    assert ts._high_chart_root is uv_geom.uv_chart_labels
    assert rm._chart_root is uv_geom.uv_chart_labels
    assert rm._face_areas3 is uv_geom.face_areas3
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 0]], float)
    F = np.array([[0, 1, 2], [1, 3, 2]], int)
    Vw, Fw = ts._weld(V, F)
    assert Vw.shape == (3, 3) and Fw.shape == (2, 3)


def test_obj_reader_contracts_parity(tmp_path):
    path = tmp_path / "fixture.obj"
    path.write_text(_FIXTURE, encoding="utf-8")
    from tools.uv import uv_atlas_match, uv_chart_shape, uv_regen, uv_swap_core
    V, F, UVc = ts.read_obj_uv(str(path))
    assert V.shape == (5, 3) and F.shape == (5, 3) and UVc.shape == (5, 3, 2)
    assert np.isnan(UVc[4, 1]).all() and np.allclose(UVc[0, 0], [0.0, 0.0])
    vts2, faces2 = uv_atlas_match.read_obj_uv(str(path))
    assert vts2 == [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0)]
    assert faces2 == [[0, 1, 2], [1, 3, 2, 0], [1, 2, 3]]
    Vr, VTr, Fr = uv_regen.read_obj(str(path))
    assert Vr.shape == (5, 3) and Fr[0] == ([1, 2, 3], [1, 2, 3])
    assert Fr[4] == ([1, 2, 3], [1, 0, 3])
    Vsw, VTsw, Fsw = uv_swap_core.read_obj(str(path))
    assert np.array_equal(Vr, Vsw) and Fr == Fsw
    Vc, VTc, Fc = uv_chart_shape.load_obj(str(path))
    assert Fc[0] == [(0, 0), (1, 1), (2, 2)] and Fc[4][1] == (1, -1)


def test_atlas_uv_reader_ignores_unrelated_vertex_and_normal_data(tmp_path):
    from tools.uv import uv_atlas_match

    path = tmp_path / "texture-only.obj"
    vts = "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
    path.write_text(
        "v unused\nv 0 0 0\nvn unused\n" + vts
        + "f /1 /2/not-a-normal ignore/3 /4\n"
          "f /-4 /-3 /-2 /-1\n"
          "vt 0.5 0.5\n"
          "f /5 /2 /3 //unused\n"
          "f /1 //unused /2\n",
        encoding="utf-8",
    )
    read_uv, polygons = uv_atlas_match.read_obj_uv(path)
    assert read_uv == [(0., 0.), (1., 0.), (1., 1.), (0., 1.), (0.5, 0.5)]
    assert polygons == [[0, 1, 2, 3], [0, 1, 2, 3], [4, 1, 2]]
    raster = uv_atlas_match.uv_coverage(read_uv, polygons, 32)
    assert raster.shape == (32, 32) and raster.all()


def test_obj_io_single_definition():
    """原 8 个模块入口都是 uv_obj_io 的 alias，不再各自定义 parser。"""
    from tools.uv import (uv_atlas_match, uv_chart_shape, uv_regen,
                    uv_seam_metrics, uv_semantic_core, uv_swap_core)
    assert uv_chart_shape.load_obj is uv_obj_io.contract_tri_corners
    # uv_from_2kpbr 顶层 import bpy，不在无 bpy 环境导入；源码 alias 约定由同源 grep 检查
    assert "load_obj = _obj_io.contract_poly_corners" in Path(
        HERE, "tools", "uv", "uv_from_2kpbr.py").read_text(encoding="utf-8")
    assert uv_regen.read_obj is uv_obj_io.contract_tri_1based
    assert uv_swap_core.read_obj is uv_obj_io.contract_tri_1based
    assert uv_seam_metrics.load_obj is uv_obj_io.contract_tri_arrays
    assert uv_semantic_core.load_obj is uv_obj_io.contract_poly_arrays
    assert ts.read_obj_uv is uv_obj_io.contract_uv_corners
    assert uv_atlas_match.read_obj_uv is uv_obj_io.contract_vt_polygons


def test_union_find_migration_rejects_local_find():
    from tools.uv import uv_incremental_weld as W
    from core.topo import UnionFind
    find, union = W._union_find(4)
    assert isinstance(find.__self__, UnionFind)
    union(0, 1); union(2, 3); union(1, 2)
    assert len({find(i) for i in range(4)}) == 1