"""test_skirt_physics_lock.py — P3 物理参数锁定的 schema 纪律

钉什么：
    ① 现网配置 schema 合法，但因 18 个 null 不许当基线；
    ② 阈值/毫米字段出现即非法；
    ③ 指纹随参数变化、不随 status 变化。
"""
import json
import sys
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "skirt"))
import skirt_physics_lock as P  # noqa: E402

DOC = json.loads((HERE / "configs" / "skirt_physics_lock.json").read_text(encoding="utf-8"))


class Schema(unittest.TestCase):
    def test_valid_but_not_baseline(self):
        problems, gaps = P.validate(DOC)
        self.assertEqual(problems, [])
        self.assertEqual(len(gaps), 18)
        self.assertEqual(DOC["status"], "draft_unlocked")

    def test_missing_key_is_problem(self):
        d = json.loads(json.dumps(DOC))
        d["solver"].pop("step_s")
        problems, _ = P.validate(d)
        self.assertTrue(any("solver.step_s" in p for p in problems))

    def test_threshold_key_rejected(self):
        d = json.loads(json.dumps(DOC))
        d["stability"]["tolerance_mm"] = 5.0
        problems, _ = P.validate(d)
        self.assertTrue(any("阈值" in p for p in problems))

    def test_locked_with_nulls_rejected(self):
        d = json.loads(json.dumps(DOC))
        d["status"] = "locked"
        problems, _ = P.validate(d)
        self.assertTrue(any("null" in p for p in problems))


class Fingerprint(unittest.TestCase):
    def test_changes_with_param_not_with_status(self):
        a = P.fingerprint(DOC)
        self.assertEqual(len(a), 16)
        d = json.loads(json.dumps(DOC))
        d["status"] = "locked"
        self.assertEqual(P.fingerprint(d), a)
        d["params"]["stiffness"] = 0.5
        self.assertNotEqual(P.fingerprint(d), a)
