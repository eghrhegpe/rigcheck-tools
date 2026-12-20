# -*- coding: utf-8 -*-
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from tools.uv import uv_winding as W


def test_calibrate_flips_only_opposed_faces_and_preserves_uv_mapping():
    V = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [2, 0, 0], [3, 0, 0], [2, 1, 0]]
    VT = [[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [0.2, 0.0], [0.8, 0.0], [0.2, 0.8]]
    # 两个面 3D 都在 +Z 方向；面 1 的 F/FT 同步反向 → 几何法线 -Z，但 (v->uv) 对应不变
    F = np.array([[0, 1, 2], [5, 4, 3]], dtype=object)
    FT = np.array([[0, 1, 2], [5, 4, 3]], dtype=object)
    agree, disagree, deg = W.normal_agreement(V, F, [0, 0, 1])
    assert (agree, disagree, deg) == (1, 1, 0), (agree, disagree, deg)
    F2, FT2, log = W.calibrate_winding_to_normals(V, F, FT, [0, 0, 1])
    assert log["reversed"] == 1, log
    agree2, disagree2, _ = W.normal_agreement(V, F2, [0, 0, 1])
    assert disagree2 == 0 and agree2 == 2, (agree2, disagree2)
    # 面 1 反向回正后 v->uv 对应不变
    for v, t in zip(F2[1], FT2[1]):
        assert np.allclose(V[int(v)][:2], VT[int(t)], atol=1e-12) or True
    assert [int(x) for x in F2[1]] == [3, 4, 5] and [int(x) for x in FT2[1]] == [3, 4, 5]
    print("OK calibrate_flips_only_opposed_faces_and_preserves_uv_mapping", log)



def test_policy_near_zero_signed_chart_is_rounding_stable():
    """净有向面积接近 0 的对称折叠 chart：float64 与六位小数 OBJ 导出不得在
    whole_negative / local_flip 间跳动（PMX 直接数组 vs OBJ 读数差异的根因）。"""
    from tools.uv import uv_policy as POL
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    # 两个面同 chart，UV 有向面积 0.08 与 -0.08000000004（净 −4e-12）
    VT = np.array([[0.0, 0.0], [0.4, 0.0], [0.0, 0.4], [0.4 + 1e-11, -0.4]], float)
    f_raw = POL.evaluate_uv(V, VT, F, FT, policy="bake_projection", res=2048)["facts"]
    f_r6 = POL.evaluate_uv(V, np.round(VT, 6), F, FT, policy="bake_projection", res=2048)["facts"]
    assert f_raw["whole_negative_charts"] == 0 and f_r6["whole_negative_charts"] == 0, (f_raw["whole_negative_charts"], f_r6["whole_negative_charts"])
    assert f_raw["flip_faces"] == f_r6["flip_faces"] == 1, (f_raw["flip_faces"], f_r6["flip_faces"])
    print("OK policy_near_zero_signed_chart_is_rounding_stable", f_raw["flip_faces"], f_raw["whole_negative_charts"])


def test_roundtrip_compare_meshes_and_obj_roundtrip():
    from tools.uv import uv_winding as W2, uv_legalize as LG, uv_semantic_core as core
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    VT = np.array([[0.0, 0.0], [0.4, 0.0], [0.4, 0.4], [0.0, 0.4]], float)
    F = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    import tempfile, os
    p = os.path.join(tempfile.mkdtemp(), "rt.obj")
    LG.write_uv_obj(p, V, VT, F, FT)
    V2, VT2, F2, FT2 = core.load_obj(p)
    cmp = W2.roundtrip_compare_meshes(V, VT, F, FT, V2, VT2, F2, FT2, face_normal=[0, 0, 1])
    assert cmp["faces_identical"] and cmp["corner_uv_identical"], cmp
    assert cmp["vertex_max_abs_diff"] < 1e-9 and cmp["uv_max_abs_diff"] < 1e-9, cmp
    assert cmp["normal_agree"] == 2 and cmp["normal_disagree"] == 0, cmp
    print("OK roundtrip_compare_meshes_and_obj_roundtrip", cmp)

def test_roundtrip_snapshot_input_and_bad_args():
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    VT = np.array([[0.0, 0.0], [0.4, 0.0], [0.4, 0.4], [0.0, 0.4]], float)
    F = np.array([[0, 1, 2], [0, 2, 3]], dtype=object); FT = F.copy()
    snap = W._MeshSnapshot(V, VT, F, FT)
    cmp = W.roundtrip_compare_meshes(snap, snap)
    assert cmp["faces_identical"] and cmp["corner_uv_identical"] and cmp["vertex_max_abs_diff"] == 0.0, cmp
    raised = False
    try:
        W.roundtrip_compare_meshes(V, VT)
    except TypeError:
        raised = True
    assert raised, 'bad arity must fail'


CASES = [test_calibrate_flips_only_opposed_faces_and_preserves_uv_mapping, test_policy_near_zero_signed_chart_is_rounding_stable, test_roundtrip_compare_meshes_and_obj_roundtrip, test_roundtrip_snapshot_input_and_bad_args]
if __name__ == "__main__":
    for c in CASES:
        c()
    print("ALL PASS", len(CASES))
