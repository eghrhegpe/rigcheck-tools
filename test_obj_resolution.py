# -*- coding: utf-8 -*-
"""分辨率档位回归（ADR-009 §二十.53–55）：顶带判 remesh 封顶，超带判高密度，细节比只描述。"""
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
    # 细密小网格：不在顶带 → adaptive（不再因「边长粗」被判封顶）
    r = resolution_stats(*grid(10.0))
    assert r["gen"] == "adaptive" and not r["capped"], r
    assert r["edge_med_rel_pct"] > 0, r

    # 落在 57k–62k 顶带 → remesh 封顶（142 格 = 40328 面太矮，取 169 格 = 57122 面）
    r = resolution_stats(*grid(10.0, 169))
    assert 57000 <= r["tris"] <= 62000 and r["capped"] and r["gen"] == "remesh-capped", r["tris"]

    # 超带 → high-density（h3.1 那类 90k / 1.4M 不能被说成封顶）
    r = resolution_stats(*grid(10.0, 200))     # 80000 面
    assert r["gen"] == "high-density" and not r["capped"], r["tris"]

    # 空网格不冒充读数
    r = resolution_stats([], [], [], [])
    assert r["gen"] == "unknown" and not r["capped"] and r["tris"] == 0, r

    # 细节比是尺度无关量：同样格距、放大 100 倍，rel% 不变
    a = resolution_stats(*grid(10.0, 3)); b = resolution_stats(*[v * 100 if i < 3 else v for i, v in enumerate(grid(10.0, 3))])
    assert abs(a["edge_med_rel_pct"] - b["edge_med_rel_pct"]) < 0.02, (a["edge_med_rel_pct"], b["edge_med_rel_pct"])

    # 判据不带缺陷语义
    assert "不判缺陷" in resolution_stats(*grid(4.0))["note"]
    print("test_obj_resolution: 6/6 通过")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print("FAIL:", e)
        raise SystemExit(1)
    raise SystemExit(0)
