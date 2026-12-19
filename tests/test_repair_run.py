# -*- coding: utf-8 -*-
"""test_repair_run.py — 执行器判据（TDD：先红后绿）。

路由器只选路；执行器负责「真的跑一次 → 重新判 → 写教训」，并且守住三条底线：
    1) 只有判词全绿才叫 repaired（自报/rc=0 都不算）
    2) 轮数到顶就停，失败资产不许留作交付
    3) 执行失败（rc≠0）要如实记进 lessons，不能当成功吞掉
判词与执行都用假件注入：这层不依赖 Blender，可纯函数测。
"""
from __future__ import annotations

import sys
import json
import tempfile
import unittest
from subprocess import CompletedProcess
from unittest.mock import patch
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.gate import repair_run as RUN  # noqa: E402


def _ev(*states):
    names = ("拖", "僵", "撕", "穿")
    return {"level": "PASS", "cards": [{"name": n, "state": s}
                                       for n, s in zip(names, states)]}


class Fake:
    """判词与执行都可编程：第 n 次判词返回 verdicts[n]，执行按路线返回 rc。"""

    def __init__(self, verdicts, rcs=None):
        self.verdicts = list(verdicts)
        self.rcs = list(rcs or [])
        self.judged = 0
        self.executed = []

    def judge(self):
        v = self.verdicts[min(self.judged, len(self.verdicts) - 1)]
        self.judged += 1
        return v

    def execute(self, route, asset):
        self.executed.append(route["id"])
        rc = self.rcs.pop(0) if self.rcs else 0
        return {"rc": rc, "stdout": "tool ran rc=%d" % rc}


class Executor(unittest.TestCase):
    def test_clean_asset_costs_nothing(self):
        f = Fake([_ev("PASS", "PASS", "PASS", "PASS")])
        r = RUN.repair("assetA", f.judge, f.execute, lessons_path=None)
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["rounds"], 0)
        self.assertEqual(f.executed, [])

    def test_fail_then_pass_is_repaired_with_one_lesson(self):
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "lessons.jsonl"
            f = Fake([_ev("FAIL", "PASS", "PASS", "PASS"), _ev("PASS", "PASS", "PASS", "PASS")])
            r = RUN.repair("assetB", f.judge, f.execute, lessons_path=lp)
            self.assertEqual(r["status"], "repaired")
            self.assertEqual(r["rounds"], 1)
            les = RUN.router.lessons(lp)
            self.assertEqual(len(les), 1)
            self.assertEqual(les[0]["result"], "pass")
            self.assertEqual(les[0]["route"], "skirt.drag.wsmooth")

    def test_never_passes_refuses_after_cap_and_never_claims_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "lessons.jsonl"
            f = Fake([_ev("PASS", "PASS", "PASS", "FAIL")])
            r = RUN.repair("assetC", f.judge, f.execute, lessons_path=lp)
            self.assertEqual(r["status"], "refused")
            self.assertEqual(r["reason"], "rounds_exhausted")
            self.assertEqual(r["rounds"], 4)
            les = RUN.router.lessons(lp)
            self.assertEqual(len(les), 4)
            self.assertTrue(all(x["result"] == "fail" for x in les))

    def test_same_route_twice_then_switch(self):
        f = Fake([_ev("PASS", "PASS", "PASS", "FAIL")])
        r = RUN.repair("assetD", f.judge, f.execute, lessons_path=None)
        ids = f.executed
        self.assertEqual(ids[0], ids[1])
        self.assertNotEqual(ids[1], ids[2])
        self.assertIn("weight_transfer", r["banned"])

    def test_execute_rc_nonzero_is_recorded_as_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "lessons.jsonl"
            # 判词序列：首判 FAIL → 跑失败仍 FAIL → 再跑成功 → PASS
            f = Fake([_ev("FAIL", "PASS", "PASS", "PASS"), _ev("FAIL", "PASS", "PASS", "PASS"),
                      _ev("FAIL", "PASS", "PASS", "PASS"), _ev("PASS", "PASS", "PASS", "PASS")],
                     rcs=[2, 0])
            r = RUN.repair("assetE", f.judge, f.execute, lessons_path=lp)
            les = RUN.router.lessons(lp)
            self.assertEqual(les[0]["result"], "fail")
            self.assertEqual(les[0]["rc"], 2)
            self.assertIn("rc=2", les[0]["note"])        # 工具原话入账，便于追责
            self.assertIn("tier", les[0])                # 结论靠哪档证据，账上要有
            self.assertEqual(r["status"], "repaired")     # 第二轮才真的修好

    def test_subprocess_executor_returns_rc_and_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            tool = d / "weight_smooth.py"
            tool.write_text("import sys\nprint('smooth', sys.argv[1])\nsys.exit(2)\n", encoding="utf-8")
            ex = RUN.subprocess_executor(tool_root=d)
            res = ex({"id": "r", "action": {"tool": "weight_smooth.py"}}, "asset.obj")
            self.assertEqual(res["rc"], 2)
            self.assertIn("smooth", res["stdout"])

    def test_subprocess_executor_missing_tool_is_rc3_not_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            ex = RUN.subprocess_executor(tool_root=Path(tmp))
            res = ex({"id": "r", "action": {"tool": "nope.py"}}, "a")
            self.assertEqual(res["rc"], 3)

    def test_from_json_rereads_each_round(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "v.json"
            p.write_text(json.dumps({"cards": [{"name": "拖", "state": "FAIL"}]}), encoding="utf-8")
            j = RUN.from_json(p)
            self.assertEqual(j()["cards"][0]["state"], "FAIL")
            p.write_text(json.dumps({"cards": [{"name": "拖", "state": "PASS"}]}), encoding="utf-8")
            self.assertEqual(j()["cards"][0]["state"], "PASS")     # 每轮重读，不吃缓存

    def test_from_json_missing_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            j = RUN.from_json(Path(tmp) / "nope.json")
            with self.assertRaises(FileNotFoundError):
                j()      # 空判词会被当成全绿，必须炸

    def test_bpy_executor_expands_blend_and_argv(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            tool = d / "fake.py"
            tool.write_text("import sys\nprint('ARGV', sys.argv[1:])\nsys.exit(0)\n", encoding="utf-8")
            ex = RUN.bpy_executor(tool_root=d, python=sys.executable, open_blend=False)
            r = ex({"id": "x", "action": {"tool": "fake.py",
                                          "argv": ["--blend", "{blend}", "--report", "r.json"]}},
                   "a.blend")
            self.assertEqual(r["rc"], 0)
            self.assertIn("a.blend", r["stdout"])
            self.assertIn("--report", r["stdout"])

    def test_candidate_requires_actual_changes_and_acceptance_even_with_rc_zero(self):
        from infrastructure.registry import blender_path

        for report in (
            None,
            {"guard_rejected": [{"reason": "拓扑变差"}], "faces_removed": 1},
            {"tiny_faces_deleted": 1, "zero_faces_deleted": 1},
            {"tiny_faces_deleted": 1, "zero_faces_deleted": 1, "faces_removed": 0},
        ):
            with self.subTest(report=report), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src = root / "source.blend"
                src.write_bytes(b"original")
                dst = root / "candidate"
                route = RUN.router.plan("skirt.tear")["route"]

                def fake_blender(argv, **kwargs):
                    args = argv[argv.index("--") + 1:]
                    Path(args[args.index("--out") + 1]).write_bytes(b"unverified")
                    if report is not None:
                        Path(args[args.index("--json") + 1]).write_text(
                            json.dumps(report), encoding="utf-8")
                    return CompletedProcess(argv, 0, "", "")

                with patch.object(blender_path, "try_find", return_value="blender"), \
                     patch.object(RUN, "run_capture", side_effect=fake_blender):
                    if report and report.get("faces_removed") == 0:
                        self.assertEqual(RUN.island_candidate(route, src, dst)["status"], "no_change")
                    else:
                        with self.assertRaises(ValueError):
                            RUN.island_candidate(route, src, dst)
                self.assertFalse(dst.exists())
                self.assertEqual(src.read_bytes(), b"original")

    def test_missing_weight_does_not_run_unrelated_tool(self):
        f = Fake([{"cards": [{"name": "零权重", "state": "FAIL"}]}])
        r = RUN.repair("assetZ", f.judge, f.execute,
                       signatures={"零权重": "bind.UNWEIGHTED_VERTS"})
        self.assertEqual(r["status"], "needs_human")
        self.assertEqual(r["route"], "bind.zero.refill")
        self.assertEqual(f.executed, [])

    def test_manual_signature_is_handed_to_human(self):
        f = Fake([{"cards": [{"name": "膝", "state": "FAIL"}]}])
        r = RUN.repair("assetF", f.judge, f.execute, signatures={"膝": "pose.knee_behind"})
        self.assertEqual(r["status"], "needs_human")
        self.assertEqual(f.executed, [])

    def test_summary_counts_match_history(self):
        f = Fake([_ev("FAIL", "PASS", "PASS", "PASS"), _ev("PASS", "PASS", "PASS", "PASS")])
        r = RUN.repair("assetG", f.judge, f.execute)
        self.assertEqual(r["rounds"], len(r["history"]))      # 轮数 = 真跑过的次数


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
