# AI生成
"""M-01…M-04：part_measure 的尺寸读数必须是可复算的几何事实

只测「量得对不对」，不测「量出来是什么语义」——测量值本身没有名分。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))

import part_measure as MM  # noqa: E402


def box(x0, x1, y0, y1, z0=0.0, z1=0.02, base=0):
    """闭合长方体，返回 (verts, faces)，面索引 1-based（与 OBJ 一致）。"""
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    f = [(1, 2, 3, 4), (5, 8, 7, 6), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 8, 4), (4, 8, 5, 1)]
    if base:
        v = [(x + base[0], y + base[1], z + base[2]) for x, y, z in v]
    return v, f


def column(x0, x1, ys, z0=0.0, z1=0.1):
    """四壁立柱：每个 y 层 4 个点、层间 4 个墙面；顶点共享（可测网格连通）。"""
    verts, faces = [], []
    for y in ys:
        verts += [(x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)]
    for lv in range(len(ys) - 1):
        b = lv * 4
        for k in range(4):
            k2 = (k + 1) % 4
            faces.append((b + k, b + k2, b + 4 + k2, b + 4 + k))
    return verts, faces


def merge(*parts):
    verts, faces, off = [], [], 0
    for v, f in parts:
        verts += v
        faces += [tuple(i + off for i in face) for face in f]
        off += len(v)
    return verts, faces


def test_m01_hull_square():
    """M-01 凸包周长/面积：1m 正方形 → 周长 4.0、面积 1.0（点=米，乘 1000 后为 mm）。"""
    h = MM._hull([(0, 0), (1, 0), (1, 1), (0, 1), (0.5, 0.5)])
    per, area = MM._hull_perim_area(h)
    assert abs(per - 4.0) < 1e-9
    assert abs(area - 1.0) < 1e-9


def test_m02_slice_profile_box_constant():
    """M-02 切面：直方体各层周长恒为 4.0m 级（2*(w+d)），不因网格粗而散成多块。"""
    v, f = box(0, 0.5, 0, 1, 0, 0.02)
    rows = MM.slice_profile(v, f, up_i=1, step_mm=5.0)
    solid = [r for r in rows if r.get("perimeter_mm") and r["points"] > 0]
    assert solid, "应至少切出一层"
    got = [r["perimeter_mm"] for r in solid]
    assert abs(min(got) - 1040.0) < 1.0   # 2*(500+20)mm 矩形周长
    assert abs(max(got) - 1040.0) < 1.0


def test_m03_below_components_two_feet():
    """M-03 下层连通块：两只分离的脚 → 2 块；合并到同一网格 → 1 块。"""
    v, f = merge(box(0, 0.1, 0, 0.3), box(0.4, 0.5, 0, 0.3))
    groups = MM._below_components(f, [p[1] for p in v], 0.25, min_verts=1)
    assert len(groups) == 2
    v1, f1 = box(0, 1, 0, 0.3, base=(0, 0, 0))
    assert len(MM._below_components(f1, [p[1] for p in v1], 0.25, min_verts=1)) == 1


def test_m04_leg_merge_height_is_grid_fact():
    """M-04 两腿合流高度 = 两脚块在网格上第一次连通的高度（不是关节位置）。

    两柱 y∈[0,1.2]，桥面只在 y=1.2 出现 → 合流高度必须是 1.2m（±2cm 内，二分 20 轮）。
    """
    ys = [round(0.02 * i, 2) for i in range(61)]      # 0…1.2，2cm 一层（够密才能被 2% 基线切到）
    va, fa = column(0, 0.1, ys)
    vb, fb = column(0.4, 0.5, ys)
    na = len(va)
    v, f = merge((va, fa), (vb, fb))
    a_top, b_top = na - 4, 2 * na - 4                  # 各自顶环起始索引
    f = f + [(a_top + 0, a_top + 1, b_top + 1, b_top + 0),
             (a_top + 2, a_top + 3, b_top + 3, b_top + 2)]
    upv = [p[1] for p in v]
    h, sizes = MM.leg_merge_height(f, upv, min(upv), max(upv), min_verts=1)
    assert h is not None
    assert abs(h - 1200.0) < 20.0
    assert len(sizes) == 2

def test_m05_cross_section_real_plane():
    """M-05 单层真实截面：直方体 10mm 处周长 1040mm；高过盒顶（1m 盒取 1100mm） → None（不插值补造）。"""
    v, f = box(0, 0.5, 0, 1, 0, 0.02)
    cs = MM.cross_section(v, f, up_i=1, height_mm=10.0)
    assert cs is not None and abs(cs["perimeter_mm"] - 1040.0) < 1.0
    assert MM.cross_section(v, f, up_i=1, height_mm=1100.0) is None
