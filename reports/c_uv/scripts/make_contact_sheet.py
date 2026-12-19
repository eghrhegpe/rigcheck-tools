#!/usr/bin/env python3
"""把 high / R1 / R2 / R4 渲染拼成对照联系表：每行一个资产，每列一条路线。"""
import json
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = "/home/user/dev/AI-3d-model-library/upstream/bench-2026-12-19/round2/C"
FIG = os.path.join(ROOT, "figures")
UIDS = ["U005", "U034", "U022"]
COLS = ["high", "R1", "R2", "R4"]
CELL = 300
PAD = 24
LABEL = 34


def load(uid, col):
    return Image.open(os.path.join(FIG, "%s__%s.png" % (uid, col))).convert("RGB")


def main():
    rows = len(UIDS)
    W = PAD + len(COLS) * (CELL + PAD)
    H = PAD + rows * (CELL + LABEL + PAD)
    sheet = Image.new("RGB", (W, H), (235, 237, 240))
    dr = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 18)
    except Exception:
        font = ImageFont.load_default()

    for ri, uid in enumerate(UIDS):
        rep = json.load(open(os.path.join(FIG, "%s__render.json" % uid)))
        for ci, col in enumerate(COLS):
            img = load(uid, col)
            img.thumbnail((CELL, CELL))
            x = PAD + ci * (CELL + PAD)
            y = PAD + ri * (CELL + LABEL + PAD)
            sheet.paste(img, (x, y))
            tag = col if col == "high" else "%s MAD=%s" % (col, rep[col]["mad"])
            dr.text((x, y + CELL + 4), "%s · %s" % (uid, tag), fill=(20, 20, 20), font=font)
    out = os.path.join(FIG, "compare_sheet.png")
    sheet.save(out)
    print("WROTE", out)


if __name__ == "__main__":
    main()
