# -*- coding: utf-8 -*-
"""test_manifest_preserve_fields.py — 重建台账不许洗掉手工/非 GLB 事实（2026-12-17）。

实测事故：莲 v24 `deliver` 全链固化后，旧账里的 `source` 被写成 ""、`superseded`
留档块整块消失、`rig` 里 GLB 读不出的 `groups/humanoid_vrm/spring` 被抹掉。
钉住：不传 --source 时沿用旧值；superseded 与 rig 三个扩展键原样保留。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
MANIFEST = HERE / "manifest.py"


class TestPreserveFields(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.p = Path(self._td.name) / "asset.json"

    def tearDown(self):
        self._td.cleanup()

    def test_rebuild_preserves_source_superseded_and_rig_extras(self):
        old = {"schema": 2, "asset": "ch_x", "kind": "character",
               "source": "Tripo3D p2.0 直绑 + 本仓改造线 v20",
               "generated": "", "files": {"stage": "S4", "part_map": "x.partmap.json"},
               "bind": "ok", "known_limits": [],
               "geometry": {"vertices": 10, "triangles": 8, "materials": 1, "images": 0,
                            "height_m": 1.0, "up_extent": [0.1, 1.0, 0.1]},
               "checks": {"split": {"verdict": "SPLIT_NA_TIER"}}, "refs": {},
               "status": "PASS_WITH_LIMITS",
               "superseded": {"note": "旧版留档", "files": {}},
               "rig": {"skins": 1, "joints": 110, "groups": 129, "max_influences": 4,
                       "humanoid_vrm": 21, "spring": {"chains": 37, "joints": 88}}}
        self.p.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
        glb = Path(self._td.name) / "x.glb"
        glb.write_bytes(b"glTF")
        gate = Path(self._td.name) / "gate.json"
        gate.write_text(json.dumps({
            "tool_rev": "t", "rule_deps": {},
            "records": [{"file": str(glb), "bytes": 4, "vertices": 10, "triangles": 8,
                         "materials": 1, "images": 0, "height": 1.0,
                         "up_extent": [0.1, 1.0, 0.1], "skins": 1, "joints": 110,
                         "max_influences": 4, "weight_sum_range": [1.0, 1.0],
                         "unweighted_vertices": 0, "animations": [], "morph_targets": 0,
                         "verdict": "PASS", "findings": []}]}),
            encoding="utf-8")
        r = subprocess.run([sys.executable, str(MANIFEST), "--asset", "ch_x", "--out", str(self.p),
                            "--bind", "ok", "--glb", str(glb), "--gate", str(gate)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        d = json.loads(self.p.read_text(encoding="utf-8"))
        self.assertEqual(d["source"], old["source"])
        self.assertEqual(d.get("superseded"), old["superseded"])
        self.assertEqual(d["rig"].get("groups"), 129)
        self.assertEqual(d["rig"].get("humanoid_vrm"), 21)
        self.assertEqual(d["rig"].get("spring"), {"chains": 37, "joints": 88})
        self.assertEqual(d["files"].get("stage"), "S4")
        self.assertEqual(d["files"].get("part_map"), "x.partmap.json")


if __name__ == "__main__":
    unittest.main()