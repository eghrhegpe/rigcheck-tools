# -*- coding: utf-8 -*-
"""test_shot_util.py — 钉住取景工具的三条底线（2026-12-08 起实现住在 shotlib）。

1. look_at 对「相机在 -y 看原点」必须给 (90,0,0)，对「相机在 +x」给 (90,0,90)——与三视图历史口径一致；
2. ortho_scale 只认最长轴（身高），不受深度轴影响；
3. 五向表恰好 5 个、名字唯一、每个位置都离开中心 radius 距离。
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.viewer import shotlib as s  # noqa: E402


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


def test_wide_body_no_crop():
    """宽件竖幅必须不裁（1165 缺陷已修）：竖向跨度要按「横向/aspect」撑开。

    历史：宽 1.4 / 高 1.0 / aspect 0.8，旧「最长轴 × margin」给 1.484，
    横向可见 1.187 < 1.4（裁 15%）。修法 = 委托 shotlib.frame_span（除 aspect）。
    """
    lo, hi, asp = (-0.7, 0, 0.0), (0.7, 0, 1.0), 0.8
    sp = s.ortho_scale(lo, hi, aspect=asp)
    assert sp * asp >= 1.4 - 1e-9, "横向可见 %.3f 仍不足 1.4" % (sp * asp)
    # 方形画幅同样不能只按身高
    assert s.ortho_scale(lo, hi, aspect=1.0) >= 1.4 - 1e-9
    # 站立体（高占优）仍只认身高：1.0 × 1.06
    tall = (-0.075, -0.185, 0.0), (0.075, 0.185, 1.0)
    assert abs(s.ortho_scale(tall[0], tall[1]) - 1.06) < 1e-9


def test_横躺资产靠画幅而不是靠轴参数():
    """横躺件（长 3.0 / 高 1.0）默认竖幅不裁但留白极大，改宽画幅才贴。

    裁定（1165 §5 未决 2 的答案）：不引入 axis 参数——取景公式已按
    `max(高度, 横向/aspect)` 撑开，任何朝向都不裁；横躺件该换的是**画幅**，不是高度轴。
    """
    lo, hi = (0, -0.15, -0.5), (3.0, 0.15, 0.5)
    portrait = s.ortho_scale(lo, hi, aspect=0.8)
    assert portrait * 0.8 >= 3.0 - 1e-9, "竖幅也不能裁"
    # 但竖向可见 3.975 vs 模型高 1.0 —— 主体只占 1/4，画面浪费
    assert portrait / 1.0 > 3.0
    wide = s.ortho_scale(lo, hi, aspect=2.0)
    assert wide * 2.0 >= 3.0 - 1e-9
    assert wide / 1.0 < 2.0, "宽画幅下留白应显著收缩（%.2f 倍）" % (wide / 1.0)


def test_触边口径与edge_touch可换算():
    """同一张遮罩：`edge_touch>0` ⇔ `framed(margin_px=1)` 报触边。

    edge_touch 是剪影回归口径（贴 1px 就让 IoU 假低，必须严厉）；
    framed(margin_px=2) 是交付图口径（容抗锯齿）。两者不合并，但换算必须成立，
    否则「触边」在两条链上会给出两种答案（docs/1165 §11）。
    """
    import numpy as np
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from tools.viewer import shotlib as L
    bg = 0.25
    for name, mask in (
        ("贴顶", np.pad(np.ones((6, 8), bool), ((0, 58), (10, 46))),),
        ("居中", np.pad(np.ones((6, 8), bool), ((20, 38), (20, 36))),),
    ):
        m = mask
        a = np.zeros((64, 64, 3), dtype=float) + bg
        a[m] = 0.70
        f = s.framed(a, bg=(bg, bg, bg), margin_px=1)
        if name == "贴顶":
            assert L.edge_touch(m) > 0 and f["touch"], "贴边必须两边都说贴边"
        else:
            assert L.edge_touch(m) == 0 and f["touch"] == [], "居中必须两边都说没贴边"


def test_序列抽帧_透明空图必拦():
    """透明序列抽帧：alpha 全 0 的帧必须抛；有主体的帧必须过（1217 序号防御）。"""
    import numpy as np
    a = np.zeros((40, 40, 4), dtype=float); a[..., 3] = 0.0          # 透明空帧
    assert s.blank_cover(a) < 0.005
    b = a.copy(); b[10:30, 10:30, 3] = 1.0                        # 有主体
    assert s.blank_cover(b) > 0.2
    import tempfile, os
    from PIL import Image
    with tempfile.TemporaryDirectory() as d:
        blank = os.path.join(d, "f0001.png")
        Image.fromarray((a * 255).astype(np.uint8)).save(blank)
        def _pil(p):
            from PIL import Image
            return np.asarray(Image.open(p).convert("RGBA"), dtype=float) / 255.0
        try:
            s.assert_sequence_samples([blank], reader=_pil)
        except AssertionError as e:
            assert "空白" in str(e), e
        else:
            raise AssertionError("透明空帧必须拦")


def test_序列抽帧_实底空图也要拦():
    """实底（alpha 全 1）序列里，纯背景帧同样算空白。"""
    import numpy as np
    a = np.zeros((40, 40, 4), dtype=float); a[..., :3] = 0.26; a[..., 3] = 1.0
    assert s.blank_cover(a) < 0.005
    a[10:30, 10:30, :3] = 0.75
    assert s.blank_cover(a) > 0.2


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
