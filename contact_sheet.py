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




INFO_BG = (252, 252, 253)
INFO_LINE = (218, 219, 226)
INFO_TITLE = (40, 40, 48)
CURVE = {"left": (28, 116, 196), "right": (198, 78, 52),
         "front": (26, 148, 92), "back": (132, 84, 184)}


def dashed(draw, xy0, xy1=None, fill=(120, 180, 210), dash=7, gap=5, width=1):
    """只画水平/垂直虚线；信息卡的等比线不压住模型轮廓。"""
    if xy1 is None or (isinstance(xy1, tuple) and len(xy1) == 3):
        if isinstance(xy1, tuple) and len(xy1) == 3:
            fill = xy1
        x0, y0, x1, y1 = xy0
    else:
        x0, y0 = xy0
        x1, y1 = xy1
    if x0 == x1:
        step = dash + gap
        for y in range(min(y0, y1), max(y0, y1), step):
            draw.line([x0, y, x0, min(y + dash, max(y0, y1))], fill=fill, width=width)
    else:
        step = dash + gap
        for x in range(min(x0, x1), max(x0, x1), step):
            draw.line([x, y0, min(x + dash, max(x0, x1)), y1], fill=fill, width=width)


def draw_info(d, info, box, fonts):
    """右栏信息卡：几何表 + 纵坐标分布 + 判据摘要。"""
    x0, y0, w, h = box
    f_h, f_cap, f_s, f_x = fonts
    compact = h < 900
    inner = w - 28
    x = x0 + 14
    y = y0 + 12
    d.rectangle([x0, y0, x0 + w, y0 + h], fill=INFO_BG, outline=INFO_LINE)

    d.text((x, y), "VIEW INFO", fill=FG, font=f_h)
    y += 30
    sub = info.get("subtitle") or ""
    d.text((x, y), fit_text(d, sub, f_s, inner), fill=SUB, font=f_s)
    y += 22
    verdict = str(info.get("verdict") or "")
    vcol = FAILC if verdict.upper().startswith("FAIL") else OKC
    d.text((x, y), f"判词 {verdict}", fill=vcol, font=f_cap)
    y += 26
    d.line([x, y, x + inner, y], fill=INFO_LINE)
    y += 12

    d.text((x, y), "VIEW GEOMETRY", fill=INFO_TITLE, font=f_cap)
    y += 22
    views = info.get("views") or {}
    order = list(info.get("view_order") or []) or (
        [v for v in ("left", "right", "front", "back") if v in views] +
        [v for v in views if v not in ("left", "right", "front", "back")])
    for v in order:
        meta = views[v]
        d.text((x, y), v, fill=INFO_TITLE, font=f_cap)
        if compact:
            d.text((x + 50, y), f"bbox {meta['bbox'][0]}–{meta['bbox'][2]} / "
                                  f"{meta['bbox'][1]}–{meta['bbox'][3]} · "
                                  f"fg {meta['fg_frac'] * 100:.1f}% · comp {meta['ncomp']}",
                   fill=SUB, font=f_x)
            y += 25
        else:
            d.text((x + 50, y), f"bbox {meta['bbox'][0]}–{meta['bbox'][2]} / "
                                  f"{meta['bbox'][1]}–{meta['bbox'][3]}", fill=SUB, font=f_x)
            y += 17
            d.text((x + 50, y), f"fg {meta['fg_frac'] * 100:.1f}% · comp {meta['ncomp']}",
                   fill=SUB, font=f_x)
            y += 24
    d.line([x, y - 2, x + inner, y - 2], fill=INFO_LINE)
    y += 10

    d.text((x, y), "Y-PROFILE / 纵坐标分布", fill=INFO_TITLE, font=f_cap)
    y += 22
    size = float(info.get("size") or 1024)
    plot_x = x + 34
    plot_w = inner - 34
    plot_y = y
    plot_h = 120 if compact else 276
    d.rectangle([plot_x, plot_y, plot_x + plot_w, plot_y + plot_h],
                outline=(232, 233, 238), fill=(255, 255, 255))
    for k in range(5):
        gy = plot_y + int(plot_h * k / 4)
        dashed(d, [plot_x, gy, plot_x + plot_w, gy], (238, 239, 243), dash=4, gap=4)
        d.text((x + 1, gy - 6), str(int(size * (4 - k) / 4)), fill=SUB, font=f_x)
    for k in range(5):
        gx = plot_x + int(plot_w * k / 4)
        dashed(d, [gx, plot_y, gx, plot_y + plot_h], (238, 239, 243), dash=4, gap=4)
    profiles = info.get("profiles") or {}
    for v in order:
        vals = profiles.get(v) or []
        if not vals:
            continue
        n = len(vals)
        pts = [(plot_x + min(1.0, float(val)) * plot_w,
                plot_y + (1.0 - (i + 0.5) / n) * plot_h) for i, val in enumerate(vals)]
        d.line(pts, fill=CURVE.get(v, (90, 90, 100)), width=2)
    ly = plot_y + plot_h + 10
    for i, v in enumerate(order):
        lx = x + (i % 2) * (inner // 2)
        yy = ly + (i // 2) * 17
        d.line([lx, yy + 7, lx + 14, yy + 7], fill=CURVE.get(v, (90, 90, 100)), width=3)
        d.text((lx + 19, yy), v, fill=SUB, font=f_x)
    y = ly + 2 * 17 + 12

    d.text((x, y), "CHECK DIGEST", fill=INFO_TITLE, font=f_cap)
    y += 22
    for c in info.get("checks") or []:
        lv = str(c.get("level") or "")
        col = FAILC if lv == "fail" else (176, 120, 30) if lv == "warn" else OKC
        msg = f"{c.get('id', '')} {lv} {c.get('summary') or c.get('cause') or ''}".strip()
        d.text((x, y), fit_text(d, msg, f_x, inner), fill=col, font=f_x)
        y += 15 if compact else 18
    y += 4
    d.line([x, y, x + inner, y], fill=INFO_LINE)
    y += 10
    a = info.get("anchors") or {}
    d.text((x, y), "ANCHOR / 等比", fill=INFO_TITLE, font=f_cap)
    y += 22
    c4 = a.get("c4") or {}
    c4s = " / ".join(f"{k} {c4[k]}" for k in ("left", "right", "front", "back") if k in c4) or "?"
    head = a.get("c3", {}).get("head_frac")
    heads = f"{float(head) * 100:.0f}%" if isinstance(head, (int, float)) else "?"
    lines = [
        f"top {a.get('top', '?')} / bottom {a.get('bottom', '?')} · height {a.get('height', '?')} px",
        f"canvas {a.get('canvas', '?')}² · C1 tol {a.get('c1', {}).get('tol', '?')} px",
        f"C1 dtop {a.get('c1', {}).get('dtop', '?')} / dbot {a.get('c1', {}).get('dbot', '?')}",
        (f"C3 body {a.get('c3', {}).get('iou')} / full {a.get('c3', {}).get('iou_full')}"
         f" · head-crop {heads}") if a.get('c3', {}).get('iou') is not None
        else "C3 n/a（需要 left+right）",
        f"C4 comps {c4s}",
        f"C6 ΔE max {a.get('c6', {}).get('deltae_max', '?')}"
        f" / mean {a.get('c6', {}).get('mean_color_deltae_max', '?')}",
    ]
    if compact:
        lines = [
            lines[0],
            f"{lines[1]} · C1 dtop {a.get('c1', {}).get('dtop', '?')} / dbot {a.get('c1', {}).get('dbot', '?')}",
            lines[3],
            lines[4],
            lines[5],
        ]
    for line in lines:
        d.text((x, y), fit_text(d, line, f_x, inner), fill=SUB, font=f_x)
        y += 15 if compact else 18
    y += 4
    d.text((x, y), "GUIDE 线 = 顶/底 + 25/50/75% + 中轴；曲线 = 每行前景宽度", fill=SUB, font=f_x)


def draw_guides(d, pos, n_rows, n_cols, tile_w, tile_h, info):
    """在四格上叠加等高分度线：top/bottom 共用，中轴共用。"""
    size = float(info.get("size") or tile_h)
    g = info.get("guides") or {}
    top = int(float(g.get("top", 0)) * tile_h / size)
    bot = int(float(g.get("bottom", size)) * tile_h / size)
    for i in range(n_rows):
        for j in range(n_cols):
            x, y = pos[i * n_cols + j]
            for yy in (top, bot):
                dashed(d, [x + 2, y + yy, x + tile_w - 3, y + yy],
                       fill=(118, 186, 214), dash=8, gap=6)
            # 体高 25/50/75% 等比线：只画在身体区间内，不拿画布中线冒充。
            for frac in (0.25, 0.50, 0.75):
                yy = top + int((bot - top) * frac)
                dashed(d, [x + 2, y + yy, x + tile_w - 3, y + yy],
                       fill=(174, 202, 220), dash=5, gap=6)
            dashed(d, [x + tile_w // 2, y + 2, x + tile_w // 2, y + tile_h - 3],
                   fill=(190, 205, 218), dash=4, gap=7)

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
    ap.add_argument("--info-w", type=int, default=0,
                    help="右栏信息卡宽度；0 = 关闭。index 里没有 info 时忽略")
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
    f_x = ImageFont.truetype(font_path, 11) if font_path else f_cap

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
        base_W, H, pos = layout(len(page_rows), len(cols), tile_w, tile_h, cap_h, pad, header_h)
        info_w = a.info_w if doc.get("info") else 0
        W = base_W + (info_w + pad if info_w else 0)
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
                    d.rectangle([x, y, x + tile_w - 1, y + tile_h - 1], outline=(222, 223, 228))
                else:
                    d.rectangle([x, y, x + tile_w - 1, y + tile_h - 1], fill=MISS)
                    d.text((x + 10, y + tile_h // 2 - 8), "MISSING %s" % v, fill=FG, font=f_s)
                    d.rectangle([x, y, x + tile_w - 1, y + tile_h - 1], outline=(222, 223, 228))
                    missing.append((r.get("state"), v))
                d.rectangle([x, y + tile_h, x + tile_w - 1, y + tile_h + cap_h - 1], fill=CAP_BG)
                cap = fit_text(d, tile_caption(r, v), f_cap, tile_w - 16)
                d.text((x + 8, y + tile_h + 10), cap, fill=FG, font=f_cap)

        if info_w:
            draw_guides(d, pos, len(page_rows), len(cols), tile_w, tile_h, doc["info"])
            draw_info(d, doc["info"],
                      (base_W + pad // 2, pad, info_w, H - 2 * pad),
                      (f_h, f_cap, f_s, f_x))

        im.save(out_p)
        made.append(out_p)
        print("SHEET %s（%d 行 × %d 列%s%s）"
              % (out_p, len(page_rows), len(cols),
                 "，缺 %d 格" % len(missing) if missing else "",
                 "，信息卡 %dpx" % info_w if info_w else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
