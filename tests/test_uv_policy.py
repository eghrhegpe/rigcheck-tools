# -*- coding: utf-8 -*-
"""uv_policy 三层模型（facts/relations/policy）与焊接视图回归。"""
import os, sys
import numpy as np
from unittest.mock import patch
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from tools.uv import uv_policy as P
P_module = P


def _panel(x0, x1, y0=0.0, y1=1.0, uv_box=(0.1, 0.5, 0.1, 0.5), uv_flip=False, u_shift=0.0):
    """生成一个 2 三角平面 chart；uv_box=(u0,u1,v0,v1)。"""
    V = np.array([[x0, y0, 0.0], [x1, y0, 0.0], [x1, y1, 0.0], [x0, y1, 0.0]], float)
    u0, u1, v0, v1 = uv_box
    u1 = u1 + u_shift
    if uv_flip:
        VT = np.array([[u1, v0], [u0, v0], [u0, v1], [u1, v1]], float)
    else:
        VT = np.array([[u0, v0], [u1, v0], [u1, v1], [u0, v1]], float)
    F = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    return V, VT, F, FT


def _combine(charts):
    Vs = []; VTs = []; Fs = []; FTs = []
    vo = 0; to = 0
    for V, VT, F, FT in charts:
        Vs.append(V); VTs.append(VT)
        Fs.extend([[int(v) + vo for v in f] for f in F])
        FTs.extend([[int(t) + to for t in ft] for ft in FT])
        vo += len(V); to += len(VT)
    return (np.vstack(Vs), np.vstack(VTs),
            np.array(Fs, dtype=object), np.array(FTs, dtype=object))


def _eval(charts, policy="bake_projection", res=2048, **kw):
    V, VT, F, FT = _combine(charts)
    return P.evaluate_uv(V, VT, F, FT, policy=policy, res=res, **kw)


def test_clean_two_charts_pass():
    r = _eval([_panel(0, 1, uv_box=(0.05, 0.35, 0.05, 0.35)),
               _panel(3, 4, uv_box=(0.60, 0.90, 0.10, 0.40))])
    assert r["verdict"] == "PASS", r["policy_report"]
    assert r["facts"]["charts"] == 2 and r["facts"]["audit_legal"], r["facts"]
    print("OK clean_two_charts_pass")


def test_unknown_overlap_fails_and_conflict_action():
    # 不同形状/尺寸的两个 chart 的 UV 完全重叠 → 不能识别为有意堆叠，标 unknown 冲突
    r = _eval([_panel(0, 1, uv_box=(0.1, 0.5, 0.1, 0.5)),
               _panel(10, 11.5, y1=0.5, uv_box=(0.1, 0.5, 0.1, 0.5))])
    rel = r["relations"]
    assert len(rel["unknown_overlaps"]) == 1 and rel["counts"].get("unknown_overlap") == 1, rel
    assert r["verdict"] == "FAIL", r["policy_report"]
    ks = [d["kind"] for d in r["policy_report"]["defects"]]
    assert "unknown_overlap" in ks, r["policy_report"]
    d = [x for x in r["policy_report"]["defects"] if x["kind"] == "unknown_overlap"][0]
    assert d["action"] == "resolve_conflict" and d["severity"] == "FAIL", d
    print("OK unknown_overlap_fails_and_conflict_action")


def test_mirror_stack_allowed_for_bake_but_conflict_for_generation():
    # 左右关于 x=0 镜像的非对称三维部件（不能用平移重合），UV 反向镜像到同一区域（有意对称复用）
    VL = np.array([[-1.2, 0, 0.0], [-0.1, 0, 0.6], [-0.2, 1, 0.2], [-1.0, 1, 0.0]], float)
    VR = VL.copy(); VR[:, 0] = -VR[:, 0]
    F = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    FT = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    VTL = np.array([[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]], float)
    VTR = np.array([[0.5, 0.1], [0.1, 0.1], [0.1, 0.5], [0.5, 0.5]], float)
    left = (VL, VTL, F, FT)
    right = (VR, VTR, F, FT)
    rel_pre = _eval([left, right], policy="bake_projection")
    rel = rel_pre["relations"]
    assert rel["counts"].get("intentional_mirror_stack") == 1, rel
    s = rel["intentional_mirror_stacks"][0]
    assert s["geometry"] == "mirror" and s["uv_relation"] == "mirrored", s
    assert rel_pre["verdict"] == "PASS", rel_pre["policy_report"]
    gen = _eval([left, right], policy="uv_space_generation")
    assert gen["verdict"] == "FAIL", gen["policy_report"]
    assert any(d["kind"] == "intentional_mirror_stack" and d["severity"] == "FAIL" for d in gen["policy_report"]["defects"]), gen
    # 明确不同材质时不能判为有意堆叠
    mats = [0, 0, 1, 1]
    diff = _eval([left, right], policy="bake_projection", material_of_face=mats)
    assert len(diff["relations"]["intentional_mirror_stacks"]) == 0 and len(diff["relations"]["unknown_overlaps"]) == 1, diff["relations"]
    print("OK mirror_stack_allowed_for_bake_but_conflict_for_generation")


def test_duplicate_part_stack_detected():
    a = _panel(0, 1, uv_box=(0.1, 0.5, 0.1, 0.5))
    b = _panel(5, 6, uv_box=(0.1, 0.5, 0.1, 0.5))
    r = _eval([a, b], policy="bake_projection")
    assert r["relations"]["counts"].get("intentional_duplicate_stack") == 1, r["relations"]
    assert r["verdict"] == "PASS", r["policy_report"]
    g = _eval([a, b], policy="uv_space_generation")
    assert g["verdict"] == "FAIL", g["policy_report"]
    print("OK duplicate_part_stack_detected")


def test_overlap_tolerance_scales_with_resolution():
    # 不同形状 chart，UV 仅 0.001×0.4 小重叠：res=64 时 ~1.6 px 记 WARN；res=2048 变成 ~1678 px FAIL
    a = _panel(0, 1, uv_box=(0.1, 0.5, 0.1, 0.5))
    b = _panel(10, 11.5, y1=0.5, uv_box=(0.499, 0.899, 0.1, 0.5))
    r64 = _eval([a, b], policy="bake_projection", res=64)
    r2k = _eval([a, b], policy="bake_projection", res=2048)
    assert r64["relations"]["counts"].get("unknown_overlap") == 1, r64["relations"]
    assert r64["verdict"] == "WARN", r64["policy_report"]
    assert r2k["verdict"] == "FAIL", r2k["policy_report"]
    print("OK overlap_tolerance_scales_with_resolution")


def test_flip_and_zero_area_are_fail_with_local_repair():
    # 蝴蝶结四边一角正一负（局部翻面），chart 总 signed area=0
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    VT = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 0.1], [1.0, 1.0]], float)
    FT = np.array([[0, 1, 2], [0, 2, 3]], dtype=object)
    r = P.evaluate_uv(V, VT, F, FT, policy="bake_projection", res=2048)
    assert r["facts"]["flip_faces"] >= 1, r["facts"]
    assert r["verdict"] == "FAIL", r["policy_report"]
    d = [x for x in r["policy_report"]["defects"] if x["kind"] == "flip_faces"][0]
    assert d["action"] == "local_repair", d
    # 零面积 UV 三角
    V2 = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    F2 = np.array([[0, 1, 2]], dtype=object)
    VT2 = np.array([[0.0, 0.0], [0.5, 0.0], [1.0, 0.0]], float)
    FT2 = np.array([[0, 1, 2]], dtype=object)
    r2 = P.evaluate_uv(V2, VT2, F2, FT2, policy="bake_projection", res=2048)
    assert r2["facts"]["zero_area"] >= 1 and r2["verdict"] == "FAIL", r2["facts"]
    assert any(x["kind"] == "zero_area" for x in r2["policy_report"]["defects"]), r2
    print("OK flip_and_zero_area_are_fail_with_local_repair")


def test_whole_negative_chart_and_out_of_canvas_policy():
    V, VT, F, FT = _panel(0, 1, uv_box=(0.1, 0.5, 0.1, 0.5), uv_flip=True)
    r = P.evaluate_uv(V, VT, F, FT, policy="bake_projection", res=2048)
    assert r["facts"]["whole_negative_charts"] == 1 and r["facts"]["flip_faces"] == 0, r["facts"]
    assert r["verdict"] == "PASS", r["policy_report"]
    assert any(x["kind"] == "whole_negative_chart" and x["action"] == "canonicalize" for x in r["policy_report"]["defects"]), r
    g = P.evaluate_uv(V, VT, F, FT, policy="uv_space_generation", res=2048)
    assert g["verdict"] == "WARN", g["policy_report"]
    # 越界：单图集 FAIL；允许 UDIM 时仅 WARN
    V2, VT2, F2, FT2 = _panel(0, 1, uv_box=(1.1, 1.5, 0.1, 0.5))
    o = P.evaluate_uv(V2, VT2, F2, FT2, policy="bake_projection", res=2048)
    assert o["facts"]["out_of_canvas_faces"] == 2 and o["verdict"] == "FAIL", o["policy_report"]
    o2 = P.evaluate_uv(V2, VT2, F2, FT2, policy="bake_projection", res=2048, udim_allowed=True)
    assert o2["verdict"] == "WARN", o2["policy_report"]
    print("OK whole_negative_chart_and_out_of_canvas_policy")


def test_weld_view_unifies_duplicate_vertices_and_keeps_uv_precision():
    # 同坐标重复顶点的一份面板，焊后岛数 1；不同壳 UV 相同也不并岛
    V, VT, F, FT = _panel(0, 1, uv_box=(0.1, 0.5, 0.1, 0.5))
    Vdup = np.vstack([V, V])
    Fdup = np.vstack([F, [[2, 3, 0]]])  # 第二个三角引用尾部的重复顶点
    FTdup = np.vstack([FT, [[2, 3, 0]]])
    r = P.evaluate_uv(Vdup, VT, Fdup, FTdup, policy="bake_projection", res=2048)
    assert r["facts"]["charts"] == 1, r["facts"]
    assert r["facts"]["dup_vert_pct"] > 0, r["facts"]
    print("OK weld_view_unifies_duplicate_vertices_and_keeps_uv_precision")


def test_rotated_duplicate_stack_and_equivalence_group():
    base = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.2, 0.8, 0.1]], float)
    th = np.pi / 2.0
    R = np.array([[np.cos(th), -np.sin(th), 0], [np.sin(th), np.cos(th), 0], [0, 0, 1.0]])
    P = base
    Q = base @ R.T + np.array([5.0, 0.2, 0.0])
    F = np.array([[0, 1, 2]], dtype=object)
    FT = np.array([[0, 1, 2]], dtype=object)
    VT = np.array([[0.1, 0.1], [0.4, 0.1], [0.2, 0.4]], float)
    r = P_module.evaluate_uv(np.vstack([P, Q]), np.vstack([VT, VT]), np.vstack([F, [[3, 4, 5]]]),
                             np.vstack([FT, FT]), policy="bake_projection", res=2048)
    rel = r["relations"]
    assert rel["counts"].get("intentional_duplicate_stack") == 1, rel
    st = rel["intentional_duplicate_stacks"][0]
    assert st["evidence"].get("transform") in ("rotation", "rotation_reflection"), st
    assert r["verdict"] == "PASS", r["policy_report"]
    # 三份平移重复件 → 一个等价组，实例数 3，深度 3
    Vs = [base + [3.0 * k, 0.0, 0.0] for k in range(3)]
    V = np.vstack(Vs); VT3 = np.vstack([VT] * 3)
    F3 = np.array([[0 + 3 * k, 1 + 3 * k, 2 + 3 * k] for k in range(3)], dtype=object)
    r3 = P_module.evaluate_uv(V, VT3, F3, np.array(F3), policy="bake_projection", res=2048)
    eq = P_module.build_equivalence_groups(V, VT3, F3, np.array(F3), r3["facts"], r3["relations"], grid=128)
    with patch.dict("sys.modules", {"cv2": None}):
        fallback = P_module.build_equivalence_groups(V, VT3, F3, np.array(F3), r3["facts"], r3["relations"], grid=128)
    assert fallback["groups"][0]["max_stack_depth"] == 3, fallback
    assert fallback["groups"][0]["shared_frac_of_group_uv"] == 1.0, fallback
    assert eq["n_groups"] == 1 and eq["groups"][0]["instances"] == 3, eq
    assert eq["groups"][0]["max_stack_depth"] == 3, eq
    assert eq["groups"][0]["shared_uv_area"] > 0 and eq["groups"][0]["shared_frac_of_group_uv"] > 0.5, eq
    print("OK rotated_duplicate_stack_and_equivalence_group", st["evidence"].get("transform"), eq["groups"][0]["max_stack_depth"])

def test_presence_is_distinct_from_existing_uv_budget():
    res = 1024
    clean = _eval([_panel(0, 1)], res=res)
    for area, expected in ((0, None), (0.5, "WARN"), (16, "WARN"), (16.5, "FAIL")):
        facts = {**clean["facts"], "self_overlap_area": area / res**2}
        details = P.evaluate_uv_policy(facts, clean["relations"], res=res)["defects"]
        rows = [row["severity"] for row in details if row["kind"] == "self_overlap"]
        assert rows == ([expected] if expected else [])
    for faces, udim, expected in ((0, False, None), (1, False, "FAIL"), (1, True, "WARN")):
        facts = {**clean["facts"], "out_of_canvas_faces": faces}
        details = P.evaluate_uv_policy(facts, clean["relations"], res=res, udim_allowed=udim)["defects"]
        rows = [row["severity"] for row in details if row["kind"] == "out_of_canvas"]
        assert rows == ([expected] if expected else [])


def test_evaluate_uv_params_mapping_and_policy_override_forwarding():
    V, VT, F, FT = _combine([_panel(0, 1, uv_box=(0.05, 0.35, 0.05, 0.35))])
    kw = P.evaluate_uv(V, VT, F, FT, policy="existing_uv_repair", res=512, udim_allowed=True)
    mp = P.evaluate_uv(V, VT, F, FT, params={"policy": "existing_uv_repair", "res": 512}, udim_allowed=True)
    assert kw["res"] == mp["res"] == 512 and kw["verdict"] == mp["verdict"]
    assert kw["relations"]["counts"] == mp["relations"]["counts"]
    try:
        P.evaluate_uv(V, VT, F, FT, params={"not_a_param": 1})
    except ValueError as exc:
        assert "not_a_param" in str(exc), exc
    else:
        raise AssertionError("unknown evaluate_uv params key must fail")


CASES = [test_evaluate_uv_params_mapping_and_policy_override_forwarding, test_presence_is_distinct_from_existing_uv_budget, test_clean_two_charts_pass, test_unknown_overlap_fails_and_conflict_action,
         test_mirror_stack_allowed_for_bake_but_conflict_for_generation,
         test_duplicate_part_stack_detected, test_overlap_tolerance_scales_with_resolution,
         test_flip_and_zero_area_are_fail_with_local_repair,
         test_whole_negative_chart_and_out_of_canvas_policy,
         test_weld_view_unifies_duplicate_vertices_and_keeps_uv_precision,
         test_rotated_duplicate_stack_and_equivalence_group]

if __name__ == "__main__":
    for c in CASES:
        c()
    print("ALL PASS", len(CASES))
