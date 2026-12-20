"""独立自动修复流程的负控。"""
import sys
import unittest
import tempfile
from unittest.mock import patch

import numpy as np
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.rig.rig_auto_repair import POSES, decide, main, run


def sample(gap):
    return dict(poses={k: dict(gap_mm=gap, peak=1.5, over2=0, opposite_mm=0, move_mm=60)
                       for k in POSES}, gate=dict(verdict="OK", g3="OK", g6="OK", g6t="OK"),
                torso=dict(p999=1.6, abs_p999_mm=25, abs_max_mm=35), ratios=[.5, .5], bad_weights=0)


class AutoTest(unittest.TestCase):
    def test_accept(self):
        self.assertEqual(decide(sample(50), sample(1))[0], "PASS")

    def test_no_gain(self):
        self.assertEqual(decide(sample(1), sample(1))[0], "REJECT")

    def test_torso(self):
        after = sample(1)
        after['torso']['p999'] = 1.75
        self.assertEqual(decide(sample(50), after)[0], "REVIEW")

    def test_gate(self):
        for value in ('FAIL', 'SKIP', None):
            after = sample(1)
            after['gate']['g3'] = value
            self.assertEqual(decide(sample(50), after)[0], 'REJECT')

    def test_pose_regression(self):
        for key, value in [('gap_mm', 55), ('peak', 2.4), ('over2', 1),
                           ('opposite_mm', 12), ('move_mm', 0)]:
            after = sample(1)
            after['poses']['right'][key] = value
            self.assertEqual(decide(sample(50), after)[0], "REJECT", key)

    def test_bad_weights_or_ratio(self):
        for key, value in [('bad_weights', 1), ('ratios', [.2, .5])]:
            after = sample(1)
            after[key] = value
            self.assertEqual(decide(sample(50), after)[0], "REJECT")


    def test_no_pairs_or_new_skip(self):
        after = sample(1)
        after["pairs"] = 0
        self.assertEqual(decide(sample(50), after)[0], "REVIEW")
        before = sample(50)
        before["gate"]["g7"] = "OK"
        self.assertEqual(decide(before, sample(1))[0], "REVIEW")

    def test_existing_work_is_protected(self):
        with tempfile.TemporaryDirectory() as name:
            marker = Path(name) / "report.json"
            marker.write_text("original")
            self.assertEqual(main(["--src", "missing.blend", "--work", name]), 2)
            self.assertEqual(marker.read_text(), "original")

    def test_trial_lifecycle(self):
        for verdict in ("PASS", "REVIEW", "REJECT", "ERROR"):
            with self.subTest(verdict=verdict), tempfile.TemporaryDirectory() as name:
                work = Path(name)
                src = work / "input.blend"
                src.write_bytes(b"original")
                before, after = sample(50), sample(1)
                if verdict == "REJECT":
                    after["bad_weights"] = 1
                if verdict == "REVIEW":
                    after["torso"]["p999"] = 2
                effects = [(row, np.zeros((1, 3)), np.zeros((1, 2))) for row in (before, after)]
                if verdict == "ERROR":
                    effects[1] = RuntimeError("failed probe")
                with patch("tools.rig.rig_auto_repair.repair", side_effect=lambda _, out: out.write_bytes(b"trial")), \
                     patch("tools.rig.rig_auto_repair._snapshot", side_effect=effects), \
                     patch("tools.rig.rig_auto_repair._gate", side_effect=[(r["gate"], r["torso"]) for r in (before, after)]):
                    if verdict == "ERROR":
                        with self.assertRaises(RuntimeError):
                            run(src, work, {})
                    else:
                        self.assertEqual(run(src, work, {})[0], verdict)
                self.assertFalse((work / ".trial.blend").exists())
                self.assertEqual((work / "candidate.blend").exists(), verdict == "PASS")
                self.assertEqual((work / "review.blend").exists(), verdict == "REVIEW")
                self.assertEqual(src.read_bytes(), b"original")


if __name__ == '__main__':
    unittest.main()
