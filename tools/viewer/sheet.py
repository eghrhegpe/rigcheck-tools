# -*- coding: utf-8 -*-
"""tools/viewer/sheet.py — 拼图画布（PIL，系统 python，不依赖 bpy）：两种模式，一个 writer

    python3 _rigcheck/sheet.py --spec spec.json --out sheet.png            # --mode panels
    python3 _rigcheck/sheet.py --index idx.json --out sheet.png --tile-w 1024 [--info-w 420]   # --mode index

为什么单独成文件（2026-12-08 T3）：拼图在仓里有 5 份实现——`contact_sheet`（index 网格 +
信息卡，**已并入**）、`preview_sheet`（spec 网格 + 数据卡，**已并入**）、`legend_render`
（色块图例，已退役）、`shot_turnaround` 的 numpy 三联（归 T6）、簇外的 `vrt_report`。
本文件是「网格类」的唯一落点，两种模式共用一个 `layout_grid` / `fit_text` / `dashed`。

**不并进 shotlib**：Blender 自带 python **没有 PIL**（实测 `import PIL` → No module），
所以拼图只能在系统 python 子进程里跑；shotlib 是 bpy 侧底座，两者不能混。

- `panels`：spec 驱动，深底，每格「图 + 标签 + 读数」或纯数据卡（不贴图只写读数）。
- `index`：`bind_views` / `viewcompare` 的 index.json 驱动，浅底，每格带标题 + 判词表头，
  可选右栏信息卡（几何表 / 纵坐标分布曲线 / 判据摘要 / 等比线），超行分页 `_p1/_p2`。
"""
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

from proc_io import append_jsonl, read_json  # noqa: E402
from paths_hash import sha256_of  # noqa: E402
import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CJK_FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
]
FONT_CANDIDATES = [*CJK_FONT_CANDIDATES, "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
# --mode index（浅底，联系表）
BG = (245, 246, 248)
CAP_BG = (255, 255, 255)
FG = (26, 26, 30)
SUB = (105, 105, 112)
MISS = (208, 208, 212)
FAILC = (176, 32, 32)
OKC = (22, 120, 60)
# --mode panels（深底，出图预览）
P_BG = (24, 24, 28)
P_FG = (235, 235, 235)
P_DIM = (170, 170, 175)
P_ACC = (255, 120, 90)
P_TITLE_H = 56
P_LABEL_SIZE = 20
P_SUB_SIZE = 16
P_CARD_TITLE = 22
P_CARD_LINE = 17
P_FOOTER = 18
P_FOOTER_H = 24
# index 模式
INFO_BG = (252, 252, 253)
INFO_LINE = (218, 219, 226)
INFO_TITLE = (40, 40, 48)
CURVE = {"left": (28, 116, 196), "right": (198, 78, 52),
         "front": (26, 148, 92), "back": (132, 84, 184)}
VIEW_PAIRS = ("left", "right", "front", "back")
VISUAL_ORDER = ("front", "left", "back", "right")


def font(size, bold=False):
    """文字一律走本机 CJK 字体；找不到就退化到默认位图字体（不崩）。"""
    p = next((c for c in FONT_CANDIDATES if os.path.exists(c)), None)
    if p is None:
        return ImageFont.load_default()
    try:
        return ImageFont.truetype(p, size, index=1 if bold else 0)
    except Exception:
        return ImageFont.truetype(p, size)


def fit_text(draw, text, font_, max_w):
    """超宽标题裁到 max_w 内并加省略号（标题跑进隔壁格 = 把别人那格的信息盖掉）。"""
    if draw.textlength(text, font=font_) <= max_w:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if draw.textlength(text[:mid] + ell, font=font_) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + ell


def dashed(draw, xy0, xy1=None, fill=(120, 180, 210), dash=7, gap=5, width=1):
    """只画水平/垂直虚线；信息卡的等比线不压住模型轮廓。"""
    if xy1 is None or (isinstance(xy1, tuple) and len(xy1) == 3):
        if isinstance(xy1, tuple) and len(xy1) == 3:
            fill = xy1
        x0, y0, x1, y1 = xy0
    else:
        x0, y0 = xy0
        x1, y1 = xy1
    step = dash + gap
    if x0 == x1:
        for y in range(min(y0, y1), max(y0, y1), step):
            draw.line([x0, y, x0, min(y + dash, max(y0, y1))], fill=fill, width=width)
    else:
        for x in range(min(x0, x1), max(x0, x1), step):
            draw.line([x, y0, min(x + dash, max(x0, x1)), y1], fill=fill, width=width)


def layout_grid(n_rows, n_cols, tile_w, tile_h, cap_h, pad, header_h):
    """返回 (W, H, 每格的 (x, y) 左上角)。行=状态，列=视角。"""
    W = pad + n_cols * (tile_w + pad)
    H = header_h + pad + n_rows * (tile_h + cap_h + pad)
    pos = []
    for r in range(n_rows):
        for c in range(n_cols):
            pos.append((pad + c * (tile_w + pad), header_h + pad + r * (tile_h + cap_h + pad)))
    return W, H, pos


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


def diagnostic_order(views):
    """单状态四视图证据表的格子顺序：front/left 在上，back/right 在下。

    canonical 顺序（front,left,right,back）按 2×2 直切会把 back 放到右上，
    读起来像“先看侧脸再看后脑勺”。这里改成 Z 字阅读顺序（方案 A）：
    上排 front/left，下排 back/right；只决定拼图格位，不改证据索引的 canonical
    view_order（`vrt_index` / `shot_manifest` 仍是 front,left,right,back）。
    非四视图原样返回。
    """
    vs = list(views)
    if len(vs) == 4 and all(v in vs for v in VIEW_PAIRS):
        return list(VISUAL_ORDER)
    return vs


def tile_top_label(row, column_key):
    """图上方的大标签：从 labels 里取视图名，判词单独上色。"""
    label = str((row.get("labels") or {}).get(column_key) or
                row.get("state") or column_key)
    name = label.split("·", 1)[0].strip() or str(column_key)
    low = label.lower()
    status = ("FAIL" if "fail" in low else "WARN" if "warn" in low else
              "PASS" if "pass" in low else "")
    return name.upper(), status


# ---------------------------------------------------------------- index 模式

def _meta_lines(d, meta, font, inner):
    """抬头行装不下就按「·」折两行——宁可占两行，也别把时间截掉。"""
    if d.textlength(meta, font=font) <= inner:
        return [meta]
    parts = [p.strip() for p in meta.split(" · ")]
    if len(parts) < 3:
        return [fit_text(d, meta, font, inner)]
    best, cut = None, 1
    for i in range(1, len(parts)):
        w = max(d.textlength(" · ".join(parts[:i]), font=font),
                d.textlength(" · ".join(parts[i:]), font=font))
        if best is None or w < best:
            best, cut = w, i
    return [" · ".join(parts[:cut]), " · ".join(parts[cut:])]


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
    meta = str(info.get("meta") or "")
    if meta:
        for ln in _meta_lines(d, meta, f_x, inner):
            d.text((x, y), fit_text(d, ln, f_x, inner), fill=SUB, font=f_x)
            y += 17
    extra = str(info.get("extra") or "")
    if extra:
        d.text((x, y), fit_text(d, extra, f_x, inner), fill=SUB, font=f_x)
        y += 17
    verdict = str(info.get("verdict") or "")
    if verdict:
        vcol = FAILC if verdict.upper().startswith("FAIL") else OKC
        d.text((x, y), f"判词 {verdict}", fill=vcol, font=f_cap)
        y += 26
    page = info.get("page") or {}
    show_page = bool(page) and not (compact and h < 700)
    if show_page:
        d.text((x, y), f"PAGE {page.get('index', '?')}/{page.get('count', '?')}"
                         f" · {len(page.get('members') or [])}/{page.get('total', '?')} variants",
               fill=SUB, font=f_x)
        y += 18
    d.line([x, y, x + inner, y], fill=INFO_LINE)
    y += 12

    views = info.get("views") or {}
    if not views:
        ref = info.get("selfcheck")
        if ref:
            try:
                views = read_json(ref).get("views") or {}
            except (OSError, ValueError):
                views = {}
    # 没有几何读数（如 bind_views：单格标题自带 max mm）就不画空表头，省掉一行误导
    if not views:
        order = []
    else:
        d.text((x, y), "VIEW GEOMETRY", fill=INFO_TITLE, font=f_cap)
        y += 22
        order = list(info.get("view_order") or []) or (
            [v for v in VIEW_PAIRS if v in views] +
            [v for v in views if v not in VIEW_PAIRS])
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

    rig = info.get("rig") or {}
    pose = info.get("pose") or {}
    if rig or pose.get("hash"):
        d.text((x, y), "RIG / 骨骼", fill=INFO_TITLE, font=f_cap)
        y += 22
        if rig.get("error"):
            d.text((x, y), fit_text(d, "读数失败：" + str(rig["error"])[:60], f_x, inner), fill=FAILC, font=f_x)
            y += 18
        elif rig:
            d.text((x, y), f"armatures {rig.get('armatures', 0)} · bones {rig.get('bones', 0)}"
                            f"（DEF {rig.get('bones_def_named', 0)} / deform {rig.get('bones_deform', 0)}）",
                   fill=SUB, font=f_x)
            y += 17
            d.text((x, y), f"meshes {rig.get('meshes', 0)} · 带权重 {rig.get('meshes_weighted', 0)}"
                            f" · 骨骼修改器 {rig.get('meshes_armature_mod', 0)}",
                   fill=SUB, font=f_x)
            y += 17
        if pose.get("hash"):
            d.text((x, y), f"pose {pose['hash']}（{pose.get('mode') or '-'}）", fill=SUB, font=f_x)
            y += 17
        d.line([x, y - 2, x + inner, y - 2], fill=INFO_LINE)
        y += 10

    profiles = info.get("profiles") or {}
    if profiles:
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
            base = CURVE.get(v, (90, 90, 100))
            # 4 条线只做“整体外轮廓”参考：细线 + 向白底混合，避免抢单视图细节。
            soft = tuple(int(255 - (255 - c) * 0.55) for c in base)
            d.line(pts, fill=soft, width=1)
        ly = plot_y + plot_h + 10
        for i, v in enumerate(order):
            lx = x + (i % 2) * (inner // 2)
            yy = ly + (i // 2) * 17
            base = CURVE.get(v, (90, 90, 100))
            soft = tuple(int(255 - (255 - c) * 0.55) for c in base)
            d.line([lx, yy + 7, lx + 14, yy + 7], fill=soft, width=1)
            d.text((lx + 19, yy), v, fill=SUB, font=f_x)
        y = ly + 2 * 17 + 12

    if info.get("checks") or info.get("edge"):
        d.text((x, y), "CHECK DIGEST", fill=INFO_TITLE, font=f_cap)
        y += 22
        for c in info.get("checks") or []:
            lv = str(c.get("level") or "")
            col = FAILC if lv == "fail" else (176, 120, 30) if lv == "warn" else OKC
            msg = f"{c.get('id', '')} {lv} {c.get('summary') or c.get('cause') or ''}".strip()
            d.text((x, y), fit_text(d, msg, f_x, inner), fill=col, font=f_x)
            y += 15 if compact else 18
        edge = info.get("edge") or {}
        if edge:
            flagged = ", ".join(str(v) for v in (edge.get("flagged") or [])) or "none"
            d.text((x, y), fit_text(d, f"MAX EDGE {edge.get('max_px', '?')}px · "
                                         f"run {edge.get('max_run', '?')} · flagged {flagged}",
                                    f_x, inner), fill=SUB, font=f_x)
            y += 16
        y += 4
        d.line([x, y, x + inner, y], fill=INFO_LINE)
    y += 10
    a = info.get("anchors") or {}
    if a:
        d.text((x, y), "ANCHOR / 等比", fill=INFO_TITLE, font=f_cap)
        y += 22
        c4 = a.get("c4") or {}
        c4s = " / ".join(f"{k} {c4[k]}" for k in VIEW_PAIRS if k in c4) or "?"
        c1 = a.get("c1") or {}
        c3 = a.get("c3") or {}
        c6 = a.get("c6") or {}
        head = c3.get("head_frac")
        heads = f"{float(head) * 100:.0f}%" if isinstance(head, (int, float)) else "?"
        lines = [
            f"top {a.get('top', '?')} / bottom {a.get('bottom', '?')} · height {a.get('height', '?')} px",
            f"canvas {a.get('canvas', '?')}² · C1 tol {c1.get('tol', '?')} px",
            f"C1 dtop {c1.get('dtop', '?')} / dbot {c1.get('dbot', '?')}",
            (f"C3 body {c3.get('iou')} / full {c3.get('iou_full')}"
             f" · head-crop {heads}") if c3.get('iou') is not None
            else "C3 n/a（需要 left+right）",
            f"C4 comps {c4s}",
            f"C6 ΔE max {c6.get('deltae_max', '?')}"
            f" / mean {c6.get('mean_color_deltae_max', '?')}",
        ]
        if compact:
            lines = [
                lines[0],
                f"{lines[1]} · C1 dtop {c1.get('dtop', '?')} / dbot {c1.get('dbot', '?')}",
                lines[3], lines[4], lines[5],
            ]
        for line in lines:
            d.text((x, y), fit_text(d, line, f_x, inner), fill=SUB, font=f_x)
            y += 15 if compact else 18
        y += 4
        d.text((x, y), "GUIDE 线 = 顶/底 + 25/50/75% + 中轴；曲线 = 每行前景宽度", fill=SUB, font=f_x)
    page_members = page.get("members") or [] if show_page else []
    if page_members:
        y += 18
        d.line([x, y, x + inner, y], fill=INFO_LINE)
        y += 10
        d.text((x, y), f"THIS PAGE ({len(page_members)})", fill=INFO_TITLE, font=f_cap)
        y += 22
        for v in page_members:
            lv = str(v.get("verdict") or "")
            col = FAILC if lv.upper().startswith("FAIL") else (176, 120, 30) if lv == "WARN" else SUB
            d.text((x, y), fit_text(d, f"{v.get('name', '?')} · {lv or '?'}", f_x, inner),
                   fill=col, font=f_x)
            y += 17
        if page_members:
            y += 16
            d.line([x, y, x + inner, y], fill=INFO_LINE)
            y += 10
            d.text((x, y), "C0–C6 MATRIX", fill=INFO_TITLE, font=f_cap)
            y += 22
            name_w, cell_w = 110, 40
            for ci in range(7):
                d.text((x + name_w + ci * cell_w + 8, y), f"C{ci}", fill=INFO_TITLE, font=f_x)
            y += 17
            for v in page_members:
                nm = str(v.get("name", "?"))
                fam = str(info.get("family") or "")
                short = nm[len(fam) + 1:] if fam and nm.startswith(fam + "_") else nm
                d.text((x, y), fit_text(d, short, f_x, name_w - 4), fill=SUB, font=f_x)
                st = v.get("checks") or {}
                for ci in range(7):
                    lv = str(st.get(f"C{ci}") or "").lower()
                    ch = "F" if lv == "fail" else "W" if lv == "warn" else "P" if lv == "pass" else "-"
                    col = FAILC if ch == "F" else (176, 120, 30) if ch == "W" else SUB
                    d.text((x + name_w + ci * cell_w + 8, y), ch, fill=col, font=f_x)
                y += 16
            d.text((x, y), "P pass · W warn · F fail · - n/a", fill=SUB, font=f_x)
            y += 18
        nxt = page.get("next") or ""
        if nxt:
            y += 6
            d.text((x, y), f"NEXT PAGE → {nxt}", fill=SUB, font=f_x)
    variants = info.get("variants") or []
    if variants:
        y += 18
        d.line([x, y, x + inner, y], fill=INFO_LINE)
        y += 10
        d.text((x, y), f"VARIANTS ({len(variants)})", fill=INFO_TITLE, font=f_cap)
        y += 22
        for v in variants:
            lv = str(v.get("verdict") or v.get("level") or "")
            col = FAILC if lv.upper().startswith("FAIL") else (176, 120, 30) if lv == "WARN" else SUB
            txt = f"{v.get('name', '?')} · {lv or '?'}"
            d.text((x, y), fit_text(d, txt, f_x, inner), fill=col, font=f_x)
            y += 17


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


def render_index(index, out, cols_n=0, tile_w=1024, title="", subtitle="",
                 max_rows=2, info_w=0):
    doc = read_json(index)
    rows = doc.get("rows") or []
    cols = doc.get("columns") or []
    if not rows or not cols:
        print("index 里没有 rows/columns", file=sys.stderr)
        return 2
    if cols_n:
        cols = cols[:cols_n]

    f_cap, f_h, f_s, f_x = (font(15), font(22), font(14), font(11))
    f_lab = font(18, True)
    top_labels = bool(doc.get("top_labels"))
    tile_label_h = 28 if top_labels else 0

    # 先按第一张有效图定比例
    ratio = 0.75
    for r in rows:
        for v in cols:
            p = (r.get("tiles") or {}).get(v)
            if p and os.path.exists(p):
                ratio = Image.open(p).height / max(1, Image.open(p).width)
                break
        else:
            continue
        break
    tile_h = int(round(tile_w * ratio))
    cap_h, pad, header_h = (0 if top_labels else 40), 12, 74

    # 12-07 分页：8 状态 × 1 视角曾拼成 792×8694（1:11），视觉模型缩到 1024 长边后每格只剩 ~120px。
    # 每页最多 max_rows 行；多页写 <stem>_p1.png / _p2.png…，每页尺寸一致。
    page_size = len(rows) if max_rows <= 0 else max_rows
    pages = [rows[i:i + page_size] for i in range(0, len(rows), page_size)]
    stem, ext = os.path.splitext(out)
    made = []
    for pi, page_rows in enumerate(pages, 1):
        out_p = out if len(pages) == 1 else "%s_p%d%s" % (stem, pi, ext or ".png")
        base_W, H, pos = layout_grid(len(page_rows), len(cols), tile_w, tile_h, cap_h, pad,
                                     header_h + tile_label_h)
        iw = info_w if doc.get("info") else 0
        W = base_W + (iw + pad if iw else 0)
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)

        t = title or doc.get("title") or ""
        verdict = doc.get("verdict") or ""
        d.text((pad, 12), t, fill=FG, font=f_h)
        if len(pages) > 1:
            d.text((W - pad - 120, 12), "第 %d/%d 页" % (pi, len(pages)), fill=SUB, font=f_s)
        vcol = FAILC if str(verdict).upper().startswith("FAIL") else OKC
        if verdict:
            d.text((pad, 40), "判词 %s" % verdict, fill=vcol, font=f_cap)
        sub = subtitle or doc.get("subtitle") or ""
        if sub:
            d.text((pad + 150, 42), sub, fill=SUB, font=f_s)

        missing = []
        for i, r in enumerate(page_rows):
            for j, v in enumerate(cols):
                x, y = pos[i * len(cols) + j]
                src = (r.get("tiles") or {}).get(v)
                blank_ok = bool(r.get("allow_blank"))
                if src and os.path.exists(src):
                    im.paste(Image.open(src).convert("RGB").resize((tile_w, tile_h), Image.LANCZOS), (x, y))
                    d.rectangle([x, y, x + tile_w - 1, y + tile_h - 1], outline=(222, 223, 228))
                elif blank_ok:
                    # 版式空位（如 5 视图的 3+2 末格）：留白，不当缺证
                    d.rectangle([x, y, x + tile_w - 1, y + tile_h - 1], fill=CAP_BG)
                    d.rectangle([x, y, x + tile_w - 1, y + tile_h - 1], outline=(222, 223, 228))
                else:
                    d.rectangle([x, y, x + tile_w - 1, y + tile_h - 1], fill=MISS)
                    d.text((x + 10, y + tile_h // 2 - 8), "MISSING %s" % v, fill=FG, font=f_s)
                    d.rectangle([x, y, x + tile_w - 1, y + tile_h - 1], outline=(222, 223, 228))
                    missing.append((r.get("state"), v))
                if blank_ok and not (src and os.path.exists(src)):
                    continue        # 版式空位：不画视图名/状态，免得读成一张失败的 C2
                if top_labels:
                    name, status = tile_top_label(r, v)
                    d.rectangle([x, y - tile_label_h, x + tile_w - 1, y - 1],
                                fill=(28, 30, 38))
                    d.text((x + 10, y - tile_label_h + 5), name, fill=(255, 255, 255),
                           font=f_lab)
                    if status:
                        scol = FAILC if status == "FAIL" else (176, 120, 30) if status == "WARN" else (120, 220, 150)
                        d.text((x + tile_w - 10 - int(d.textlength(status, font=f_lab)),
                                y - tile_label_h + 5), status, fill=scol, font=f_lab)
                if cap_h:
                    d.rectangle([x, y + tile_h, x + tile_w - 1, y + tile_h + cap_h - 1], fill=CAP_BG)
                    d.text((x + 8, y + tile_h + 10), fit_text(d, tile_caption(r, v), f_cap, tile_w - 16),
                           fill=FG, font=f_cap)

        if iw:
            draw_guides(d, pos, len(page_rows), len(cols), tile_w, tile_h, doc["info"])
            draw_info(d, doc["info"], (base_W + pad // 2, pad, iw, H - 2 * pad),
                      (f_h, f_cap, f_s, f_x))

        im.save(out_p)
        made.append(out_p)
        print("SHEET %s（%d 行 × %d 列%s%s）"
              % (out_p, len(page_rows), len(cols),
                 "，缺 %d 格" % len(missing) if missing else "",
                 "，信息卡 %dpx" % iw if iw else ""))
    return 0


# --------------------------------------------------------------- panels 模式

def draw_panels(sp, out, pad=18, label_h=34, footer_h=0):
    """网格 + 每格标签 + 整张页脚。返回 (W, H)。"""
    panels = sp["panels"]
    cols = int(sp.get("cols", len(panels)) or 1)
    rows = (len(panels) + cols - 1) // cols
    imgs = [None if p.get("type") == "text" else Image.open(p["path"]).convert("RGB")
            for p in panels]
    real = [i for i in imgs if i is not None]
    cw = int(sp.get("card_w") or (max(i.width for i in real) if real else 700))
    ch = int(sp.get("card_h") or (max(i.height for i in real) if real else 900))
    footer_lines = sp.get("footer", [])
    fh = footer_h or (len(footer_lines) * P_FOOTER_H + 20 if footer_lines else 0)
    W = cols * cw + (cols + 1) * pad
    H = P_TITLE_H + rows * (ch + label_h) + rows * pad + fh + pad
    sheet = Image.new("RGB", (W, H), P_BG)
    d = ImageDraw.Draw(sheet)
    d.text((pad, 12), sp.get("title", ""), font=font(26, True), fill=P_FG)
    for idx, (p, im) in enumerate(zip(panels, imgs)):
        r, c = divmod(idx, cols)
        x = pad + c * (cw + pad)
        y = P_TITLE_H + r * (ch + label_h + pad)
        if im is None:                        # 数据卡
            d.rectangle((x, y, x + cw, y + ch), fill=(34, 34, 40))
            d.text((x + 22, y + 24), p.get("title", "数据卡"),
                   font=font(P_CARD_TITLE, True), fill=P_ACC)
            ty = y + 64
            for ln in p.get("lines", []):
                d.text((x + 22, ty), ln, font=font(P_CARD_LINE), fill=P_FG)
                ty += 27
        else:
            sheet.paste(im, (x + (cw - im.width) // 2, y))
        lab = p.get("label") or os.path.basename(p.get("path") or "数据卡")
        d.text((x + 6, y + ch + 6), lab, font=font(P_LABEL_SIZE), fill=P_FG)
        if p.get("sub"):
            d.text((x + cw - 6 - d.textlength(p["sub"], font=font(P_SUB_SIZE)), y + ch + 9),
                   p["sub"], font=font(P_SUB_SIZE), fill=P_DIM)
    if footer_lines:
        fy = H - fh + 4
        d.line((pad, fy - 8, W - pad, fy - 8), fill=(70, 70, 78), width=1)
        for i, ln in enumerate(footer_lines):
            d.text((pad, fy + i * P_FOOTER_H), ln, font=font(P_FOOTER), fill=P_DIM)
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    sheet.save(out)
    return sheet.size


MODES = ("panels", "index")


def _record_use(mode, out, caller, index_path="", info_w=0):
    """用量台账：谁（哪条入口）在什么时候、用什么模式、拼了哪张图。

    为什么要记：这套版式的「利用频率」此前只能靠 `find -newermt` 数文件，分不清
    `run.py shots` 的验收入口和 `bind_views` 的排障入口各占多少；口径一吵就回到猜。
    台账是 append-only 的 jsonl，渲染失败不记（不是「用过」，是「试过」）。
    路径可用 RIGCHECK_SHEET_USAGE 覆盖（测试/临时跑不污染生产账）。
    """
    from tools.viewer.sheet_usage import DEFAULT
    path = Path(os.environ.get("RIGCHECK_SHEET_USAGE") or DEFAULT)
    root = Path(__file__).resolve().parents[3]
    try:
        inside = Path(out).resolve().is_relative_to(root)
    except (OSError, ValueError):
        inside = False
    if not inside and os.environ.get("RIGCHECK_SHEET_USAGE_SCOPE") != "all":
        # /tmp 里的测试/探针产物不是生产用量，记进去只会污染频率
        print("SHEET_USAGE_SKIP 仓外产物不记", file=sys.stderr)
        return
    sha = ""
    sha = sha256_of(out, short=16) or ""
    tiles = 0
    if index_path:
        try:
            tiles = len((read_json(index_path) or {}).get("rows") or [])
        except (OSError, ValueError):
            tiles = 0
    row = {"ts": datetime.now().isoformat(timespec="seconds"),
           "mode": mode, "caller": caller or "tools/viewer/sheet.py",
           "out": str(out), "sha": sha, "rows": tiles, "info_w": int(info_w or 0)}
    try:
        append_jsonl(path, row)
    except OSError as e:          # 记账失败不挡出图：图和台账是两份证据，缺一份不该让另一份消失
        print(f"SHEET_USAGE_SKIP {type(e).__name__}: {e}", file=sys.stderr)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="", choices=MODES, help="留空则按是否给 --index 自动选")
    ap.add_argument("--spec")
    ap.add_argument("--index")
    ap.add_argument("--out", required=True)
    ap.add_argument("--cols", type=int, default=0)
    ap.add_argument("--tile-w", type=int, default=1024, help="index 模式单格宽（12-07 统一 1024）")
    ap.add_argument("--title", default="")
    ap.add_argument("--subtitle", default="")
    ap.add_argument("--max-rows", type=int, default=2, help="index 模式每页最多几行，超出分页")
    ap.add_argument("--info-w", type=int, default=0, help="index 模式右栏信息卡宽；0=关")
    ap.add_argument("--pad", type=int, default=18, help="panels 模式外边距")
    ap.add_argument("--label-h", type=int, default=34, help="panels 模式标签带高")
    ap.add_argument("--footer-h", type=int, default=0, help="panels 模式页脚高；0=自动")
    ap.add_argument("--caller", default="", help="谁在调（shots/vrt_report/bind_views/…），只进用量台账")
    a = ap.parse_args(argv)

    caller = a.caller or Path(sys.argv[0]).stem
    mode = a.mode or ("index" if a.index else "panels")
    if mode == "index":
        if not a.index:
            ap.error("index 模式需要 --index")
        rc = render_index(a.index, a.out, a.cols, a.tile_w, a.title, a.subtitle,
                          a.max_rows, a.info_w)
        if rc == 0:
            _record_use("index", a.out, caller, a.index, a.info_w)
        return rc
    if not a.spec:
        ap.error("panels 模式需要 --spec")
    sp = read_json(a.spec)
    w, h = draw_panels(sp, a.out, a.pad, a.label_h, a.footer_h)
    _record_use("panels", a.out, caller)
    print("SHEET", a.out, "%dx%d" % (w, h))     # 输出格式与旧 preview_sheet 一致
    return 0


if __name__ == "__main__":
    sys.exit(main())
