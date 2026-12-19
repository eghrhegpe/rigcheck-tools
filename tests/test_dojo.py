# -*- coding: utf-8 -*-
"""test_dojo.py — 练习场的三条底线：满分够得着、留缺陷过不了、自报不实过不了。

这三条是评分卡能不能用的全部：任何一条松了，分数就不再是「修得好不好」的度量
（要么人人满分，要么撒谎也能过）。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.viewer import dojo  # noqa: E402


def _write_candidate(path: Path, faces=None):
    V, F, truth = dojo.build_source()
    keep = np.asarray(truth["keep_faces"])
    out = F[keep] if faces is None else F[faces]
    dojo.write_obj(path, V, out)
    return V, F, truth


def _evidence(path: Path, **kw):
    base = {"defect_cleared_pct": 100.0, "keep_preserved_pct": 100.0,
            "islands": 1, "degenerate_faces": 0}
    base.update(kw)
    path.write_text(json.dumps(base), encoding="utf-8")


class DojoRubric(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        V, F, truth = dojo.build_source()
        (self.dir / "truth.json").write_text(json.dumps(truth, ensure_ascii=False), encoding="utf-8")
        self.V, self.F, self.truth = V, F, truth

    def tearDown(self):
        self._tmp.cleanup()

    def test_source_is_one_shell_with_injected_pouch(self):
        """题面本身：1 个壳、384 保留面、74 缺陷面——内囊是连着的，浮岛判据抓不到。"""
        self.assertEqual(len(self.truth["keep_faces"]), 384)
        self.assertEqual(len(self.truth["defect_faces"]), 74)
        self.assertEqual(dojo.count_shells(self.V, self.F), 1)

    def test_perfect_fix_scores_100(self):
        faces = np.asarray(self.truth["keep_faces"])
        card = dojo.grade_mesh(self.V, self.F[faces], self.truth,
                              {"defect_cleared_pct": 100.0, "keep_preserved_pct": 100.0,
                               "islands": 1, "degenerate_faces": 0})
        self.assertEqual(card["total_score"], 100.0, card)
        self.assertEqual(card["status"], "PASS")

    def test_untouched_source_cannot_pass(self):
        """不修就拿不到缺陷分；自报 100 反而把证据分也赔掉（防「嘴上修了」）。"""
        card = dojo.grade_mesh(self.V, self.F, self.truth,
                              {"defect_cleared_pct": 100.0, "keep_preserved_pct": 100.0,
                               "islands": 1, "degenerate_faces": 0})
        self.assertEqual(card["measured"]["defect_cleared_pct"], 0.0)
        self.assertFalse(card["evidence"]["ok"])
        self.assertEqual(card["total_score"], 50.0)
        self.assertEqual(card["status"], "FAIL")

    def test_lying_evidence_caps_below_pass_line(self):
        """盘上修满、自报壳体数不实 → 90，卡在 95 线下：撒谎永远过不了。"""
        faces = np.asarray(self.truth["keep_faces"])
        card = dojo.grade_mesh(self.V, self.F[faces], self.truth,
                              {"defect_cleared_pct": 100.0, "keep_preserved_pct": 100.0,
                               "islands": 3, "degenerate_faces": 0})
        self.assertEqual(card["total_score"], 90.0)
        self.assertEqual(card["status"], "FAIL")
        self.assertFalse(card["evidence"]["ok"])

    def test_degenerate_face_costs_two(self):
        faces = self.truth["keep_faces"] + [self.truth["defect_faces"][0]]
        cand = self.F[faces].copy()
        cand[-1] = [cand[-1][0], cand[-1][0], cand[-1][1]]      # 重复顶点 → 退化
        card = dojo.grade_mesh(self.V, cand, self.truth,
                               {"defect_cleared_pct": 98.65, "keep_preserved_pct": 100.0,
                                "islands": 1, "degenerate_faces": 1})
        self.assertEqual(card["measured"]["degenerate_faces"], 1)
        self.assertEqual(card["rubric"]["mesh_cleanliness_10"], 8.0)


class DojoCli(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run([sys.executable, str(HERE / "tools" / "viewer" / "dojo.py"), *args],
                              capture_output=True, text=True, cwd=str(HERE))

    def test_setup_then_grade_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = self._run("setup", "--dir", tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            for name in ("source.obj", "truth.json", "dojo_README.md"):
                self.assertTrue((Path(tmp) / name).is_file(), name)

            _write_candidate(Path(tmp) / "candidate.obj")
            _evidence(Path(tmp) / "dojo_evidence.json")
            r = self._run("grade", "--dir", tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            card = json.loads((Path(tmp) / "dojo_scorecard.json").read_text(encoding="utf-8"))
            self.assertEqual(card["status"], "PASS")
            self.assertEqual(card["total_score"], 100.0)

    def test_baseline_gives_delta_zero_on_identical_round(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self._run("setup", "--dir", tmp).returncode, 0)
            _write_candidate(Path(tmp) / "candidate.obj")
            _evidence(Path(tmp) / "dojo_evidence.json")
            self.assertEqual(self._run("grade", "--dir", tmp).returncode, 0)
            r = self._run("grade", "--dir", tmp, "--baseline", "dojo_scorecard.json")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            card = json.loads((Path(tmp) / "dojo_scorecard.json").read_text(encoding="utf-8"))
            self.assertIn("delta", card)
            self.assertEqual(card["delta"]["defect_cleared_pct"]["delta"], 0.0)

    def test_missing_candidate_is_rc2(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self._run("setup", "--dir", tmp).returncode, 0)
            r = self._run("grade", "--dir", tmp)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn("找不到候选件", r.stderr)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
