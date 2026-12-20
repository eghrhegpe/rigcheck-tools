# -*- coding: utf-8 -*-
"""test_skin_classify.py — body_skin_classify 的纯函数判据（不需要 bpy）。"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.body import body_skin_classify as sk  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

FAIL = []


def check(name, cond, msg=""):
    if cond:
        print("PASS %s" % name)
    else:
        FAIL.append(name)
        print("FAIL %s %s" % (name, msg))


def test_is_skin():
    check("is_skin 皮肤色", sk.is_skin((0.86, 0.70, 0.62)))
    check("is_skin 灰布拒", not sk.is_skin((0.45, 0.45, 0.46)))
    check("is_skin 深蓝拒", not sk.is_skin((0.08, 0.10, 0.30)))
    check("is_skin 白布拒", not sk.is_skin((0.95, 0.95, 0.95)))


def test_cluster():
    a = [(0, 0, 0), (0.001, 0, 0), (0.002, 0, 0)]
    b = [(0.20, 0, 0)]
    res = sk.cluster(a + b, cell=0.006)
    sizes = sorted(len(r) for r in res)
    check("cluster 近点并块", sizes == [1, 3], sizes)
    near = sk.cluster([(0, 0, 0), (0.007, 0, 0)], cell=0.006)
    check("cluster 邻格也并", len(near) == 1, [len(r) for r in near])
    far = sk.cluster([(0, 0, 0), (0.05, 0, 0)], cell=0.006)
    check("cluster 远点分块", len(far) == 2)


def _tube(n=400, r=0.012, L=0.12, waist=None):
    rng = np.random.default_rng(7)
    t = rng.uniform(0, L, n)
    ang = rng.uniform(0, 2 * np.pi, n)
    rr = np.full(n, r)
    if waist is not None:
        tt, rw = waist
        m = np.abs(t - tt) < 0.010
        rr[m] = rw
    P = np.stack([rr * np.cos(ang), rr * np.sin(ang), t], 1)
    return P


def test_strip_axis():
    P = _tube()
    c, axis, p0, p1 = sk.strip_axis(P)
    check("strip_axis 主轴≈z", abs(abs(axis[2]) - 1) < 0.05, axis)
    check("strip_axis 两端≈管长", abs(np.linalg.norm(p1 - p0) - 0.12) < 0.02, np.linalg.norm(p1 - p0))


def test_wrist_t():
    P = _tube(waist=(0.09, 0.005))
    axis, p0 = np.array([0.0, 0.0, 1.0]), np.array([0.0, 0.0, 0.0])
    tw = sk.wrist_t(P, axis, p0)
    check("wrist_t 找到细腰", tw is not None and 0.6 < tw < 0.9, tw)
    flat = _tube()
    check("wrist_t 等粗管给 None", sk.wrist_t(flat, axis, p0) is None)


def test_arm_strips():
    arm = [(0.06 + 0.01 * np.cos(i), 0.10, 0.72 + 0.001 * i) for i in range(150)]
    arm = np.array(arm)
    far = np.array([[0.30, 0.10, 0.95]] * 150)   # 高度带外
    low = np.array([[0.0, 0.0, 0.10]] * 150)
    got = sk.arm_strips(np.vstack([arm, far, low]))
    check("arm_strips 只留高度带内的块", len(got) == 1, [len(g) for g in got])


if __name__ == "__main__":
    test_is_skin()
    test_cluster()
    test_strip_axis()
    test_wrist_t()
    test_arm_strips()
    print("FAILED %d" % len(FAIL))
    raise SystemExit(emit_rc(1 if FAIL else 0))
