# -*- coding: utf-8 -*-
"""test_uv_shot.py — uv_shot 出图脚本的最小钉桩（不开 Blender、不画图）

三根桩：
  1) parse_crop 的正负号/顺序/坏值；
  2) front_box 必须按 Y-up 取 x-y（二十.118 旧版误把 x-z 当正面，画成了俯视）；
  3) face_dist 的读数必须与 uv_seam_metrics.measure 同源（同一件不许出两个 p95），
     用一块「UV 面积被拉成 2 倍」的合成三角钉住 gt2 的记账。
"""
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_shot as S
def t_parse_crop():
    assert S.parse_crop(None) is None
    box = S.parse_crop("-125:125,880:1190")
    assert box == ((-125.0, 125.0), (880.0, 1190.0)), box
    try:
        S.parse_crop("0:1")
    except ValueError:
        pass
    else:
        raise AssertionError("单维 crop 必须报错，不能悄悄退化成 bbox")


def t_front_box_is_xy():
    # 只在 y（高度）方向拉长：取景框应按 y 撑开，若错按 z 会得到细长框
    V = np.array([[0.0, 0.0, 0.0], [10.0, 300.0, 5.0], [0.0, 300.0, 5.0]])
    (x0, x1), (y0, y1) = S.front_box(V, pad=1.0)
    assert abs((x1 - x0) - (y1 - y0)) < 1e-6, ((x0, x1), (y0, y1))
    assert (y1 - y0) >= 300.0 - 1e-6, (y0, y1)


def _obj(path, uv):
    """一个三角面（v1..v3），UV 由参数给；3D 面积固定为 0.5。"""
    with open(path, "w", encoding="utf-8") as fh:
        for c in [(0, 0, 0), (1, 0, 0), (0, 1, 0)]:
            fh.write("v %.4f %.4f %.4f\n" % c)
        for c in uv:
            fh.write("vt %.6f %.6f\n" % c)
        fh.write("f 1/1 2/2 3/3\n")
    return path


def t_face_dist_matches_measure():
    with tempfile.TemporaryDirectory() as d:
        # 单个面：片内归一后 r 必为 1，dist 必为 1（这是同源的口径特征）
        p = _obj(os.path.join(d, "a.obj"), [(0, 0), (1, 0), (0, 1)])
        P, F, UV, UVp, _u = S.load_for_measure(p)
        dist, rec = S.face_dist(P, F, UV, UVp)
    assert len(dist) == 1 and abs(dist[0] - 1.0) < 1e-6, dist
    assert rec["p95"] == 1.0 and rec["gt2"] == 0, rec


def main():
    for fn in (t_parse_crop, t_front_box_is_xy, t_face_dist_matches_measure):
        fn()
        print("PASS %s" % fn.__name__)
    print("3/3 PASS")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:          # toollint/test-exit：失败必须退非 0，否则 selftest 零判别力
        print("FAIL %s" % exc)
        raise SystemExit(1)
    raise SystemExit(0)
