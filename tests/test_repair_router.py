# -*- coding: utf-8 -*-
"""test_repair_router.py — 修复路由器的判据（先写测试，跑红再实现）。

上游 hello-3dneko 的长程能力不在模型，在 `cloth_rig_agent_loop.py` 那张写死的路由表：
签名 → 参数动作、最多 4 轮、一条 route 失败整族拉黑、`failure_lessons.jsonl` 回读重排。
这里只复刻**决策层**：给定判据签名与历史，选出下一条 route 或拒跑。
执行层（真去改权重）不在本文件范围——router 只保证「选得对、不重试死路、不假装修好」。
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.weight import repair_router as R  # noqa: E402


def _lesson(sig, route, result="fail", rnd=0, asset="a"):
    return {"asset": asset, "signature": sig, "route": route, "round": rnd, "result": result}


class Routes(unittest.TestCase):
    def test_every_signature_has_declared_route(self):
        for sig in ("skirt.drag", "skirt.stiff", "skirt.tear", "skirt.poke",
                    "bind.MAX_INFLUENCES", "bind.UNWEIGHTED_VERTS", "bind.WEIGHT_SUM",
                    "bind.RIGID_DOM", "anim.ANIM_CONSTANT"):
            plan = R.plan(sig)
            self.assertEqual(plan["status"], "route", sig)
            self.assertTrue(plan["route"]["id"], sig)

    def test_unknown_signature_refuses_not_guesses(self):
        plan = R.plan("skirt.something_new")
        self.assertEqual(plan["status"], "refuse")
        self.assertEqual(plan["reason"], "no_route")

    def test_plan_is_deterministic(self):
        a = R.plan("skirt.drag", history=[], lessons=[])
        b = R.plan("skirt.drag", history=[], lessons=[])
        self.assertEqual(a, b)

    def test_four_rounds_then_refuse(self):
        ids = R.route_ids("skirt.drag")
        hist = [{"signature": "skirt.drag", "route": ids[i % len(ids)], "result": "fail"}
                for i in range(4)]                       # 真的打了 4 轮（不是只有两条候选）
        plan = R.plan("skirt.drag", history=hist)
        self.assertEqual(plan["status"], "refuse")
        self.assertEqual(plan["reason"], "rounds_exhausted")

    def test_same_route_twice_bans_family_and_moves_on(self):
        first = R.route_ids("skirt.drag")[0]
        second = R.route_ids("skirt.drag")[1]
        hist = [_lesson("skirt.drag", first, rnd=0), _lesson("skirt.drag", first, rnd=1)]
        plan = R.plan("skirt.drag", history=hist)
        self.assertEqual(plan["status"], "route")
        self.assertEqual(plan["route"]["id"], second)
        self.assertIn(R.family_of(first), plan["banned"])

    def test_all_candidates_banned_refuses(self):
        ids = R.route_ids("skirt.tear")
        hist = []
        for i, rid in enumerate(ids):
            hist += [_lesson("skirt.tear", rid, rnd=2 * i), _lesson("skirt.tear", rid, rnd=2 * i + 1)]
        plan = R.plan("skirt.tear", history=hist)
        self.assertEqual(plan["status"], "refuse")
        self.assertIn(plan["reason"], ("family_banned", "rounds_exhausted"))

    def test_lessons_append_and_read_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "failure_lessons.jsonl"
            R.record(p, _lesson("skirt.poke", "skirt.poke.wsmooth"))
            R.record(p, _lesson("skirt.poke", "skirt.poke.wsmooth", result="pass"))
            got = R.lessons(p)
            self.assertEqual(len(got), 2)
            self.assertEqual([x["result"] for x in got], ["fail", "pass"])

    def test_learned_recipe_is_tried_first(self):
        ids = R.route_ids("skirt.poke")
        win = ids[1]
        lessons = [_lesson("skirt.poke", win, result="pass", asset="other")]
        plan = R.plan("skirt.poke", history=[], lessons=lessons)
        self.assertEqual(plan["route"]["id"], win)          # 别人修好过的那条先试

    def test_verdict_to_queue_keeps_card_order(self):
        ev = {"cards": [{"name": "拖", "state": "FAIL"},
                        {"name": "僵", "state": "PASS"},
                        {"name": "撕", "state": "WARN"},
                        {"name": "穿", "state": "FAIL"}]}
        q = R.queue(ev)
        self.assertEqual([x["signature"] for x in q], ["skirt.drag", "skirt.poke"])
        self.assertTrue(all(x["status"] == "route" for x in q))

    def test_verdict_all_pass_yields_empty_queue(self):
        ev = {"cards": [{"name": "拖", "state": "PASS"}, {"name": "穿", "state": "PASS"}]}
        self.assertEqual(R.queue(ev), [])

    def test_migrated_routes_select_their_own_tools(self):
        for sig, route_id, tool in (
            ("skirt.tear", "skirt.tear.islands", "mesh/mesh_fix_tiny_islands.py"),
            ("foot.cross", "foot.cross.repair", "tools/weight/weight_foot_cross_repair.py"),
            ("bind.STRETCH", "bind.STRETCH.evidence", "tools/weight/weight_edge_weights.py"),
        ):
            with self.subTest(signature=sig):
                plan = R.plan(sig)
                self.assertEqual(plan["status"], "route")
                self.assertEqual(plan["route"]["id"], route_id)
                self.assertEqual(plan["route"]["action"]["tool"], tool)
                self.assertTrue((HERE / tool).is_file(), tool)

    def test_unsupported_refills_require_manual_review(self):
        skirt = "skirt.drag"
        first = R.plan(skirt)["route"]["id"]
        for sig, history, route_id in (
            (skirt, [_lesson(skirt, first)] * 2, "skirt.drag.refill"),
            ("bind.UNWEIGHTED_VERTS", [], "bind.zero.refill"),
        ):
            with self.subTest(signature=sig):
                plan = R.plan(sig, history=history)
                self.assertEqual(plan["status"], "route")
                self.assertEqual(plan["reason"], "needs_human")
                self.assertEqual(plan["route"]["id"], route_id)
                self.assertIsNone(plan["route"]["action"])

    def test_old_normalize_lesson_cannot_auto_refill_zeros(self):
        sig = "bind.UNWEIGHTED_VERTS"
        plan = R.plan(sig, lessons=[_lesson(sig, "bind.zero.normalize", result="pass")])
        self.assertEqual(plan["reason"], "needs_human")
        self.assertIsNone(plan["route"]["action"])
        self.assertEqual(R.plan("bind.WEIGHT_SUM")["route"]["id"], "bind.sum.normalize")
        self.assertIsNotNone(R.plan("bind.WEIGHT_SUM")["route"]["action"])

    def test_route_tools_exist_on_disk(self):
        for sig, routes in R.table()["signatures"].items():
            for r in routes:
                tool = (r.get("action") or {}).get("tool")
                if tool:
                    self.assertTrue((HERE / tool).is_file(), "%s 指向不存在的工具 %s" % (sig, tool))

    def test_no_route_claims_repair_without_action(self):
        # needs_human 族必须显式标注，不能被当成"修好了"
        for sig, routes in R.table()["signatures"].items():
            for r in routes:
                if R.family_of(r["id"]) == "manual":
                    self.assertTrue(r.get("needs_human"), "%s 的手工族没标 needs_human" % sig)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
