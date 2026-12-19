import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from pose import pose_strain_pick as strain_pick


def test_all_positive():
    xs = [70.0, 72.0, 68.5]
    r = strain_pick.pick_xsign(xs, [0, 1, 2])
    assert r["xsign"] == 1.0 and r["pos"] == 3 and r["neg"] == 0


def test_all_negative():
    xs = [-70.0, -69.0, -71.5]
    r = strain_pick.pick_xsign(xs, [0, 1, 2])
    assert r["xsign"] == -1.0 and r["neg"] == 3


def test_mean_near_zero_still_majority():
    # 实况：脚骨顶点均值 ≈0（±0.1mm），但绝大多数在正侧——均值定号会抖，多数票不会
    xs = [0.12, 0.11, 0.09, 0.10, -0.4]
    r = strain_pick.pick_xsign(xs, [0, 1, 2, 3, 4])
    assert r["pos"] == 4 and r["neg"] == 1
    assert r["xsign"] == 1.0
    assert abs(r["mean"]) < 0.1


def test_tie_falls_back_to_mean():
    xs = [-5.0, 6.0]
    r = strain_pick.pick_xsign(xs, [0, 1])
    assert r["pos"] == 1 and r["neg"] == 1
    assert r["xsign"] == 1.0


def test_empty_is_none():
    r = strain_pick.pick_xsign([], [])
    assert r["xsign"] is None and r["n"] == 0
