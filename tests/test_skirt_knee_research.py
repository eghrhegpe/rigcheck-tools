"""第十三轮 P1：候选评估口径（体积公式、误覆盖不进 Recall、膝不在 out-of-scope 里重复计）。"""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skirt"))

import skirt_knee_research_eval as K  # noqa: E402


class CandidateEval(unittest.TestCase):
    def test_volume_formula(self):
        cap = {"a": [0, 0, 0], "b": [0, 0, 0.1], "radius_m": 0.01}   # r=10mm, L=100mm
        want = math.pi * 100.0 * 100.0 + 4.0 / 3.0 * math.pi * 1000.0
        self.assertAlmostEqual(K.volume_mm3(cap), want, places=3)

    def test_out_of_scope_is_limb_regions_not_knee(self):
        self.assertEqual(K.OUT_OF_SCOPE, ("waist", "thigh", "hip"))
        self.assertNotIn("knee", K.OUT_OF_SCOPE)

    def test_eval_doc_keeps_decision_research_only(self):
        import json
        doc = json.loads((ROOT / "research" / "skirt_knee_candidate_eval_card2_flex50L_f30.json")
                         .read_text(encoding="utf-8"))
        self.assertEqual(doc["decision"], "RESEARCH_ONLY")
        self.assertTrue(doc["readonly"])
        for tag, r in doc["comparison"].items():
            # 误覆盖必须与 Recall 分开报，不许并成一个分数
            self.assertIn("knee_recall_candidate_only", r)
            self.assertIn("extra_false_positive_outside_knee", r)
            self.assertIn("candidate_volume_mm3", r)
        p90 = doc["comparison"]["knee_mesh_capsule_p90"]
        self.assertEqual(p90["knee_recall_candidate_only"], 0.0)   # 99.4mm 也盖不住
        self.assertGreater(p90["extra_false_positive_outside_knee"]["thigh"], 0)


if __name__ == "__main__":
    unittest.main()
