# -*- coding: utf-8 -*-
"""test_shotlib.py — 出图底座里**不含 bpy** 的那几件判据（系统 python 直接跑）

这几件重复过四份（tpose/silhouette/part_sweep/bind_views），抽共享时最怕改坏：
  IoU 分母写空 → 两张空图返回 1.0（假绿）
  镜像度定义左右反了 → 「源本身不对称」的判断失去意义
  拼图行列算错 → 少一格、越界写
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import numpy as np
from tools.viewer import shotlib as S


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
    # 中线 + 顶部右侧一块凸起：自身 bbox 内左右不对称
    m = np.zeros((3, 6), bool)
    m[:, 2] = True
    m[0, 3] = True
    assert S.mirror_iou(m) < 1.0, S.mirror_iou(m)


@t
def mirror_ignores_frame_offset():
    # 同一形状整体左移：绕自身 bbox 中线镜像仍算对称（老实现绕画面中线，会把偏移算成不对称）
    m = np.zeros((6, 12), bool)
    m[1:5, 1:4] = True
    eq(S.mirror_iou(m), 1.0)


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
        hits = [pat for pat in ("to_track_quat", "1.5707963", "ortho_scale =",
                                "bpy.data.cameras.new")
                if pat in txt]
        if hits:
            bad.append("%s: %s" % (f.name, ",".join(hits)))
    assert not bad, "papers 里复写了相机：%s（改用 shotlib.fit/ortho）" % bad


@t
def frame_span_portrait_keeps_width():
    # 720×900（aspect=0.8）：宽 500 / 高 600 的件要 500/0.8=625 才装得下宽度
    eq(S.frame_span(500, 600, 0.8, 1.0), 625.0)


@t
def frame_span_tall_wins():
    eq(S.frame_span(200, 600, 0.8, 1.0), 600.0)


@t
def frame_span_square_aspect():
    eq(S.frame_span(700, 500, 1.0, 1.0), 700.0)


@t
def frame_span_z_mode_ignores_width():
    # mode="z" 是历史口径：只按身高（tpose_shot / silhouette 的机位）
    eq(S.frame_span(900, 300, 0.5, 1.35, mode="z"), 405.0)


# 12-07 芦花实测——**修正后**读数（并集取景 + bbox 中线镜像；旧 frame-centered 数已退役：
# rest 0.7006 / t 0.7298 / sym 0.7633 / src 0.6967）。六项进判据，别只锁两个 IoU。
LUHUA = {"threshold": 0.95, "rest_iou": 0.7002, "rest_src_rot": 0, "rest_scale": 0.977,
         "sym_t": 0.7986, "t_iou": 0.7300, "t_src_rot": 90, "t_scale": 0.977,
         "sym_src_t": 0.9445}


@t
def regress_luhua_snapshot():
    assert S.regress_fails(LUHUA) == ["REST_IOU", "T_IOU", "SYM_IOU"], S.regress_fails(LUHUA)


@t
def regress_pass_case():
    ok = {"rest_iou": 0.99, "t_iou": 0.98, "sym_t": 0.90, "sym_src_t": 0.90,
          "rest_scale": 1.00, "t_scale": 1.01}
    assert S.regress_fails(ok) == []


@t
def regress_no_source_is_empty_not_red():
    # 没给源就没测：不能拿缺省 0 冒充「低于 0.95」（旧实现会假红 REST_IOU）
    assert S.regress_fails({}) == []
    assert S.regress_fails({"sym_t": 0.5, "sym_src_t": 0.6}) == []


@t
def regress_threshold_boundary():
    assert S.regress_fails({"rest_iou": 0.95}) == []
    assert S.regress_fails({"rest_iou": 0.9499}) == ["REST_IOU"]


@t
def regress_sym_is_relative_to_source():
    # 源本身不对称（0.69）：绑定件 0.70 不算缺对称；掉到 0.66 才 FAIL
    base = {"rest_iou": 0.99, "t_iou": 0.99}
    assert S.regress_fails(dict(base, sym_t=0.70, sym_src_t=0.69)) == []
    assert S.regress_fails(dict(base, sym_t=0.66, sym_src_t=0.69)) == ["SYM_IOU"]


@t
def regress_scale_reports_once():
    r = {"rest_iou": 0.99, "t_iou": 0.99, "sym_t": 0.9, "sym_src_t": 0.9,
         "rest_scale": 1.10, "t_scale": 0.80}
    assert S.regress_fails(r) == ["SCALE"]


@t
def edge_touch_detects_border():
    m = np.zeros((6, 7), bool)
    m[0, 3] = True
    m[5, 1] = True
    assert S.edge_touch(m) == 2


@t
def edge_touch_inset_is_zero():
    m = np.zeros((6, 7), bool)
    m[2:4, 2:5] = True
    assert S.edge_touch(m) == 0


@t
def geom_diff_shift_is_mm2_and_components():
    ref = np.zeros((20, 20), bool)
    ref[3:7, 3:7] = True
    cand = np.zeros((20, 20), bool)
    cand[3:7, 4:8] = True
    g = S.geom_diff(ref, cand, mm_per_px=10)
    assert g["diff_px"] == 8, g
    assert g["union_px"] == 20, g
    assert abs(g["ratio"] - 0.4) < 1e-9, g
    assert g["diff_mm2"] == 800.0, g
    assert g["components_n"] == 2, g
    centers = {tuple(c["center_mm"]) for c in g["components"]}
    assert (-15.0, 0.0) in centers and (25.0, 0.0) in centers, centers
    assert g["components"][0]["size_mm"] == [10.0, 40.0], g["components"]


@t
def geom_diff_empty_is_zero():
    g = S.geom_diff(np.zeros((4, 5), bool), np.zeros((4, 5), bool))
    assert g["ratio"] == 0.0 and g["components_n"] == 0, g


@t
def overlay_diff_colors_ref_red_cand_blue():
    ref = np.zeros((8, 8), bool)
    cand = np.zeros((8, 8), bool)
    ref[2, 2] = True
    cand[2, 6] = True
    o = S.overlay_diff(ref, cand)
    assert np.allclose(o[2, 2], (0.95, 0.25, 0.20)), o[2, 2]
    assert np.allclose(o[2, 6], (0.20, 0.50, 0.95)), o[2, 6]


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
