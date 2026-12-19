"""边级导出与服务端边级图同口径：obj_three.defect_edges 与 suspect_render.edge_classes 计数必须一致。

为什么锁：前端「缺陷边」模式完全依赖 three.json 的 defect_edges；若两份焊接/分类口径漂移，
3D 里看到的线会和服务端四图对不上，又回到「两套说法」。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.part import obj_three  # noqa: E402
from tools.viewer import suspect_render  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OBJ = os.path.join(ROOT, "rigcheck-assets", "千恋万花-鞍马小春", "甜品店服",
                   "生成源（tripo3d-p2）", "智能网格", "全身-局部重试", "全身-v1-局部重试-v3.obj")


def test_counts_match_suspect_render():
    if not os.path.isfile(OBJ):
        print("skip: 夹具不在"); return
    (xs, ys, zs), polys = obj_three.load_raw_mesh(OBJ)
    nm, flip = obj_three.defect_edges(xs, ys, zs, polys)
    Vw, Tw = suspect_render.load_welded(OBJ)
    ec = suspect_render.edge_classes(Tw, Vw)
    assert len(nm) == len(ec["nm"]), (len(nm), len(ec["nm"]))
    assert len(flip) == len(ec["flip"]), (len(flip), len(ec["flip"]))
    assert all(isinstance(e[0], int) and 0 <= e[0] < len(xs) for e in nm[:5])


if __name__ == "__main__":
    test_counts_match_suspect_render()
    print("ok")
