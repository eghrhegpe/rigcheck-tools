# -*- coding: utf-8 -*-
"""Animation Regression Runner 契约测试（纯 Python，不启动 Blender）。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.gate import anim_regression as AR  # noqa: E402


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


CASES = [("指标比较状态", test_compare_metric_statuses),
         ("缺指标判 UNTESTED", test_compare_documents_reports_missing_metric_as_untested),
         ("金样记录/运行/环境/产物新鲜度", test_record_and_run_environment_and_status_contracts)]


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
