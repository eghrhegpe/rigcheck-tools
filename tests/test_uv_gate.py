# -*- coding: utf-8 -*-
"""test_uv_gate.py — 缝/畸变/翻面这一轨的判决码（只测 judge，不读资产）

为什么不叫 test_uv_verdict：那个名字已经属于 `glb_uv_peek.grade()`（采样/观感/成本
三问）。两条轨问的不是一件事，测试件与码表也都不许混用，否则又变成「同一件两个档」。

钉六条：
  1) 干净读数 → OK；缝与可见缝都为 0 时 → SEAM_CLEAN（这是本线唯一的「完美」档）；
  2) p99 超 ABS_P999_MAX → FAIL_GEOM；
  3) p95 超 P95_MAX 但 p99 没超 → WARN（不许升级成 FAIL_GEOM）；
  4) 翻面 → FAIL_GEOM（硬失败，不是警告）；
  5) 面积退化 → INVALID_SCALE（算不出密度就判读数无效，不许输出 400000 这种数）；
  6) 登记为已知项 → KNOWN，而不是 OK。
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_verdict as V
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def _r(**kw):
    base = {
        "charts": 3, "dist_p95": 1.20, "dist_p99": 1.50, "flip": 0,
        "p5_ratio": 0.92, "area_mm2": 0.2,
        "seam_len_mm": 0.4, "seam_vis_mm": 0.1,
    }
    base.update(kw)
    return base


def t_ok():
    code, why = V.judge(_r())
    assert code == "OK" and why == [], (code, why)


def t_seam_clean():
    code, why = V.judge(_r(seam_len_mm=0.0, seam_vis_mm=0.0))
    assert code == "SEAM_CLEAN" and why == [], (code, why)


def t_p99_fail():
    code, why = V.judge(_r(dist_p99=V.ABS_P999_MAX + 0.1))
    assert code == "FAIL_GEOM" and any("p99" in w for w in why), (code, why)


def t_p95_warn_only():
    code, why = V.judge(_r(dist_p95=V.P95_MAX + 0.05))
    assert code == "WARN", (code, why)


def t_flip_fail():
    code, why = V.judge(_r(flip=3))
    assert code == "FAIL_GEOM" and any("翻面" in w for w in why), (code, why)


def t_degenerate_area():
    code, why = V.judge(_r(area_mm2=0.0))
    assert code == "INVALID_SCALE" and any("退化" in w for w in why), (code, why)


def t_judge_accepts_area_without_legacy_area_mm2():
    r = _r()
    r["area"] = r.pop("area_mm2")
    code, why = V.judge(r)
    assert code == "OK" and why == [], (code, why)
    base = dict(r)
    r2 = _r()
    r2["area"] = 10.0
    code2, why2 = V.judge(r2, base=base)
    assert code2 == "OK" and why2 == [], (code2, why2)


def t_known():
    code, _why = V.judge(_r(), known=True)
    assert code == "KNOWN", code


def t_density_vs_degenerate_common_returns_zero_common():
    import tempfile
    td = tempfile.mkdtemp()
    p = os.path.join(td, "deg.obj")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 0.5 0\nvt 1 0\nf 1/1 2/2 3/3\n")
    r = V.density_vs(p, p, res=1024)
    assert r == {"common": 0}, r


if __name__ == "__main__":
    tests = [t_ok, t_seam_clean, t_p99_fail, t_p95_warn_only,
             t_flip_fail, t_degenerate_area, t_known,
             t_density_vs_degenerate_common_returns_zero_common,
             t_judge_accepts_area_without_legacy_area_mm2]
    bad = 0
    for t in tests:
        try:
            t()
            print("PASS %s" % t.__name__)
        except AssertionError as e:
            bad += 1
            print("FAIL %s: %s" % (t.__name__, e))
    print("test_uv_gate %d/%d PASS" % (len(tests) - bad, len(tests)))
    raise SystemExit(emit_rc(1 if bad else 0))
