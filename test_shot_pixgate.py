# -*- coding: utf-8 -*-
"""test_shot_pixgate.py — 硬门禁（排除 AA 的逐像素差异）的正反例

为什么单独一个文件：这道门禁的作用是**抓 SSIM 抓不到的孤立内容变化**，
所以它必须同时满足两件事——真 AA 不许报红（否则退役证据永远通不过），
真变化不许放过（否则它就只是个装饰）。四条测试各钉一头。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_ssim as SS  # noqa: E402


def _img(seed=0):
    rng = np.random.default_rng(seed)
    a = np.full((64, 64, 3), 0.7, np.float32)
    a[20:44, 20:44] = 0.3                      # 一个「主体」方块
    a += (rng.random((64, 64, 1)) * 0.004).astype(np.float32)
    return a


def test_identical_is_pass():
    a = _img()
    r = SS.strict_diff(a, a.copy())
    assert r["gate"] == "pass" and r["hard_px"] == 0, r


def test_two_px_shift_is_fail():
    a = _img()
    r = SS.strict_diff(a, np.roll(a, 2, axis=1))
    assert r["gate"] == "fail" and r["hard_px"] > 50, r


def test_local_block_recolor_is_fail():
    a = _img()
    b = a.copy()
    b[34:40, 34:40, 0] = 0.95                  # 6×6 一块换色（不是边缘）
    r = SS.strict_diff(a, b)
    assert r["gate"] == "fail", r
    x, y = r["first_hard_xy"]
    assert 30 <= x <= 44 and 30 <= y <= 44, (x, y)


def test_flat_region_small_change_is_fail():
    """平坦区 10/255 的位移是内容变化，不是 AA —— 必须报红（tol=8/255）。"""
    a = _img()
    b = a.copy()
    b[5:12, 5:12] += 10 / 255.0
    r = SS.strict_diff(a, b)
    assert r["gate"] == "fail", r


def test_shift_one_px_is_caught_deterministically():
    """1px 平移：逐像素判据可能一个 hard 都剩不下，平移搜索必须抓到。"""
    a = _img()
    for k in (1, 2, 3):
        r = SS.best_shift(a, np.roll(a, k, axis=1), r=3)
        assert r["gate"] == "fail", (k, r)
        assert abs(r["shift"][0]) == k and r["shift"][1] == 0, (k, r)


def test_no_shift_on_identical():
    a = _img()
    r = SS.best_shift(a, a.copy(), r=3)
    assert r["shift"] == [0, 0] and r["gate"] == "pass", r


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    fail = []
    for t in tests:
        try:
            t()
        except AssertionError as e:
            fail.append("%s → %s" % (t.__name__, e))
    print("%d/%d 通过" % (len(tests) - len(fail), len(tests)))
    for f in fail:
        print("  × " + f)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
