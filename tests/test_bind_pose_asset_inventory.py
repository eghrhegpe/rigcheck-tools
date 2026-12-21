# -*- coding: utf-8 -*-
import unittest
from bind import bind_pose_asset_inventory as inv


class TestAssetInventory(unittest.TestCase):
    def test_qualify_rejects_empty_and_low_def(self):
        self.assertFalse(inv.qualify_asset({"def_match": 0, "meshes": 1, "vertices": 5000})[0])
        ok, reasons = inv.qualify_asset({"def_match": 23, "def_bones": 27, "meshes": 1,
                                         "vertices": 5000, "edges": 9000, "mods_ok": True})
        ok, reasons = inv.qualify_asset({"arm": "Rig", "def_match": 23, "def_bones": 27,
                                         "meshes": 1, "vertices": 5000, "edges": 9000,
                                         "mods_ok": True})
        self.assertTrue(ok, reasons)

    def test_dedupe_by_geometry_keeps_first_and_records_duplicate(self):
        rows = [
            {"asset_id": "a", "geo_hash": "h1"},
            {"asset_id": "b", "geo_hash": "h2"},
            {"asset_id": "c", "geo_hash": "h1"},
        ]
        kept, dups = inv.dedupe_manifest(rows)
        self.assertEqual([r["asset_id"] for r in kept], ["a", "b"])
        self.assertEqual(dups[0]["asset_id"], "c")
        self.assertEqual(dups[0]["duplicate_of"], "a")

    def test_assign_split_is_stable_and_covers_all_three(self):
        rows = [{"asset_id": "asset-%02d" % i} for i in range(12)]
        inv.assign_splits(rows)
        self.assertEqual({r["split"] for r in rows}, {"train", "dev", "blind"})
        first = [r["split"] for r in rows]
        inv.assign_splits(rows)
        self.assertEqual(first, [r["split"] for r in rows])
        self.assertEqual([first.count(k) for k in ("train", "dev", "blind")], [4, 4, 4])


if __name__ == "__main__":
    unittest.main()
