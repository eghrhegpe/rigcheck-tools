# -*- coding: utf-8 -*-
"""分辨率封顶判据回归（ADR-009 §二十.53）：只看分辨率，不看缺陷；混元全判出、tripo 全不判。"""
import sys
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from obj_three import resolution_stats


def grid(spacing_mm, n=2):
    xs, ys, zs = [], [], []
    for j in range(n + 1):
        for i in range(n + 1):
            xs.append(i * spacing_mm / 1000.0); ys.append(j * spacing_mm / 1000.0); zs.append(0.0)
    tris = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i; b = a + 1; c = a + n + 1; d = c + 1
            tris += [a, b, d, a, d, c]
    return xs, ys, zs, tris


def main():
    xs, ys, zs, tris = grid(4.0)
    r = resolution_stats(xs, ys, zs, tris)
    assert r["gen"] == "adaptive" and not r["capped"], r
    assert abs(r["edge_med_mm"] - 4.0) < 1e-6 or abs(r["edge_med_mm"] - 5.657) < 1e-6, r

    xs, ys, zs, tris = grid(10.0)
    r = resolution_stats(xs, ys, zs, tris)
    assert r["capped"] and r["gen"] == "remesh-capped", r
    assert "边长中位" in r["rule"], r

    # 面数顶：把阈值压到 1，任何网格都该按面数判出
    xs, ys, zs, tris = grid(3.0)
    r = resolution_stats(xs, ys, zs, tris, tris_cap=1)
    assert r["capped"] and "面数" in r["rule"], r

    # 空网格不判红、不冒充 adaptive
    r = resolution_stats([], [], [], [])
    assert r["gen"] == "unknown" and not r["capped"], r

    # 判据不带缺陷语义：把 note 里的口径写清楚，防止后人拿它当缺陷闸门
    r = resolution_stats(*grid(4.0))
    assert "不判缺陷" in r["note"], r
    print("test_obj_resolution: 5/5 通过")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print("FAIL:", e)
        raise SystemExit(1)
    raise SystemExit(0)
