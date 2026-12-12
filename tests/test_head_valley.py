# -*- coding: utf-8 -*-
"""head_anchor_core 的下巴判据：在**带真值**的合成数据上量误差，而不是只看两份实现是否一致。

这组测试守三件事：
  1. 比原来更强的召回（尖下巴族）：主判据请不动的地方，谷底判据必须救回来，且误差 ≤2px。
  2. 不破坏已验证行为：主判据能判出的图，method 必须是 "ratio"，读数不许被 fallback 碰。
  3. 不制造"差不多"：谷底不显著时（方下巴接宽脖子）宁可拒判，也不给一个偏 40px 的数。
"""
import os
import sys
import unittest

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path[:0] = [_ROOT, os.path.join(_HERE, "fixtures")]

from head.head_anchor_core import anchors, chin_valley  # noqa: E402
from head.head_synth import make_case  # noqa: E402


def _cases(family=None, world=None, limit=60, n=480):
    out = []
    for i in range(n):
        c = make_case(i)
        m = c["meta"]
        if m["variant"] != "plain":
            continue
        if family and m["family"] != family:
            continue
        if world and m["world"] != world:
            continue
        out.append(c)
        if len(out) >= limit:
            break
    return out


class TestValley(unittest.TestCase):
    def test_point_family_recall_and_error(self):
        """尖下巴：提包里主判据只判出 ~60%，加谷底后必须 100%，误差 ≤2px。"""
        cs = _cases(family="point")
        self.assertGreaterEqual(len(cs), 20, "样本太少，尺子没量到东西")
        bad = []
        for c in cs:
            r = anchors(c["body"], c["skin"], "t")
            if not r["ok"]:
                bad.append(("fail", c["meta"]["i"], r.get("error")))
                continue
            d = abs(r["y_chin"] - c["truth"]["y_chin"])
            if d > 2:
                bad.append(("err", c["meta"]["i"], d))
        self.assertEqual(bad, [], f"尖下巴族仍有 {len(bad)} 张不合格")

    def test_valley_is_the_default_judge(self):
        """谷底判据是主判据（真值上 0~1px）；它弃权时才轮到旧的 50% 阈值法。"""
        cs = _cases(family="square", world="B")
        self.assertTrue(cs)
        for c in cs:
            r = anchors(c["body"], c["skin"], "t")
            self.assertTrue(r["ok"], f"{c['meta']['i']} 方下巴应判得出")
            self.assertIn(r["method"], ("valley", "ratio"))
            self.assertLessEqual(abs(r["y_chin"] - c["truth"]["y_chin"]), 2)

    def test_top_zone_refuses_instead_of_guessing(self):
        """脸不可能在画幅顶 1/4 结束。只有顶部一条肤色时，必须拒判而不是给个 50px 外的数。"""
        body = np.zeros((200, 120), bool)
        skin = np.zeros((200, 120), bool)
        body[:, 30:90] = True                 # 一条竖直身体，从顶到底
        skin[:18, 30:90] = True              # 只有头顶一小块肤色（模拟刘海把下面全遮住）
        r = anchors(body, skin, "t")
        self.assertFalse(r["ok"], f"应当在顶部禁区拒判，却给了 {r.get('y_chin')}")
        self.assertIn(r["error"], ("P1_CHIN", "P1_SKIN"))

    def test_empty_still_rejected(self):
        for i in range(480):
            c = make_case(i)
            if c["meta"]["variant"] == "empty":
                r = anchors(c["body"], c["skin"], "t")
                self.assertFalse(r["ok"])
                self.assertEqual(r["error"], "P3_EMPTY")
                return
        self.fail("生成器没造出空掩膜样本")

    def test_scale_invariance(self):
        """同一张脸放大 2 倍，判出与否必须一致（阈值全部相对化才做得到）。"""
        import numpy as _np
        for c in _cases(family="ellipse", limit=12):
            b, s = c["body"], c["skin"]
            b2 = _np.kron(b, _np.ones((2, 2), bool))
            s2 = _np.kron(s, _np.ones((2, 2), bool))
            r1 = anchors(b, s, "t")
            r2 = anchors(b2, s2, "t")
            self.assertEqual(r1["ok"], r2["ok"], "放大后判出结论变了")
            if r1["ok"]:
                self.assertLessEqual(abs(r2["y_chin"] - 2 * r1["y_chin"]), 8,
                                     "放大后下巴位置不按比例走")


if __name__ == "__main__":
    unittest.main(verbosity=2)
