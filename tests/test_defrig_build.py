# -*- coding: utf-8 -*-
"""test_defrig_build.py — 手臂重建的口径钉子（docs/1003 §十六之二）

纯函数，不开 Blender。钉三件事：
  1. 拉普拉斯收缩把管状壳往中轴收，但不会把两端缩没；
  2. 折线切点按**弧长**走，长度和与给的一致；超尾沿最后方向延长；
  3. 重采样点数固定，且沿主轴有序。
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bind import bind_defrig_build as d  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def _tube(n=8, r=0.05, length=0.4):
    """一圈一圈的正方形管，轴沿 +z。"""
    pts, edges = [], []
    for i in range(n):
        z = length * i / (n - 1)
        for dx, dy in ((r, 0), (0, r), (-r, 0), (0, -r)):
            pts.append([dx, dy, z])
    for i in range(n - 1):
        for k in range(4):
            a = i * 4 + k
            b = i * 4 + (k + 1) % 4
            edges.append((a, b))
            edges.append((a, a + 4))
    return np.array(pts), edges


def test_contract_pulls_to_axis():
    pts, edges = _tube()
    V = d.contract(pts, edges, iters=20)
    assert np.abs(V[:, 0]).max() < 0.01, "收缩后 x 应贴到中轴"
    assert np.abs(V[:, 1]).max() < 0.01


def test_resample_restores_length():
    """收缩会把两端一起缩；resample 用原始点云的两端把它推回去。"""
    pts, edges = _tube()
    V = d.contract(pts, edges, iters=20)
    shrunk = V[:, 2].max() - V[:, 2].min()
    R = d.resample(V, k=12, orig=pts)
    grown = R[:, 2].max() - R[:, 2].min()
    assert shrunk < 0.30, "收缩确实会缩短，%.3f" % shrunk
    assert grown > 0.35, "推回后应恢复接近原始长度，%.3f" % grown


def test_walk_path_cumulative_lengths():
    path = np.array([[0, 0, 0], [0, 0, 0.1], [0, 0.1, 0.1]], dtype=float)
    j = d.walk_path(path, [0.05, 0.05, 0.05, 0.05])
    lens = [np.linalg.norm(j[i + 1] - j[i]) for i in range(len(j) - 1)]
    assert np.allclose(lens, [0.05] * 4, atol=2e-3)


def test_walk_past_end_extends():
    path = np.array([[0, 0, 0], [0, 0, 0.1]], dtype=float)
    j = d.walk_path(path, [0.05, 0.10])
    assert j[-1][2] > 0.14, "超出末端要沿最后一段方向延长"


def test_resample_count_and_order():
    pts, edges = _tube()
    V = d.contract(pts, edges, iters=10)
    R = d.resample(V, k=12, orig=pts)
    assert len(R) == 12
    z = np.diff(R[:, 2])
    assert np.all(z > -1e-6) or np.all(z < 1e-6), "沿主轴单调（SVD 主轴正负不定）"
from infrastructure.ci import testkit  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep_or_raise(globals(), "bind_defrig_build", utf8=False)
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
