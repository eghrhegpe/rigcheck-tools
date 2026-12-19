# -*- coding: utf-8 -*-
"""heat_legend.py — 位移热力图的色标条（图例）。

背景（docs/1003 §550、ADR §十七）：
  出图时只在终端打 `HEAT` 行、json 里记 `heat.max_mm`，图本身没有色标条；
  `legend_render.py` 2026-12-08 已退役（零调用方），`bind_views` 里的 bpy 文字版也关了
  （Workbench 工作室光下白字打灰底看不见）。于是「图上的黄到底是多少 mm」只能靠对读。

口径：色标必须与 `bind/bind_views.py:_paint_heat` **同源**，否则图例是假证据。
  这里直接 import `core/heat_palette.py`（该模块就是从那三行公式抽出来的唯一定义）。

用法：
  python3 _rigcheck/heat_legend.py --vmax 10 --gate 9 --out legend.png
  python3 _rigcheck/heat_legend.py --vmax 10 --gate 9 --tile tile.png --out tile_legend.png
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.heat_palette import heat_color  # noqa: E402

FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
FONT_B = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"


def _font(size, bold=False):
    path = FONT_B if bold else FONT
    if not os.path.exists(path):
        path = FONT
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def draw_legend(width=1024, height=124, vmax=10.0, gate=None, unit="mm", title="位移"):
    img = Image.new("RGB", (width, height), (250, 250, 248))
    d = ImageDraw.Draw(img)
    f_title = _font(19, bold=True)
    f_tick = _font(15)
    f_small = _font(14)

    x0, x1 = 76, width - 76
    y0, y1 = 60, 86
    ramp = heat_color(np.linspace(0, 1, x1 - x0 + 1))
    for i in range(x1 - x0 + 1):
        c = tuple(int(round(v * 255)) for v in ramp[i])
        d.line([(x0 + i, y0), (x0 + i, y1)], fill=c)
    d.rectangle([x0 - 1, y0 - 1, x1 + 1, y1 + 1], outline=(120, 120, 120))

    d.text((x0, 6), "%s（%s）｜0 → %.1f %s" % (title, unit, vmax, unit), font=f_title, fill=(30, 30, 30))

    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        x = x0 + int(frac * (x1 - x0))
        d.line([(x, y1 + 1), (x, y1 + 7)], fill=(90, 90, 90))
        label = "%.1f" % (frac * vmax)
        w = d.textlength(label, font=f_tick)
        d.text((x - w / 2, y1 + 10), label, font=f_tick, fill=(40, 40, 40))

    if gate is not None and 0 < gate < vmax:
        gx = x0 + int(gate / vmax * (x1 - x0))
        d.polygon([(gx - 6, y0 - 10), (gx + 6, y0 - 10), (gx, y0 - 2)], fill=(20, 20, 20))
        d.line([(gx, y0 - 10), (gx, y0 - 1)], fill=(20, 20, 20), width=2)
        gl = "闸 %.1f %s" % (gate, unit)
        gw = d.textlength(gl, font=f_small)
        d.text((min(max(gx - gw / 2, x0), x1 - gw), 34), gl, font=f_small, fill=(20, 20, 20))

    note = "色标与 _paint_heat 同源"
    d.text((x1 - d.textlength(note, font=f_small), 8), note, font=f_small, fill=(120, 120, 120))
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vmax", type=float, required=True, help="热力量程上限（mm，对应红色）")
    ap.add_argument("--gate", type=float, default=None, help="闸线（mm），画在色带上")
    ap.add_argument("--unit", default="mm")
    ap.add_argument("--title", default="位移")
    ap.add_argument("--width", type=int, default=1024)
    ap.add_argument("--tile", help="要拼图的单格 PNG（宽会被对齐到 --width）")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    legend = draw_legend(a.width, 124, a.vmax, a.gate, a.unit, a.title)
    if a.tile:
        base = Image.open(a.tile).convert("RGB")
        if base.width != a.width:
            base = base.resize((a.width, int(base.height * a.width / base.width)))
        canvas = Image.new("RGB", (a.width, base.height + legend.height), (255, 255, 255))
        canvas.paste(base, (0, 0))
        canvas.paste(legend, (0, base.height))
        canvas.save(a.out)
        print("LEGEND %s  tile=%dx%d + legend %dx%d" % (a.out, base.width, base.height, a.width, legend.height))
    else:
        legend.save(a.out)
        print("LEGEND %s %dx%d" % (a.out, a.width, legend.height))


if __name__ == "__main__":
    main()
