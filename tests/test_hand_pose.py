# -*- coding: utf-8 -*-
"""hand_pose 纯函数单测：curl 参数解析（不需要 bpy）。"""
import os, sys
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from hand import hand_pose as hp


def t_default():
    assert hp.parse_curl("") == [20.0, 20.0, 20.0]
    assert hp.parse_curl(None) == [20.0, 20.0, 20.0]


def t_three():
    assert hp.parse_curl("30,45,40") == [30.0, 45.0, 40.0]


def t_pad_and_trim():
    assert hp.parse_curl("10") == [10.0, 0.0, 0.0], "缺的段要补 0（不是补默认值）"
    assert hp.parse_curl("10,20,30,40") == [10.0, 20.0, 30.0], "多出来的段忽略"


def t_negative():
    assert hp.parse_curl("-12,-10,-8") == [-12.0, -10.0, -8.0], "负角＝过伸（张开）"


def t_rest_co_applies_world_matrix():
    import numpy as np
    from types import SimpleNamespace

    class _Mat:
        def __matmul__(self, v):
            return np.array([v[0] + 2.0, v[1] + 3.0, v[2] + 4.0])

    ob = SimpleNamespace(
        matrix_world=_Mat(),
        data=SimpleNamespace(vertices=[SimpleNamespace(co=np.array([1.0, 0.0, 0.0])),
                                       SimpleNamespace(co=np.array([0.0, 1.0, 0.0]))]),
    )
    V = hp.rest_co(ob)
    assert np.allclose(V, [[3, 3, 4], [2, 4, 4]])


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep(globals())
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
