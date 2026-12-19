# -*- coding: utf-8 -*-
"""test_criteria.py — 判据外置层的判据网（TDD：先红后绿）。

要证明四件事：
1. **等价**：`criteria/anim_clip.json` 评出来的 verdict 与 `anim_clip_suite` 原来那条
   if 链逐分支一致（oracle 就是旧代码的抄本，随机 200 组 + 8 个定点用例）。
2. **可换口径**：同一份 metrics，只改 criteria 里的 limit，verdict 能翻转——这正是
   参考仓 `criteria.json` 的能力，也是我们原来做不到的。
3. **判据可追责**：每个读数带 unit / op / limit / excess / penalty，criteria 有 hash。
4. **delta**：当前值对基线，出 value/baseline/delta/delta_pct，并能按 delta 设门。
"""
from __future__ import annotations

import json
import math
import random
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.registry import criteria as C  # noqa: E402

CRIT = HERE / "criteria" / "anim_clip.json"


# ── oracle：旧 if 链的抄本（单位换算成 mm / deg）────────────────
def legacy(m: dict) -> str:
    rom_max = m["rom_deg_max"]
    bob_mm = m["bob_mm"]
    head_mm = m["head_disp_mm"]
    stride = m["stride_mm"]
    corr = m["phase_corr"]
    kfw = m["knee_fwd_mm"]
    stance = m["stance_knee_deg"]
    slip = m["slip_mm_max"]
    minz = m["foot_minz_mm_min"]
    jerk = m["jerk_deg"]
    p99 = m["gate_p99"]

    v = "OK"
    if rom_max < 5.0 and bob_mm < 5.0 and head_mm < 5.0:
        v = "FROZEN"
    if stride > 0 and m["rom_deg_min"] > 5 and corr > -0.5:
        v = "WRONG_PHASE" if v == "OK" else v
    if stride > 0 and kfw <= 0.0:
        v = "KNEE_BEHIND"
    if stance > 35.0 and v == "OK":
        v = "WARN"
    if (not math.isnan(slip)) and slip > 3.0 and v in ("OK", "WARN"):
        v = "FOOT_SLIP"
    if minz > 8.0 and stride > 0 and v == "OK":
        v = "FLOAT"
    if jerk > 12.0 and v in ("OK", "WARN"):
        v = "JERK"
    if p99 > 1.2:
        v = "GATE"
    return v


def base_metrics(**kw):
    m = dict(rom_deg_max=40.0, rom_deg_min=38.0, bob_mm=18.0, head_disp_mm=12.0,
             phase_corr=-0.8, stride_mm=520.0, knee_fwd_mm=6.0, stance_knee_deg=20.0,
             slip_mm_max=0.8, foot_minz_mm_min=0.0, jerk_deg=4.0, gate_p99=1.02)
    m.update(kw)
    return m


class Equivalence(unittest.TestCase):
    """新判据层必须能完全复现旧判词，否则不是重构而是改判。"""

    CASES = {
        "ok": base_metrics(),
        "frozen": base_metrics(rom_deg_max=2.0, bob_mm=1.0, head_disp_mm=1.0),
        "wrong_phase": base_metrics(phase_corr=+0.6),
        "knee_behind": base_metrics(knee_fwd_mm=-3.0),
        "soft_knee": base_metrics(stance_knee_deg=41.0),
        "foot_slip": base_metrics(slip_mm_max=5.5),
        "float": base_metrics(foot_minz_mm_min=12.0),
        "jerk": base_metrics(jerk_deg=15.0),
        "gate": base_metrics(gate_p99=1.31),
        "gate_beats_knee": base_metrics(knee_fwd_mm=-3.0, gate_p99=1.4),
        "frozen_beats_wrong_phase": base_metrics(rom_deg_max=2.0, bob_mm=1.0,
                                                 head_disp_mm=1.0, phase_corr=0.7),
        "slip_not_over_frozen": base_metrics(rom_deg_max=2.0, bob_mm=1.0,
                                             head_disp_mm=1.0, slip_mm_max=9.0),
    }

    def setUp(self):
        self.crit = C.load(CRIT)

    def test_fixed_cases_match_legacy(self):
        for name, m in self.CASES.items():
            with self.subTest(name):
                self.assertEqual(C.evaluate(self.crit, m)["verdict"], legacy(m),
                                 f"{name}: {m}")

    def test_random_200_match_legacy(self):
        rng = random.Random(20261212)
        bad = []
        for _ in range(200):
            m = base_metrics(
                rom_deg_max=rng.choice([2, 8, 40, 70]),
                rom_deg_min=rng.choice([1, 6, 38]),
                bob_mm=rng.choice([1, 9, 30]),
                head_disp_mm=rng.choice([1, 9, 25]),
                phase_corr=rng.uniform(-0.99, 0.99),
                stride_mm=rng.choice([0, 300, 700]),
                knee_fwd_mm=rng.uniform(-8, 20),
                stance_knee_deg=rng.uniform(0, 60),
                slip_mm_max=rng.choice([float("nan"), 1.0, 4.5]),
                foot_minz_mm_min=rng.uniform(-2, 20),
                jerk_deg=rng.uniform(0, 20),
                gate_p99=rng.uniform(0.9, 1.5),
            )
            got, want = C.evaluate(self.crit, m)["verdict"], legacy(m)
            if got != want:
                bad.append((got, want, m))
        self.assertEqual(bad, [], f"{len(bad)} 组不一致，首例 {bad[:1]}")


class Swappable(unittest.TestCase):
    """改口径不改代码：同一份 metrics，换 limit 必须能翻转判词。"""

    def test_limit_override_flips_verdict(self):
        crit = C.load(CRIT)
        m = base_metrics(stance_knee_deg=41.0)
        self.assertEqual(C.evaluate(crit, m)["verdict"], "WARN")
        crit2 = C.load(CRIT)
        crit2.set_limit("soft_knee", 45.0)
        self.assertEqual(C.evaluate(crit2, m)["verdict"], "OK")

    def test_criteria_hash_changes_with_limit(self):
        a, b = C.load(CRIT), C.load(CRIT)
        self.assertEqual(C.fingerprint(a), C.fingerprint(b))
        b.set_limit("foot_slip", 4.0)
        self.assertNotEqual(C.fingerprint(a), C.fingerprint(b))

    def test_hash_is_12_hex(self):
        h = C.fingerprint(C.load(CRIT))
        self.assertRegex(h, r"^[0-9a-f]{12}$")


class Traceability(unittest.TestCase):
    def setUp(self):
        self.crit = C.load(CRIT)

    def test_rows_carry_unit_op_limit(self):
        r = C.evaluate(self.crit, base_metrics(slip_mm_max=5.5))
        row = next(x for x in r["rows"] if x["id"] == "foot_slip")
        self.assertEqual(row["unit"], "mm")
        self.assertEqual(row["limit"], 3.0)
        self.assertEqual(row["value"], 5.5)
        self.assertAlmostEqual(row["excess"], 2.5)
        self.assertTrue(row["violated"])

    def test_soft_penalty_is_scored(self):
        r = C.evaluate(self.crit, base_metrics(stance_knee_deg=45.0))
        self.assertTrue(r["passed"], r)               # 软项只扣分不拦
        self.assertLess(r["score"], 100.0)
        self.assertAlmostEqual(r["score"], 95.0, places=6)   # 0.5 分/度 × 10 度

    def test_hard_failure_blocks_regardless_of_score(self):
        r = C.evaluate(self.crit, base_metrics(gate_p99=1.4))
        self.assertFalse(r["passed"])
        self.assertIn("mesh_gate", r["failure_classes"])

    def test_missing_metric_is_loud(self):
        m = base_metrics()
        del m["gate_p99"]
        r = C.evaluate(self.crit, m)
        self.assertFalse(r["passed"])
        self.assertIn("missing_metric", r["failure_classes"])
        self.assertIn("gate_p99", r["missing"])

    def test_verdict_class_normalized(self):
        r = C.evaluate(self.crit, base_metrics(slip_mm_max=5.5))
        self.assertEqual(r["verdict_class"], "FAIL")


class Delta(unittest.TestCase):
    def setUp(self):
        self.crit = C.load(CRIT)

    def test_compare_reports_delta_and_pct(self):
        cur = base_metrics(gate_p99=1.12)
        old = base_metrics(gate_p99=1.00)
        d = C.compare(cur, old, self.crit)
        self.assertEqual(d["gate_p99"]["unit"], "ratio")
        self.assertAlmostEqual(d["gate_p99"]["delta"], 0.12, places=6)
        self.assertAlmostEqual(d["gate_p99"]["delta_pct"], 12.0, places=3)
        self.assertAlmostEqual(d["bob_mm"]["delta"], 0.0)

    def test_delta_pct_is_none_on_zero_baseline(self):
        d = C.compare(base_metrics(stride_mm=10.0), base_metrics(stride_mm=0.0), self.crit)
        self.assertIsNone(d["stride_mm"]["delta_pct"])

    def test_delta_rule_gates_regression(self):
        doc = json.loads(CRIT.read_text(encoding="utf-8"))
        doc["rules"].append({"id": "p99_regression", "op": "delta_max",
                             "terms": [{"key": "gate_p99", "cmp": ">", "limit": 0.05}],
                             "verdict": "REGRESSION", "hard": True, "unit": "ratio"})
        crit = C.load_json(doc)
        cur = base_metrics(gate_p99=1.12)
        r = C.evaluate(crit, cur, baseline=base_metrics(gate_p99=1.00))
        self.assertFalse(r["passed"])
        self.assertIn("p99_regression", r["failure_classes"])
        ok = C.evaluate(crit, cur, baseline=base_metrics(gate_p99=1.10))
        self.assertTrue(ok["passed"], ok)


class Cli(unittest.TestCase):
    def _run(self, *args):
        import subprocess
        return subprocess.run([sys.executable, str(HERE / "infrastructure/registry/criteria.py"), *args],
                              capture_output=True, text=True, cwd=str(HERE))

    def test_check_ok(self):
        r = self._run("check", str(CRIT))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("结构 OK", r.stdout)

    def test_check_rejects_duplicate_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = json.loads(CRIT.read_text(encoding="utf-8"))
            doc["rules"].append(dict(doc["rules"][0]))
            p = Path(tmp) / "bad.json"
            p.write_text(json.dumps(doc), encoding="utf-8")
            r = self._run("check", str(p))
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("重复", r.stdout)

    def test_eval_reports_verdict_and_exit_code(self):
        import tempfile as tf
        with tf.TemporaryDirectory() as tmp:
            p = Path(tmp) / "m.json"
            p.write_text(json.dumps(base_metrics(slip_mm_max=5.5)), encoding="utf-8")
            r = self._run("eval", "--criteria", str(CRIT), "--metrics", str(p))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("FOOT_SLIP", r.stdout)
            p.write_text(json.dumps(base_metrics()), encoding="utf-8")
            r = self._run("eval", "--criteria", str(CRIT), "--metrics", str(p))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)


class ThreeLevel(unittest.TestCase):
    """裙判据是三档（PASS/WARN/FAIL），不是布尔——引擎要能表达，且不许把 WARN 判成 FAIL。"""

    DOC = {"name": "three", "rules": [
        {"id": "drag", "op": "max", "terms": [{"key": "drag_ratio", "cmp": ">", "limit": 1.6}],
         "warn_limit": 1.9, "unit": "ratio"},
        {"id": "stiff", "op": "min", "terms": [{"key": "turn_own_mm", "cmp": "<", "limit": 3.0}],
         "warn_limit": 1.5, "unit": "mm"},
        {"id": "rest", "op": "max", "terms": [{"key": "rest_mm_max", "cmp": ">", "limit": 1.0}],
         "warn_limit": 1.0, "max_level": "WARN", "unit": "mm"},
    ]}

    def setUp(self):
        self.crit = C.load_json(self.DOC)

    def test_states(self):
        f = lambda **kw: {r["id"]: r["state"] for r in C.states(self.crit, kw)}  # noqa: E731
        self.assertEqual(f(drag_ratio=1.2, turn_own_mm=5, rest_mm_max=0)["drag"], "PASS")
        self.assertEqual(f(drag_ratio=1.7, turn_own_mm=5, rest_mm_max=0)["drag"], "WARN")
        self.assertEqual(f(drag_ratio=2.1, turn_own_mm=5, rest_mm_max=0)["drag"], "FAIL")
        self.assertEqual(f(drag_ratio=1.0, turn_own_mm=2, rest_mm_max=0)["stiff"], "WARN")
        self.assertEqual(f(drag_ratio=1.0, turn_own_mm=0.5, rest_mm_max=0)["stiff"], "FAIL")

    def test_max_level_caps_at_warn(self):
        s = {r["id"]: r["state"] for r in C.states(self.crit, dict(drag_ratio=1.0, turn_own_mm=9,
                                                                  rest_mm_max=50.0))}
        self.assertEqual(s["rest"], "WARN")

    def test_missing_key_yields_na_not_fail(self):
        s = {r["id"]: r["state"] for r in C.states(self.crit, dict(drag_ratio=1.0))}
        self.assertEqual(s["stiff"], "N/A")


class LoadCachedTest(unittest.TestCase):
    """criteria.load_cached：同路径同版本共享、文件一改就换对象（skirt_eval/gt 共用）。"""

    DOC = {"name": "t", "pass_score": 90, "rules": [
        {"id": "r", "op": "max", "terms": [{"key": "x", "limit": 1}]}]}

    def test_hit_then_invalidate(self):
        import os, time
        cache = {}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c.json"
            p.write_text(json.dumps(self.DOC), encoding="utf-8")
            a = C.load_cached(p, cache)
            b = C.load_cached(p, cache)
            self.assertIs(a, b, "同路径同版本必须命中缓存（否则每帧都重读文件）")
            doc2 = dict(self.DOC, name="t2")
            time.sleep(0.01)
            p.write_text(json.dumps(doc2), encoding="utf-8")
            os.utime(p)          # 保证 mtime_ns 前进（同秒写两次也能区分）
            c = C.load_cached(p, cache)
            self.assertIsNot(a, c, "文件改动后必须重新加载，不许拿回旧对象（假绿来源）")
            self.assertEqual(c.name, "t2")

    def test_missing_file_raises_not_cached(self):
        cache = {}
        with self.assertRaises(Exception):
            C.load_cached("/tmp/no-such-criteria-file.json", cache)
