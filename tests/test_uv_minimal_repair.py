# -*- coding: utf-8 -*-
"""uv_minimal_repair（原 UV 最小干预修复）回归：不重排、不拆好岛、只修坏面/整岛负向。"""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from tools.uv import uv_minimal_repair as MR
from tools.uv import uv_policy as POL


def _check_policy(r, **ov):
    p = POL.evaluate_uv_policy(r["facts_after"], r["relations"], policy="existing_uv_repair", **ov)
    return p


def test_mirrored_chart_canonicalized_without_split():
    V = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]
    # 两个三角组成一个四边形 chart，U 整岛镜像（全负）
    VT = [[0.8, 0.0], [0.2, 0.0], [0.2, 0.5], [0.8, 0.5]]
    F = [[0, 1, 2], [0, 2, 3]]
    FT = [[0, 1, 2], [0, 2, 3]]
    r = MR.minimal_repair_uv(V, VT, F, FT, res=512)
    L = r["log"]
    assert L["charts_before"] == 1 and L["charts_after"] == 1, L
    assert L["mirrored_charts"] == 1 and L["fixed_faces"] == 0, L
    assert r["facts_after"]["flip_faces"] == 0 and r["facts_after"]["whole_negative_charts"] == 0
    u0, v0 = VT[0][0], VT[0][1]; u1, v1 = VT[1][0], VT[1][1]
    assert np.allclose(r["VT"][0], [u1 + u0 - VT[0][0], v0]), r["VT"][0]
    assert np.allclose(r["VT"][3], [u1 + u0 - VT[3][0], VT[3][1]]), r["VT"][3]
    assert _check_policy(r)["verdict"] == "PASS"
    print("OK mirrored_chart_canonicalized_without_split")


def test_local_flip_only_detaches_bad_face():
    # 一致 3D 绕序的相邻两面（共享边 0-1 方向相反），UV 共用同一对边顶点；第二面把第三点折回第一面内侧 → 局部翻面
    V = [[0, 0, 0], [1, 0, 0], [0.5, 1, 0], [0.5, 0.4, -0.1]]
    VT = [[0.0, 0.0], [1.0, 0.0], [0.5, 1.0], [0.5, 0.4]]
    F = [[0, 1, 2], [1, 0, 3]]
    FT = [[0, 1, 2], [1, 0, 3]]
    r = MR.minimal_repair_uv(V, VT, F, FT, res=512)
    L = r["log"]
    assert L["charts_before"] == 1 and L["charts_after"] == 2, L
    assert L["fixed_flip_faces"] == 1 and L["fixed_degenerate_faces"] == 0, L
    assert r["facts_after"]["flip_faces"] == 0
    # 好面（面 0）的 FT 必须原样保留
    assert [int(t) for t in r["FT"][0]] == [0, 1, 2], r["FT"][0]
    # 坏面被改为独立 VT 副本，且正面积；重叠保留为风险（不自动重排）
    b = [int(t) for t in r["FT"][1]]
    assert all(t >= 4 for t in b), b
    uv = r["VT"][b]
    a2 = (uv[1, 0] - uv[0, 0]) * (uv[2, 1] - uv[0, 1]) - (uv[1, 1] - uv[0, 1]) * (uv[2, 0] - uv[0, 0])
    assert a2 > 0, a2
    assert r["relations"]["counts"]["unknown_overlap"] >= 1, r["relations"]
    print("OK local_flip_only_detaches_bad_face")


def test_tiny_overlap_is_not_globally_rebuilt():
    # 两张正面积小岛轻微重叠；无翻面/退化 → 最小干预不应改任何坐标（重叠只记风险）
    V = [[0, 0, 0], [1, 0, 0], [0.5, 1, 0], [2.5, 0.2, 0.1], [3.6, 0.1, 0.2], [2.4, 0.9, 0.5]]
    VT = [[0.0, 0.0], [0.8, 0.0], [0.4, 0.8], [0.2, 0.05], [0.9, 0.1], [0.35, 0.5]]
    F = [[0, 1, 2], [3, 4, 5]]
    FT = [[0, 1, 2], [3, 4, 5]]
    r = MR.minimal_repair_uv(V, VT, F, FT, res=512)
    L = r["log"]
    assert L["fixed_faces"] == 0 and L["charts_before"] == L["charts_after"] == 2, L
    assert np.allclose(r["VT"], VT), r["VT"]
    p = _check_policy(r)
    assert p["verdict"] in ("WARN", "FAIL") and any(d["kind"] in ("self_overlap", "unknown_overlap") for d in p["defects"]), p
    print("OK tiny_overlap_is_not_globally_rebuilt", p["verdict"])


def test_degenerate_quad_repaired_inside_canvas():
    V = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]
    VT = [[0.0, 0.0], [0.0, 0.0], [0.0, 0.0], [0.0, 0.0]]
    F = [[0, 1, 2, 3]]
    FT = [[0, 1, 2, 3]]
    r = MR.minimal_repair_uv(V, VT, F, FT, res=512)
    assert r["log"]["fixed_degenerate_faces"] == 1, r["log"]
    assert r["facts_after"]["zero_area"] == 0
    assert r["facts_after"]["out_of_canvas_faces"] == 0
    uv = r["VT"][[int(t) for t in r["FT"][0]]]
    assert uv[:, 0].min() >= 0 and uv[:, 0].max() <= 1 and uv[:, 1].min() >= 0 and uv[:, 1].max() <= 1
    print("OK degenerate_quad_repaired_inside_canvas")


def test_concave_quad_fan_rotation_preserves_mapping():
    # 凹四边形 fan 从角 0 出发会有一个负面积三角；应按循环旋转扇区起点修好且不改 V->UV 对应
    V = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]
    VT = [[0.0, 0.0], [1.0, 0.0], [0.5, 0.2], [0.5, 1.0]]
    F = [[0, 1, 2, 3]]
    FT = [[0, 1, 2, 3]]
    r = MR.minimal_repair_uv(V, VT, F, FT, res=512)
    assert r["facts_after"]["flip_faces"] == 0, r["facts_after"]
    # 修复后每个 3D 顶点绑定的 UV 必须还是原来的点（F 与 FT 同步旋转）
    pt_of_v = {0: (0.0, 0.0), 1: (1.0, 0.0), 2: (0.5, 0.2), 3: (0.5, 1.0)}
    for v, t in zip(r["F"][0], r["FT"][0]):
        assert np.allclose(r["VT"][int(t)], pt_of_v[int(v)]), (v, t, r["VT"][int(t)])
    print("OK concave_quad_fan_rotation_preserves_mapping")


def test_phase2_nudges_unknown_cross_overlap():
    # 两个不同几何的合法 chart 仅有几像素宽的重叠；第二阶段应小位移解决而不是拆岛/缩图
    V = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
         [2, 0.1, 0.2], [2.7, 0.1, 0.2], [2.5, 0.8, 0.5], [2.1, 0.6, 0.3]]
    VT = [[0.0, 0.0], [0.5, 0.0], [0.5, 0.5], [0.0, 0.5],
          [0.494, 0.0], [0.8, 0.0], [0.8, 0.5], [0.494, 0.5]]
    F = [[0, 1, 2, 3], [4, 5, 6, 7]]
    FT = [[0, 1, 2, 3], [4, 5, 6, 7]]
    r = MR.minimal_repair_uv(V, VT, F, FT, res=512, max_nudge_px=16)
    L = r["log"]
    assert len(L["overlap_fixes"]) == 1, L
    fx = L["overlap_fixes"][0]
    assert fx["action"] == "relocate" and fx["max_px_used"] <= 8 and fx["pair"] == [0, 1], fx
    assert r["facts_after"]["cross_chart_px"] < 1e-6, r["facts_after"]["cross_chart_px"]
    assert r["facts_after"]["charts"] == 2 and r["facts_after"]["flip_faces"] == 0
    assert _check_policy(r)["verdict"] == "PASS", _check_policy(r)
    print("OK phase2_nudges_unknown_cross_overlap", fx)

def test_normalize_minimal_repair_params_and_mapping_call():
    base = MR.normalize_minimal_repair_params()
    assert base["res"] == 2048 and base["fix_cross_overlaps"] is True
    cfg = MR.normalize_minimal_repair_params({"res": 256, "max_nudge_px": 4}, res=512, fix_cross_overlaps=False)
    assert cfg["res"] == 512 and cfg["max_nudge_px"] == 4 and cfg["fix_cross_overlaps"] is False
    assert base["res"] == 2048
    for bad, exc in (({"not_a_param": 1}, ValueError),):
        try:
            MR.normalize_minimal_repair_params(bad)
        except exc:
            pass
        else:
            raise AssertionError("unknown mapping key must fail")
    try:
        MR.normalize_minimal_repair_params(not_a_param=1)
    except TypeError:
        pass
    else:
        raise AssertionError("unknown keyword must fail")
    V = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    VT = [[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]
    r = MR.minimal_repair_uv(V, VT, [[0, 1, 2]], [[0, 1, 2]], params={"res": 256})
    assert r["log"]["res"] == 256 and r["log"]["verdict"] == "PASS", r["log"]
    print("OK normalize_minimal_repair_params_and_mapping_call")


def test_normalize_relax_params_and_mapping_call():
    base = MR.normalize_relax_params()
    assert base["res"] == 2048 and base["ring"] == 0 and base["max_sweeps"] == 8
    cfg = MR.normalize_relax_params({"ring": 1, "max_sweeps": 2}, ring=0, res=512)
    assert cfg["res"] == 512 and cfg["ring"] == 0 and cfg["max_sweeps"] == 2
    assert base["ring"] == 0 and base["max_sweeps"] == 8
    try:
        MR.normalize_relax_params({"not_a_param": 1})
    except ValueError:
        pass
    else:
        raise AssertionError("unknown mapping key must fail")
    try:
        MR.normalize_relax_params(not_a_param=1)
    except TypeError:
        pass
    else:
        raise AssertionError("unknown keyword must fail")
    V = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0.2, 0.2, 0]]
    VT = [[0.0, 0.0], [0.8, 0.0], [0.0, 0.8], [0.2, 0.2]]
    F = [[0, 1, 2], [0, 3, 2]]
    _, rl = MR.relax_self_overlaps(V, VT, F, F, params={"res": 512, "ring": 0, "max_sweeps": 1})
    assert rl["res"] == 512 and rl["max_sweeps"] == 1 and rl["ring"] == 0, rl
    print("OK normalize_relax_params_and_mapping_call")


CASES = [test_mirrored_chart_canonicalized_without_split, test_local_flip_only_detaches_bad_face,
         test_tiny_overlap_is_not_globally_rebuilt, test_degenerate_quad_repaired_inside_canvas,
         test_concave_quad_fan_rotation_preserves_mapping, test_phase2_nudges_unknown_cross_overlap,
         test_normalize_minimal_repair_params_and_mapping_call, test_normalize_relax_params_and_mapping_call]

if __name__ == "__main__":
    for c in CASES:
        c()
    print("ALL PASS", len(CASES))
