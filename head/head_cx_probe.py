# -*- coding: utf-8 -*-
"""head_cx_probe.py — 面中线 cx 的真值对拍（只读，不写盘，不需要 Blender）。

为什么单独量：`cx` 是 `align_workbench` 算左右对齐偏移 dx 的**唯一输入**，
而它的实现是 `body` 在 [y_top, y_chin] 行段里的列范围中点。单侧大发/发饰会
把 body 撑宽，中点就被拉过去——ACG 资产几乎都有单侧刘海/披发。

真值：合成时脸椭圆的圆心（不是 body 的包围盒中心）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [_HERE, os.path.dirname(_HERE)]


def _cv(h, w):
    return np.zeros((h, w), bool), np.zeros((h, w), bool)


def _ell(m, cy, cx, a, b, h, w):
    yy, xx = np.ogrid[:h, :w]
    m[(yy - cy) ** 2 / b ** 2 + (xx - cx) ** 2 / a ** 2 <= 1] = True


def _base(h=400, w=400, fx=200, fa=40, fb=55):
    body, skin = _cv(h, w)
    _ell(body, 90, fx, fa, fb, h, w)
    _ell(skin, 90, fx, fa, fb, h, w)
    body[145:400, fx - 50:fx + 50] = True      # 躯干
    skin[145:175, fx - 20:fx + 20] = True      # 脖子（肤色，world A）
    return body, skin


def _cases():
    out = []
    b, s = _base(); out.append(("symmetric", b, s, 200.0))
    b, s = _base(); b[40:150, 95:150] = True; out.append(("hair_left_big", b, s, 200.0))
    b, s = _base(); b[40:150, 250:305] = True; out.append(("hair_right_big", b, s, 200.0))
    b, s = _base(); b[40:150, 95:150] = True; b[40:150, 250:305] = True; out.append(("twintail_sym", b, s, 200.0))
    b, s = _base(fx=210); b[145:400, 160:260] = True; s[145:175, 190:230] = True
    out.append(("face_off20", b, s, 210.0))
    b, s = _base(); b[60:130, 115:165] = True; out.append(("bang_left", b, s, 200.0))
    return out


def _cx_body(r, body):
    band = body[r["y_top"]:r["y_chin"] + 1]
    c = np.where(band.any(0))[0]
    return float((c[0] + c[-1]) / 2.0) if len(c) else float("nan")


def _cx_skin(r, skin):
    band = skin[r["y_top"]:r["y_chin"] + 1]
    c = np.where(band.any(0))[0]
    return float((c[0] + c[-1]) / 2.0) if len(c) else float("nan")


def run():
    from head_anchor_core import anchors
    rows = []
    for name, body, skin, truth in _cases():
        r = anchors(body, skin, name)
        if not r["ok"]:
            rows.append(dict(case=name, truth=truth, ok=False, error=r.get("error")))
            continue
        rows.append(dict(case=name, truth=truth, ok=True,
                         cx_body=round(_cx_body(r, body) - truth, 1),
                         cx_skin=round(_cx_skin(r, skin) - truth, 1),
                         face_max=r["face_max"]))
    return rows


def verdict(row):
    if not row["ok"]:
        return "拒判"
    if abs(row["cx_body"]) > 0.05 * max(row["face_max"], 1):
        return "红(body 偏)"
    if abs(row["cx_skin"]) > 0.05 * max(row["face_max"], 1):
        return "红(skin 偏)"
    return "绿"


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="head_cx_probe")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    rows = run()
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0
    print(f"{'case':16s} {'真值':>5s} {'body':>7s} {'skin':>7s} {'facew':>6s}  判")
    reds = 0
    for r in rows:
        if not r["ok"]:
            print(f"{r['case']:16s} {r['truth']:5.0f}   拒判 {r['error']}")
            reds += 1
            continue
        v = verdict(r)
        reds += v.startswith("红")
        print(f"{r['case']:16s} {r['truth']:5.0f} {r['cx_body']:+7.1f} {r['cx_skin']:+7.1f} "
              f"{r['face_max']:6d}  {v}")
    print(f"\n{reds}/{len(rows)} 条红（判据：偏差 > 5% 脸宽）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
