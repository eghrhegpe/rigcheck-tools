# -*- coding: utf-8 -*-
"""legend_render.py — 分件图例（PIL 画，干净字体 + 色块 + 顶点数）

    python3 _rigcheck/legend_render.py --colors x_colors.json --out x_legend.png [--cols 6]

为什么不用 pose_shot 里的 bpy 文字版：3D FONT 受 Workbench 工作室光影响，
白字打在灰底上几乎看不见（实测渲出来一层雾），而且字号要被名字长度压到 11px 以下。
分件图例是**给人对照用的**，就该交给栅格字体画。

`--colors` 接受两种形状（向后兼容）：
  {"件名": [r,g,b]}                     ← pose_shot 早期输出
  {"件名": {"rgb": [r,g,b], "verts": n}} ← 2026-12-07 起（带顶点数，按大小排）
"""
import argparse
import json
import sys

from PIL import Image, ImageDraw, ImageFont

# 中文标题需要 CJK 字体；件名是 ASCII，DejaVu 就够。先找 CJK，找不到退回 DejaVu。
FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
PAD, ROW_H, SW, GAP = 14, 30, 22, 10
BG = (250, 250, 251)
FG = (28, 28, 32)
SUB = (110, 110, 118)


def load_colors(path):
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    out = {}
    for name, v in raw.items():
        if isinstance(v, dict):
            rgb, verts = v.get("rgb") or v.get("color"), v.get("verts")
        else:
            rgb, verts = v, None
        if not rgb or len(rgb) < 3:
            continue
        out[name] = (tuple(int(round(c * 255)) for c in rgb[:3]), verts)
    return out


def grid(cols, n):
    return max(1, min(int(cols), n)) if n else 1, (n + max(1, min(int(cols), n)) - 1) // max(1, min(int(cols), n))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--colors", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cols", type=int, default=6)
    ap.add_argument("--title", default="")
    a = ap.parse_args(argv)
    items = load_colors(a.colors)
    if not items:
        print("没有可画的件", file=sys.stderr)
        return 2
    order = sorted(items.items(), key=lambda kv: (-(kv[1][1] or 0), kv[0]))
    font_path = next((p for p in FONT_CANDIDATES if __import__("os").path.exists(p)), None)
    f = ImageFont.truetype(font_path, 15) if font_path else ImageFont.load_default()
    fs = ImageFont.truetype(font_path, 12) if font_path else f
    label_w = max(int(f.getlength(n)) for n, _ in order) + SW + GAP
    cols = max(1, min(a.cols, len(order)))
    rows = (len(order) + cols - 1) // cols
    W = PAD * 2 + cols * (label_w + PAD)
    title_h = 34 if a.title else 0
    H = PAD * 2 + title_h + rows * ROW_H
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    if a.title:
        d.text((PAD, PAD), a.title, fill=FG, font=f)
    for i, (name, (rgb, verts)) in enumerate(order):
        cx, cy = i % cols, i // cols
        x = PAD + cx * (label_w + PAD)
        y = PAD + title_h + cy * ROW_H
        d.rectangle([x, y + 4, x + SW, y + 4 + SW], fill=rgb, outline=(0, 0, 0))
        d.text((x + SW + GAP, y + 5), name, fill=FG, font=f)
        if verts:
            d.text((x + SW + GAP, y + 20), "%d v" % verts, fill=SUB, font=fs)
    im.save(a.out)
    print("LEGEND %s（%d 件，%d 列）" % (a.out, len(order), cols))
    return 0


if __name__ == "__main__":
    sys.exit(main())
