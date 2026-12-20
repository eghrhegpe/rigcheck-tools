# -*- coding: utf-8 -*-
"""shot_diff_pk.py — 像素差口径 PK：shot_diff vs 朴素 numpy vs ImageMagick（2026-12-07）

    python3 _rigcheck/papers/shot_diff_pk.py --a before.png --b after.png [--outdir /tmp/pk]
        [--md pk.md] [--json pk.json]

为什么：候选卡说 shot_diff 是"报告项"，但没人把它和既有口径摆在一起比过。这里用同一张
真实同帧对，派生四种情况（原样 / 移 1px / 移 2px / 加 σ=1 噪声 / 1px 竖裂缝），让三套
口径同时打分，看各自在哪一类上会骗人：

- 朴素 AE（任何像素差 1 就计数）：对 σ=1 噪声报 96%——噪声与真改动不可分，不能当闸门；
- RMSE/PSNR：2px 位移仍给 RMSE 8.7 / PSNR 29.3 的"正常"数字——不同帧照样出数；
- shot_diff：2px 转 INVALID（不出数），噪声下面积读数不动；但**面积统计看不见 1px 裂缝**，
  所以补了 max_abs_diff + hot_bbox（60px 裂缝面积 0.01%、max=137、bbox 1×60）。

裂缝位置自动挑：前景里最长连续段、RGB 方差最小的那一列，取段中 60px。只做分析、
不进闸门；ImageMagick 缺失就跳过对应列（标 N/A）。
"""
import tempfile
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np                     # noqa: E402
from PIL import Image                  # noqa: E402
from shot import shot_diff as sd                   # noqa: E402


def load_rgba(p):
    return np.asarray(Image.open(p).convert("RGBA"))


def save(arr, path):
    Image.fromarray(arr, "RGBA").save(path)
    return path


def shift(arr, dx):
    o = np.empty_like(arr)
    o[:] = arr
    if dx > 0:
        o[:, dx:] = arr[:, :-dx]
        o[:, :dx] = arr[:, :1]
    else:
        o[:, :dx] = arr[:, -dx:]
        o[:, dx:] = arr[:, -1:]
    return o


def add_noise(arr, sigma, seed=7):
    rng = np.random.default_rng(seed)
    o = arr.astype(np.float32)
    o[..., :3] += rng.normal(0, sigma, o[..., :3].shape)
    o = np.clip(o, 0, 255).astype(np.uint8)
    o[..., 3] = arr[..., 3]
    return o


def pick_scratch(arr, length=60):
    """前景里最长连续段 + 方差最小的一列；返回 (x, y0, y1)。找不到就抛错。"""
    fg = sd.fg_mask(arr)
    best = None
    for x in range(arr.shape[1]):
        col = fg[:, x]
        y0 = None
        for y in range(len(col) + 1):
            v = col[y] if y < len(col) else False
            if v and y0 is None:
                y0 = y
            if not v and y0 is not None:
                if y - y0 >= length:
                    var = float(arr[y0:y, x, :3].std())
                    if best is None or var < best[0]:
                        best = (var, x, y0, y - 1)
                y0 = None
    if best is None:
        raise RuntimeError("找不到 >=%dpx 的前景列" % length)
    _, x, y0, y1 = best
    mid = (y0 + y1) // 2
    a = max(y0, mid - length // 2)
    b = a + length - 1
    return x, a, b


def draw_scratch(arr, x, y0, y1):
    o = arr.copy()
    o[y0:y1 + 1, x, :3] = 255
    return o


def naive(a_p, b_p):
    a = np.asarray(Image.open(a_p).convert("RGB"), np.float32)
    b = np.asarray(Image.open(b_p).convert("RGB"), np.float32)
    d = np.abs(a - b)
    px = d.max(axis=2)
    return {
        "mean": round(float(d.mean()), 3),
        "rmse": round(float(np.sqrt(((a - b) ** 2).mean())), 3),
        "max": int(px.max()),
        "ae_pct": round(float((px > 0).mean()) * 100, 3),
    }


def im_metric(a_p, b_p, metric, fuzz=None):
    exe = "magick" if run_capture(["which", "magick"]).returncode == 0 else "compare"
    cmd = [exe, "-metric", metric]
    if fuzz:
        cmd += ["-fuzz", fuzz]
    cmd += [a_p, b_p, "null:"]
    r = run_capture(cmd)
    txt = (r.stderr or r.stdout).strip().splitlines()
    return txt[-1] if txt else "N/A"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="像素差口径 PK（只分析，不进闸门）")
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    ap.add_argument("--outdir", default=os.path.join(tempfile.gettempdir(), "pk"))
    ap.add_argument("--md", default=None)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)

    os.makedirs(a.outdir, exist_ok=True)
    A, B = load_rgba(a.a), load_rgba(a.b)
    if A.shape != B.shape:
        print("SIZE_MISMATCH %s vs %s" % (A.shape, B.shape))
        return 3

    x, y0, y1 = pick_scratch(A)
    print("PICK scratch x=%d y=%d..%d" % (x, y0, y1))

    cases = [
        ("real", a.a, a.b),
        ("shift1", a.a, save(shift(B, 1), os.path.join(a.outdir, "shift1.png"))),
        ("shift2", a.a, save(shift(B, 2), os.path.join(a.outdir, "shift2.png"))),
        ("noise1", a.a, save(add_noise(B, 1.0), os.path.join(a.outdir, "noise1.png"))),
        ("scratch", a.a, save(draw_scratch(B, x, y0, y1), os.path.join(a.outdir, "scratch.png"))),
    ]

    rows, md = [], []
    hdr = ("| case | shot_diff | mean | p95 | max | over32% | hot_px | hot_bbox | AE% | RMSE | IM AE | IM AE fz2 | IM RMSE | IM PSNR |\n"
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    md.append(hdr)
    for name, a_p, b_p in cases:
        rep = sd.report(a_p, b_p)
        m = rep.get("metrics", {})
        nv = naive(a_p, b_p)
        row = {
            "case": name, "verdict": rep.get("verdict"), "frame_check": rep.get("frame_check"),
            "shot_diff": m, "naive": nv,
            "im": {
                "AE": im_metric(a_p, b_p, "AE"),
                "AE_fuzz2": im_metric(a_p, b_p, "AE", "2%"),
                "RMSE": im_metric(a_p, b_p, "RMSE"),
                "PSNR": im_metric(a_p, b_p, "PSNR"),
            },
        }
        rows.append(row)
        md.append("| %s | %s | %.3f | %.1f | %.0f | %.3f | %d | %s | %.3f | %.3f | %s | %s | %s | %s |" % (
            name, row["verdict"], m.get("global_mean_abs_diff", 0), m.get("p95_abs_diff", 0),
            m.get("max_abs_diff", 0), m.get("over_ratio", 0) * 100, m.get("hot_px", -1),
            m.get("hot_bbox"), nv["ae_pct"], nv["rmse"], row["im"]["AE"],
            row["im"]["AE_fuzz2"], row["im"]["RMSE"], row["im"]["PSNR"]))

    text = "\n".join(md)
    print(text)
    if a.md:
        with open(a.md, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("MD", a.md)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"a": a.a, "b": a.b, "scratch": [x, y0, y1], "rows": rows}, f,
                      ensure_ascii=False, indent=1)
        print("JSON", a.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
