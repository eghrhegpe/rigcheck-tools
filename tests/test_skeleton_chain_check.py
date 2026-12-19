# -*- coding: utf-8 -*-
"""bone_skeleton_chain_check 的纯函数测试（不跑 bpy）。"""
import unittest

from bone import bone_skeleton_chain_check as sc


class Audit(unittest.TestCase):
    def test_clean_chain_ok(self):
        parent = {"root": None, "spine": "root", "chest": "spine",
                  "arm": "chest", "hand": "arm"}
        self.assertTrue(sc.audit(parent, {"spine", "chest", "arm", "hand"})["ok"])

    def test_control_parent_flagged(self):
        parent = {"spine": None, "ORG-shoulder": "spine",
                  "DEF-shoulder": "ORG-shoulder", "DEF-arm": "DEF-shoulder"}
        r = sc.audit(parent, {"spine", "DEF-shoulder", "DEF-arm"})
        self.assertFalse(r["ok"])
        self.assertEqual(r["bad"], [["DEF-shoulder", "ORG-shoulder", 0]])

    def test_root_allowlisted(self):
        parent = {"root": None, "DEF-spine": "root"}
        self.assertTrue(sc.audit(parent, {"DEF-spine"}, allow=("root",))["ok"])
        self.assertEqual(sc.audit(parent, {"DEF-spine"}, allow=())["bad"],
                         [["DEF-spine", "root", 0]])

    def test_vertex_count_reported(self):
        parent = {"spine": None, "ORG-x": "spine", "DEF-x": "ORG-x"}
        r = sc.audit(parent, {"spine", "DEF-x"}, {"DEF-x": 530})
        self.assertEqual(r["bad"][0][2], 530)

    def test_orphan_parent_not_in_map(self):
        parent = {"DEF-x": "GHOST"}
        self.assertEqual(sc.audit(parent, {"DEF-x"})["bad"], [["DEF-x", "GHOST", 0]])


if __name__ == "__main__":
    unittest.main()
