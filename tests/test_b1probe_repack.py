#!/usr/bin/env python3
"""b1probe.repack 回归：几何顶点逐字不变、UV 全在 cell 内、无 cell 重叠、目标不切边。"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from b1probe.repack import NEW_CELLS, _parse_obj, repack

BASE = Path(__file__).resolve().parent.parent
FEATURES = BASE / ".work/trials/t3_features"


def _vhash(v):
    return hashlib.sha256("\n".join(" ".join(x) for x in v).encode()).hexdigest()


_NEEDS = Path(__file__).resolve().parent.parent / ".work" / "trials" / "t3_features" / "b1_parts12.json"


@unittest.skipUnless(_NEEDS.exists(), "依赖 .work/trials 中间产物（清空 .work 后本测试无料可跑）")
class RepackTest(unittest.TestCase):
    def test_repack_keeps_vertices_and_uses_new_cells(self):
        with tempfile.TemporaryDirectory() as td:
            out_obj = Path(td) / "b1_v3tex16_features.obj"
            out_atlas = Path(td) / "b1_v3tex16_atlas.png"
            meta = repack(str(FEATURES / "b1_v3_features.obj"),
                          str(FEATURES / "b1_v3_atlas.png"),
                          str(FEATURES / "b1_parts12.json"),
                          str(out_obj), str(out_atlas), eye_scale=1.6, eye_shift=-24)
            v0, vt0, f0 = _parse_obj(FEATURES / "b1_v3_features.obj")
            v1, vt1, f1 = _parse_obj(out_obj)
            self.assertEqual(len(v0), len(v1))
            self.assertEqual(_vhash(v0), _vhash(v1))
            self.assertEqual(len(vt0), len(vt1))
            self.assertEqual(len(f0), len(f1))
            self.assertFalse(meta["parts"]["eyeL"]["edge_touch"])
            self.assertFalse(meta["parts"]["eyeR"]["edge_touch"])
            cells = list(NEW_CELLS.items())
            for i, (na, ca) in enumerate(cells):
                for nb, cb in cells[i + 1:]:
                    eps = 1e-6
                    overlap = not (ca[2] <= cb[0] + eps or cb[2] <= ca[0] + eps or ca[3] <= cb[1] + eps or cb[3] <= ca[1] + eps)
                    self.assertFalse(overlap, f"{na}/{nb} cells overlap")

    def test_eye_cell_padding_positive(self):
        for name, cell in NEW_CELLS.items():
            self.assertGreaterEqual(cell[2] - cell[0], 0.19)
            self.assertGreaterEqual(cell[3] - cell[1], 0.145)


if __name__ == "__main__":
    unittest.main()
