# AI生成
"""eyediag_cover.py — 覆盖量：件按设定行程露出来后，自己的投影框里"真的有卡"的比例。

为什么单独一件：渲染两版（无卡 / 有卡推出去）在 Blender 侧出图，逐像素差要 PIL，
而 Blender 里没有 PIL。所以本件跑在系统 python，只做一件事：
  在 json 的 pts 凸包内数「两图 diff > 阈值的像素」，得 cover_px / cover%（写回 json）。

口径（写死）：
  - 分母 = 件投影凸包的像素数（同样来自 json 的 pts，与标注图同源）
  - 分子 = 两图在该凸包内 diff>阈值 的像素数
  - 只报"件自己盖住了多少投影面积"，不判"盖住的是不是眼睛"——那是目视的事
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rigcheck_util  # noqa: E402

rigcheck_util.ensure_utf8_stdio()
from eyediag_core import cover_ratio, hull2d  # noqa: E402

from PIL import Image, ImageChops, ImageDraw

DIFF_THRESHOLD = 6   # 0-255；低于此视为同一像素（渲染噪点/AA）


def compute(json_path: str, base_png: str, parts_png: str, diff_threshold: int = DIFF_THRESHOLD) -> dict:
    data = json.loads(Path(json_path).read_text(encoding="utf-8"))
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
    Path(json_path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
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
    for part, v in res.items():
        print(f"  {part}: 覆盖 {v['cover']}（{v['cover_px']}/{v['hull_px']}px）")
    if not res:
        print("  覆盖量：无有效投影框（跳过）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
