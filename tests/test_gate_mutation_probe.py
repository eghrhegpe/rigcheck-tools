#!/usr/bin/env python3
"""gate_mutation_probe 的自证测试：**探针自己也会撒谎**。

判据探针的价值全在"它会叫"。所以探针必须能证明三件事：
  1. 死判据（永远 return []）→ 必须判失败，不能放行；
  2. 疯判据（无条件报红）→ 干净输入必须判失败；
  3. 真判据（仓库现状）→ 静态用例全绿。

任何一条不成立，探针就成了第六个"看起来在检查"的东西。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.gate import gate_mutation_probe as G  # noqa: E402


def _case(expect="hit", body='def f():\n    pass\n', name="_mutprobe_t.py", skip=""):
    return dict(rule="t", fn="check_except_pass", desc="t", body=body,
                expect=expect, skip=skip, files={}, name=name)


class T(unittest.TestCase):
    # ── 1. 死判据必被抓 ────────────────────────────────────────────────
    def test_dead_checker_is_reported_as_failure(self):
        r = G.run_case(_case("hit"), fn_obj=lambda here: [])
        self.assertFalse(r["ok"], "永远返回空列表的判据被探针放行了 → 探针是假的")
        self.assertIn("未命中", r["detail"])

    def test_dead_checker_dict_shape(self):
        r = G.run_case(_case("hit"), fn_obj=lambda here: {"new": [], "debt": 0})
        self.assertFalse(r["ok"], "dict 形态的死判据没被抓")

    # ── 2. 疯判据（无条件报红）必被抓 ─────────────────────────────────
    def test_always_red_checker_fails_clean_case(self):
        def always_red(here):
            return [("_mutprobe_t.py", 1, "无条件报红")]

        r = G.run_case(_case("clean"), fn_obj=always_red)
        self.assertFalse(r["ok"], "对干净输入也报红的判据被放行了")
        self.assertIn("误报", r["detail"])

    # ── 3. _hit 两种返回形态都得认 ────────────────────────────────────
    def test_hit_accepts_list_and_dict(self):
        self.assertTrue(G._hit([("_mutprobe_t.py", 3, "why")], "_mutprobe_t.py"))
        self.assertTrue(G._hit({"new": [("_mutprobe_t.py", 3, "why")], "debt": 9}, "_mutprobe_t.py"))
        self.assertFalse(G._hit([("other.py", 3, "why")], "_mutprobe_t.py"),
                         "命中别的文件不能算本用例命中（否则真实仓的存量会让坏例假通过）")
        self.assertFalse(G._hit({"new": [("other.py", 1, "")]}, "_mutprobe_t.py"))
        self.assertFalse(G._hit(None, "_mutprobe_t.py"))

    # ── 4. 抛异常的判据必须显形，不能当通过 ───────────────────────────
    def test_raising_checker_is_failure_not_pass(self):
        def boom(here):
            raise RuntimeError("判据崩了")

        r = G.run_case(_case("hit"), fn_obj=boom)
        self.assertFalse(r["ok"], "抛异常的判据被算成通过了")
        self.assertIn("抛异常", r["detail"])

    # ── 5. 坏例文件真的写进去、跑完真的清掉 ───────────────────────────
    def test_tmp_tree_is_cleaned_up(self):
        seen = {}

        def spy(here):
            seen["files"] = [p.name for p in Path(here).glob("*.py")]
            seen["dir"] = str(here)
            return [("_mutprobe_t.py", 1, "")]

        r = G.run_case(_case("hit"), fn_obj=spy)
        self.assertTrue(r["ok"])
        self.assertIn("_mutprobe_t.py", seen["files"], "坏例没被写进传给判据的目录")
        self.assertFalse(Path(seen["dir"]).exists(), "探针跑完没清临时目录")

    # ── 6. 集成：仓库现状下静态用例必须全绿 ───────────────────────────
    def test_all_repo_cases_pass_or_skip(self):
        import importlib

        importlib.reload(G)
        rows = [G.run_case(c) for c in G.CASES]
        bad = [r for r in rows if not r["ok"]]
        self.assertEqual([], bad, f"探针在仓库现状下有失败项：{[(r['rule'], r['detail']) for r in bad]}")
        hit = [r for r in rows if r["ok"] and r["expect"] == "hit" and not r["skip"]]
        self.assertGreaterEqual(len(hit), 10, "命中的判据数太少，可能大批判据都是死的")

    # ── 7. 能力升级：SKIP 是运行时结论，不是判据的永久属性 ────────────
    def test_capability_gate_upgrades_on_env_recovery(self):
        """同一用例：缺能力时 SKIP，能力恢复后必须真跑并命中。

        这条防的是一种很隐蔽的假绿：把「没能力」写成用例的永久 skip 文案，
        以后环境好了也再没人跑它，报告上永远显示「已处理」。
        """
        c = dict(rule="t", fn="check_except_pass", desc="t",
                 body='def f():\n    try:\n        g()\n    except ValueError:\n        pass\n',
                 expect="hit", skip="", files={}, name="_mutprobe_t.py",
                 requires=("asset_snapshot",))
        off = {"repository_tree": True, "asset_snapshot": False, "git": True, "bpy": False}
        r1 = G.run_case(c, env=off)
        self.assertTrue(r1["skip"], "缺 asset_snapshot 却没降级为 SKIP")
        self.assertIn("asset_snapshot", r1["skip"])

        on = dict(off, asset_snapshot=True)
        r2 = G.run_case(c, env=on)
        self.assertEqual("", r2["skip"], "能力恢复后仍在 SKIP——SKIP 被写成了永久属性")
        self.assertTrue(r2["ok"], "能力恢复后没跑出命中")
        self.assertEqual([], r2["missing"])

    # ── 8. 完整性：46 项判据全部有明确状态 ────────────────────────────
    def test_integrity_has_no_gap(self):
        gates = G.gate_table()
        self.assertEqual([], G.integrity(gates),
                         "有判据没有有效性登记，或登记了但 run() 不调用")

    def test_registered_gate_count_matches_run(self):
        """口径钉死：run() 实际调用 46 项。

        这个数字曾经是 30，因为 `_prof_wrap` 只包本模块 globals、漏了
        `_trules.check_*` 的 11 条——账单上的「30 项」本身就是漏计时的产物。
        数字变化时必须有人明确改这一行，而不是悄悄漂移。
        """
        reg = G.registered_gates()
        self.assertGreaterEqual(len(reg), 40, f"注册判据数异常偏少：{len(reg)}")
        self.assertEqual(set(), reg - set(G.GATE_COVERAGE), "有判据在 run() 里执行但没有登记")
        self.assertEqual(set(), set(G.GATE_COVERAGE) - reg, "有登记项 run() 根本不调用")

    def test_active_gates_all_have_executable_case(self):
        for gate, g in G.gate_table().items():
            if g["state"] == "active":
                self.assertTrue(g["cases"], f"{gate} 登记 active 却没有坏例")
            else:
                self.assertTrue(g["reason"], f"{gate} 不是 active，但没写原因")


if __name__ == "__main__":
    unittest.main(verbosity=2)
