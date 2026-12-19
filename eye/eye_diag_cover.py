# AI生成
"""eye_diag_cover.py — 覆盖量：件按设定行程露出来后，自己的投影框里"真的有卡"的比例。

为什么单独一件：渲染两版（无卡 / 有卡推出去）在 Blender 侧出图，逐像素差要 PIL，
而 Blender 里没有 PIL。所以本件跑在系统 python，只做一件事：
  在 json 的 pts 凸包内数「两图 diff > 阈值的像素」，得 cover_px / cover%（写回 json）。

口径（写死）：
  - 分母 = 件投影凸包的像素数（同样来自 json 的 pts，与标注图同源）
  - 分子 = 两图在该凸包内 diff>阈值 的像素数
  - 只报"件自己盖住了多少投影面积"，不判"盖住的是不是眼睛"——那是目视的事
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

import argparse
import json
import os
import sys
from pathlib import Path

from proc_io import read_json, write_json  # noqa: E402
import rigcheck_util  # noqa: E402

rigcheck_util.ensure_utf8_stdio()
from eye.eye_diag_core import cover_ratio, hull2d  # noqa: E402
from eye.eye_diag_core import classify as core_classify  # noqa: E402

from PIL import Image, ImageChops, ImageDraw

DIFF_THRESHOLD = 6   # 0-255；低于此视为同一像素（渲染噪点/AA）


def _cover_in_hull(diff_img, hull, size, diff_threshold: int) -> tuple[int, int]:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).polygon(hull, fill=255)
    inter = ImageChops.multiply(diff_img, mask)
    return sum(1 for v in mask.getdata() if v), sum(1 for v in inter.getdata() if v)


def sweep_series(base_png: str, sweep_files: dict, readings, hull_scale=(1.0, 1.0),
                 diff_threshold: int = DIFF_THRESHOLD) -> dict:
    """逐档覆盖曲线：{件名: [{offset_mm, cover, cover_px, hull_px}]}。

    sweep 图是半分辨率的，所以**把底图缩到 sweep 尺寸**再比（不是把 sweep 放大）：
    放大只会让边缘插值出假差异，而且坐标系一歪，凸包就对不上。
    """
    base = Image.open(base_png).convert("RGB")
    first = next(iter(sorted(sweep_files.items(), key=lambda kv: float(kv[0]))), None)
    if first is None:
        return {}
    ref_size = Image.open(first[1]).convert("RGB").size
    if base.size != ref_size:
        base = base.resize(ref_size, Image.BILINEAR)
    out = {}
    for r in readings:
        hull = hull2d([(p["px"][0] * hull_scale[0], p["px"][1] * hull_scale[1])
                       for p in r.get("pts") or []])
        if len(hull) < 3:
            continue
        series = []
        for off, path in sorted(sweep_files.items(), key=lambda kv: float(kv[0])):
            b = Image.open(path).convert("RGB")
            if b.size != base.size:
                b = b.resize(base.size, Image.BILINEAR)
            diff = ImageChops.difference(base, b).convert("L").point(
                lambda v: 255 if v > diff_threshold else 0)
            hull_px, cov_px = _cover_in_hull(diff, hull, base.size, diff_threshold)
            series.append({"offset_mm": float(off), "cover": cover_ratio(cov_px, hull_px),
                           "cover_px": cov_px, "hull_px": hull_px})
        if series:
            out[r["part"]] = series
    return out


def compute(json_path: str, base_png: str, parts_png: str, diff_threshold: int = DIFF_THRESHOLD) -> dict:
    data = read_json(Path(json_path))
    a = Image.open(base_png).convert("RGB")
    b = Image.open(parts_png).convert("RGB")
    if a.size != b.size:
        print(f"× 两版尺寸不一致：base{a.size} parts{b.size}", file=sys.stderr)
        return {}
    diff = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > diff_threshold else 0)
    w, h = a.size
    out = {}
    for r in data.get("readings") or []:
        hull = hull2d([p["px"] for p in r.get("pts") or []])
        if len(hull) < 3:
            r["cover"] = None
            r["cover_px"] = 0
            r["hull_px"] = 0
            continue
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).polygon(hull, fill=255)
        inter = ImageChops.multiply(diff, mask)
        hull_px = sum(1 for v in mask.getdata() if v)
        cov_px = sum(1 for v in inter.getdata() if v)
        r["hull_px"] = hull_px
        r["cover_px"] = cov_px
        r["cover"] = cover_ratio(cov_px, hull_px)
        out[r["part"]] = {"hull_px": hull_px, "cover_px": cov_px, "cover": r["cover"]}
    write_json(Path(json_path), data, indent=1)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--base", required=True, help="无卡底图（<shot>.base.png）")
    ap.add_argument("--parts", required=True, help="卡片按行程推出后的图（<shot>.png）")
    ap.add_argument("--diff", type=int, default=DIFF_THRESHOLD)
    a = ap.parse_args()
    for p in (a.json, a.base, a.parts):
        if not Path(p).is_file():
            print(f"用法错误：找不到 {p}", file=sys.stderr)
            return 2
    b, c = Image.open(a.base).convert("RGB"), Image.open(a.parts).convert("RGB")
    if b.size != c.size:
        print(f"× 两版尺寸不一致：base{b.size} parts{c.size}", file=sys.stderr)
        return 2
    res = compute(a.json, a.base, a.parts, a.diff)
    data = read_json(Path(a.json))
    sweep_files = data.get("sweep_files") or {}
    if sweep_files:
        sw = data.get("sweep_res") or data["stats"]["cam"]["res"]
        scale = (sw[0] / data["stats"]["cam"]["res"][0], sw[1] / data["stats"]["cam"]["res"][1])
        series = sweep_series(a.base, sweep_files, data.get("readings") or [], scale, a.diff)
        for r in data.get("readings") or []:
            if r["part"] in series:
                r["sweep"] = series[r["part"]]
        # sweep 是渲染后才有的事实，判据要在这里重算一遍（否则 verdict 看不到曲线）
        cls = core_classify(data["readings"], data["stats"].get("pose_deg", 20.0),
                            data["stats"]["cam"].get("shift_mm"))
        data["ok"], data["verdict"], data["codes"] = cls["ok"], cls["verdict"], cls["codes"]
        write_json(Path(a.json), data, indent=1)
        for part, s in series.items():
            on = next((x["offset_mm"] for x in s if x["cover"] >= 0.05), None)
            print(f"  {part}: 起效 {on}mm（" + " ".join(f"{x['offset_mm']:g}→{x['cover']}" for x in s) + "）")
    for part, v in res.items():
        print(f"  {part}: 覆盖 {v['cover']}（{v['cover_px']}/{v['hull_px']}px）")
    if not res:
        print("  覆盖量：无有效投影框（跳过）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
