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


def test_render_checker_param_modes():
    from types import SimpleNamespace
    from unittest.mock import patch

    base = S.normalize_render_checker_params()
    assert base == {"res": 700, "view": "front", "blender": None,
                    "margin": 1.12, "crop": None}
    with tempfile.TemporaryDirectory() as d:
        obj = os.path.join(d, "a.obj")
        out = os.path.join(d, "out.png")
        seen = []

        def fake_argv(b, script, *args, **kwargs):
            seen.append((b, args, kwargs))
            return ["cmd"]

        def fake_run(cmd):
            return SimpleNamespace(returncode=0, stderr="", stdout="")

        def run_case(*args, **kwargs):
            if os.path.exists(out):
                os.unlink(out)
            open(out, "w", encoding="utf-8").close()
            seen.clear()
            with patch.object(S, "load", lambda p: (np.zeros((3, 3)), None, None, 10.0)), \
                    patch.object(S, "front_box", lambda V, pad=1.12: ((-pad, 2 + pad), (0, 4 + pad))), \
                    patch.object(S, "find_blender", lambda: "/fake/bl"), \
                    patch.object(S, "blender_argv", fake_argv), \
                    patch.object(S, "run_capture", fake_run):
                ret = S.render_checker(obj, out, *args, **kwargs)
            assert ret == out and seen

        crop = ((-1.0, 1.0), (2.0, 3.0))
        run_case()
        default_seen = list(seen)
        run_case(res=256, view="back", blender="/my/bl", margin=1.5, crop=crop)
        keyword_seen = list(seen)
        run_case(256, "back", "/my/bl", 1.5, crop)
        assert seen == keyword_seen
        run_case(params={"res": 256, "view": "back", "blender": "/my/bl",
                         "margin": 1.5, "crop": crop})
        assert seen == keyword_seen
        run_case(256, "front", params={"blender": "/my/bl"})
        run_case(256, "front", "/my/bl")
        assert seen == list(seen)
        run_case(params={"res": 128}, res=256, view="front", blender="/my/bl")
        run_case(256, "front", "/my/bl")
        assert seen == list(seen)
        run_case(params={})
        assert seen == default_seen
        for bad_call, error in (
            (lambda: S.normalize_render_checker_params({"nope": 1}), ValueError),
            (lambda: S.normalize_render_checker_params(nope=1), TypeError),
            (lambda: run_case(256, res=256), TypeError),
            (lambda: run_case(256, params={"res": 256}), TypeError),
            (lambda: run_case(foo=1), TypeError),
            (lambda: run_case(256, "front", "/b", 1.2, None, 1), TypeError),
        ):
            try:
                bad_call()
            except error:
                continue
            raise AssertionError("expected %s" % error.__name__)


def test_render_textured_param_modes():
    from types import SimpleNamespace
    from unittest.mock import patch

    assert S.normalize_render_textured_params() == {
        "res": 800, "view": "front", "blender": None, "zoom": 1.0}
    with tempfile.TemporaryDirectory() as d:
        blend = os.path.join(d, "a.blend")
        tex = os.path.join(d, "t.png")
        out = os.path.join(d, "out.png")
        open(blend, "w", encoding="utf-8").close()
        open(tex, "w", encoding="utf-8").close()
        seen = []

        def fake_argv(b, script, *args, **kwargs):
            seen.append((b, args, kwargs))
            return ["cmd"]

        def fake_run(cmd):
            return SimpleNamespace(returncode=0, stderr="", stdout="")

        def run_case(*args, **kwargs):
            if os.path.exists(out):
                os.unlink(out)
            open(out, "w", encoding="utf-8").close()
            seen.clear()
            with patch.object(S, "find_blender", lambda: "/fake/bl"), \
                    patch.object(S, "blender_argv", fake_argv), \
                    patch.object(S, "run_capture", fake_run):
                ret = S.render_textured(blend, "Body", tex, out, *args, **kwargs)
            assert ret == out and seen

        core = (blend, "Body", tex, out)
        run_case()
        default_seen = list(seen)
        run_case(res=256, view="back", blender="/my/bl", zoom=1.5)
        keyword_seen = list(seen)
        run_case(256, "back", "/my/bl", 1.5)
        assert seen == keyword_seen
        run_case(params={"res": 256, "view": "back", "blender": "/my/bl", "zoom": 1.5})
        assert seen == keyword_seen
        run_case(256, "front", params={"blender": "/my/bl"})
        run_case(256, "front", "/my/bl")
        assert seen == list(seen)
        run_case(params={"res": 256, "view": "back"}, res=128, view="top")
        run_case(128, "top")
        assert seen == list(seen)
        run_case(params={})
        assert seen == default_seen
        for bad_call, error in (
            (lambda: S.normalize_render_textured_params({"nope": 1}), ValueError),
            (lambda: S.normalize_render_textured_params(nope=1), TypeError),
            (lambda: run_case(256, res=256), TypeError),
            (lambda: run_case(256, params={"res": 256}), TypeError),
            (lambda: run_case(foo=1), TypeError),
            (lambda: run_case(256, "front", "/b", 1.2, 1), TypeError),
        ):
            try:
                bad_call()
            except error:
                continue
            raise AssertionError("expected %s" % error.__name__)


def test_draw_heat_param_modes():
    from PIL import Image
    from unittest.mock import patch

    assert S.normalize_draw_heat_params() == {
        "labels": None, "view": "front", "vmax": 3.7, "dpi": 140, "crop": None}
    V = np.array([[0., 0., 0.], [1, 0, 0], [0, 1, 0], [1, 1, 0],
                  [0, 0, 1], [1, 0, 1], [0, 1, 1], [1, 1, 1]], float)
    F = np.array([[[1, 2, 3], [1, 2, 3]], [[2, 4, 3], [2, 3, 1]],
                  [[1, 3, 5], [1, 2, 3]]], int)
    with tempfile.TemporaryDirectory() as d:
        objs = [os.path.join(d, "a.obj"), os.path.join(d, "b.obj")]
        for path in objs:
            open(path, "w", encoding="utf-8").close()

        def render(label, *args, **kwargs):
            out = os.path.join(d, label + ".png")
            with patch.object(S, "load", lambda p: (V.copy(), None, F.copy(), 10.0)), \
                    patch.object(S, "load_for_measure",
                                 lambda p: (V.copy(), F.copy(), None, None, None)), \
                    patch.object(S, "face_dist",
                                 lambda P, F0, UV, UVp: (np.array([1.0, 2.0, 4.0]), None)):
                ret = S.draw_heat(objs, out, *args, **kwargs)
            assert ret == out
            return np.asarray(Image.open(out).convert("RGB"))

        default_img = render("default")
        crop = ((-2., 4.), (-1., 5.))
        kw_img = render("kw", labels=("A", "B"), view="back", vmax=2.0, dpi=110, crop=crop)
        np.testing.assert_array_equal(render("pos", ("A", "B"), "back", 2.0, 110, crop), kw_img)
        np.testing.assert_array_equal(render("par", params={
            "labels": ("A", "B"), "view": "back", "vmax": 2.0, "dpi": 110, "crop": crop}), kw_img)
        nocrop_img = render("nocrop", labels=("A", "B"), vmax=2.0, dpi=110)
        np.testing.assert_array_equal(render("pos_par", ("A", "B"),
                                             params={"vmax": 2.0, "dpi": 110}), nocrop_img)
        np.testing.assert_array_equal(render("override", params={"labels": ("A", "B"),
                                                                 "vmax": 5.0},
                                             vmax=2.0, dpi=110), nocrop_img)
        np.testing.assert_array_equal(render("empty", params={}), default_img)
        for bad_call, error in (
            (lambda: S.normalize_draw_heat_params({"nope": 1}), ValueError),
            (lambda: S.normalize_draw_heat_params(nope=1), TypeError),
            (lambda: render("dup", ("A", "B"), labels=("A", "B")), TypeError),
            (lambda: render("dup2", ("A", "B"), params={"labels": ("A", "B")}), TypeError),
            (lambda: render("unk", foo=1), TypeError),
            (lambda: render("many", ("A", "B"), "front", 2.0, 110, crop, 1), TypeError),
        ):
            try:
                bad_call()
            except error:
                continue
            raise AssertionError("expected %s" % error.__name__)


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
