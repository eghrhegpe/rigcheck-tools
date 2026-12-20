# -*- coding: utf-8 -*-
"""test_uv_source_gate.py — 源 UV 三档闸门（DIRECT / REPAIR / BLOCK）。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_gate_tier as gt


def _g(**kw):
    d = dict(stage_group="贴图生成", flipped_rate_pct=0.2, cross_chart_rate_pct=0.3,
             bad_charts_rate_pct=0.2)
    d.update(kw)
    return gt.source_gate(**d)


def t_direct():
    r = _g()
    assert r["verdict"] == "DIRECT", r


def t_raw_stage_blocked_even_with_clean_metrics():
    r = _g(stage_group="原始/混元生成源", flipped_rate_pct=0.0)
    assert r["verdict"] == "BLOCK", r
    padded = _g(stage_group=" 原始/混元生成源\t ", flipped_rate_pct=0.0)
    assert padded == r, padded


def t_repair_on_moderate_flip_and_cross():
    assert _g(flipped_rate_pct=5.0)["verdict"] == "REPAIR"
    assert _g(cross_chart_rate_pct=1.2)["verdict"] == "REPAIR"
    assert _g(bad_charts_rate_pct=0.6)["verdict"] == "REPAIR"


def t_block_on_high_flip_or_cross():
    assert _g(flipped_rate_pct=12.0)["verdict"] == "BLOCK"
    assert _g(cross_chart_rate_pct=3.0)["verdict"] == "BLOCK"


def t_rates_from_counts_use_face_denominator():
    m = gt.source_gate_metrics(faces=1000, flipped_faces=15, cross_chart_pairs=12, bad_charts=6)
    assert {k: round(v, 6) for k, v in m.items()} == {
        "flipped_rate_pct": 1.5, "cross_chart_rate_pct": 1.2,
        "bad_charts_rate_pct": 0.6}, m
    r = gt.source_gate_from_counts("贴图生成", faces=1000, flipped_faces=15,
                                   cross_chart_pairs=12, bad_charts=6)
    assert r["verdict"] == "REPAIR", r
    assert abs(r["metrics"]["bad_charts_rate_pct"] - 0.6) < 1e-9


def _raises_value_error(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


def t_counts_validation():
    for bad in (0, -1):
        assert _raises_value_error(lambda b=bad: gt.source_gate_metrics(b, 0, 0, 0)), bad
    assert _raises_value_error(lambda: gt.source_gate_metrics(100, -1, 0, 0))


def t_threshold_boundaries_are_inclusive():
    # limit=PASS 上界，warn_limit=WARN 上界（含边界）
    assert _g(flipped_rate_pct=2.0)["verdict"] == "DIRECT"
    assert _g(flipped_rate_pct=2.001)["verdict"] == "REPAIR"
    assert _g(flipped_rate_pct=10.0)["verdict"] == "REPAIR"
    assert _g(flipped_rate_pct=10.001)["verdict"] == "BLOCK"
    assert _g(cross_chart_rate_pct=1.0)["verdict"] == "DIRECT"
    assert _g(cross_chart_rate_pct=1.001)["verdict"] == "REPAIR"
    assert _g(cross_chart_rate_pct=2.0)["verdict"] == "REPAIR"
    assert _g(cross_chart_rate_pct=2.001)["verdict"] == "BLOCK"
    assert _g(bad_charts_rate_pct=0.5)["verdict"] == "DIRECT"
    assert _g(bad_charts_rate_pct=0.501)["verdict"] == "REPAIR"
    assert _g(bad_charts_rate_pct=2.5)["verdict"] == "REPAIR"


def t_from_audit_and_mesh():
    assert _raises_value_error(lambda: gt.source_gate_from_audit("贴图生成", {"faces": 10}))
    a = dict(faces=100, flipped_faces=0, cross_chart_pairs=0, bad_charts=0)
    r = gt.source_gate_from_audit("贴图生成", a)
    assert r["verdict"] == "DIRECT", r
    assert r["audit_summary"]["faces"] == 100

    # 干净两三角正方形：semantic_audit → source_gate_mesh 应 DIRECT
    V = np.asarray([(0.05, 0.05, 0), (0.45, 0.05, 0),
                    (0.45, 0.45, 0), (0.05, 0.45, 0)], float)
    VT = np.asarray([(0.05, 0.05), (0.45, 0.05),
                     (0.45, 0.45), (0.05, 0.45)], float)
    F = np.asarray([[0, 1, 3], [1, 2, 3]], dtype=object)
    FT = np.asarray([[0, 1, 3], [1, 2, 3]], dtype=object)
    rm = gt.source_gate_mesh(V, VT, F, FT, "贴图生成", res=256)
    assert rm["verdict"] == "DIRECT", rm
    assert rm["audit"]["faces"] == 2 and rm["audit"]["chart_count"] == 1


def t_source_mesh_does_not_authorize_out_of_canvas_uvs():
    V = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]])
    F = FT = [[0, 1, 2]]
    clean = np.array([[.1, .1], [.4, .1], [.1, .4]])
    ok = gt.source_gate_mesh(V, clean, F, FT, "贴图生成", res=64)
    bad = gt.source_gate_mesh(V, clean + 2, F, FT, "贴图生成", res=64)
    assert ok["verdict"] == "DIRECT", ok
    assert bad["audit"]["semantic_verdict"] == "FAIL", bad
    assert bad["verdict"] == "BLOCK", bad
    assert bad["audit_summary"]["out_of_canvas_faces"] == 1, bad
    assert "source_out_of_canvas=FAIL" in bad["reasons"], bad
    # Optional evidence does not change the legacy count-only contract.
    assert gt.source_gate_from_counts("贴图生成", 1, 0, 0, 0)["verdict"] == "DIRECT"
    audit = dict(faces=100, flipped_faces=0, cross_chart_pairs=0, bad_charts=3,
                 semantic_verdict="FAIL", out_of_canvas_faces=0)
    assert gt.source_gate_from_audit("贴图生成", audit)["verdict"] == "REPAIR"


def t_source_cli_blocks_off_canvas_and_rejects_blank_mode():
    obj = "v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 2 2\nvt 3 2\nvt 2 3\nf 1/1 2/2 3/3\n"
    script = os.path.join(HERE, "tools", "uv", "uv_gate_tier.py")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "off.obj"
        path.write_text(obj, encoding="utf-8")
        out = Path(tmp) / "source.json"
        argv = [sys.executable, script, str(path), "--res", "64", "--source-gate"]
        result = subprocess.run(argv + ["贴图生成", "--json", str(out)],
                                capture_output=True)
        assert result.returncode == 1 and b"BLOCK" in result.stdout, result
        evidence = json.loads(out.read_text(encoding="utf-8"))
        assert evidence["verdict"] == "BLOCK", evidence
        assert evidence["audit_summary"]["out_of_canvas_faces"] == 1, evidence
        blank = Path(tmp) / "blank.json"
        for value, flags in (("", ["--coverage-bounds"]), ("   ", []), ("", [])):
            result = subprocess.run(argv + [value, *flags, "--json", str(blank)],
                                    capture_output=True)
            assert result.returncode == 2 and not blank.exists(), result
            assert b"nonblank" in result.stderr, result



def t_invalid_source_mesh_never_runs_geometry_audit():
    v = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    vt = [[.1, .1], [.6, .1], [.1, .6]]
    f = [[0, 1, 2]]
    cases = [
        (v, [], f, [[-1, -1, -1]], "zero_uv"),
        (v, vt, f, [[0, 1, -1]], "missing_corner"),
        (v, [[float("nan"), .1], *vt[1:]], f, f, "nonfinite_uv"),
        (v, vt, f, [[0, 1, 9]], "illegal_index"),
        (v, vt, [], [], "invalid_face"),
        (None, vt, f, f, "invalid_face"),
    ]
    with patch.object(gt.SC, "semantic_audit", side_effect=AssertionError("invalid audit executed")):
        for v0, vt0, f0, ft0, defect in cases:
            r = gt.source_gate_mesh(v0, vt0, f0, ft0, "贴图生成", res=64)
            assert r["verdict"] == "BLOCK", r
            assert r["audit"] == {"status": "NOT_RUN"}, r
            assert r["states"] == {"source_input_l0": "FAIL"}, r
            assert r["metrics"] == {}, r
            assert defect in {d["category"] for d in r["input_defects"]}, r


def t_invalid_source_cli_returns_a_block_report_not_exception():
    base = "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
    cases = [
        ("f 1 2 3\n", "zero_uv"),
        ("vt .1 .1\nvt .6 .1\nf 1/1 2/2 3\n", "missing_corner"),
        ("vt nan .1\nvt .6 .1\nvt .1 .6\nf 1/1 2/2 3/3\n", "nonfinite_uv"),
    ]
    script = os.path.join(HERE, "tools", "uv", "uv_gate_tier.py")
    with tempfile.TemporaryDirectory() as tmp:
        for snippet, category in cases:
            path = Path(tmp) / (category + ".obj")
            out = path.with_suffix(".json")
            path.write_text(base + snippet, encoding="utf-8")
            r = subprocess.run([sys.executable, script, str(path), "--res", "64",
                                "--source-gate", "贴图生成", "--json", str(out)],
                               capture_output=True)
            assert r.returncode == 1 and b"BLOCK" in r.stdout and b"Traceback" not in r.stderr, r
            report = json.loads(out.read_text(encoding="utf-8"))
            assert report["audit"]["status"] == "NOT_RUN", report
            assert category in {d["category"] for d in report["input_defects"]}, report



def t_source_mapping_evidence_explains_direct_without_changing_it():
    # One degenerate chart among 225 keeps the old rate policy DIRECT.
    uv = []
    for i in range(225):
        x, y = (i % 15) / 16, (i // 15) / 16
        uv.extend([(x, y), (x + .02, y), (x, y + .02)])
    uv[2] = (.01, 0.)
    v = [(x, y, i) for i in range(225) for x, y in ((0, 0), (1, 0), (0, 1))]
    f = [list(range(3*i, 3*i+3)) for i in range(225)]
    mesh = (v, uv, f, f)
    old = gt.source_gate_mesh(*mesh, "贴图生成", res=64)
    assert old["verdict"] == "DIRECT"
    with patch.object(gt, "_l2_checks", side_effect=AssertionError("L2 ran")):
        new = gt.source_gate_mesh(*mesh, "贴图生成", res=64, mapping_evidence=True)
    assert new.pop("mapping_evidence") == {
        "l1_tier": "FAIL", "categories": ["degenerate"], "overlap_scan_complete": True}
    assert new == old


def t_source_mapping_evidence_legal_reuse_and_scan_limit_are_explicit():
    v = [(x, y, z) for z in (0, 1) for x, y in ((0, 0), (1, 0), (0, 1))]
    uv = [[.1, .2], [.9, .2], [.5, .65]] * 2
    f = [[0, 1, 2], [3, 4, 5]]
    mesh = (v, uv, f, f)
    r = gt.source_gate_mesh(*mesh, "贴图生成", res=64, mapping_evidence=True)
    assert r["verdict"] == "BLOCK" and r["mapping_evidence"] == {
        "l1_tier": "WARN", "categories": ["legal_reuse"], "overlap_scan_complete": True}
    with patch.object(gt.INJ, "DEFAULT_MAX_OVERLAP_PAIRS", 1):
        r = gt.source_gate_mesh(*mesh, "贴图生成", res=64, mapping_evidence=True)
        assert r["mapping_evidence"] == {
            "l1_tier": "UNVERIFIED", "categories": ["legal_reuse"], "overlap_scan_complete": False}
        v[5] = (0, 2, 1)
        r = gt.source_gate_mesh(*mesh, "贴图生成", res=64, mapping_evidence=True)
        assert r["mapping_evidence"] == {
            "l1_tier": "FAIL", "categories": ["unexpected_overlap"], "overlap_scan_complete": False}


def t_source_mapping_budget_does_not_change_formal_l1():
    # The retained prefix is legal reuse; legacy L1 also sees the later mismatch.
    v = [(x, y, z) for z in range(4) for x, y in ((0, 0), (1, 0), (0, 1))]
    v[-1] = (0, 2, 3)
    uv = [(.1, .1), (.3, .1), (.1, .3)] * 2 + [(.6, .1), (.8, .1), (.6, .3)] * 2
    f = [[i, i + 1, i + 2] for i in range(0, 12, 3)]
    args = (np.asarray(v, dtype=float), np.asarray(uv, dtype=float), f, f)
    _, params = gt._thresholds()
    groups = gt.INJ.chart_groups_from_corners(f, f, list(range(4)))
    with patch.object(gt.INJ, "DEFAULT_MAX_OVERLAP_PAIRS", 1):
        defects, _ = gt._l1_checks(*args, groups, params)
        assert gt._l1_tier(defects) == "FAIL"
        evidence = gt.source_gate_mesh(*args, "贴图生成", res=64, mapping_evidence=True)
        assert evidence["mapping_evidence"] == {
            "l1_tier": "UNVERIFIED", "categories": ["legal_reuse"], "overlap_scan_complete": False}


def t_source_mapping_cli_is_opt_in_and_skips_invalid_input():
    with tempfile.TemporaryDirectory() as tmp:
        obj = Path(tmp) / "zero.obj"
        obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
        script = os.path.join(HERE, "tools", "uv", "uv_gate_tier.py")
        out = obj.with_suffix(".json")
        args = [sys.executable, script, str(obj), "--mapping-evidence", "--json", str(out)]
        p = subprocess.run(args, capture_output=True)
        assert p.returncode == 2 and not out.exists(), p
        p = subprocess.run(args + ["--source-gate", "贴图生成"], capture_output=True)
        assert p.returncode == 1 and b"UVMAPPING L1=NOT_RUN" in p.stdout, p
        r = json.loads(out.read_text(encoding="utf-8"))
        assert r["verdict"] == "BLOCK" and r["mapping_evidence"] == {
            "l1_tier": "NOT_RUN", "categories": []}



def main():
    t_direct(); print("PASS t_direct")
    t_raw_stage_blocked_even_with_clean_metrics(); print("PASS t_raw_stage_blocked_even_with_clean_metrics")
    t_repair_on_moderate_flip_and_cross(); print("PASS t_repair_on_moderate_flip_and_cross")
    t_block_on_high_flip_or_cross(); print("PASS t_block_on_high_flip_or_cross")
    t_rates_from_counts_use_face_denominator(); print("PASS t_rates_from_counts_use_face_denominator")
    t_counts_validation(); print("PASS t_counts_validation")
    t_threshold_boundaries_are_inclusive(); print("PASS t_threshold_boundaries_are_inclusive")
    t_from_audit_and_mesh(); print("PASS t_from_audit_and_mesh")
    t_source_mesh_does_not_authorize_out_of_canvas_uvs(); print("PASS off-canvas API")
    t_source_cli_blocks_off_canvas_and_rejects_blank_mode(); print("PASS off-canvas CLI")
    t_invalid_source_mesh_never_runs_geometry_audit(); print("PASS malformed source API")
    t_invalid_source_cli_returns_a_block_report_not_exception(); print("PASS malformed source CLI")
    t_source_mapping_evidence_explains_direct_without_changing_it()
    t_source_mapping_evidence_legal_reuse_and_scan_limit_are_explicit()
    t_source_mapping_cli_is_opt_in_and_skips_invalid_input()
    t_source_mapping_budget_does_not_change_formal_l1()
    print("16/16 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
