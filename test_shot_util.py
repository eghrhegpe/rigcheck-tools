# -*- coding: utf-8 -*-
"""test_shot_util.py — 钉住取景工具的三条底线。

1. look_at 对「相机在 -y 看原点」必须给 (90,0,0)，对「相机在 +x」给 (90,0,90)——与三视图历史口径一致；
2. ortho_scale 只认最长轴（身高），不受深度轴影响；
3. 五向表恰好 5 个、名字唯一、每个位置都离开中心 radius 距离。
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import shot_util as s  # noqa: E402


def test_正视相机欧拉角():
    rx, ry, rz = s.look_at((0, -3, 0), (0, 0, 0))
    assert abs(rx - 90) < 1e-6 and abs(ry) < 1e-6 and abs(rz) < 1e-6


def test_侧视相机欧拉角():
    rx, ry, rz = s.look_at((3, 0, 0), (0, 0, 0))
    assert abs(rx - 90) < 1e-6 and abs(rz - 90) < 1e-6


def test_正交尺寸只看身高():
    loft = [(-0.15, -0.37, 0.0), (0.15, 0.37, 1.0)]
    assert abs(s.ortho_scale(loft[0], loft[1]) - 1.06) < 1e-9
    # 深度轴更长的模型（横躺），仍按最长轴取景，不会把相机推到看不见
    assert abs(s.ortho_scale((-3, 0, 0), (3, 0, 1)) - 6.36) < 1e-9


def test_五向表完整且唯一():
    lo, hi = (-0.15, -0.37, 0.0), (0.15, 0.37, 1.0)
    tb = s.views(lo, hi)
    assert len(tb) == 5
    names = [n for n, _, _ in tb]
    assert len(set(names)) == 5
    R = 1.0
    for n, loc, c in tb:
        assert math.dist(loc, c) > 0.9 * R


def test_视线与up平行不崩():
    # 相机在正上方俯视，up 与视线平行 → 必须换 up 而不是除零
    out = s.look_at((0, 0, 3), (0, 0, 0))
    assert all(isinstance(v, float) and not math.isnan(v) for v in out)


def test_空图必须被拦():
    import numpy as np
    bg = (0.26, 0.28, 0.34)
    blank = np.zeros((64, 64, 3), dtype=float) + np.array(bg)
    try:
        s.assert_not_blank(blank, bg, min_cover=0.02)
    except AssertionError:
        pass
    else:
        raise AssertionError("纯背景图必须抛错")
    # 中间放一块前景 → 覆盖约 25%，应通过
    half = blank.copy()
    half[16:48, 16:48] = (0.72, 0.73, 0.78)
    assert s.assert_not_blank(half, bg) > 0.2


def test_framed_center_is_clean():
    import numpy as np
    """居中方块：外接框完整、不触边、assert_framed 通过。"""
    bgc = (0.26, 0.28, 0.34)
    a = np.zeros((64, 64, 3), dtype=float) + np.array(bgc)
    a[16:48, 16:48] = (0.72, 0.73, 0.78)
    f = s.framed(a, bgc)
    assert f["touch"] == [], f["touch"]
    assert f["x0"] >= 2 and f["x1"] <= 61 and f["y0"] >= 2 and f["y1"] <= 61
    s.assert_framed(a, bgc)


def test_framed_touching_edge_raises():
    import numpy as np
    """方块贴左/上边：touch 必须报出两边，assert_framed 必须抛错。"""
    bgc = (0.26, 0.28, 0.34)
    a = np.zeros((64, 64, 3), dtype=float) + np.array(bgc)
    a[0:30, 0:20] = (0.72, 0.73, 0.78)
    f = s.framed(a, bgc)
    assert set(f["touch"]) == {"left", "top"}, f["touch"]
    try:
        s.assert_framed(a, bgc)
    except AssertionError as e:
        assert "裁边" in str(e), e
    else:
        raise AssertionError("贴边必须抛错")


def test_framed_blank_raises_as_blank_not_crop():
    import numpy as np
    """纯背景：assert_framed 报「空图」，不能误报成「裁边」。"""
    bgc = (0.26, 0.28, 0.34)
    a = np.zeros((64, 64, 3), dtype=float) + np.array(bgc)
    try:
        s.assert_framed(a, bgc)
    except AssertionError as e:
        assert "空图" in str(e), e
    else:
        raise AssertionError("纯背景必须抛错")


def test_wide_body_crop_pinned():
    """现状快照：宽件（1.4 宽 × 1.0 高）在竖幅 0.8 下，shot_util 的取景会裁掉 15% 宽。

    这不是期望行为，是把 2026-12-08 的缺陷钉住——修法见 docs/1165：取景公式应委托
    shotlib.frame_span（宽件要 **除** aspect），而不是 shotlib 坑 6 描述的「乘」。
    钉住的意义：改公式时这条断言必须翻转，否则等于没修。
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import shotlib as L
    lo, hi, asp = (-0.7, 0, 0.0), (0.7, 0, 1.0), 0.8
    sp = s.ortho_scale(lo, hi)
    visible_w = sp * asp
    assert visible_w < 1.4, "若已修好，此断言应失败——请改成 >= 1.4 并删掉本注释"
    assert abs(1.4 - visible_w - 0.213) < 0.02
    # 正确口径：frame_span 在同样 margin 下不会裁
    good = L.frame_span(1.4, 1.0, asp, mult=1.06)
    assert good * asp >= 1.4


if __name__ == "__main__":
    # R31-F3 口径：run.py 直接执行本文件、以 rc 判定，所以这里必须自带收集器。
    # （2026-12-08 实测：本文件此前没有 __main__，`python3 test_xxx.py` 恒 rc=0 空转，是假绿。）
    import sys, traceback
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    bad = []
    for fn in fns:
        try:
            fn()
            print("ok   %s" % fn.__name__)
        except BaseException:
            bad.append(fn.__name__)
            print("FAIL %s" % fn.__name__)
            traceback.print_exc()
    print("PASS %d/%d" % (len(fns) - len(bad), len(fns)))
    sys.exit(1 if bad else 0)
