# -*- coding: utf-8 -*-
"""test_pose_sweep.py — pose_sweep 的判据（纯函数，不需要 bpy）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pose import pose_sweep as ps    # noqa: E402

FAIL = []


def check(name, cond, msg=""):
    if cond:
        print("PASS %s" % name)
    else:
        FAIL.append(name)
        print("FAIL %s %s" % (name, msg))


def test_parse_range():
    check("parse_range 常规", ps.parse_range("-60,60,30", (-1, 1, 1)) == [-60, -30, 0, 30, 60])
    check("parse_range 含 0", 0.0 in ps.parse_range("-90,90,30", (-1, 1, 1)))
    check("parse_range 坏值退默认", ps.parse_range("", (-30, 30, 30)) == [-30, 0, 30])
    check("parse_range step=0 退默认", ps.parse_range("-30,30,0", (-30, 30, 30)) == [-30, 0, 30])
    check("parse_range 反向退默认", ps.parse_range("30,-30,10", (-30, 30, 30)) == [-30, 0, 30])


def test_klass():
    check("klass 头发", ps.klass("hair_long_L_01") == "hair")
    check("klass 皮肤", ps.klass("leg_L_01") == "skin")
    check("klass 布料", ps.klass("cloth_top_03") == "cloth")
    check("klass 裸名 head 算皮肤（拆件后件名）", ps.klass("head") == "skin")


def _row(part, ratio, p999=None, cls=None):
    return {"part": part, "ratio": ratio, "p999": ratio if p999 is None else p999,
            "class": cls or ps.klass(part), "bone": "DEF-upper_arm.L", "x": 0, "z": 0}


def test_worst_rows():
    rows = [_row("cloth_top_03", 2.0), _row("cloth_top_04", 3.5), _row("hair_long_L_01", 1.0)]
    top = ps.worst_rows(rows, k=2)
    check("worst_rows 排序", [r["part"] for r in top] == ["cloth_top_04", "cloth_top_03"], top)
    only = ps.worst_rows(rows, k=5, klass_filter="hair")
    check("worst_rows 过滤", len(only) == 1 and only[0]["part"] == "hair_long_L_01")


def test_verdict():
    limits = {"skin": 2.0, "hair": 3.0, "cloth": 2.75}
    ok_rows = [_row("cloth_top_03", 4.0, p999=2.0), _row("leg_L_01", 5.0, p999=1.0)]
    _w, v = ps.verdict(ok_rows, limits)
    check("verdict 只吃 p99.9（单边尖峰不判死）", v == "OK", v)
    bad_rows = [_row("cloth_top_03", 4.0, p999=3.7)]
    _w, v = ps.verdict(bad_rows, limits)
    check("verdict 成片拉伸判红", v == "FAIL CLOTH", v)
    # 2026-12-09 回归：一行 ratio 9×/p99.9 1.0（退化边）不能把另一行 p99.9 2.6 的成片拉伸挡掉
    mask = [_row("cloth_top_03", 9.0, p999=1.0), _row("leg_L_01", 2.7, p999=2.6)]
    _w, v = ps.verdict(mask, limits)
    check("verdict 取行按 p99.9（退化边不能挡红）", v == "FAIL SKIN", v)
    check("verdict 报的 p99.9 是成片那个", _w["skin"]["p999"] == 2.6, _w["skin"])
    two = [_row("cloth_top_03", 4.0, p999=3.7), _row("leg_L_01", 5.0, p999=2.4)]
    _w, v = ps.verdict(two, limits)
    check("verdict 两档都超", v == "FAIL SKIN+CLOTH", v)


if __name__ == "__main__":
    test_parse_range()
    test_klass()
    test_worst_rows()
    test_verdict()
    print("FAILED %d" % len(FAIL))
    sys.exit(1 if FAIL else 0)
