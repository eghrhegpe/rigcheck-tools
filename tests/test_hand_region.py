# -*- coding: utf-8 -*-
"""hand_region 纯函数单测：无 mathutils 可 import、版本常量与摘要口径。"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from hand import hand_region as HR  # noqa: E402


def t_constants_frozen():
    assert HR.VERSION == "MASK-v1" and HR.VERSION2 == "MASK-v2"
    assert (HR.RAD_EST, HR.TMIN, HR.RTOL) == (0.65, 0.15, 0.55)


def t_digest_is_order_independent_and_sensitive():
    d1 = HR.digest([3, 1, 2])
    assert d1 == HR.digest([1, 2, 3]), "摘要按排序后的下标序列"
    assert d1 != HR.digest([1, 2])
    assert len(d1) == 16
    assert HR.digest([]) == HR.digest([])


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))