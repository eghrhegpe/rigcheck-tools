# -*- coding: utf-8 -*-
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.gate import skill_route_check as SC
def _make_skill(break_gate=False, break_link=False):
    d = tempfile.mkdtemp(prefix="skill_")
    ref = os.path.join(d, "references"); os.makedirs(ref)
    phases = " ".join(SC.REQUIRED_PHASES)
    gates = "\n".join("%d. **闸 %d**：说明" % (i, i) for i in range(1, 10))
    if break_gate:
        gates = "\n".join("%d. **闸 %d**：说明" % (i, i) for i in range(1, 9)) + "\n8. **闸 8**：重复\n"
    s = ("# 入口\n\n路由 %s\n\n[voice](references/voice.md)\n[ok](references/a.md)\n%s\n\n## 全阶段共用的九条硬闸（违反即停）\n\n%s\n\n## 下一节\n" %
         (phases, "[bad](references/missing.md)" if break_link else "", gates))
    open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8").write(s)
    open(os.path.join(ref, "voice.md"), "w", encoding="utf-8").write(" ".join(SC.REQUIRED_VOICE))
    open(os.path.join(ref, "a.md"), "w", encoding="utf-8").write("ok")
    return d


class T(unittest.TestCase):
    def test_ok(self):
        r = SC.check(_make_skill()); self.assertTrue(r["ok"], r)

    def test_dead_link_and_missing_gate(self):
        r = SC.check(_make_skill(break_gate=True, break_link=True))
        self.assertFalse(r["ok"])
        self.assertTrue(any("死链" in x for x in r["issues"]))
        self.assertTrue(any("硬闸编号" in x for x in r["issues"]))

    def test_unlinked_reference_is_warning_not_fail(self):
        d = _make_skill()
        open(os.path.join(d, "references", "extra.md"), "w", encoding="utf-8").write("x")
        r = SC.check(d)
        self.assertTrue(r["ok"])
        self.assertTrue(any("extra.md" in x for x in r["warnings"]))


if __name__ == "__main__":
    unittest.main()
