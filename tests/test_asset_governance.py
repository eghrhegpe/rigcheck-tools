"""Exercise opt-in CLI events and geometric invariants used by asset audits."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.geom import seg_dist
from core.mesh_io import weld_vertices
from proc_io import record_cli_call


class UsageEvents(unittest.TestCase):
    def test_opt_in_records_only_an_outcome_and_preserves_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "calls.jsonl"
            with patch.dict(os.environ, {"RIGCHECK_USAGE_LOG": str(path)}):
                self.assertEqual(record_cli_call("tool", "probe", lambda: 3), 3)
                with self.assertRaises(SystemExit) as err:
                    record_cli_call("tool", "probe", lambda: sys.exit("private text"))
            self.assertEqual(err.exception.code, "private text")
            events = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual([row["exit_code"] for row in events], [3, 1])
            self.assertEqual([row["status"] for row in events], ["returned", "exited"])
            self.assertNotIn("private text", path.read_text())

    def test_disabled_and_unwritable_log_preserve_output(self):
        for path in ("", str(Path(__file__).parent)):
            with patch.dict(os.environ, {"RIGCHECK_USAGE_LOG": path}):
                stdout, stderr = io.StringIO(), io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    self.assertIsNone(record_cli_call("command", "probe", lambda: print("unchanged")))
                self.assertEqual(stdout.getvalue(), "unchanged\n")
                self.assertEqual(stderr.getvalue(), "")


class GeometryInvariants(unittest.TestCase):
    def test_segment_distance_rigid_transform_scale_and_permutation(self):
        rng = np.random.default_rng(620)
        points = rng.normal(size=(32, 3))
        start, end = rng.normal(size=(2, 3))
        rotation = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
        shift = np.array([4., -3., 2.])
        order = rng.permutation(len(points))
        expected = seg_dist(points, start, end)
        np.testing.assert_allclose(seg_dist(7 * points[order] @ rotation + shift,
                                           7 * start @ rotation + shift,
                                           7 * end @ rotation + shift),
                                   7 * expected[order], atol=1e-12)
        np.testing.assert_allclose(seg_dist(points, start, start),
                                   np.linalg.norm(points - start, axis=1), atol=1e-12)

    def test_weld_partitions_survive_permutation_and_duplication(self):
        vertices = [(0., 0., 0.), (1., 2., 3.), (0., 0., 0.), (2., 3., 4.)]
        mapping, count = weld_vertices(vertices, one_based=False)
        order = [1, 3, 0, 2, 1]
        after, after_count = weld_vertices([vertices[i] for i in order], one_based=False)
        self.assertEqual(count, after_count)
        for i, left in enumerate(order):
            for j, right in enumerate(order):
                self.assertEqual(mapping[left] == mapping[right], after[i] == after[j])


if __name__ == "__main__":
    unittest.main()
