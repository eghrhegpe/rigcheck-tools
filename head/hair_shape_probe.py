# -*- coding: utf-8 -*-
"""hair_shape_probe.py — 发饰形状的带真值语料 + 三项锚点误差（只读，不写盘）。

为什么需要它：`tests/fixtures/head_anchor_golden.json` 的 120 张只覆盖
「4 种头型 × 2 个世界」，**没有一张带发饰**。后果有两条，都实测过：

  1. cx 改成皮肤口径后，120 张 golden「零变化」——不是改动没风险，是语料盖不到；
  2. `head_cx_probe` 里 twintail_sym / bang_left 直接拒判，而 golden 里找不到同类形状。

ACG 资产几乎都有单侧刘海或双马尾，这是主流量而不是边角。所以这里补一个
「发饰形状」维，与头型、世界**三向正交**：

    family = ("ellipse","square","point","long")[k % 4]
    world  = ("A","B")[k // 4 % 2]        A=脖子涂肤色（难） B=不涂
    hair   = HAIRS[k // 8 % 6]

最小公倍 48，采样 192 张时每个 (family, world, hair) 组合恰好 2 张。

真值全部来自构造：脸椭圆圆心 = cx，脸底 = y_chin，梯形起宽行 = shoulder。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [_HERE, os.path.dirname(_HERE)]

HAIRS = ("none", "twintail_sym", "bang_left", "bang_right", "prop_left", "prop_right")
FAMILIES = ("ellipse", "square", "point", "long")
_P = {"ellipse": 2.0, "square": 6.0, "point": 1.3, "long": 2.0}


def make_case(k, n_per_cell=2):
    """k = 0..47*ceil(n_per_cell/..)；返回 dict(body, skin, truth, meta)。"""
    family = FAMILIES[k % 4]
    world = "AB"[(k // 4) % 2]
    hair = HAIRS[(k // 8) % len(HAIRS)]

    rng = np.random.default_rng(77000 + k)
    W = int(rng.integers(240, 360))
    H = int(rng.integers(340, 480))
    a = W * rng.uniform(0.115, 0.145)
    b = a * rng.uniform(1.18, 1.38)
    b_dn = b * (1.30 if family == "long" else 1.0)
    cx = W * rng.uniform(0.47, 0.53)
    y_top = H * rng.uniform(0.07, 0.12)
    cy = y_top + b
    y_chin = cy + b_dn
    shoulder_y = y_chin + b * rng.uniform(0.50, 0.70)
    shoulder_half = W * rng.uniform(0.40, 0.46)
    neck_w = a * rng.uniform(0.38, 0.50)

    yy, xx = np.mgrid[0:H, 0:W]
    P = _P[family]
    bb = np.where(yy <= cy, b, b_dn)
    head = np.abs((xx - cx) / a) ** P + np.abs((yy - cy) / bb) ** P <= 1.0

    neck = (np.abs(xx - cx) <= neck_w) & (yy >= y_chin) & (yy <= shoulder_y)
    grow = 0.55 * np.clip(yy - shoulder_y, 0, None)
    shoulder = (yy >= shoulder_y) & (np.abs(xx - cx) <= shoulder_half + grow)

    body = head | neck | shoulder
    skin = head.copy()
    if world == "A":
        skin |= neck

    # 发饰：只涂 body，不涂 skin
    hair_m = np.zeros((H, W), bool)
    if hair == "twintail_sym":
        for s in (-1, 1):
            hair_m |= ((xx >= cx + s * 1.10 * a) & (xx <= cx + s * 1.60 * a)
                       & (yy >= y_top + 0.15 * b) & (yy <= y_chin))
    elif hair in ("bang_left", "bang_right"):
        s = -1 if hair == "bang_left" else 1
        x_lo, x_hi = (cx + s * 1.15 * a, cx + s * 0.15 * a)
        hair_m |= ((xx >= min(x_lo, x_hi)) & (xx <= max(x_lo, x_hi))
                   & (yy >= y_top) & (yy <= y_top + 0.50 * b))
    elif hair in ("prop_left", "prop_right"):
        s = -1 if hair == "prop_left" else 1
        x_lo, x_hi = (cx + s * 1.85 * a, cx + s * 0.85 * a)
        hair_m |= ((xx >= min(x_lo, x_hi)) & (xx <= max(x_lo, x_hi))
                   & (yy >= y_top + 0.10 * b) & (yy <= y_chin + 0.30 * b))
    body |= hair_m

    truth = {"cx": float(cx), "y_chin": int(round(y_chin)), "shoulder": int(round(shoulder_y))}
    meta = {"k": k, "family": family, "world": world, "hair": hair}
    return {"body": body, "skin": skin, "truth": truth, "meta": meta}


def run(n=192):
    from head_anchor_core import anchors

    rows = []
    for k in range(n):
        c = make_case(k)
        r = anchors(c["body"], c["skin"], "h%d" % k)
        m = dict(c["meta"])
        if not r["ok"]:
            m["fail"] = r.get("error", "?")
            rows.append(m)
            continue
        t = c["truth"]
        m.update({
            "cx_err": round(r["cx"] - t["cx"], 1),
            "cx_tol": round(0.05 * r["face_max"], 1),
            "chin_err": int(r["y_chin"] - t["y_chin"]),
            "sh_err": int(r["shoulder"] - t["shoulder"]),
            "face_max": int(r["face_max"]),
        })
        rows.append(m)
    return rows


def summarize(rows):
    from collections import defaultdict
    ok = [r for r in rows if "fail" not in r]
    out = {"n": len(rows), "judged": len(ok), "fail_by": {}, "hair": {}, "family": {}}
    for r in rows:
        if "fail" in r:
            out["fail_by"][r["fail"]] = out["fail_by"].get(r["fail"], 0) + 1

    def agg(group):
        d = defaultdict(list)
        for r in ok:
            d[r[group]].append(r)
        res = {}
        for key, rs in sorted(d.items()):
            cx_bad = sum(1 for r in rs if abs(r["cx_err"]) > r["cx_tol"])
            chin_bad = sum(1 for r in rs if abs(r["chin_err"]) > 3)
            sh_bad = sum(1 for r in rs if abs(r["sh_err"]) > 8)
            res[key] = {"n": len(rs), "cx_bad": cx_bad, "chin_bad": chin_bad, "sh_bad": sh_bad,
                        "cx_max": max(abs(r["cx_err"]) for r in rs),
                        "chin_max": max(abs(r["chin_err"]) for r in rs),
                        "sh_max": max(abs(r["sh_err"]) for r in rs)}
        return res

    out["hair"] = agg("hair")
    out["family"] = agg("family")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hair_shape_probe")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--n", type=int, default=192)
    a = ap.parse_args(argv)
    rows = run(a.n)
    s = summarize(rows)
    if a.json:
        print(json.dumps({"summary": s, "rows": rows}, ensure_ascii=False, indent=1))
        return 0
    print(f"判出 {s['judged']}/{s['n']}   拒判: {s['fail_by']}")
    print(f"{'发饰':14s} {'n':>3s} {'cx超差':>6s} {'下巴>3px':>8s} {'肩>8px':>7s} {'cxMax':>6s} {'chinMax':>7s} {'shMax':>5s}")
    for k, v in s["hair"].items():
        print(f"{k:14s} {v['n']:3d} {v['cx_bad']:6d} {v['chin_bad']:8d} {v['sh_bad']:7d} "
              f"{v['cx_max']:6.1f} {v['chin_max']:7d} {v['sh_max']:5d}")
    print(f"\n{'头型':10s} {'n':>3s} {'cx超差':>6s} {'下巴':>5s} {'肩':>4s}")
    for k, v in s["family"].items():
        print(f"{k:10s} {v['n']:3d} {v['cx_bad']:6d} {v['chin_bad']:5d} {v['sh_bad']:4d}")
    return 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    raise SystemExit(main())
