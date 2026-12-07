# -*- coding: utf-8 -*-
"""test_shotlib.py — 出图底座里**不含 bpy** 的那几件判据（系统 python 直接跑）

这几件重复过四份（tpose/silhouette/part_sweep/bind_views），抽共享时最怕改坏：
  IoU 分母写空 → 两张空图返回 1.0（假绿）
  镜像度定义左右反了 → 「源本身不对称」的判断失去意义
  拼图行列算错 → 少一格、越界写
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import numpy as np
import shotlib as S


def eq(a, b, tol=1e-6):
    assert abs(a - b) <= tol, "%r != %r" % (a, b)


TESTS = []


def t(fn):
    TESTS.append(fn)
    return fn


@t
def iou_identical():
    m = np.zeros((8, 8), bool)
    m[2:6, 3:5] = True
    eq(S.iou(m, m), 1.0)


@t
def iou_disjoint():
    a = np.zeros((6, 6), bool)
    b = np.zeros((6, 6), bool)
    a[:2, :2] = True
    b[4:, 4:] = True
    eq(S.iou(a, b), 0.0)


@t
def iou_empty_is_zero_not_one():
    e = np.zeros((5, 5), bool)
    eq(S.iou(e, e), 0.0)          # 分母为 0 时必须 0，不能 1.0


@t
def iou_half_overlap():
    a = np.zeros((4, 4), bool)
    b = np.zeros((4, 4), bool)
    a[:, :3] = True               # 12
    b[:, 1:] = True               # 12
    eq(S.iou(a, b), 8.0 / 16.0)


@t
def mirror_symmetric_is_one():
    m = np.zeros((4, 5), bool)
    m[:, 2] = True
    eq(S.mirror_iou(m), 1.0)


@t
def mirror_asymmetric():
    m = np.zeros((3, 6), bool)
    m[:, 0] = True                # 只贴最左
    m2 = m[:, ::-1]
    eq(S.mirror_iou(m), S.iou(m, m2))


@t
def grid_layout_shape():
    shape, xs = S.grid_layout(9, 3, 10, 20, pad=4)
    assert shape == (3 * 14 + 4, 3 * 24 + 4), shape
    assert xs[0] == (4, 4) and xs[8] == (4 + 48, 4 + 28), xs


@t
def grid_layout_partial_row():
    shape, xs = S.grid_layout(3, 2, 10, 10, pad=0)
    assert shape == (20, 20), shape
    assert xs[-1] == (0, 10), xs


@t
def papers_do_not_reimplement_camera():
    """`papers/*.py` 里不许再写相机：取景/欧拉角/正交都走 shotlib。

    这是抽共享之后唯一会退化的方式——下一个人图省事又抄一遍 `(pi/2,0,pi)`，
    然后同样的"图躺着/图是上一轮姿势"再来一次。存量四份已在 2026-12-07 收编。
    """
    import re
    # 豁免要写理由（并行改线中，改它=抢同一路径）：pose_proof.py 正在被另一条线改
    ALLOW = {"pose_proof.py"}
    bad = []
    for f in sorted((HERE / "papers").glob("*.py")):
        if f.name in ALLOW:
            continue
        txt = f.read_text(encoding="utf-8", errors="replace")
        if "shotlib" in txt:
            continue
        hits = [pat for pat in ("to_track_quat", "1.5707963", "ortho_scale =")
                if pat in txt]
        if hits:
            bad.append("%s: %s" % (f.name, ",".join(hits)))
    assert not bad, "papers 里复写了相机：%s（改用 shotlib.fit/ortho）" % bad


def main(argv=None):
    bad = 0
    for fn in TESTS:
        try:
            fn()
            print("ok   %s" % fn.__name__)
        except AssertionError as e:
            bad += 1
            print("FAIL %s: %s" % (fn.__name__, e))
    print("%d/%d" % (len(TESTS) - bad, len(TESTS)))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
