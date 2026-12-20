# -*- coding: utf-8 -*-
"""架构治理第 8 批：共享模块下沉 core 与旧路径兼容回归。"""
import importlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CoreSharedRound8Test(unittest.TestCase):
    def test_core_modules_are_importable_and_old_paths_alias_them(self):
        for core_name in ("core.hand_curl", "core.deform_stretch", "core.gate_codes",
                          "core.structure_probe", "core.glbchunk", "core.rig_audit"):
            importlib.import_module(core_name)
        self.assertIs(importlib.import_module("tools.rig.rig_audit"),
                      importlib.import_module("core.rig_audit"))
        # asset_contract 顶层依赖 bpy，本机无 bpy 时核对源码转发声明
        core_src = (ROOT / "core" / "asset_contract.py").read_text(encoding="utf-8")
        old_src = (ROOT / "tools" / "asset" / "asset_contract.py").read_text(encoding="utf-8")
        self.assertIn("from core import verdict_map", core_src)
        self.assertIn("core.asset_contract", old_src)

    def test_shared_primitives_are_single_source(self):
        from core import deform_stretch, gate_codes, glbchunk, hand_curl, structure_probe
        from hand import hand_pose

        self.assertIs(hand_pose.PALM_N, hand_curl.PALM_N)
        self.assertIs(hand_pose.curl_bone, hand_curl.curl_bone)
        # bind_views 顶层依赖 bpy；本机无 bpy 时核对静态转发到 core
        bv_src = (ROOT / "bind" / "bind_views.py").read_text(encoding="utf-8")
        self.assertIn("from core.deform_stretch import edge_topo as _edge_topo", bv_src)
        self.assertIn("stretch as _stretch", bv_src)
        self.assertTrue(gate_codes.STRUCT_CODES)
        self.assertEqual(tuple(s[0] for s in gate_codes.STRUCTURE_ROW_SPECS),
                         gate_codes.STRUCT_CODES)
        self.assertTrue(hasattr(structure_probe, "structure_of"))
        from tools.glb import glb_gate
        self.assertIs(glb_gate.accessor_np, glbchunk.accessor_np)

    def test_accessor_np_reads_vec3(self):
        import struct
        from core import glbchunk

        binc = struct.pack("<6f", 1.0, 2.0, 3.0, 4.0, 5.0, 6.0)
        js = {
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(binc)}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 2,
                           "type": "VEC3"}],
        }
        arr = glbchunk.accessor_np(js, binc, 0)
        self.assertIsNotNone(arr)
        self.assertEqual(arr.shape, (2, 3))
        self.assertEqual(arr.tolist(), [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])

    def test_callers_wire_to_core_and_core_has_no_domain_imports(self):
        from core import shot_root
        from deliver import deliver_shots

        self.assertEqual(deliver_shots._epoch(), shot_root.CURRENT_EPOCH)
        wiring = {
            "split/split_contract.py": "from core import asset_contract as ac",
            "tripo/tripo_stageb.py": "from core import rig_audit as ra",
            "deliver/deliver_shots.py": "from core import shot_root as S",
            "mesh/mesh_si.py": "from core.hand_curl import curl_bone",
            "pose/pose_metrics.py": "from core.deform_stretch import",
            "pose/pose_deform_edge_forensics.py": "from core import glbchunk as _gg",
            "variant/variant_select.py": "from core.gate_codes import STRUCT_CODES",
        }
        for rel, needle in wiring.items():
            self.assertIn(needle, (ROOT / rel).read_text(encoding="utf-8"), rel)
        self.assertIn("from core.structure_probe import structure_of",
                      (ROOT / "variant/variant_select.py").read_text(encoding="utf-8"))
        for stem in ("asset_contract", "rig_audit", "hand_curl", "deform_stretch",
                     "gate_codes", "structure_probe", "glbchunk"):
            src = (ROOT / "core" / ("%s.py" % stem)).read_text(encoding="utf-8")
            for forbidden in ("from tools", "import tools", "from bind", "import bind",
                              "from hand", "import hand", "from pose", "import pose",
                              "from shot", "import shot", "from split", "import split",
                              "from variant", "import variant", "from tripo", "import tripo"):
                self.assertNotIn(forbidden, src, "%s: %s" % (stem, forbidden))


if __name__ == "__main__":
    unittest.main()