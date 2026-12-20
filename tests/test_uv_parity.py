# -*- coding: utf-8 -*-
"""test_uv_parity.py — uv_overlap 与 glb_uv_overlap_peek 的 overlap_area 必须逐对同判。

背景：两份实现曾长期并存，uv_overlap 那版漏了 R38-F48 修复（s1 用循环变量 A/B
投影，遍历 t2 的边时退化为自投影），随机 2 万对 4.90% 假阳。修回去还不够 ——
必须有一条测试把「两版又分叉」这件事本身钉住，否则下一次复制粘贴会重演。
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.glb import glb_uv_overlap_peek as peek    # noqa: E402
from core import uv_overlap as uo  # noqa: E402  （实现已下沉 core；tools.uv.uv_overlap 是转发壳）


def _tri(*pts):
    return [c for p in pts for c in p]


def test_parity_random():
    rnd = random.Random(7)
    for _ in range(20000):
        t1 = [rnd.random() for _ in range(6)]
        t2 = [rnd.random() for _ in range(6)]
        assert bool(peek.overlap_area(t1, t2)) == bool(uo.overlap_area(t1, t2)), (t1, t2)


def test_shared_edge_is_not_overlap():
    a = _tri((0, 0), (1, 0), (0, 1))
    b = _tri((1, 0), (0, 1), (1, 1))
    assert not uo.overlap_area(a, b), "共边邻接不等于重叠（R38-F48 的假阳来源）"
    assert bool(peek.overlap_area(a, b)) == bool(uo.overlap_area(a, b))


def test_shared_vertex_is_not_overlap():
    a = _tri((0, 0), (1, 0), (0, 1))
    b = _tri((1, 0), (2, 0), (2, 1))
    assert not uo.overlap_area(a, b)
    assert bool(peek.overlap_area(a, b)) == bool(uo.overlap_area(a, b))


def test_real_overlap_is_overlap():
    a = _tri((0, 0), (1, 0), (0, 1))
    b = _tri((0.2, 0.2), (0.8, 0.2), (0.2, 0.8))
    assert uo.overlap_area(a, b) and peek.overlap_area(a, b)


def test_identical_triangles_overlap():
    a = _tri((0, 0), (1, 0), (0, 1))
    assert uo.overlap_area(a, a) and peek.overlap_area(a, a)


def test_cli_md_report_formats_and_uses_flipped_winding():
    """--md 报告：表头字面 % 必须转义，翻面列读 flipped_winding（曾写成不存在的 flipped 恒 0 且整条 % 格式化崩）。"""
    import tempfile
    td = tempfile.mkdtemp()
    md = str(Path(td) / "r.md")
    fake = dict(glb="x.glb", tris_total=10, utilization=0.5, overlap_tri_frac=0.1,
                overlap_area_frac=0.002, overlap_pairs=3, mirrored_dup_shells=1,
                flipped_winding=7, degenerate=2)
    old_probe, old_argv = uo.probe, sys.argv
    uo.probe = lambda path, max_tris=None: dict(fake)
    sys.argv = ["uv_overlap.py", "x.glb", "--md", md]
    try:
        assert uo.main() == 0
    finally:
        uo.probe, sys.argv = old_probe, old_argv
    txt = Path(md).read_text(encoding="utf-8")
    assert "重叠面%" in txt and "重叠面积%" in txt, txt
    assert "| x.glb | 10.0000 | 0.20000 | 3 | 1 | 7 | 2 | OVERLAP |" in txt, txt
