# -*- coding: utf-8 -*-
"""uv_disk_param 单测：盘拓扑切缝/边界环、Tutte 凸边界嵌入、SLIM 降能且保持单射、梯度有限差分。"""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from tools.uv import uv_disk_param as DP
from tools.uv import uv_injectivity as inj
from tools.uv import uv_legalize as LG


def _grid_mesh():
    # 3x3 平面网格（9 顶点，8 三角，CCW +z）；边界 8 边一个环
    # 故意非对称的平面网格，避免 Tutte 圆形边界下内部点恰为驻点（测试 SLIM 真降能）
    V = np.array([[0.0, 0.0, 0], [1.0, 0.0, 0], [3.0, 0.0, 0],
                  [0.0, 1.2, 0], [0.8, 1.0, 0], [2.6, 1.1, 0],
                  [0.0, 2.5, 0], [1.3, 2.0, 0], [2.5, 2.8, 0]], float)
    F = np.array([[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4],
                  [3, 4, 7], [3, 7, 6], [4, 5, 8], [4, 8, 7]], dtype=object)
    return V, F, list(range(len(F)))


def test_build_disk_mesh_and_tutte_embedding_is_exact_legal():
    V, F, faces = _grid_mesh()
    m = DP.build_disk_mesh(V, F, faces)
    assert m['nv'] == 9 and len(m['tris']) == 8 and len(m['boundary']) == 8, m
    pos, interior = DP.tutte_positions(m)
    assert len(interior) == 1 and int(interior[0]) not in set(m['boundary']), (pos, interior)
    VT, FT = DP.faces_uv_from_pos(m, pos)
    assert len(VT) == m['nv'] and len(FT) == len(faces), (VT.shape, len(FT))
    # 内部顶点位于边界多边形内部；所有三角 UV 面积为正（保持 3D 朝向）
    br = np.linalg.norm(VT[m['boundary']], axis=1)
    assert np.linalg.norm(VT[int(interior[0])]) < br.max(), int(interior[0])
    r = inj.audit_faces(V, VT, F, np.asarray(FT, dtype=object), faces, include_pairs=False)
    assert LG.exact_legal(r), r
    assert r['flipped_faces'] == 0 and r['canonical_flipped_faces'] == 0 and r['overlap_pairs'] == 0, r
    # 边界顶点全部落在圆上（同一半径）
    b = m['boundary']; rad = np.linalg.norm(VT[b], axis=1)
    assert np.ptp(rad) < 1e-8, rad
    print('OK build_disk_mesh_and_tutte_embedding_is_exact_legal', np.round(rad[:2], 4))


def test_slim_reduces_symmetric_dirichlet_energy_and_keeps_legal():
    V, F, faces = _grid_mesh()
    out0 = DP.slim_optimize(V, F, faces, maxiter=0)
    out = DP.slim_optimize(V, F, faces, maxiter=120)
    assert out['energy_after'] < out0['energy_after'] * 0.96, (out0['energy_after'], out['energy_after'])
    VT = np.asarray(out['VT'], float); FT = np.asarray(out['FT'], dtype=object)
    r = inj.audit_faces(V, VT, F, FT, faces, include_pairs=False)
    assert LG.exact_legal(r), r
    # 边界保持凸圆不变（只优化内部点）
    b = out['mesh']['boundary']
    r0 = np.linalg.norm(out0['VT'][b], axis=1); r1 = np.linalg.norm(VT[b], axis=1)
    assert np.allclose(r0, r1, atol=1e-9), (r0, r1)
    print('OK slim_reduces_symmetric_dirichlet_energy_and_keeps_legal',
          round(out0['energy_after'], 4), '->', round(out['energy_after'], 4), 'res', out['res'].success, out['res'].nit)


def test_slim_analytic_gradient_matches_finite_difference():
    V, F, faces = _grid_mesh()
    out = DP.slim_optimize(V, F, faces, maxiter=1)
    fun = out['fun']; x0 = out['x0']
    e0, g = fun(x0)
    assert g.shape == x0.shape, (g.shape, x0.shape)
    h = 1e-6; err = 0.0
    for i in range(len(x0)):
        xp = x0.copy(); xp[i] += h
        xm = x0.copy(); xm[i] -= h
        fd = (fun(xp)[0] - fun(xm)[0]) / (2 * h)
        err = max(err, abs(fd - g[i]) / max(1.0, abs(fd), abs(g[i])))
    assert err < 2e-4, err
    print('OK slim_analytic_gradient_matches_finite_difference max_rel_err=%.2e' % err)


def test_build_disk_mesh_rejects_closed_or_disconnected_topology_and_respects_seams():
    # 闭合四面体无边界：不是盘
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
    F = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]], dtype=object)
    try:
        DP.build_disk_mesh(V, F, [0, 1, 2, 3])
        assert False, 'expected ValueError'
    except ValueError as e:
        assert 'disk' in str(e).lower() or 'boundary' in str(e).lower(), str(e)
    # 两三角组成的四边形：共享对角线若设为 seam，会断成两个边界环 -> 非盘
    V2 = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    F2 = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    m = DP.build_disk_mesh(V2, F2, [0, 1])
    assert len(m['boundary']) == 4 and m['nv'] == 4, m
    try:
        DP.build_disk_mesh(V2, F2, [0, 1], seam_edges=[(0, 2)])
        assert False, 'expected ValueError'
    except ValueError as e:
        assert 'disk' in str(e).lower() or 'boundary' in str(e).lower(), str(e)
    # 闭合四面体沿 0 的三条边切开后成为单边界盘（nv=6, 6 边环），Tutte 后仍精确合法
    m2 = DP.build_disk_mesh(V, F, [0, 1, 2, 3], seam_edges=[(0, 1), (0, 2), (0, 3)])
    assert m2['nv'] == 6 and len(m2['boundary']) == 6, (m2['nv'], m2['boundary'])
    pos, inter = DP.tutte_positions(m2)
    VT, FT = DP.faces_uv_from_pos(m2, pos)
    r2 = inj.audit_faces(V, VT, F, np.asarray(FT, dtype=object), [0, 1, 2, 3], include_pairs=False)
    assert LG.exact_legal(r2), r2
    print('OK build_disk_mesh_rejects_closed_or_disconnected_topology_and_respects_seams')


if __name__ == '__main__':
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()


def test_slim_options_alias_and_unknown_keyword():
    V, F, faces = _grid_mesh()
    out = DP.repair_to_uv(V, F, faces, maxiter=0, verbose=False)
    assert out['energy_before'] == out['energy_after']
    try:
        DP.slim_optimize(V, F, faces, not_an_option=1)
        assert False, 'unknown keyword must fail'
    except TypeError as e:
        assert 'not_an_option' in str(e), str(e)
    try:
        DP.repair_to_uv(V, F, faces, not_an_option=1)
        assert False, 'unknown keyword must fail'
    except TypeError as e:
        assert 'not_an_option' in str(e), str(e)
    print('OK slim_options_alias_and_unknown_keyword')
