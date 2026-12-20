# -*- coding: utf-8 -*-
"""test_uv_migration_pipeline.py — 单次调用 UV 迁移管线（源闸门 → 表面迁移 → 保向咬合）回归。"""
import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_migration_pipeline as MP  # noqa: E402
from tools.uv import uv_transfer_surface as TS  # noqa: E402
from proc_io import py_argv, run_capture  # noqa: E402


def _raises_value_error(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


def _quad():
    V = np.asarray([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0),
                    (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)], float)
    F = np.asarray([[0, 1, 2], [0, 2, 3]], int)
    UV = np.asarray([[(0.1, 0.1), (0.4, 0.1), (0.4, 0.4)],
                     [(0.1, 0.1), (0.4, 0.4), (0.1, 0.4)]], float)
    return V, F, UV


def t_clean_quad_migrates_and_passes_gate():
    V, F, UV = _quad()
    r = MP.migrate_surface(V, F, UV, V.copy(), F.copy(), stage_group="贴图生成", gate_res=256)
    assert r["source_gate"]["verdict"] == "DIRECT", r["source_gate"]
    assert r["gate_action"] == "proceed"
    assert r["uv"].shape == UV.shape and np.isfinite(r["uv"]).all()
    assert r["transfer"]["uncovered"].sum() == 0
    assert set(r["weld"].keys()) >= {"groups", "clusters", "rejected_clusters", "changed_corners"}
    assert r["params"]["weld_cluster_tol"] == 0.1 and r["params"]["transfer_candidate_k"] == 24
    print("OK clean_quad_migrates_and_passes_gate")


def t_blocked_source_refuses_and_override():
    V, F, UV = _quad()
    try:
        MP.migrate_surface(V, F, UV, V.copy(), F.copy(),
                           stage_group="原始/混元生成源", gate_res=256)
    except MP.SourceGateBlocked as exc:
        assert exc.gate["verdict"] == "BLOCK"
    else:
        raise AssertionError("BLOCK source must raise SourceGateBlocked")
    r = MP.migrate_surface(V, F, UV, V.copy(), F.copy(),
                           stage_group="原始/混元生成源", allow_blocked=True, gate_res=256)
    assert r["source_gate"]["verdict"] == "BLOCK" and r["gate_action"] == "proceed_allowed_blocked"
    print("OK blocked_source_refuses_and_override")


def t_export_uncovered_policy():
    V, F, UV = _quad()
    bad = UV.copy(); bad[0, 1, 0] = np.nan
    with tempfile.TemporaryDirectory(prefix="uvmig_") as td:
        p_err = os.path.join(td, "err.obj"); p_zero = os.path.join(td, "zero.obj")
        assert _raises_value_error(lambda: MP.export_uv_obj(p_err, V, F, bad))
        assert not os.path.exists(p_err)
        MP.export_uv_obj(p_zero, V, F, bad, uncovered_policy="zero")
        _, F2, UV2 = TS.read_obj_uv(p_zero)
        assert len(F2) == len(F) and np.isfinite(UV2).all() and UV2[0, 1, 0] == 0.0
    print("OK export_uncovered_policy")


def t_obj_io_and_cli():
    V, F, UV = _quad()
    with tempfile.TemporaryDirectory(prefix="uvmig_") as td:
        hp = os.path.join(td, "high.obj"); lp = os.path.join(td, "low.obj")
        op = os.path.join(td, "out.obj"); rp = os.path.join(td, "rep.json")
        TS.write_transfer_obj(hp, V, F, UV)
        TS.write_transfer_obj(lp, V, F, UV)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = MP.main(["--high", hp, "--low", lp, "--stage", "贴图生成",
                          "--out", op, "--report", rp, "--gate-res", "256"])
        assert rc == 0, (rc, buf.getvalue())
        assert "UVMIGRATE" in buf.getvalue() and "DIRECT" in buf.getvalue()
        assert os.path.isfile(op) and os.path.isfile(rp)
        rep = json.load(open(rp, encoding="utf-8"))
        assert rep["island_action"] == "preserve" and rep["island_precision"] == 0.0, rep
        V2, F2, UV2 = TS.read_obj_uv(op)
        assert len(F2) == len(F) and np.isfinite(UV2).all()
        # BLOCK 时 CLI 必须返回非零且不写输出 OBJ
        op2 = os.path.join(td, "blocked.obj")
        with redirect_stdout(io.StringIO()):
            rc2 = MP.main(["--high", hp, "--low", lp, "--stage", "原始/混元生成源",
                           "--out", op2, "--gate-res", "256"])
        assert rc2 == 1 and not os.path.exists(op2), rc2
    print("OK obj_io_and_cli")


def t_malformed_source_reports_block_even_with_override():
    V, F, UV = _quad()
    with tempfile.TemporaryDirectory(prefix="uvmig_bad_") as td:
        root = Path(td)
        high = root / "missing.obj"
        low = root / "valid.obj"
        report = root / "reports" / "blocked.json"
        out = root / "must-not-exist.obj"
        high.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
        TS.write_transfer_obj(low, V, F, UV)
        with patch.object(MP._ts, "transfer_surface", side_effect=AssertionError("invalid transfer")):
            with redirect_stdout(io.StringIO()):
                rc = MP.main(["--high", str(high), "--low", str(low), "--stage", "贴图生成",
                              "--report", str(report), "--out", str(out), "--allow-blocked"])
        assert rc == 1 and not out.exists(), rc
        evidence = json.loads(report.read_text(encoding="utf-8"))
        assert evidence["gate_action"] == "blocked", evidence
        assert evidence["source_gate"]["audit"]["status"] == "NOT_RUN", evidence
        assert evidence["source_gate"]["input_defects"], evidence


def t_cli_reports_refused_export_without_touching_obj():
    v, f, uv = _quad()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        high, low = root / "高.obj", root / "低.obj"
        out, report = root / "候选.obj", root / "reports" / "report.json"
        TS.write_transfer_obj(high, v, f, uv)
        low_faces = np.vstack((f, [[4, 5, 6]]))
        TS.write_transfer_obj(low, np.vstack((v, v[:3] + [0, 0, 10])), low_faces,
                              np.concatenate((uv, uv[:1])))
        argv = py_argv(Path(MP.__file__), "--high", high, "--low", low,
                       "--stage", "贴图生成", "--gate-res", 64, "--mapping-evidence",
                       "--out", out, "--report", report)
        first = run_capture(argv)
        assert first.returncode == 1 and "Traceback" not in first.stderr, first
        assert not out.exists(), out
        denied = json.loads(report.read_text(encoding="utf-8"))
        assert denied["output_status"] == "blocked_uncovered", denied
        assert denied["output"] is None and denied["requested_output"] == str(out), denied
        assert denied["output_nonfinite_corners"] == denied["transfer"]["uncovered_corners"] == 3, denied
        assert denied["gate_action"] == "proceed", denied
        assert denied["source_gate"]["mapping_evidence"]["l1_tier"] == "PASS", denied
        assert denied["uncovered_policy"] == "error", denied
        assert _raises_value_error(lambda: MP.migrate_surface_obj(str(high), str(low), out_path=str(out)))
        previous = b"prior OBJ must survive"
        out.write_bytes(previous)
        assert run_capture(argv).returncode == 1
        assert out.read_bytes() == previous

        zero = run_capture([*argv, "--uncovered", "zero"])
        assert zero.returncode == 0, zero
        exported = json.loads(report.read_text(encoding="utf-8"))
        assert exported["output"] == str(out) and exported["uncovered_policy"] == "zero", exported
        assert "output_status" not in exported and exported["transfer"]["uncovered_corners"] == 3, exported
        _, faces, uv_out = TS.read_obj_uv(out)
        assert np.array_equal(faces, low_faces) and np.all(uv_out[-1] == 0), uv_out
        assert np.allclose(uv_out[:2], uv), uv_out

        report_only = run_capture([*argv[:-4], "--report", str(report)])
        assert report_only.returncode == 0, report_only
        observed = json.loads(report.read_text(encoding="utf-8"))
        assert observed["output"] is None and "output_status" not in observed, observed
        assert observed["transfer"]["uncovered_corners"] == 3, observed
    print("OK cli_reports_refused_export_without_touching_obj")


def t_cli_rejects_report_aliases():
    v, f, uv = _quad()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        high, low, out = (root / name for name in ("high.obj", "low.obj", "out.obj"))
        for path in (high, low, out):
            TS.write_transfer_obj(path, v, f, uv)
        snapshots = [path.read_bytes() for path in (high, low, out)]
        argv = py_argv(Path(MP.__file__), "--high", high, "--low", low, "--out", out)
        for path in (high, low, out):
            result = run_capture([*argv, "--report", str(path)])
            assert result.returncode == 2 and "--report" in result.stderr, result
        assert [path.read_bytes() for path in (high, low, out)] == snapshots
    print("OK cli_rejects_report_aliases")


def t_cli_reports_wrong_indices_before_any_projection():
    v, f, uv = _quad()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        high, low, out, report = (root / name for name in ("high.obj", "low.obj", "out.obj", "report.json"))
        out.write_bytes(b"original")
        for index, invalid in enumerate((high, low)):
            TS.write_transfer_obj(high, v, f, uv)
            TS.write_transfer_obj(low, v, f, uv)
            obj = invalid.read_text(encoding="utf-8").replace("f 1/1", "f 1/0", 1)
            invalid.write_text(obj + "vt 0.5 0.5\n", encoding="utf-8")
            args = [str(x) for x in ("--high", high, "--low", low, "--out", out,
                                     "--report", report, "--allow-blocked")]
            with patch.object(MP, "migrate_surface", side_effect=AssertionError("must not project")):
                with redirect_stdout(io.StringIO()):
                    assert MP.main(args) == 1
            evidence = json.loads(report.read_text(encoding="utf-8"))
            assert evidence["output"] is None and evidence["source_gate"] is None, evidence
            assert evidence["input_error"]["role"] == ("high", "low")[index], evidence
            assert evidence["input_error"]["code"] == "invalid_obj_index", evidence
            assert evidence["input_error"]["index_kind"] == "vt", evidence
            assert out.read_bytes() == b"original"


def t_island_policy_controls():
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                  [2, 0, 0], [3, 0, 0], [2, 1, 0]], float)
    F = np.array([[0, 1, 2], [3, 4, 5]], int)
    UV = np.array([[[0.0, 0.0], [0.3, 0.0], [0.0, 0.3]],
                   [[0.7, 0.7], [1.0, 0.7], [0.7, 1.0]]], float)
    Vl = np.array([[0.5, 0.2, 0], [2.5, 0.2, 0], [1.0, 0.8, 0]], float)
    Fl = np.array([[0, 1, 2]], int)
    p = {"transfer_max_dist_frac": 0.3, "transfer_normal_filter": 0,
         "transfer_candidate_k": 24, "transfer_chart_atol": 1e-6,
         "weld_area_weight": 1, "weld_cluster_tol": 0.1,
         "weld_edge_connected": 1, "weld_preserve_orientation": 1,
         "weld_orientation_fallback": 1}
    base = MP.migrate_surface(V, F, UV, Vl, Fl, params=p)
    assert base["strict_island"] is False and base["island_precision"] == 0.0
    assert base["island_action"] == "preserve"
    assert not base["transfer"]["uncovered"].any()
    summary = MP.migration_summary(base)
    assert summary["island_action"] == "preserve"
    assert summary["island_precision"] == 0.0
    assert summary["transfer"]["island_conflict_corners"] == 1
    assert summary["transfer"]["island_conflict_qualified_corners"] == 0
    assert "islands_fully_supported" in summary["transfer"]
    graded = MP.migrate_surface(V, F, UV, Vl, Fl, params=p, island_precision=0.5)
    assert graded["island_action"] == "drop" and graded["island_precision"] == 0.5
    assert graded["transfer"]["uncovered"].any()
    assert MP.migration_summary(graded)["transfer"]["island_conflict_qualified_corners"] == 1
    loose = MP.migrate_surface(V, F, UV, Vl, Fl, params=p, island_precision=0.2)
    assert not loose["transfer"]["uncovered"].any()
    preserved = MP.migrate_surface(V, F, UV, Vl, Fl, params=p,
                                   island_precision=1.0, island_action="preserve")
    assert preserved["island_action"] == "preserve"
    assert not preserved["transfer"]["uncovered"].any()
    assert np.isfinite(preserved["uv"]).all()
    assert MP.migration_summary(preserved)["transfer"]["island_conflict_corners"] == 1
    assert MP.migration_summary(preserved)["transfer"]["island_conflict_qualified_corners"] == 1
    strict = MP.migrate_surface(V, F, UV, Vl, Fl, params=p, strict_island=True)
    assert strict["strict_island"] is True and strict["island_precision"] == 1.0
    assert strict["island_action"] == "drop"
    assert strict["transfer"]["uncovered"].any()
    explicitly_dropped = MP.migrate_surface(V, F, UV, Vl, Fl, params=p, island_action="drop")
    assert explicitly_dropped["island_precision"] == 1.0
    assert explicitly_dropped["transfer"]["uncovered"].any()
    lp = MP.load_migration_params()
    assert lp["transfer_island_precision"] == 0.0 and lp["transfer_island_action"] == "auto"
    assert _raises_value_error(lambda: MP.migrate_surface(
        V, F, UV, Vl, Fl, params=p, island_precision=-0.1)), "非法 island_precision 应抛 ValueError"
    assert _raises_value_error(lambda: MP.migrate_surface(
        V, F, UV, Vl, Fl, params=p, island_action="bogus")), "非法 island_action 应抛 ValueError"
    print("OK island_policy_controls")


def t_param_normalization_and_partial_overrides():
    defaults = MP.load_migration_params()
    assert MP.normalize_migration_params() == defaults
    partial = {"transfer_max_dist_frac": 0.25, "weld_cluster_tol": None,
               "custom_metric": 7}
    merged = MP.normalize_migration_params(partial)
    assert merged["transfer_max_dist_frac"] == 0.25
    assert merged["weld_cluster_tol"] is None
    assert merged["custom_metric"] == 7
    assert merged["transfer_candidate_k"] == defaults["transfer_candidate_k"]
    assert merged["transfer_island_action"] == defaults["transfer_island_action"]
    assert merged["weld_orientation_fallback"] == defaults["weld_orientation_fallback"]
    assert partial == {"transfer_max_dist_frac": 0.25, "weld_cluster_tol": None,
                       "custom_metric": 7}, "调用方入参不应被修改"
    V, F, UV = _quad()
    # 只覆盖一个键也能驱动完整管线，缺省键从 criteria 补齐
    r = MP.migrate_surface(V, F, UV, V.copy(), F.copy(),
                           params={"transfer_candidate_k": 8}, gate_res=256)
    assert r["params"]["transfer_candidate_k"] == 8
    assert r["params"]["weld_cluster_tol"] == defaults["weld_cluster_tol"]
    assert MP.migrate_surface(V, F, UV, V.copy(), F.copy(),
                              params={"weld_cluster_tol": None}, gate_res=256)["uv"].shape == UV.shape
    bad_cases = (
        "not-a-mapping", {"transfer_max_dist_frac": -0.1},
        {"transfer_island_precision": 1.5}, {"transfer_chart_atol": float("nan")},
        {"transfer_candidate_k": 0}, {"weld_edge_connected": 2},
        {"weld_cluster_tol": "far"}, {"weld_orientation_fallback": None},
    )
    for bad in bad_cases:
        assert _raises_value_error(lambda b=bad: MP.normalize_migration_params(b)), bad
    print("OK param_normalization_and_partial_overrides")


def t_migration_reports_source_mapping_without_changing_route():
    v, f, uv = _quad()
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        high, low = p / "源.obj", p / "低.obj"
        report = p / "report.json"
        TS.write_transfer_obj(high, v, f, uv)
        TS.write_transfer_obj(low, v, f, uv)
        args = ["--high", str(high), "--low", str(low), "--report", str(report), "--gate-res", "64"]
        with redirect_stdout(io.StringIO()):
            assert MP.main(args + ["--stage", "贴图生成"]) == 0
        prior = json.loads(report.read_text(encoding="utf-8"))
        with redirect_stdout(io.StringIO()):
            assert MP.main(args + ["--stage", "贴图生成", "--mapping-evidence"]) == 0
        new = json.loads(report.read_text(encoding="utf-8"))
        assert new["source_gate"].pop("mapping_evidence") == {
            "l1_tier": "PASS", "categories": [], "overlap_scan_complete": True}
        assert new == prior and new["gate_action"] == "proceed"
        with redirect_stdout(io.StringIO()):
            assert MP.main(args + ["--stage", "贴图生成", "--mapping-evidence", "--strict-island"]) == 0
        both = json.loads(report.read_text(encoding="utf-8"))
        assert both["strict_island"] and both["source_gate"]["mapping_evidence"]["l1_tier"] == "PASS"



def t_unknown_option_rejected():
    V, F, UV = _quad()
    for call, label in (
        (lambda: MP.migrate_surface(V, F, UV, V, F, bogus_option=1), "migrate_surface"),
        (lambda: MP.migrate_surface_obj("x.obj", "y.obj", bogus_option=1), "migrate_surface_obj"),
    ):
        try:
            call()
        except TypeError as exc:
            assert "bogus_option" in str(exc), (label, exc)
        else:
            raise AssertionError("%s must reject unknown keyword options" % label)
    print("OK unknown_option_rejected")


def test_source_gate_for_uvc_param_call_modes_equivalence():
    V, F, UV = _quad()
    seen = []

    def stub(*args, **kwargs):
        seen.append((args[4], [np.asarray(x).tolist() for x in args[:4]], kwargs))
        return {"verdict": "DIRECT"}

    base = MP.normalize_source_gate_for_uvc_params()
    assert base == {"res": 2048, "mapping_evidence": False}
    with patch.object(MP._gt, "source_gate_mesh", stub):
        kw = dict(res=512, mapping_evidence=True)
        MP.source_gate_for_uvc(V, F, UV, "body", **kw)
        MP.source_gate_for_uvc(V, F, UV, "body", params=kw)
        MP.source_gate_for_uvc(V, F, UV, "body", params={"res": 128}, res=512,
                               mapping_evidence=True)
        assert seen[0][0] == "body" and seen[0][2] == {"res": 512, "mapping_evidence": True}
        assert seen[1] == seen[0] and seen[2] == seen[0]

    def _fails(fn, error):
        try:
            fn()
        except error:
            return True
        return False

    assert _fails(lambda: MP.normalize_source_gate_for_uvc_params({"bad": 1}), ValueError)
    assert _fails(lambda: MP.normalize_source_gate_for_uvc_params(bad=1), TypeError)
    assert _fails(lambda: MP.source_gate_for_uvc(V, F, UV, "body", 512), TypeError)
    assert _fails(lambda: MP.source_gate_for_uvc(V, F, UV, "body", *kw.values()), TypeError)
    assert _fails(lambda: MP.source_gate_for_uvc(V, F, UV, "body", 512, res=512), TypeError)
    assert _fails(lambda: MP.source_gate_for_uvc(V, F, UV, "body", 512, params={"res": 512}), TypeError)
    assert _fails(lambda: MP.source_gate_for_uvc(V, F, UV, "body", foo=1), TypeError)
    assert _fails(lambda: MP.source_gate_for_uvc(V, F, UV, "body", 512, True), TypeError)


def main():
    t_clean_quad_migrates_and_passes_gate()
    t_blocked_source_refuses_and_override()
    t_export_uncovered_policy()
    t_obj_io_and_cli()
    t_malformed_source_reports_block_even_with_override()
    t_island_policy_controls()
    t_param_normalization_and_partial_overrides()
    t_migration_reports_source_mapping_without_changing_route()
    t_cli_reports_refused_export_without_touching_obj()
    t_cli_rejects_report_aliases()
    t_cli_reports_wrong_indices_before_any_projection()
    t_unknown_option_rejected()
    print("12/12 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
