# -*- coding: utf-8 -*-
"""part_sheet.py — part_suite 的图册：图 + 数据卡，按难度/空间关系排序（系统 python，要 PIL）。

    python3 _rigcheck/part_sheet.py --dir <part_suite 输出目录>

产出：
  sheet_difficulty.png  按"坏的程度"排：FAIL(max 降序) → NEAR → PASS
  sheet_body.png        按空间关系排：头→颈→肩→肘→腕→胸→腰→髋→膝→踝→趾→裙
  sheet_part_<id>.png   有 FAIL 的部位出单页（该部位所有坏动作，按严重度排）
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from PIL import Image, ImageDraw, ImageFont

from shot import shot_meta as SMETA
from rigcheck_util import ensure_utf8_stdio, read_json  # noqa: E402

FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
FONT_B = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"

# 字体不能写死一条路径：CI runner 上没有 Noto CJK，`ImageFont.truetype` 直接 OSError，
# 于是一条「页眉高度」契约在 CI 上永远是红的（12-11 首次跑 testrun 全域时实测）。
# 中文会退成方块，但版面高度/留白这些**几何**契约与字形无关；本机仍优先 Noto。
_FALLBACK = ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
             "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
             "/System/Library/Fonts/Supplemental/Arial.ttf")


def _font(path: str, size: int):
    for cand in (path, *_FALLBACK):
        try:
            return ImageFont.truetype(cand, size)
        except OSError:
            continue
    raise RuntimeError("找不到可用字体（试过 Noto 与 DejaVu）：版面契约需要任意可加载字体")
C_FAIL, C_NEAR, C_PASS = (198, 40, 40), (230, 145, 20), (46, 125, 50)
BODY_ORDER = ["head", "neck", "shoulder", "elbow", "wrist", "chest", "waist",
              "leg_hip", "leg_knee", "leg_ankle", "leg_toe", "skirt"]


def _opt(flag, d=None):
    a = sys.argv
    return a[a.index(flag) + 1] if flag in a and a.index(flag) + 1 < len(a) else d


def color(v):
    return {"FAIL": C_FAIL, "NEAR": C_NEAR, "PASS": C_PASS}.get(v, C_PASS)


def rank(p):
    v = p["rec"]["verdict"]
    return ({"FAIL": 0, "NEAR": 1, "NA": 2, "N/A": 2, "PASS": 2}[v], -p["rec"]["max_mm"])


def panel(path, p, gate, img_w=300, img_h=400, card_w=270):
    im = Image.open(path)
    if im.mode == "RGBA":
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.getchannel("A"))
        im = bg
    im = im.convert("RGB").resize((img_w, img_h))
    ov = (p.get("overlay") or {}).get(p["view"]) or {}
    d0 = ImageDraw.Draw(im)
    g = ov.get("ground")
    if g is not None:  # 地面参考线（z=0），虚线
        gy = max(0, min(img_h - 1, int(round((1.0 - g) * img_h))))
        for xx in range(6, img_w - 6, 12):
            d0.line([xx, gy, xx + 6, gy], fill=(190, 190, 190), width=1)
    bl = ov.get("blame")
    if bl:  # 责任骨：红线加粗，一眼看到是谁在拉
        d0.line([bl[0] * img_w, (1 - bl[1]) * img_h, bl[2] * img_w, (1 - bl[3]) * img_h],
                fill=(200, 60, 60), width=3)
    for ln in ov.get("lines") or []:  # 该部位骨段折线
        d0.line([ln[0] * img_w, (1 - ln[1]) * img_h, ln[2] * img_w, (1 - ln[3]) * img_h],
                fill=(120, 120, 190), width=2)
    W, H = img_w + card_w, 30 + img_h + 6
    out = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(out)
    r = p["rec"]
    col = color(r["verdict"])
    out.paste(im, (4, 30 + (img_h - im.height) // 2))
    d.rectangle([0, 26, 4 + img_w, 30], fill=col)
    f_t = _font(FONT_B, 16)
    f = _font(FONT, 13)
    x = img_w + 12
    y = 6
    d.text((x, y), f"{p['meta_idx']:02d} {p['label']}", font=f_t, fill=(20, 20, 20)); y += 27
    d.text((x, y), p['desc'], font=f, fill=(110, 110, 110)); y += 26
    lines = [
        ("骨", r["bone"]),
        ("动作", f"{r['motion'][0]} 轴 · {r['dir']} {abs(r['deg'])}°"),
        ("max", f"{r['max_mm']:.1f} mm"),
        ("p99", f"{r['p99_mm']:.1f} mm"),
        ("gate", f"{gate:.2f} mm"),
        ("超线边", f"{r['over']}"),
        ("最坏件", r["worst"]),
        ("测量件", f"{r['cluster_n']}"),
    ]
    if r.get("blame") and r["blame"] != "-":
        lines.append(("责任骨", f"{r['blame'].replace('DEF-', '')}  Δ{r['blame_dw']:.2f}"))
    if r.get("blame_joint_mm") and r.get("blame_pred_mm") is not None:
        lines.append(("清前三骨", f"余 {r['blame_pred_mm']:.1f} mm  (降 {r['blame_joint_mm']:.1f})"))
    for k, v in lines:
        hot = (k in ("责任骨", "清前三骨"))
        d.text((x, y), k, font=f, fill=(135, 135, 135))
        d.text((x + 58, y), str(v), font=f, fill=(180, 45, 45) if hot else (25, 25, 25))
        y += 19
    y += 8
    label, chip = r["verdict"], col
    if r["cluster_n"] == 0:
        label, chip = "空骨", C_NEAR
    d.rectangle([x, y, x + (110 if label == "空骨" else 92), y + 26], fill=chip)
    d.text((x + 12, y + 3), label, font=f_t, fill="white")
    return out


def grid(panels, dirpath, gate, cols, outname, title, meta=""):
    if not panels:
        return
    tw = 300 + 270
    th = 430
    rows = (len(panels) + cols - 1) // cols
    head = 56 if meta else 34
    img = Image.new("RGB", (tw * cols + 12 * (cols - 1), th * rows + 12 * (rows - 1) + head), "white")
    d = ImageDraw.Draw(img)
    f = _font(FONT_B, 20)
    d.text((6, 6), title, font=f, fill=(20, 20, 20))
    if meta:
        f_m = _font(FONT, 14)
        d.text((8, 32), meta, font=f_m, fill=(110, 110, 110))
    for i, p in enumerate(panels):
        x = (i % cols) * (tw + 12)
        y = (i // cols) * (th + 12) + head
        img.paste(panel(os.path.join(dirpath, p["files"][p["view"]]), p, gate), (x, y))
    img.save(os.path.join(dirpath, outname))
    print("→", outname, img.size)


def main():
    dp = _opt("--dir")
    if not dp:
        print("用法: python3 part_sheet.py --dir <part_suite 输出目录>", file=sys.stderr)
        raise SystemExit(2)
    js = read_json(os.path.join(dp, "part_suite.json"))
    pj = read_json(os.path.join(dp, "panels.json"))
    gate = js["gate_mm"]
    panels = pj["panels"]
    _fail = sum(1 for p in panels if p["rec"]["verdict"] == "FAIL")
    _meta = SMETA.meta_line(asset=js.get("asset") or os.path.basename(os.path.dirname(dp.rstrip(os.sep))) or "part_suite",
                            verdict="FAIL" if _fail else "PASS",
                            key="%d/%d 格 FAIL · gate %.1fmm" % (_fail, len(panels), gate),
                            sha=js.get("source_sha8") or "",
                            tool="part_sheet", rev="1",
                            when=js.get("generated"))

    # 1) 难度序：FAIL → NEAR → PASS，同级按 max 降序
    grid(sorted(panels, key=rank), dp, gate, 3, "sheet_difficulty.png",
         "部位测试 · 按难度排（FAIL 优先）", _meta)

    # 2) 空间序：每个部位取一条最狠的
    best, seen = [], set()
    for p in sorted(panels, key=rank):
        if p["part"] in seen:
            continue
        seen.add(p["part"])
        best.append(p)
    best.sort(key=lambda p: BODY_ORDER.index(p["part"]) if p["part"] in BODY_ORDER else 99)
    grid(best, dp, gate, 4, "sheet_body.png", "部位测试 · 按空间顺序（头 → 趾）", _meta)

    # 3) 单页：有坏动作的部位，按严重度
    for part in dict.fromkeys(p["part"] for p in panels if p["rec"]["verdict"] == "FAIL"):
        rows = [p for p in panels if p["part"] == part]
        rows.sort(key=rank)
        grid(rows, dp, gate, 3, f"sheet_part_{part}.png",
             f"{rows[0]['meta_idx']:02d} {rows[0]['label']} · 全部坏动作（{len(rows)}）", _meta)


if __name__ == "__main__":
    ensure_utf8_stdio()
    main()
