# -*- coding: utf-8 -*-
"""Animation Regression Runner 契约测试（纯 Python，不启动 Blender）。"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.gate import anim_regression as AR  # noqa: E402


def test_quality_count_uses_existing_detector_verdict():
    for tool, field, sample in (
        ("anim_probe", "edges_over_gate", lambda x: {"edge_summary": [{"edges_over_gate": x}]}),
        ("anim_defect_export", "over_frames", lambda x: {"action_summary": {"walk": {"over_frames": x}}}),
        ("anim_defect_export", "seam_over_total", lambda x: {"seam_over_total": x}),
    ):
        case = AR.RegressionCase(id=field, tool=tool, asset="unused")
        assert AR.evaluate_quality(case, sample(0))["status"] == "PASS"
        assert AR.evaluate_quality(case, sample(1))["status"] == "FAIL"
        assert AR.evaluate_quality(case, sample(float("nan")))["status"] == "FAIL"


def test_saved_fingerprint_serialization_stays_compatible():
    prepared = [{"名字": "动作", "order": 2}]
    raw = json.dumps(prepared, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert AR.sha256_json(prepared, short=16) == hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    with tempfile.TemporaryDirectory() as td:
        repo = Path(td)
        assert AR.criteria_hash(repo) == ""
        folder = repo / "criteria"
        (folder / "nested").mkdir(parents=True)
        (folder / "nested/z.json").write_bytes(b"{}")
        (folder / "a.json").write_bytes(b"[]")
        expected = hashlib.sha256(b"a.json\0[]\0nested/z.json\0{}\0").hexdigest()
        assert AR.criteria_hash(repo) == expected


def test_report_writer_preserves_previous_complete_json_on_failure():
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "run.json"
        original = {"状态": "ok"}
        AR._write(path, original)
        before = path.read_bytes()
        assert before == json.dumps(original, ensure_ascii=False, indent=1).encode("utf-8")
        with patch("proc_io.os.replace", side_effect=OSError("publication refused")):
            try:
                AR._write(path, {"状态": "new"})
            except OSError:
                pass
            else:
                raise AssertionError("write must not bypass publication failure")
        assert path.read_bytes() == before


def _proc(rc=0, out="", err=""):
    return SimpleNamespace(returncode=rc, stdout=out, stderr=err)


def _write_doc(out_json, doc):
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def _case(asset, compare=None):
    return AR.RegressionCase(
        id="clip.walk", tool="clip_suite", asset=str(asset),
        args={"clips": ["walk"]},
        compare=compare or [
            {"path": "clips.walk.parts.clothing.p99", "direction": "lower", "tolerance": 1e-4},
            {"path": "clips.walk.verdict", "direction": "equal"},
        ])


def test_compare_metric_statuses():
    assert AR.compare_metric(1.2, 1.2) == "UNCHANGED"
    assert AR.compare_metric(1.2, 1.21, direction="lower", tolerance=0.02) == "UNCHANGED"
    assert AR.compare_metric(1.2, 1.1, direction="lower") == "IMPROVED"
    assert AR.compare_metric(1.2, 1.3, direction="lower") == "REGRESSED"
    assert AR.compare_metric(90.0, 95.0, direction="higher") == "IMPROVED"
    assert AR.compare_metric(90.0, 85.0, direction="higher") == "REGRESSED"
    assert AR.compare_metric("OK", "OK", direction="equal") == "UNCHANGED"
    assert AR.compare_metric("OK", "GATE", direction="equal") == "REGRESSED"
    assert AR.compare_metric([1.0, 2.0], [1.0, 2.001], tolerance=0.01) == "UNCHANGED"
    assert AR.compare_metric([1.0, 2.0], [1.0, 2.5], tolerance=0.01) == "REGRESSED"


def test_compare_documents_reports_missing_metric_as_untested():
    base = {"clips": {"walk": {"p99": 1.2, "verdict": "OK"}}}
    cur = {"clips": {"walk": {"p99": 1.2}}}
    status, rows = AR.compare_documents(base, cur, [
        {"path": "clips.walk.p99", "direction": "lower"},
        {"path": "clips.walk.verdict", "direction": "equal"},
    ])
    assert status == "UNTESTED"
    assert rows[0]["status"] == "UNCHANGED"
    assert rows[1]["status"] == "UNTESTED"


def test_record_and_run_environment_and_status_contracts():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        asset = root / "asset.blend"
        asset.write_bytes(b"fake-blend")
        case = _case(asset)
        baseline_dir = root / "baseline"
        out_dir = root / "out"

        docs = {"doc": {"clips": {"walk": {"parts": {"clothing": {"p99": 1.2}},
                                            "verdict": "OK"}}}}
        def fake(cmd, cwd, timeout, out_json):
            _write_doc(out_json, docs["doc"])
            return _proc(0)

        manifest = AR.record_suite([case], baseline_dir, None, "fake-blender",
                                   note="initial golden", executor=fake)
        assert case.id in manifest["cases"]
        assert (baseline_dir / "manifest.json").exists()
        assert (baseline_dir / "clip.walk.json").exists()
        # 金样记录必须带 note；已有基线必须 --force 才能覆盖
        try:
            AR.record_suite([case], baseline_dir, None, "fake", note=" ", executor=fake)
        except ValueError:
            pass
        else:
            raise AssertionError("空 note 应拒绝")
        try:
            AR.record_suite([case], baseline_dir, None, "fake", note="again", executor=fake)
        except FileExistsError:
            pass
        else:
            raise AssertionError("已有基线无 --force 应拒绝")

        rep = AR.run_suite([case], baseline_dir, out_dir, None, "fake-blender", executor=fake)
        assert rep["status"] == "UNCHANGED" and rep["results"][0]["status"] == "UNCHANGED"

        docs["doc"]["clips"]["walk"]["parts"]["clothing"]["p99"] = 1.3
        rep = AR.run_suite([case], baseline_dir, out_dir, None, "fake-blender", executor=fake)
        assert rep["status"] == "REGRESSED"
        docs["doc"]["clips"]["walk"]["parts"]["clothing"]["p99"] = 1.1
        rep = AR.run_suite([case], baseline_dir, out_dir, None, "fake-blender", executor=fake)
        assert rep["status"] == "IMPROVED"

        # 环境变化 -> INCOMPARABLE，而不是误判 REGRESSED/UNCHANGED
        orig_ver = AR.blender_version
        AR.blender_version = lambda b: "Blender 1.0" if b == "fake-blender" else "Blender 2.0"
        try:
            rep = AR.run_suite([case], baseline_dir, out_dir, None, "other-blender", executor=fake)
        finally:
            AR.blender_version = orig_ver
        assert rep["status"] == "INCOMPARABLE"

        # 缺少基线 -> UNTESTED
        rep = AR.run_suite([case], root / "no_baseline", out_dir, None, "fake-blender", executor=fake)
        assert rep["status"] == "UNTESTED"

        # 缺失当前产物 -> ERROR，不得读旧结果
        def missing(cmd, cwd, timeout, out_json):
            return _proc(0)
        rep = AR.run_suite([case], baseline_dir, out_dir, None, "fake-blender", executor=missing)
        assert rep["status"] == "ERROR" and rep["results"][0]["reason"] == "missing_artifact"

        # 旧产物 mtime -> ERROR
        def stale(cmd, cwd, timeout, out_json):
            _write_doc(out_json, docs["doc"])
            old = time.time() - 3600
            os.utime(out_json, (old, old))
            return _proc(0)
        rep = AR.run_suite([case], baseline_dir, out_dir, None, "fake-blender", executor=stale)
        assert rep["status"] == "ERROR" and rep["results"][0]["reason"] == "stale_artifact"

        # 资产缺失 -> ERROR
        missing_asset = _case(root / "absent.blend")
        rep = AR.run_suite([missing_asset], baseline_dir, out_dir, None, "fake-blender", executor=fake)
        assert rep["status"] == "ERROR"

        html_path = root / "cmp.html"
        AR.export_visual_comparison(rep, html_path)
        assert html_path.exists() and "ERROR" in html_path.read_text(encoding="utf-8")


def test_quality_status_is_orthogonal_to_regression_status():
    def clip_doc(p99=1.2, walk="JERK", run="GATE", idle="OK"):
        return {"clips": {
            "walk": {"verdict": walk, "parts": {"clothing": {"p99": p99}}},
            "run": {"verdict": run}, "idle": {"verdict": idle}}}
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        asset = root / "asset.blend"; asset.write_bytes(b"x")
        case = _case(asset, compare=[
            {"path": "clips.walk.parts.clothing.p99", "direction": "lower", "tolerance": 1e-4}])
        state = {"doc": clip_doc()}
        def fake(cmd, cwd, timeout, out_json):
            _write_doc(out_json, state["doc"]); return _proc(0)
        bdir = root / "base"; odir = root / "out"
        AR.record_suite([case], bdir, None, "fake", note="gold", executor=fake)
        rep = AR.run_suite([case], bdir, odir, None, "fake", executor=fake)
        r = rep["results"][0]
        assert r["regression_status"] == "UNCHANGED"
        assert r["status"] == "UNCHANGED"
        assert r["quality_status"] == "FAIL"
        assert r["quality_codes"] == ["GATE", "JERK"]
        assert rep["quality_counts"]["FAIL"] == 1
        # 有改善但仍未达标 -> IMPROVED + FAIL
        state["doc"] = clip_doc(p99=1.1)
        r = AR.run_suite([case], bdir, odir, None, "fake", executor=fake)["results"][0]
        assert (r["regression_status"], r["quality_status"]) == ("IMPROVED", "FAIL")
        # 质量下降但尚未越线 -> REGRESSED + PASS
        state["doc"] = clip_doc(p99=1.25, walk="OK", run="OK")
        r = AR.run_suite([case], bdir, odir, None, "fake", executor=fake)["results"][0]
        assert (r["regression_status"], r["quality_status"]) == ("REGRESSED", "PASS")
        # probe / defect 的默认质量推导
        probe_case = AR.RegressionCase(id="p", tool="anim_probe", asset=str(asset), compare=[])
        q = AR.evaluate_quality(probe_case, {"edge_summary": [
            {"action": "walk", "edges_over_gate": 2}, {"action": "idle", "edges_over_gate": 0}]})
        assert q["status"] == "FAIL" and q["codes"] == ["EDGE_OVER_GATE"]
        assert AR.evaluate_quality(probe_case, {"edge_summary": [
            {"action": "walk", "edges_over_gate": 0}]})["status"] == "PASS"
        defect_case = AR.RegressionCase(id="d", tool="anim_defect_export", asset=str(asset), compare=[])
        q = AR.evaluate_quality(defect_case, {
            "action_summary": {"walk": {"over_frames": 3}}, "seam_over_total": 4})
        assert q["status"] == "FAIL" and q["codes"] == ["EDGE_OVER_GATE", "SEAM_OVER_GATE"]
        # 显式声明 checks 覆盖默认推导
        custom = AR.RegressionCase(id="c", tool="clip_suite", asset=str(asset), compare=[],
                                   quality={"checks": [{"path": "score", "pass": [1], "code": "LOW"}]})
        assert AR.evaluate_quality(custom, {"score": 0})["codes"] == ["LOW"]


CASES = [("指标比较状态", test_compare_metric_statuses),
         ("缺指标判 UNTESTED", test_compare_documents_reports_missing_metric_as_untested),
         ("金样记录/运行/环境/产物新鲜度", test_record_and_run_environment_and_status_contracts),
         ("回归状态与质量状态正交", test_quality_status_is_orthogonal_to_regression_status)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("anim regression %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
