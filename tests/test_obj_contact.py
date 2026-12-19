# -*- coding: utf-8 -*-
"""contact_stats 回归：跨件接触计数（ADR-009 §二十.46）。

锁三件真实边界：
1. 两块平行片相距 1mm，9 对顶点重合 → 记 9 对、落 "8+"；
2. 相距 5mm → 0 对；
3. 同一连通块内部近邻 → 不计。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.part import obj_three  # noqa: E402


def plate(z, n=3):
    xs, ys, zs = [], [], []
    for j in range(n):
        for i in range(n):
            xs.append(i * 0.01); ys.append(j * 0.01); zs.append(z)
    return xs, ys, zs


def main():
    a = plate(0.0); b = plate(0.001)
    xs, ys, zs = a[0] + b[0], a[1] + b[1], a[2] + b[2]
    comp = [0] * 9 + [1] * 9
    st = obj_three.contact_stats(xs, ys, zs, comp, radius_mm=1.5)
    assert st["shells"] == 2, st
    assert st["pairs"] == 1, st
    assert st["pair_vert_pairs"]["8+"] == 1, st
    assert st["max_pairs_one_pair"] == 9, st
    assert len(st["top"]) == 1 and st["top"][0]["verts"] == 9, st

    a = plate(0.0); b = plate(0.005)
    xs, ys, zs = a[0] + b[0], a[1] + b[1], a[2] + b[2]
    st = obj_three.contact_stats(xs, ys, zs, [0] * 9 + [1] * 9, radius_mm=1.5)
    assert st["pairs"] == 0, st

    a = plate(0.0)
    st = obj_three.contact_stats(a[0], a[1], a[2], [0] * 9, radius_mm=1.5)
    assert st["pairs"] == 0, st

    # 单点接触落 "1"
    xs, ys, zs = [0, 0.01, 0.02, 0.0], [0, 0.01, 0.02, 0.0], [0, 0, 0, 0.0005]
    st = obj_three.contact_stats(xs, ys, zs, [0, 0, 0, 1], radius_mm=1.5)
    assert st["pair_vert_pairs"]["1"] == 1, st
    print("test_obj_contact: 4/4 通过")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print("FAIL:", e)
        raise SystemExit(1)
    raise SystemExit(0)
