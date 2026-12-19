# -*- coding: utf-8 -*-
"""分辨率档位回归（ADR-009 §二十.53–55）：顶带判 remesh 封顶，超带判高密度，细节比只描述。"""
import sys
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from tools.part.obj_three import resolution_stats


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


def scaled(g, k):
    """逐元素缩放坐标（前三元），tris 原样。"""
    return ([x * k for x in g[0]], [y * k for y in g[1]], [z * k for z in g[2]], g[3])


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
    # 注意：坐标是 list，得逐元素乘（`list * 100` 只是把列表重复 100 次，原版这行是空转）
    a = resolution_stats(*grid(10.0, 3)); b = resolution_stats(*scaled(grid(10.0, 3), 100.0))
    assert abs(a["edge_med_rel_pct"] - b["edge_med_rel_pct"]) < 0.02, (a["edge_med_rel_pct"], b["edge_med_rel_pct"])

    # 尺度带（ADR §二十.57）：1m 正常、100m 判单位错、贴片件判过小；出带要顶到 rule 最前
    assert resolution_stats(*grid(1000.0))["scale"] == "ok"   # 1m 网格
    big = resolution_stats(*scaled(grid(1000.0), 100.0))
    assert big["scale"] == "unit-suspect", big["bbox_mm"]
    assert big["rule"].startswith("尺度"), big["rule"]
    small = resolution_stats(*scaled(grid(1000.0), 0.1))
    assert small["scale"] == "tiny", small["bbox_mm"]

    # 现状快照：库内那件 100× 的小春高精度 glb 必须被判出，正常件不被误判
    import os
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "rigcheck-assets", "千恋万花-鞍马小春")
    bad = os.path.join(root, "制服", "生成源（tripo3d-高精度h3.1）", "参考件", "鞍马小春-制服-全身-h31-原件-v1.glb")
    if os.path.exists(bad):
        from tools.part.obj_three import load_raw_mesh
        (xs, ys, zs), polys = load_raw_mesh(bad)   # faces 是 1-based，转 0-based 再喂
        tris = []
        for p in polys:
            for k in range(1, len(p) - 1):
                tris += [p[0] - 1, p[k] - 1, p[k + 1] - 1]
        r = resolution_stats(xs, ys, zs, tris)
        assert r["scale"] == "unit-suspect" and r["bbox_mm"] > 50000, r
    good = os.path.join(root, "制服", "生成源（tripo3d-p2）", "智能网格")
    for f in sorted(os.listdir(good)) if os.path.isdir(good) else []:
        if f.endswith(".obj"):
            from tools.part.obj_three import load_raw_mesh
            (xs, ys, zs), polys = load_raw_mesh(os.path.join(good, f))
            tris = []
            for p in polys:
                for k in range(1, len(p) - 1):
                    tris += [p[0] - 1, p[k] - 1, p[k + 1] - 1]
            assert resolution_stats(xs, ys, zs, tris)["scale"] == "ok", f
            break

    # 判据不带缺陷语义
    assert "不判缺陷" in resolution_stats(*grid(4.0))["note"]
    print("test_obj_resolution: 9/9 通过")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print("FAIL:", e)
        raise SystemExit(1)
    raise SystemExit(0)
