# -*- coding: utf-8 -*-
"""test_core_quantile.py — core.metrics 快速分位数与 numpy.quantile(linear) 同口径钉住。

背景：pose_sweep 在莲 103 件 × 多姿态下每轮 5280 次 np.quantile（profile 1.9s，主要花在
numpy 的参数校验/包装开销而不是计算）。`core.metrics.quantile` 用 partition 做 linear 插值，
必须与 np.quantile 默认口径在空/单点/重复值/大数组上一致，否则 p99.9 门禁会漂。
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import metrics as M  # noqa: E402


def test_matches_numpy_linear():
    rng = np.random.default_rng(20261217)
    for n in (1, 2, 3, 4, 5, 8, 16, 37, 99, 250):
        for q in (0.0, 0.5, 0.9, 0.999, 1.0):
            a = rng.uniform(0.5, 3.0, size=n)
            got = M.quantile(a, q)
            exp = float(np.quantile(a, q))
            assert abs(got - exp) <= 1e-12, (n, q, got, exp)
            # 重复值/整数输入
            b = rng.integers(0, 3, size=n)
            got = M.quantile(b, q)
            exp = float(np.quantile(b, q))
            assert abs(got - exp) <= 1e-12, (n, q, got, exp)


def test_list_and_2d_and_roundtrip():
    assert abs(M.quantile([1.0, 2.0, 3.0, 4.0], 0.999) - float(np.quantile([1.0, 2.0, 3.0, 4.0], 0.999))) < 1e-12
    a = np.arange(12.0).reshape(3, 4)
    assert abs(M.quantile(a, 0.5) - float(np.quantile(a, 0.5))) < 1e-12
    # 不修改调用方数组
    b = np.array([3.0, 1.0, 2.0])
    M.quantile(b, 0.5)
    assert b.tolist() == [3.0, 1.0, 2.0]


def main():
    test_matches_numpy_linear()
    test_list_and_2d_and_roundtrip()
    print("core_quantile 判据全过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
