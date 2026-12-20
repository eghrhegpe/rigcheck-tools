# -*- coding: utf-8 -*-
"""arm_profile_core 纯函数单测：OBJ 顶点读入、手臂剖面、局部极小与三段比例。"""
import math
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from core.arm import profile_core as pc


def t_load_vertices_ignores_non_vertex_lines():
    text = ("# comment\n"
            "v 0.1 0.2 0.3\n"
            "vt 0.5 0.5\n"
            "vn 0.0 1.0 0.0\n"
            "v -1 2 3.5\n"
            "f 1/1/1 2/2/1\n")
    with tempfile.NamedTemporaryFile("w", suffix=".obj", delete=False, encoding="utf-8") as fh:
        fh.write(text)
        p = fh.name
    try:
        V = pc.load_vertices(p)
        assert V == [(0.1, 0.2, 0.3), (-1.0, 2.0, 3.5)], V
    finally:
        os.unlink(p)


def t_minima_finds_two_dips_and_merges_plateau():
    rows = [{"x": i * 0.01, "radial": 0.050} for i in range(60)]
    rows[12]["radial"] = 0.040      # 深 0.010 的单点谷
    rows[30]["radial"] = 0.045      # 深 0.005 的谷
    rows[31]["radial"] = 0.045      # 相邻平台：合并成一个，保留更早/更深的
    rows[45]["radial"] = 0.049      # 深 0.001：低于 4mm 门槛，不算关节
    ms = pc.minima(rows, win=8)
    xs = [m[0] for m in ms]
    assert len(ms) == 2, ms
    assert math.isclose(xs[0], 0.12) and math.isclose(xs[1], 0.30)
    assert math.isclose(ms[0][2], 0.010) and math.isclose(ms[1][2], 0.005)


def t_minima_needs_both_sides_window():
    rows = [{"x": i * 0.01, "radial": 0.050} for i in range(10)]
    rows[5]["radial"] = 0.010
    assert pc.minima(rows, win=8) == [], "行数不足 2*win 时不判极小（避免端点伪影）"


def _synth_arm(side="R", dips=(156, 168), n_bins=30):
    """合成一条沿 +z 的手臂管：每个 bin 8 个顶点绕 (cx, 0.75) 圆周，两处收细。"""
    V = [(0.0, 0.0, 0.0), (0.0, 1.0, 0.0)]   # 身高参照 y0=0, H=1.0
    cx = 0.20
    for k in range(150, 150 + n_bins):
        r = 0.030
        if k in dips:
            r = 0.020
        z = (k + 0.5) * 0.002                 # 侧向坐标 z；bin_mm=2.0 时正好落在一个 bin 中心
        if side == "L":
            z = -z
        for j in range(8):
            a = 2 * math.pi * j / 8
            V.append((cx + r * math.cos(a), 0.75 + r * math.sin(a), z))
    return V


def t_profile_bins_radii_and_dips():
    V = _synth_arm("R", dips=(156, 168))
    rows, H, amax = pc.profile(V, side="R", bin_mm=2.0)
    assert math.isclose(H, 1.0)
    assert amax > 0.30, "手臂最外侧必须过 0.30H 才进 far 采样"
    assert len(rows) == 30, len(rows)
    by_x = {round(r["x"], 4): r["radial"] for r in rows}
    # 每个 bin 半径≈0.030；两处收细≈0.020（外接圆到最远顶点）
    normal = [r["radial"] for k, r in enumerate(rows) if (150 + k) not in (156, 168)]
    assert all(0.029 < r < 0.031 for r in normal)
    assert by_x[round((156 + 0.5) * 0.002, 4)] < 0.021
    assert by_x[round((168 + 0.5) * 0.002, 4)] < 0.021
    ms = pc.minima(rows, win=6)
    assert len(ms) == 2, ms
    assert math.isclose(ms[0][0], (156 + 0.5) * 0.002, abs_tol=1e-6)
    assert math.isclose(ms[1][0], (168 + 0.5) * 0.002, abs_tol=1e-6)


def t_profile_left_side_uses_negated_lateral():
    V = _synth_arm("L", dips=(158, 170))
    rows, _H, amax = pc.profile(V, side="L", bin_mm=2.0)
    assert amax > 0.30
    assert len(rows) == 30
    ms = pc.minima(rows, win=6)
    assert len(ms) == 2, ms


def t_profile_rejects_far_from_arm_axis_and_short_bins():
    V = [(0.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    # 53 个远端参照点（z 间距 0.01，每 bin 不足 6 点不成行）把 arm_y 钉在 0.75
    for i in range(53):
        V.append((0.2, 0.75, 0.31 + i * 0.01))
    # 偏离手臂轴 0.25H 的裙摆/躯干点 → 不计入横截面
    for j in range(8):
        V.append((0.2 + 0.01 * j, 0.50, 0.35))
    rows, _H, _amax = pc.profile(V, side="R", bin_mm=2.0)
    assert rows == [], rows
    # 轴线上但同一 bin 只有 5 个点（<6）→ 该 bin 丢弃
    V2 = [(0.0, 0.0, 0.0), (0.0, 1.0, 0.0)] + [(0.2, 0.75, 0.35)] * 5
    rows2, _H2, _amax2 = pc.profile(V2, side="R", bin_mm=2.0)
    assert rows2 == [], rows2


def t_segment_ratios_and_zero_total():
    r = pc.segment_ratios(0.10, 0.30, 0.45, 0.60)
    assert math.isclose(r["ua"], 0.20) and math.isclose(r["fa"], 0.15) and math.isclose(r["hd"], 0.15)
    assert math.isclose(r["tot"], 0.50)
    assert math.isclose(r["frac"][0], 0.40) and math.isclose(r["frac"][1], 0.30)
    assert math.isclose(r["dev_pct"][0], (0.40 / 0.401 - 1) * 100)
    assert r["medical"] == (0.401, 0.348, 0.247)
    z = pc.segment_ratios(0.0, 0.0, 0.0, 0.0)
    assert z["frac"] == (0.0, 0.0, 0.0) and z["dev_pct"] == (0.0, 0.0, 0.0)


def t_scripts_use_shared_core():
    root = HERE
    with open(os.path.join(root, "scripts/arm_profile_obj.py"), encoding="utf-8") as _fh:
        src = _fh.read()
    assert "from core.arm import profile_core as PC" in src
    assert "def profile(" not in src and "def minima(" not in src and "def load(" not in src
    assert "PC.load_vertices(" in src and "PC.profile(" in src and "PC.minima(" in src
    assert "PC.segment_ratios(" in src


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))