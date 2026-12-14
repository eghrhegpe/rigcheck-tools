"""test_skirt_action_util.py — 分层 action 的 fcurve 展平（纯 Python，不碰 bpy）

钉住三件事：
1. 一个 action 的所有 slot × strip 的 fcurve 都被展平、不重不漏；
2. channelbag 为空（该 strip 没给这个 slot 打键）时跳过，不报错；
3. 两件消费脚本（blend_actions / bridge_edges）真的在用这份实现，而不是各自抄。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "skirt"))

from skirt.skirt_action_util import fcurves_of  # noqa: E402


class _Bag:
    def __init__(self, curves):
        self.fcurves = curves


class _Strip:
    def __init__(self, bags):
        self._bags = bags

    def channelbag(self, slot):
        return self._bags.get(slot)


class _Layer:
    def __init__(self, strips):
        self.strips = strips


class _Act:
    def __init__(self, layers, slots):
        self.layers = layers
        self.slots = slots


class FcurvesOfTest(unittest.TestCase):
    def test_flatten_all_slots(self):
        # 2 layers × 1 strip × 2 slots，其中 (lay1, slotB) 没打键
        a = _Act(
            layers=[_Layer([_Strip({"A": _Bag(["x1", "x2"]), "B": _Bag(["y1"])})]),
                    _Layer([_Strip({"A": _Bag(["z1"])})])],
            slots=["A", "B"],
        )
        got = fcurves_of(a)
        self.assertEqual(got, ["x1", "x2", "y1", "z1"])

    def test_empty_everything(self):
        self.assertEqual(fcurves_of(_Act(layers=[], slots=[])), [])
        self.assertEqual(fcurves_of(_Act(layers=[_Layer([])], slots=["A"])), [])

    def test_consumers_use_shared_impl(self):
        for name in ("skirt_blend_actions.py", "skirt_bridge_edges.py"):
            src = (HERE / "skirt" / name).read_text(encoding="utf-8")
            self.assertIn("from skirt_action_util import fcurves_of", src,
                          "%s 没接共享件" % name)
            self.assertNotIn("def fcurves_of", src, "%s 仍留着本地副本" % name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
