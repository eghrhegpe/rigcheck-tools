# -*- coding: utf-8 -*-
"""OBJ 解析与边分类单源回归。

R44：obj_three 不再维护第二份 OBJ v/f 循环，边分类单源到 edge_diag；这里锁住两个
真实边界：负索引归一、四边形三角化后的边集合与服务端完全一致。
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.part import obj_three  # noqa: E402
from tools.viewer import suspect_render  # noqa: E402


QUAD_OBJ = """v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
f -4 -3 -2 -1
"""


def _write(tmp_path):
    p = tmp_path / "quad.obj"
    p.write_text(QUAD_OBJ, encoding="utf-8")
    return str(p)


def test_negative_indices_and_quad_edges():
    with tempfile.TemporaryDirectory() as tmp:
        _check_quad_edges(_write(Path(tmp)))


def _check_quad_edges(path):
    (xs, ys, zs), polys = obj_three.load_raw_mesh(path)
    assert len(xs) == 4
    # OBJ 负索引相对当前顶点数归一为 1-based；不能原样留下 ≤0 的索引
    assert polys[0] == [1, 2, 3, 4]

    nm, flip = obj_three.defect_edges(xs, ys, zs, polys)
    Vw, Tw = suspect_render.load_welded(path)
    ec = suspect_render.edge_classes(Tw, Vw)
    assert set(map(tuple, nm)) == set(map(tuple, ec["nm"]))
    assert set(map(tuple, flip)) == set(map(tuple, ec["flip"]))
    # 单个四边形：四条边界边，无缺陷边；三角化对角线不能被误判成翻转
    assert ec["bnd"] and not nm and not flip


if __name__ == "__main__":
    test_negative_indices_and_quad_edges()
    print("ok")
