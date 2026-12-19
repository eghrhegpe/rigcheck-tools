# -*- coding: utf-8 -*-
"""独立 Oracle 合成夹具 + 单帧缺陷注入的 Blender 真实求值回归。

用法：python3 tests/test_anim_oracle_blender.py
无 Blender 时自动跳过 Blender 用例（纯 Oracle 校验仍运行）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(HERE / "tests") not in sys.path:
    sys.path.insert(0, str(HERE / "tests"))

from infrastructure.registry import blender_path  # noqa: E402
from anim_oracle import (  # noqa: E402
    ORACLE_SPIKE_ACTION, ORACLE_SPIKE_POSED_MM, ORACLE_SPIKE_REST_MM,
    oracle_edge_facts,
)

BLENDER = blender_path.find()


class TestOraclePure(unittest.TestCase):
    def test_truth_is_independent_and_self_contained(self):
        facts = oracle_edge_facts(ORACLE_SPIKE_REST_MM, ORACLE_SPIKE_POSED_MM)
        self.assertEqual(facts["worst_action_frame"], 3)
        self.assertAlmostEqual(facts["max_delta_mm"], 20.0)
        self.assertAlmostEqual(facts["max_ratio"], 1.2)
        zeros = [r["frame"] for r in facts["per_frame"] if r["delta_mm"] == 0.0]
        self.assertEqual(zeros, [1, 2, 4, 5])


def _run(cmd, timeout=180):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


@unittest.skipUnless(os.path.exists(BLENDER), "本机没有 blender")
class TestBlenderOracle(unittest.TestCase):
    def test_probe_and_defect_match_independent_oracle_on_single_frame_spike(self):
        facts = oracle_edge_facts(ORACLE_SPIKE_REST_MM, ORACLE_SPIKE_POSED_MM)
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            fixture = HERE / "tests" / "blender_anim_oracle_fixture.py"
            r = _run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1",
                      "-P", str(fixture), "--", str(d)])
            self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
            blend = d / "oracle_spike.blend"
            glb = d / "oracle_spike.glb"
            self.assertTrue(blend.exists() and glb.exists())

            probe_json = d / "probe.json"
            r = _run([BLENDER, "-b", "--python-exit-code", "1", str(blend),
                      "-P", str(HERE / "anim" / "anim_probe.py"),
                      "--", "--out", str(probe_json), "--step", "1"])
            self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
            probe = json.loads(probe_json.read_text(encoding="utf-8"))
            frames = [f for f in probe["frames"] if f["action"] == ORACLE_SPIKE_ACTION]
            self.assertEqual([f["frame"] for f in frames], [1, 2, 3, 4, 5])
            high = [f for f in frames if f["max_mm"] > 0.5]
            # 单帧尖峰只能命中一帧：旧“生成器耗尽/全帧测末帧”缺陷会在此直接失败
            self.assertEqual([f["frame"] for f in high], [3], frames)
            self.assertAlmostEqual(high[0]["max_mm"], facts["max_delta_mm"], places=2)
            self.assertEqual(frames[2]["over"], 3)
            summary = [s for s in probe["edge_summary"] if s["action"] == ORACLE_SPIKE_ACTION]
            self.assertEqual(len(summary), 1)
            self.assertAlmostEqual(summary[0]["worst_edge_mm"], facts["max_delta_mm"], places=2)

            defect_json = d / "defect.json"
            r = _run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1",
                      "-P", str(HERE / "anim" / "anim_defect_export.py"),
                      "--", "--glb", str(glb), "--out", str(defect_json),
                      "--step", "1", "--actions", ORACLE_SPIKE_ACTION, "--posed-frames", "0"])
            self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
            defect = json.loads(defect_json.read_text(encoding="utf-8"))
            ds = defect["action_summary"][ORACLE_SPIKE_ACTION]
            self.assertAlmostEqual(ds["worst_mm"], facts["max_delta_mm"], places=2)
            self.assertEqual(ds["worst_frame"], 3)
            self.assertEqual(ds["over_frames"], 1)
            bad_poses = [p for p in defect["poses"] if p.get("max_mm", 0) > 0.5]
            self.assertEqual([p["frame"] for p in bad_poses], [3])
            self.assertAlmostEqual(bad_poses[0]["max_mm"], facts["max_delta_mm"], places=2)
            # 两个检测器不仅互相一致，还必须一致于独立 Oracle
            self.assertAlmostEqual(summary[0]["worst_edge_mm"], ds["worst_mm"], places=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
