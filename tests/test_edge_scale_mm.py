# -*- coding: utf-8 -*-
"""边长尺度中位数单一实现：si_cluster / si_split 共用 core.geom.edge_scale_mm。"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.geom import edge_scale_mm  # noqa: E402


def test_square_median_mean_and_dedupe():
    verts = [(0, 0, 0), (3, 0, 0), (3, 4, 0), (0, 4, 0)]
    med, mean = edge_scale_mm(verts, [[1, 2, 3, 4]])
    assert med == 4000.0 and mean == 3500.0, (med, mean)
    # 同一面重复输入：无向边去重后结果不变
    med2, mean2 = edge_scale_mm(verts, [[1, 2, 3, 4], [1, 2, 3, 4]])
    assert (med2, mean2) == (med, mean), (med2, mean2)


def test_invalid_vertices_and_empty():
    verts = [(0, 0, 0), (0, 2, 0)]
    # 0 / 越界顶点号都跳过；有效边只有 1→2（2mm）
    med, mean = edge_scale_mm(verts, [[0, 1, 2, 99]])
    assert med == 2000.0 and mean == 2000.0, (med, mean)
    assert edge_scale_mm(verts, []) == (None, None)
    assert edge_scale_mm(verts, [[0, 99]]) == (None, None)


def test_scripts_use_shared_impl():
    from si import si_split
    from si import si_cluster
    assert si_split._edge_scale_mm is edge_scale_mm
    assert si_cluster._edge_scale_mm(verts=[(0, 0, 0), (0, 5, 0)], faces=[[1, 2]]) == 5000.0


CASES = [("中位/均值与去重", test_square_median_mean_and_dedupe),
         ("坏顶点与空面", test_invalid_vertices_and_empty),
         ("两脚本同一实现", test_scripts_use_shared_impl)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("edge_scale_mm 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
