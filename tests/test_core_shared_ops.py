# -*- coding: utf-8 -*-
"""架构治理：拓扑/零件探针/目标选择/权重平滑/姿势指纹纯共享原语下沉 core。"""
import unittest
import numpy as np


class CoreSharedOpsTest(unittest.TestCase):
    def test_imports_and_old_forwarding(self):
        from core import mesh_topology, part_peek, target_pick, weight_smooth, pose_hash
        from mesh import mesh_topology as MT
        from tools.part import part_peek as PP, target_pick as TP
        from tools.weight import weight_smooth as WS
        from pose import pose_hash as PH
        self.assertIs(MT.build, mesh_topology.build)
        self.assertIs(PP.analyze, part_peek.analyze)
        self.assertIs(TP.pick, target_pick.pick)
        self.assertIs(WS.smooth, weight_smooth.smooth)
        self.assertIs(PH.pose_hash, pose_hash.pose_hash)
        self.assertEqual(part_peek.semantic_gap(part_peek.TOOL_REV), [])
        self.assertIn("first_multi_outfit", target_pick.PROFILES)
        self.assertEqual(weight_smooth.adjacency(3, [(0, 1)]), [[1], [0], []])
        self.assertEqual(pose_hash._round_list([1.23456], 3), [1.235])


if __name__ == "__main__":
    unittest.main()
