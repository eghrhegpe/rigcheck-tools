# -*- coding: utf-8 -*-
"""contact_sheet.py — 把一批渲染图拼成「一张能看懂的对照表」（PIL，系统 python）

    python3 _rigcheck/contact_sheet.py --index tiles/index.json --out sheet.png \
        [--cols 3] [--tile-w 1024] [--title "…"] [--subtitle "…"]

为什么要有：`pose_shot` 拼的 sheet 只能拼「同一状态不同视角」的方格，图上一行字都没有。
状态一多（十几根骨 × 四视角），看的人不知道哪格是「左臂上抬 90°」还是「左臂后摆 60°」，
只能回去翻命令——这正是「抽象表达不出来」的那部分信息被丢掉了。

视图顺序：单状态四视图由 `diagnostic_order()` 统一排成 left/right、front/back；
本工具只做一件事：**每格带标题**（状态名/视角/读数），并在表头放判词。
输入 `index.json`（由 `bind_views.py` 产出）：

    {"title": "...", "verdict": "...", "columns": ["front", "right", ...],
     "rows": [{"state": "L_up90", "bone": "DEF-upper_arm.L", "deg": 90,
               "read": "max 26.7mm / 4596v",
               "tiles": {"front": "…/x_front.png", "right": "…"}}]}

只读 PNG，不改渲染结果；缺图的那格画成灰底 + `MISSING`，绝不悄悄跳过（少一格会被看成没缺陷）。
"""
import argparse
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
BG = (245, 246, 248)
CAP_BG = (255, 255, 255)
FG = (26, 26, 30)
SUB = (105, 105, 112)
MISS = (208, 208, 212)
FAILC = (176, 32, 32)
OKC = (22, 120, 60)


def tile_caption(row, view):
    """一格标题：显式 labels > 状态 + 视角 + 读数（纯字符串，单测钉住）。"""
    labels = row.get("labels") or {}
    if view in labels:
        return str(labels[view])[:120]
    parts = [str(row.get("state", "?"))]
    if row.get("bone"):
        parts.append(str(row["bone"]).replace("DEF-", ""))   # 前缀人人一样，占地方
    if row.get("deg") is not None:
        parts.append("%+g°" % float(row["deg"]))
    parts.append(str(view))
    head = " · ".join(parts)
    read = row.get("read")
    return head + ("｜" + str(read) if read else "")


def fit_text(draw, text, font, max_w):
    """超宽标题裁到 max_w 内并加省略号（标题跑进隔壁格 = 把别人那格的信息盖掉）。"""
    if draw.textlength(text, font=font) <= max_w:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if draw.textlength(text[:mid] + ell, font=font) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + ell


VIEW_PAIRS = ("left", "right", "front", "back")


def diagnostic_order(views):
    """单状态四视图证据表的格子顺序：left/right 同排，front/back 同排。

    2×2 按 canonical 顺序直切会把 left/right 放到对角，C3 镜像对没法一眼对照；
    这里只决定格子里放谁，不改 2×2 尺寸。非四视图原样返回。
    """
    vs = list(views)
    if len(vs) == 4 and all(v in vs for v in VIEW_PAIRS):
        return list(VIEW_PAIRS)
    return vs


def layout(n_rows, n_cols, tile_w, tile_h, cap_h, pad, header_h):
    """返回 (W, H, 每格的 (x, y) 左上角)。行=状态，列=视角。"""
    W = pad + n_cols * (tile_w + pad)
    H = header_h + pad + n_rows * (tile_h + cap_h + pad)
    pos = []
    for r in range(n_rows):
        for c in range(n_cols):
            x = pad + c * (tile_w + pad)
            y = header_h + pad + r * (tile_h + cap_h + pad)
            pos.append((x, y))
    return W, H, pos


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cols", type=int, default=0)
    ap.add_argument("--tile-w", type=int, default=1024, help="12-07 统一单格 1024²")
    ap.add_argument("--title", default="")
    ap.add_argument("--subtitle", default="")
    ap.add_argument("--max-rows", type=int, default=2,
                    help="每页最多几行；超过则分页 _p1/_p2…（12-07 每页 2×2 格 = 2048²，避免长条）")
    a = ap.parse_args(argv)

    with open(a.index, encoding="utf-8") as f:
        doc = json.load(f)
    rows = doc.get("rows") or []
    cols = doc.get("columns") or []
    if not rows or not cols:
        print("index 里没有 rows/columns", file=sys.stderr)
        return 2
    if a.cols:
        cols = cols[:a.cols]

    font_path = next((p for p in FONT_CANDIDATES if os.path.exists(p)), None)
    f_cap = ImageFont.truetype(font_path, 15) if font_path else ImageFont.load_default()
    f_h = ImageFont.truetype(font_path, 22) if font_path else f_cap
    f_s = ImageFont.truetype(font_path, 14) if font_path else f_cap

    # 先按第一张有效图定比例
    ratio = 0.75
    for r in rows:
        for v in cols:
            p = (r.get("tiles") or {}).get(v)
            if p and os.path.exists(p):
                im = Image.open(p)
                ratio = im.height / max(1, im.width)
                break
        else:
            continue
        break
    tile_w = a.tile_w
    tile_h = int(round(tile_w * ratio))
    cap_h, pad, header_h = 40, 12, 74

    # 12-07 分页：8 状态 × 1 视角曾拼成 792×8694（1:11），视觉模型缩到 1024 长边后每格只剩 ~120px。
    # 每页最多 max_rows 行；多页写 <stem>_p1.png / _p2.png…，每页尺寸一致。
    page_size = len(rows) if a.max_rows <= 0 else a.max_rows
    pages = [rows[i:i + page_size] for i in range(0, len(rows), page_size)]
    stem, ext = os.path.splitext(a.out)
    made = []
    for pi, page_rows in enumerate(pages, 1):
        out_p = a.out if len(pages) == 1 else "%s_p%d%s" % (stem, pi, ext or ".png")
        W, H, pos = layout(len(page_rows), len(cols), tile_w, tile_h, cap_h, pad, header_h)
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)

        title = a.title or doc.get("title") or ""
        verdict = doc.get("verdict") or ""
        d.text((pad, 12), title, fill=FG, font=f_h)
        if len(pages) > 1:
            d.text((W - pad - 120, 12), "第 %d/%d 页" % (pi, len(pages)), fill=SUB, font=f_s)
        vcol = FAILC if str(verdict).upper().startswith("FAIL") else OKC
        if verdict:
            d.text((pad, 40), "判词 %s" % verdict, fill=vcol, font=f_cap)
        sub = a.subtitle or doc.get("subtitle") or ""
        if sub:
            d.text((pad + 150, 42), sub, fill=SUB, font=f_s)

        missing = []
        for i, r in enumerate(page_rows):
            for j, v in enumerate(cols):
                x, y = pos[i * len(cols) + j]
                src = (r.get("tiles") or {}).get(v)
                if src and os.path.exists(src):
                    t = Image.open(src).convert("RGB").resize((tile_w, tile_h), Image.LANCZOS)
                    im.paste(t, (x, y))
                else:
                    d.rectangle([x, y, x + tile_w - 1, y + tile_h - 1], fill=MISS)
                    d.text((x + 10, y + tile_h // 2 - 8), "MISSING %s" % v, fill=FG, font=f_s)
                    missing.append((r.get("state"), v))
                d.rectangle([x, y + tile_h, x + tile_w - 1, y + tile_h + cap_h - 1], fill=CAP_BG)
                cap = fit_text(d, tile_caption(r, v), f_cap, tile_w - 16)
                d.text((x + 8, y + tile_h + 10), cap, fill=FG, font=f_cap)

        im.save(out_p)
        made.append(out_p)
        print("SHEET %s（%d 行 × %d 列%s）"
              % (out_p, len(page_rows), len(cols), "，缺 %d 格" % len(missing) if missing else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
