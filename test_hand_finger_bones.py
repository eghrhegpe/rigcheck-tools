# -*- coding: utf-8 -*-
"""hand_finger_bones 纯函数单测：折线取点与骨段划分（不需要 bpy）。"""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import hand_finger_bones as hb


def t_endpoints():
    p = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]], float)
    assert np.allclose(hb.path_point(p, 0.0), [0, 0, 0])
    assert np.allclose(hb.path_point(p, 1.0), [2, 0, 0])


def t_midpoint():
    p = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]], float)
    assert np.allclose(hb.path_point(p, 0.5), [1, 0, 0])
    assert np.allclose(hb.path_point(p, 0.25), [0.5, 0, 0])


def t_segments_cover_tip_to_base():
    """三段必须从指尖(0)接到基座(1)，且顺序为 03→02→01（远端先）。"""
    segs = hb.SEGS
    assert segs[0][0] == "01" and abs(segs[0][1] - 1.0) < 1e-9
    assert abs(segs[-1][2]) < 1e-9
    for a, b in zip(segs, segs[1:]):
        assert abs(a[2] - b[1]) < 1e-9, (a, b)


def t_short_path_no_crash():
    p = np.array([[0, 0, 0]], float)
    assert np.allclose(hb.path_point(p, 0.7), [0, 0, 0])


def main():
    names = [k for k, v in sorted(globals().items()) if k.startswith("t_") and callable(v)]
    fails = 0
    for n in names:
        try:
            globals()[n](); print("PASS " + n)
        except AssertionError as e:
            fails += 1; print("FAIL " + n + " -> " + repr(e))
    print(str(len(names) - fails) + "/" + str(len(names)) + " PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
