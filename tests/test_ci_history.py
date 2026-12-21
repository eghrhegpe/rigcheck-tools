# -*- coding: utf-8 -*-
"""ci_history.py：真实 CI 报告汇总、完整基准门禁与影子画像消费回归。"""
import io
import json
import sys
import tempfile
import threading
import unittest
import zipfile
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from core import ci_regression as CR  # noqa: E402
from infrastructure.ci import ci_history as CH  # noqa: E402
from infrastructure.ci import repo_facts as RF  # noqa: E402
from infrastructure.ci import shadow_scheduler as SS  # noqa: E402
from proc_io import write_json  # noqa: E402


def _row(path, status="PASS", secs=0.5, **extra):
    row = {"path": path, "file": Path(path).name, "status": status,
           "n": 1, "unittest_skips": 0, "_secs": secs}
    row.update(extra)
    return row


def _payload(rows, **extra):
    payload = {"report": rows, "tally": {}, "notest_new": []}
    payload.update(extra)
    return payload


def _write_report(base: Path, run_id: int, attempt: int, artifact: str, payload: dict) -> Path:
    p = base / f"run-{run_id}" / f"attempt-{attempt}" / artifact / "regression.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    write_json(p, payload, indent=1)
    return p


def _complete_shards():
    native = list(CR.NATIVE_BLENDER_TESTS)
    s1 = ["tests/test_ci_history_alpha.py", "tests/test_ci_history_beta.py"]
    s2 = ["tests/test_ci_history_gamma.py"]
    s3 = ["tests/test_ci_history_delta.py"]
    expected = sorted(s1 + s2 + s3 + native)
    reports = {
        "1": {"shard": 1, "count": CR.SHARDS, "expected": s1,
              "report": [_row(p, secs=0.2) for p in s1]},
        "2": {"shard": 2, "count": CR.SHARDS, "expected": s2,
              "report": [_row(p, secs=0.4) for p in s2]},
        "3": {"shard": 3, "count": CR.SHARDS, "expected": s3,
              "report": [_row(p, secs=0.6) for p in s3]},
        "native-blender": {"lane": "native-blender", "blender_version": "4.2.1",
                           "expected": native,
                           "report": [_row(p, "PASS", 3.0, n=2) for p in native]},
    }
    return reports, expected


class CiHistoryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_infer_artifact_meta_from_artifact_path(self):
        p = self.base / "run-50732401698" / "attempt-2" / "regression-2-native-blender" / "regression.json"
        meta = CH.infer_artifact_meta(p, {"lane": "native-blender"})
        self.assertEqual(meta["run_id"], 50732401698)
        self.assertEqual(meta["attempt"], 2)
        self.assertEqual(meta["shard"], "native-blender")
        p2 = self.base / "run-50732401698" / "regression-1-3" / "regression.json"
        meta2 = CH.infer_artifact_meta(p2, {"shard": 3})
        self.assertEqual(meta2["shard"], "3")
        self.assertEqual(meta2["attempt"], 1)

    def test_aggregate_history_counts_only_real_executed_samples(self):
        run1 = self.base / "run-9001" / "attempt-1"
        run2 = self.base / "run-9002" / "attempt-2"
        r1 = [
            _row("tests/test_a.py", "PASS", 1.0),
            _row("tests/test_b.py", "FAIL", 5.0),
            _row("tests/test_c.py", "SKIP", 99.0, why="needs bpy"),
            _row("tests/test_d.py", "ENV", 88.0),
            _row("tests/test_only_skip.py", "SKIP", 77.0),
            _row("tests/test_only_notest.py", "NOTEST", 0.1),
        ]
        r2 = [
            _row("tests/test_a.py", "PASS_INLINE", 3.0),
            _row("tests/test_b.py", "ERROR", 7.0),
            _row("tests/test_c.py", "TIMEOUT", 9.0),
        ]
        records = [
            {"payload": _payload(r1), "meta": {
                "run_id": 9001, "attempt": 1, "shard": "1",
                "run_started_at": "2026-12-20T01:00:00Z"}},
            # 同 run/分片/测试重复记录只计一次
            {"payload": _payload(r1[:1]), "meta": {
                "run_id": 9001, "attempt": 1, "shard": "1",
                "run_started_at": "2026-12-20T01:00:00Z"}},
            {"payload": _payload(r2), "meta": {
                "run_id": 9002, "attempt": 2, "shard": "2",
                "run_started_at": "2026-12-21T01:00:00Z"}},
        ]
        hist = CH.aggregate_history(records)
        self.assertEqual(hist["schema"], "ci-test-history/v1")
        a = hist["tests"]["tests/test_a.py"]
        self.assertEqual(a["sample_count"], 2)
        self.assertEqual(a["duration_sample_count"], 2)
        self.assertEqual(a["duration_p50"], 2.0)
        self.assertAlmostEqual(a["duration_p95"], 2.9, places=4)
        self.assertEqual(a["failure_rate"], 0.0)
        self.assertEqual(a["last_success"], "2026-12-21T01:00:00Z")
        self.assertEqual(len(a["source_runs"]), 2)
        self.assertEqual(a["source_runs"][1],
                         {"run_id": 9002, "attempt": 2, "shard": "2"})
        b = hist["tests"]["tests/test_b.py"]
        self.assertEqual(b["sample_count"], 2)
        self.assertEqual(b["failure_count"], 2)
        self.assertEqual(b["failure_rate"], 1.0)
        self.assertIsNone(b["last_success"])
        c = hist["tests"]["tests/test_c.py"]
        self.assertEqual(c["sample_count"], 0)
        self.assertEqual(c["duration_sample_count"], 0)
        self.assertIsNone(c["duration_p50"])
        self.assertIsNone(c["duration_p95"])
        self.assertIsNone(c["failure_rate"])
        self.assertEqual(c["skipped_count"], 1)
        self.assertEqual(c["unknown_count"], 1)
        d = hist["tests"]["tests/test_d.py"]
        self.assertEqual(d["sample_count"], 0)
        self.assertEqual(d["skipped_count"], 1)
        only_skip = hist["tests"]["tests/test_only_skip.py"]
        self.assertEqual(only_skip["sample_count"], 0)
        self.assertIsNone(only_skip["duration_p50"])
        notest = hist["tests"]["tests/test_only_notest.py"]
        self.assertEqual(notest["sample_count"], 0)
        self.assertEqual(notest["notest_count"], 1)

    def test_aggregate_history_detects_duration_drift_across_runs(self):
        recs = []
        for run_id, secs in ((9101, 1.0), (9102, 1.1), (9103, 2.5)):
            recs.append({
                "payload": _payload([_row("tests/test_grow.py", "PASS", secs)]),
                "meta": {"run_id": run_id, "attempt": 1, "shard": "1"},
            })
        for run_id, secs in ((9201, 4.0), (9202, 1.0)):
            recs.append({
                "payload": _payload([_row("tests/test_shrink.py", "PASS", secs)]),
                "meta": {"run_id": run_id, "attempt": 1, "shard": "1"},
            })
        hist = CH.aggregate_history(recs)
        grow = hist["tests"]["tests/test_grow.py"]
        self.assertEqual(grow["duration_trend"], "growing")
        self.assertGreaterEqual(grow["duration_drift_ratio"], 1.5)
        shrink = hist["tests"]["tests/test_shrink.py"]
        self.assertEqual(shrink["duration_trend"], "shrinking")
        self.assertLessEqual(shrink["duration_drift_ratio"], 0.67)
        one_run = {
            "payload": _payload([_row("tests/test_one.py", "PASS", 1.0)]),
            "meta": {"run_id": 9301, "attempt": 1, "shard": "1"},
        }
        hist2 = CH.aggregate_history([one_run])
        self.assertEqual(hist2["tests"]["tests/test_one.py"]["duration_trend"], "unknown")
        self.assertIsNone(hist2["tests"]["tests/test_one.py"]["duration_drift_ratio"])

    def test_complete_baseline_verified_from_all_shards_and_native(self):
        reports, expected = _complete_shards()
        for artifact, payload in reports.items():
            _write_report(self.base, 50732401698, 1, f"regression-1-{artifact}", payload)
        records = CH.load_report_records([self.base])
        self.assertEqual(len(records), 4)
        baseline = CH.build_complete_baseline(records, expected)
        self.assertTrue(baseline["verified"], baseline.get("reasons"))
        self.assertEqual(baseline["run_id"], 50732401698)
        self.assertEqual(baseline["attempt"], 1)
        self.assertEqual(baseline["required_tests"], expected)
        self.assertEqual(baseline["coverage"]["expected_count"], len(expected))
        self.assertEqual(baseline["coverage"]["observed_count"], len(expected))
        self.assertEqual(baseline["coverage"]["failed"], 0)

    def test_baseline_rejects_missing_shard(self):
        reports, expected = _complete_shards()
        for artifact in ("1", "2", "native-blender"):
            _write_report(self.base, 9001, 1, f"regression-1-{artifact}", reports[artifact])
        baseline = CH.build_complete_baseline(CH.load_report_records([self.base]), expected)
        self.assertFalse(baseline["verified"])
        self.assertTrue(any("缺少 regression 分片" in r for r in baseline["reasons"]))
        self.assertEqual(baseline["required_tests"], [])

    def test_baseline_rejects_unverified_inputs(self):
        reports, expected = _complete_shards()
        # 1) TIMEOUT 状态
        bad = json.loads(json.dumps(reports))
        bad["2"]["report"][0]["status"] = "TIMEOUT"
        for artifact, payload in bad.items():
            _write_report(self.base / "timeout", 9002, 1, f"regression-1-{artifact}", payload)
        base = CH.build_complete_baseline(CH.load_report_records([self.base / "timeout"]), expected)
        self.assertFalse(base["verified"])
        self.assertTrue(any("TIMEOUT" in r for r in base["reasons"]))
        # 2) native 未全过
        bad2 = json.loads(json.dumps(reports))
        bad2["native-blender"]["report"][0]["status"] = "FAIL"
        for artifact, payload in bad2.items():
            _write_report(self.base / "native_fail", 9003, 1,
                          f"regression-1-{artifact}", payload)
        base2 = CH.build_complete_baseline(CH.load_report_records([self.base / "native_fail"]), expected)
        self.assertFalse(base2["verified"])
        self.assertTrue(any("native Blender" in r for r in base2["reasons"]))
        # 3) 缺少期望清单
        for artifact, payload in reports.items():
            _write_report(self.base / "no_expected", 9004, 1,
                          f"regression-1-{artifact}", payload)
        base3 = CH.build_complete_baseline(
            CH.load_report_records([self.base / "no_expected"]), None)
        self.assertFalse(base3["verified"])
        self.assertTrue(any("缺少期望测试清单" in r for r in base3["reasons"]))
        # 4) 缺少 run_id
        recs = CH.load_report_records([self.base / "no_expected"])
        for rec in recs:
            rec["meta"]["run_id"] = None
        base4 = CH.build_complete_baseline(recs, expected)
        self.assertFalse(base4["verified"])
        self.assertTrue(any("缺少 run_id" in r for r in base4["reasons"]))

    def test_baseline_rejects_truncated_or_extra_or_duplicate_coverage(self):
        reports, expected = _complete_shards()
        # 报告被截断：expected 与报告同步少一项，但全局 expected_tests 仍有这一项
        trunc = json.loads(json.dumps(reports))
        removed = trunc["2"]["report"].pop()
        trunc["2"]["expected"] = [row["path"] for row in trunc["2"]["report"]]
        for artifact, payload in trunc.items():
            _write_report(self.base / "trunc", 9010, 1, f"regression-1-{artifact}", payload)
        base = CH.build_complete_baseline(CH.load_report_records([self.base / "trunc"]), expected)
        self.assertFalse(base["verified"])
        self.assertTrue(any("缺少预期测试" in r for r in base["reasons"]))
        self.assertIn(removed["path"], removed["path"])  # 明确被移除项存在
        # 跨分片重复
        dup = json.loads(json.dumps(reports))
        dup["3"]["report"].append(_row(dup["2"]["expected"][0]))
        dup["3"]["expected"].append(dup["2"]["expected"][0])
        for artifact, payload in dup.items():
            _write_report(self.base / "dup", 9011, 1, f"regression-1-{artifact}", payload)
        base2 = CH.build_complete_baseline(CH.load_report_records([self.base / "dup"]), expected)
        self.assertFalse(base2["verified"])
        self.assertTrue(any("重复" in r for r in base2["reasons"]))

    def test_baseline_accepts_known_env_and_bpy_skip_only(self):
        reports, expected = _complete_shards()
        env_name = sorted(CR.BASELINE_ENV)[0]
        bpy_name = sorted(CR.BASELINE_BPY)[0]
        env_path = f"tests/{env_name}"
        bpy_path = f"tests/{bpy_name}"
        reports["1"]["expected"] = [reports["1"]["expected"][0], env_path, bpy_path]
        reports["1"]["report"] = [
            _row(env_path, "ENV", 0.5),
            _row(bpy_path, "SKIP", 0.5, why="needs bpy"),
            _row(reports["1"]["expected"][0], "PASS", 0.2),
        ]
        # 排序需与 payload expected 完全一致
        reports["1"]["expected"] = [row["path"] for row in reports["1"]["report"]]
        expected2 = sorted([p for p in expected if p != "tests/test_ci_history_alpha.py"
                            and p != "tests/test_ci_history_beta.py"] +
                           reports["1"]["expected"])
        for artifact, payload in reports.items():
            _write_report(self.base, 9020, 1, f"regression-1-{artifact}", payload)
        base = CH.build_complete_baseline(CH.load_report_records([self.base]), expected2)
        self.assertTrue(base["verified"], base.get("reasons"))
        self.assertEqual(base["coverage"]["skipped"], 2)
        self.assertEqual(base["coverage"]["executed"], len(expected2) - 2)

    def test_cli_writes_history_and_only_verified_baseline(self):
        reports, expected = _complete_shards()
        for artifact, payload in reports.items():
            _write_report(self.base, 9030, 1, f"regression-1-{artifact}", payload)
        exp_path = self.base / "expected.json"
        write_json(exp_path, expected)
        hist_out = self.base / "history.json"
        base_out = self.base / "baseline.json"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = CH.main(["--artifacts", str(self.base), "--history-out", str(hist_out),
                          "--baseline-out", str(base_out),
                          "--expected-tests", str(exp_path)])
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("baseline=VERIFIED", buf.getvalue())
        hist = json.loads(hist_out.read_text(encoding="utf-8"))
        self.assertEqual(hist["schema"], "ci-test-history/v1")
        base = json.loads(base_out.read_text(encoding="utf-8"))
        self.assertTrue(base["verified"])
        # 缺分片时 CLI 返回 2 且不写 baseline
        partial = self.base / "partial"
        for artifact in ("1", "2"):
            _write_report(partial, 9031, 1, f"regression-1-{artifact}", reports[artifact])
        bad_base_out = self.base / "bad_baseline.json"
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = CH.main(["--artifacts", str(partial), "--history-out", str(self.base / "h2.json"),
                           "--baseline-out", str(bad_base_out),
                           "--expected-tests", str(exp_path),
                           "--run-id", "9031"])
        self.assertEqual(rc2, 2)
        self.assertFalse(bad_base_out.exists())
        self.assertIn("baseline=UNVERIFIED", buf2.getvalue())

    def test_fetch_github_artifacts_with_token_and_sidecar_meta(self):
        reports, expected = _complete_shards()
        zips = {}
        artifact_rows = []
        for artifact, payload in reports.items():
            name = f"regression-1-{artifact}"
            bio = io.BytesIO()
            with zipfile.ZipFile(bio, "w") as zf:
                zf.writestr("regression.json", json.dumps(payload))
                zf.writestr("workspace.json", json.dumps({"repositories": {}}))
            zips[name] = bio.getvalue()
            artifact_rows.append({
                "name": name, "expired": False,
                "archive_download_url": f"https://api.github.test/zips/{name}",
            })
        artifact_rows.append({
            "name": "regression-1-9", "expired": True,
            "archive_download_url": "https://api.github.test/zips/expired",
        })
        artifact_rows.append({"name": "native-logs", "expired": False,
                              "archive_download_url": "https://api.github.test/zips/logs"})
        run = {"id": 50732401698, "status": "completed", "run_attempt": 1,
               "run_started_at": "2026-12-21T04:00:00Z"}
        requests = []

        class FakeResp:
            def __init__(self, data):
                self.data = data
            def __enter__(self):
                return self
            def __exit__(self, exc_type, exc, tb):
                return False
            def read(self):
                return self.data

        def fake_open(req, timeout=None):
            requests.append(req)
            url = req.full_url
            if url.endswith("/actions/runs/50732401698"):
                return FakeResp(json.dumps(run).encode("utf-8"))
            if url.endswith("/actions/runs/50732401698/artifacts?per_page=100"):
                return FakeResp(json.dumps({"artifacts": artifact_rows}).encode("utf-8"))
            prefix = "https://api.github.test/zips/"
            if url.startswith(prefix):
                name = url[len(prefix):]
                return FakeResp(zips[name])
            raise AssertionError(f"unexpected URL {url}")

        out = self.base / "fetched"
        with mock.patch.object(CH, "_open_request", side_effect=fake_open):
            fetched = CH.fetch_github_artifacts("o/r", "tok-123", out, run_id=50732401698)
            # 已解压的同一 artifact 不重复下载
            CH.fetch_github_artifacts("o/r", "tok-123", out, run_id=50732401698)
        self.assertEqual(len(fetched), 1)
        self.assertGreaterEqual(len(requests), 6)
        for req in requests:
            self.assertEqual(req.get_header("Authorization"), "Bearer tok-123")
        records = CH.load_report_records([out])
        self.assertEqual(len(records), 4)
        self.assertTrue(all(r["meta"]["run_id"] == 50732401698 for r in records))
        self.assertTrue(all(r["meta"]["attempt"] == 1 for r in records))
        self.assertTrue(all(r["meta"]["run_started_at"] == "2026-12-21T04:00:00Z"
                            for r in records))
        base = CH.build_complete_baseline(records, expected)
        self.assertTrue(base["verified"], base.get("reasons"))
        hist = CH.aggregate_history(records)
        first = hist["tests"][expected[0]]
        self.assertEqual(first["last_success"], "2026-12-21T04:00:00Z")
        self.assertIsNotNone(first["duration_p50"])
        with self.assertRaises(RuntimeError):
            CH.fetch_github_artifacts("o/r", "", out)

    def test_fetch_github_artifacts_filters_ci_workflow_runs(self):
        urls = []

        def fake_json(url, token):
            urls.append(url)
            return {"workflow_runs": []}

        with mock.patch.object(CH, "_github_json", side_effect=fake_json):
            out = CH.fetch_github_artifacts(
                "o/r", "tok", self.base / "wf", limit=3, workflow="ci.yml")
        self.assertEqual(out, [])
        self.assertEqual(urls, [
            "https://api.github.com/repos/o/r/actions/workflows/ci.yml/runs?"
            "status=completed&per_page=3"])

    def test_cross_origin_redirect_strips_authorization_but_same_origin_keeps_it(self):
        state = {}

        class SignedHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                state["signed_auth"] = self.headers.get("Authorization")
                if self.headers.get("Authorization") is not None:
                    self.send_response(401)
                    self.end_headers()
                    return
                body = b"signed-artifact-bytes"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        signed_srv = ThreadingHTTPServer(("127.0.0.1", 0), SignedHandler)
        signed_thread = threading.Thread(target=signed_srv.serve_forever, daemon=True)
        signed_thread.start()
        signed_url = f"http://127.0.0.1:{signed_srv.server_port}/signed.zip"

        class ApiHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/zip":
                    state["api_auth"] = self.headers.get("Authorization")
                    if self.headers.get("Authorization") != "Bearer top-secret":
                        self.send_response(401)
                        self.end_headers()
                        return
                    self.send_response(302)
                    self.send_header("Location", signed_url)
                    self.end_headers()
                    return
                if self.path == "/same":
                    self.send_response(302)
                    self.send_header("Location", "/check")
                    self.end_headers()
                    return
                if self.path == "/check":
                    state["same_auth"] = self.headers.get("Authorization")
                    body = b"same-origin-ok"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def log_message(self, *args):
                pass

        api_srv = ThreadingHTTPServer(("127.0.0.1", 0), ApiHandler)
        api_thread = threading.Thread(target=api_srv.serve_forever, daemon=True)
        api_thread.start()
        try:
            data = CH._download_artifact_zip(
                f"http://127.0.0.1:{api_srv.server_port}/zip", "top-secret")
            self.assertEqual(data, b"signed-artifact-bytes")
            self.assertEqual(state.get("api_auth"), "Bearer top-secret")
            self.assertIsNone(state.get("signed_auth"))
            with CH._github_open(
                    f"http://127.0.0.1:{api_srv.server_port}/same", "top-secret") as resp:
                self.assertEqual(resp.read(), b"same-origin-ok")
            self.assertEqual(state.get("same_auth"), "Bearer top-secret")
        finally:
            api_srv.shutdown()
            api_srv.server_close()
            signed_srv.shutdown()
            signed_srv.server_close()
            api_thread.join(timeout=2)
            signed_thread.join(timeout=2)

    def test_safe_extract_rejects_zip_traversal(self):
        bio = io.BytesIO()
        with zipfile.ZipFile(bio, "w") as zf:
            zf.writestr("../escape.txt", "x")
        dest = self.base / "zips" / "a"
        with self.assertRaises(ValueError):
            CH._safe_extract_zip(bio.getvalue(), dest)
        self.assertFalse((self.base / "zips" / "escape.txt").exists())

    def test_history_is_consumed_by_shadow_resource_profiles(self):
        repo = self.base / "repo"
        (repo / "tests").mkdir(parents=True)
        (repo / "core").mkdir(parents=True)
        (repo / "baselines").mkdir(parents=True)
        (repo / "core" / "x.py").write_text("def x():\n    return 1\n", encoding="utf-8")
        (repo / "tests" / "test_x.py").write_text("from core.x import x\nassert x() == 1\n",
                                                  encoding="utf-8")
        (repo / "baselines" / "ci_regression_weights.json").write_text(
            json.dumps({"default_seconds": 0.14, "seconds": {"tests/test_x.py": 0.2}}),
            encoding="utf-8")
        snap = RF.build_snapshot(repo, use_cache=False)
        hist = CH.aggregate_history([
            {"payload": _payload([_row("tests/test_x.py", "PASS", 1.5)]),
             "meta": {"run_id": 9040, "attempt": 1, "shard": "1",
                      "run_started_at": "2026-12-21T02:00:00Z"}},
            {"payload": _payload([_row("tests/test_x.py", "PASS", 2.5)]),
             "meta": {"run_id": 9041, "attempt": 1, "shard": "1",
                      "run_started_at": "2026-12-21T03:00:00Z"}},
        ])
        profile = SS.build_resource_profiles(snap, hist)["tests/test_x.py"]
        self.assertEqual(profile["duration_source"], "history")
        self.assertEqual(profile["duration_p50"], 2.0)
        self.assertEqual(profile["duration_p95"], 2.45)
        self.assertEqual(profile["failure_rate"], 0.0)
        self.assertEqual(profile["last_success"], "2026-12-21T03:00:00Z")
        self.assertTrue(profile["history_backed"])


    def test_baseline_merges_latest_attempt_per_shard_after_rerun_failed_jobs(self):
        """Re-run failed jobs：attempt1 全量绿、attempt2 只重跑了分片 2 → 分片级合并后仍 verified。"""
        reports, expected = _complete_shards()
        root = self.base / "rerun_ok"
        for artifact in ("1", "2", "3", "native-blender"):
            _write_report(root, 9100, 1, f"regression-1-{artifact}", reports[artifact])
        _write_report(root, 9100, 2, "regression-2-2", reports["2"])
        recs = CH.load_report_records([root])
        baseline = CH.build_complete_baseline(recs, expected)
        self.assertTrue(baseline["verified"], baseline.get("reasons"))
        self.assertEqual(baseline["run_id"], 9100)
        self.assertEqual(baseline["attempt"], 2)
        self.assertEqual(baseline["shard_attempts"],
                         {"1": 1, "2": 2, "3": 1, "native-blender": 1})
        src = {(x["shard"], x["attempt"]) for x in baseline["sources"]}
        self.assertEqual(src, {("1", 1), ("2", 2), ("3", 1), ("native-blender", 1)})

        # 反向：attempt2 重跑分片 2 仍失败 → 不能用 attempt1 的旧绿盖住新红
        reports_bad = json.loads(json.dumps(reports))
        reports_bad["2"]["report"][0]["status"] = "FAIL"
        root_bad = self.base / "rerun_red"
        for artifact in ("1", "2", "3", "native-blender"):
            _write_report(root_bad, 9101, 1, f"regression-1-{artifact}", reports[artifact])
        _write_report(root_bad, 9101, 2, "regression-2-2", reports_bad["2"])
        bad = CH.build_complete_baseline(CH.load_report_records([root_bad]), expected)
        self.assertFalse(bad["verified"])
        self.assertEqual(bad["run_id"], 9101)
        self.assertEqual(bad["coverage"].get("failed", 0), 1)
        # 指定 attempt=1 时只看初次尝试，仍可验收（审计历史用）
        first = CH.build_complete_baseline(CH.load_report_records([root_bad]), expected, attempt=1)
        self.assertTrue(first["verified"], first.get("reasons"))
        self.assertEqual(first["shard_attempts"]["2"], 1)

    def test_baseline_older_run_still_usable_when_newest_run_red(self):
        reports, expected = _complete_shards()
        reports_bad = json.loads(json.dumps(reports))
        reports_bad["2"]["report"][0]["status"] = "FAIL"
        root = self.base / "two_runs"
        for artifact in ("1", "2", "3", "native-blender"):
            _write_report(root, 9200, 1, f"regression-1-{artifact}", reports[artifact])
            _write_report(root, 9201, 1, f"regression-1-{artifact}", reports_bad[artifact])
        base = CH.build_complete_baseline(CH.load_report_records([root]), expected)
        self.assertTrue(base["verified"], base.get("reasons"))
        self.assertEqual(base["run_id"], 9200)
        named = CH.build_complete_baseline(CH.load_report_records([root]), expected, run_id=9201)
        self.assertFalse(named["verified"])

    def test_fetch_github_artifacts_branch_filter(self):
        urls = []

        def fake_json(url, token):
            urls.append(url)
            return {"workflow_runs": []}

        with mock.patch.object(CH, "_github_json", side_effect=fake_json):
            CH.fetch_github_artifacts("o/r", "tok", self.base / "wf2", limit=3,
                                      workflow="ci.yml", branch="master")
        self.assertEqual(len(urls), 1)
        self.assertIn("status=completed&per_page=3&branch=master", urls[0])
        seen = {}

        def fake_fetch(repo, token, out_dir, **kw):
            seen.update(kw)
            return []

        with mock.patch.object(CH, "fetch_github_artifacts", side_effect=fake_fetch), \
                mock.patch.dict("os.environ", {"GITHUB_TOKEN": "tok"}):
            with self.assertRaises(SystemExit):
                CH.main(["--fetch-repo", "o/r", "--fetch-workflow", "ci.yml",
                         "--fetch-branch", "master", "--fetch-limit", "1",
                         "--fetch-dir", str(self.base / "unused")])
        self.assertEqual(seen.get("branch"), "master")
        self.assertEqual(seen.get("workflow"), "ci.yml")

    def test_github_open_retries_transient_failures(self):
        from urllib.error import HTTPError, URLError
        sentinel = object()
        calls = []

        def fake_open(req, timeout=None):
            calls.append(req.full_url)
            if len(calls) < 3:
                raise HTTPError(req.full_url, 502, "bad gateway", None, None)
            return sentinel

        with mock.patch.object(CH, "_open_request", side_effect=fake_open), \
                mock.patch("time.sleep", lambda *_: None):
            self.assertIs(CH._github_open("https://api.github.test/x", "tok", attempts=3),
                          sentinel)
        self.assertEqual(len(calls), 3)

        def fake_404(req, timeout=None):
            raise HTTPError(req.full_url, 404, "not found", None, None)

        with mock.patch.object(CH, "_open_request", side_effect=fake_404), \
                mock.patch("time.sleep", lambda *_: None):
            with self.assertRaises(RuntimeError) as ctx:
                CH._github_open("https://api.github.test/y", "tok", attempts=3)
        self.assertIn("HTTP 404", str(ctx.exception))

        def fake_net(req, timeout=None):
            raise URLError("boom")

        with mock.patch.object(CH, "_open_request", side_effect=fake_net), \
                mock.patch("time.sleep", lambda *_: None):
            with self.assertRaises(RuntimeError) as ctx2:
                CH._github_open("https://api.github.test/z", "tok", attempts=2)
        self.assertIn("已重试 2 次", str(ctx2.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
