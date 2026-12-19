# -*- coding: utf-8 -*-
"""bone_views 纯函数单测：链前缀、三视图基、权重色（不需要 bpy）。"""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from bone import bone_views as bv


def t_prefix():
    assert bv.chain_prefix("DEF-f3.03.R") == "DEF-f3"
    assert bv.chain_prefix("DEF-thumb.02.L") == "DEF-thumb"
    assert bv.chain_prefix("DEF-hand.R") == "DEF-hand"


def t_frame_orthonormal():
    n, t, a = bv.frame(np.array([1.0, 0, 0]), np.array([0, 0, 1.0]))
    for v in (n, t, a):
        assert abs(np.linalg.norm(v) - 1.0) < 1e-9
    assert abs(np.dot(n, t)) < 1e-9 and abs(np.dot(n, a)) < 1e-9 and abs(np.dot(t, a)) < 1e-9


def t_frame_normal_projected():
    """法线若与轴不垂直，要先投影掉轴向分量（否则三视图不是正交的）。"""
    n, t, a = bv.frame(np.array([0, 1.0, 0]), np.array([0, 0.6, 0.8]))
    assert abs(np.dot(n, a)) < 1e-9


def t_parallel_normal_fallback():
    """法线与骨轴平行时不许退化成零切向量（2026-12-19 修）。"""
    a = np.array([0.0, 0.0, 1.0])
    n, t, ax = bv.frame(a, a.copy())
    for v in (n, t, ax):
        assert abs(np.linalg.norm(v) - 1.0) < 1e-9
    assert abs(np.dot(n, ax)) < 1e-9 and abs(np.dot(t, ax)) < 1e-9 and abs(np.dot(n, t)) < 1e-9


def t_chain_members_same_side():
    """同名指链左右必须分开选（2026-12-19 修：旧版 startswith(pre+'.') 会把 .L/.R 混在一起）。"""
    class _B:
        def __init__(self, name):
            self.name = name

    class _A:
        def __init__(self, names):
            self.data = type("D", (), {"bones": [_B(x) for x in names]})()

    arm = _A(["DEF-f3.01.L", "DEF-f3.02.L", "DEF-f3.01.R", "DEF-f3.02.R",
              "DEF-hand.L", "DEF-hand.R", "DEF-thumb.01.L", "DEF-thumb.01.R"])
    assert [b.name for b in bv.chain_members(arm, "DEF-f3.01.L")] == ["DEF-f3.01.L", "DEF-f3.02.L"]
    assert [b.name for b in bv.chain_members(arm, "DEF-f3.02.R")] == ["DEF-f3.01.R", "DEF-f3.02.R"]
    assert [b.name for b in bv.chain_members(arm, "DEF-hand.R")] == ["DEF-hand.R"]
    assert bv.same_side("DEF-x.L.001", "L") and not bv.same_side("DEF-x.R", "L")


def t_heat_neutral_and_red():
    assert tuple(round(x, 2) for x in bv.heat_rgba(0.0)) == (0.86, 0.86, 0.86, 1.0)
    r = bv.heat_rgba(1.0)
    assert r[0] > 0.9 and r[1] < 0.35 and r[2] < 0.1


def t_heat_monotonic():
    """灰→青段红分量会先降（设计如此），所以只对 0.5 以上要求红单调升、绿单调降。"""
    ws = [bv.heat_rgba(w) for w in (0.5, 0.75, 1.0)]
    assert all(a[0] < b[0] for a, b in zip(ws, ws[1:])), "红分量应单调升"
    assert all(a[1] >= b[1] for a, b in zip(ws, ws[1:])), "绿分量应单调降"
    assert bv.heat_rgba(0.2)[0] <= bv.heat_rgba(0.0)[0], "灰→青段红分量不升"


def t_srgb_lin():
    assert abs(bv.srgb_lin(0.0)) < 1e-9
    assert abs(bv.srgb_lin(1.0) - 1.0) < 1e-9
    assert abs(bv.srgb_lin(0.5) - 0.2140) < 1e-3, "0.5 应在 0.214 附近（线性化）"
    assert bv.srgb_lin(0.3) < 0.3, "线性值必须比 sRGB 值小（否则画面发白）"


def t_palette_distinct():
    cs = [bv.palette_rgba(i)[:3] for i in range(24)]
    for i in range(11):
        assert sum(abs(a - b) for a, b in zip(cs[i], cs[i + 1])) > 0.5, "相邻索引要拉得开"
    assert sum(cs[13]) < sum(cs[1]) - 0.3, "第二轮起要压暗，别与同名色混淆"


def t_seg_rgba_bounds():
    assert bv.seg_rgba(0) != bv.seg_rgba(1) != bv.seg_rgba(2)
    assert bv.seg_rgba(3) == (0.86, 0.86, 0.86, 1.0), "越界回落中性灰"
    assert bv.seg_rgba(-1) == (0.86, 0.86, 0.86, 1.0)


def t_dist_to_seg():
    P = np.array([[0.0, 0, 0], [0.5, 0, 0], [1.0, 0, 0], [0.5, 0.2, 0], [1.5, 0, 0]])
    d = bv.dist_to_seg(P, (0, 0, 0), (1, 0, 0))
    assert abs(d[0]) < 1e-9 and abs(d[1]) < 1e-9 and abs(d[2]) < 1e-9
    assert abs(d[3] - 0.2) < 1e-9, "垂距应精确"
    assert abs(d[4] - 0.5) < 1e-9, "超端点要按端点算（不是投影到延长线）"
from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep(globals())
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
