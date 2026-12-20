# -*- coding: utf-8 -*-
"""shot_compare_sheet.py — 把 shots_compare 的三态图拼成一张带判词的对照表（PIL，系统 python）

    python _rigcheck/shot/shot_compare_sheet.py --dir DIR --tag f14_spineX45 [--view side] [--cols 3]

为什么单独一个脚本：Blender 自带的 python 没有 PIL，渲染进程里拼图要么装依赖要么走私服；
按仓库既有分工（eyediag 渲染 / eyediag_draw 画图），拆成「渲染」与「排版」两段，
排版段在系统 python 里跑，字体、角标、图例都好控。

判词一律取自 shots_compare 落盘的 metrics.json（同一把尺子），不在排版层重算，
避免「图上一套数字、台账另一套」。
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json  # noqa: E402
import argparse, os, sys
from PIL import Image, ImageDraw, ImageFont

from core import shot_meta as SMETA    # noqa: E402

FONTS = [
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    os.path.join(str(TOOL_REPO_ROOT), "assets", "fonts", "NotoSansSC.ttf"),
]


def header_lines(rep: dict, tag: str, dirpath: str) -> tuple[str, str]:
    """抬头与图例的纯计算（不画图，便于单测锁语义）。

    语义坑（2026-12-09 实测纠正）：metrics 里 `red` 是**超线边数**，`red_mm` 才是
    **红线阈值**（默认 2×gate）；把两者混用会让图例写「红线 >0mm」。"""
    now = rep.get("now") or {}
    mx = now.get("max_mm")
    red_n = now.get("red")
    org_n = now.get("orange")
    red_mm = now.get("red_mm")
    gate = rep.get("gate_mm", now.get("gate_mm", 9))
    asset = (rep.get("asset")
             or os.path.splitext(os.path.basename(str(rep.get("blend") or "")))[0]
             or os.path.basename(os.path.dirname(dirpath.rstrip(os.sep))) or tag)
    meta = SMETA.meta_line(
        asset=asset,
        verdict=str(rep.get("verdict") or now.get("verdict") or ""),
        key="%s · max %smm · red %s / 橙 %s · gate %smm" % (
            tag, ("%.1f" % mx) if isinstance(mx, (int, float)) else "?",
            red_n if red_n is not None else "?", org_n if org_n is not None else "?",
            gate),
        sha=rep.get("source_sha8") or "", tool="shots_compare_sheet", rev="1")
    g = int(gate)
    r = int(red_mm) if isinstance(red_mm, (int, float)) else 2 * g
    leg = "红线 = 单边拉伸 >%dmm（2×gate）　橙 = %d–%dmm　gate=%dmm" % (r, g, r, g)
    return meta, leg


def load_font(size):
    for f in FONTS:
        if os.path.exists(f):
            try:
                return ImageFont.truetype(f, size)
            except (OSError, ValueError):
                continue
    return ImageFont.load_default()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--view", default="side")
    ap.add_argument("--cols", type=int, default=3)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    rep = read_json(os.path.join(a.dir, a.tag + "_metrics.json"))
    states = [s for s in ("rest", "now", "expected") if os.path.exists(
        os.path.join(a.dir, "%s_%s_%s.png" % (a.tag, s, a.view)))]
    caps = rep.get("captions", {})
    label = {"rest": "静息基准", "now": "现状", "expected": caps.get("expected", "预期")}

    W, bar, pad = 900, 108, 14

    def wrap(txt, maxw):
        """按**像素宽**折行，且在中文标点处断；数字（22.2mm / 24.0→46.3）不许被劈开。

        第一版按字符数硬切，把 `max 17.4mm` 切成 `max 17`/`.4mm`——图上数字错位比没图更糟。
        """
        def width(t):
            return dr.textlength(t, font=f1)
        lines, cur = [], ""
        for ch in txt.lstrip("（"):
            cand = cur + ch
            if width(cand) <= maxw:
                cur = cand
                continue
            # 到界：回退到最近的中文标点/空格断开；断点落在数字里就再往前找
            cut = max(cur.rfind(p) for p in "，、；（ ") if cur else -1
            if cut <= 0:
                cut = len(cur)
                while cut > 0 and (cur[cut - 1].isdigit() or cur[cut - 1] in ".→%"):
                    cut -= 1
            lines.append(cur[:cut].rstrip("（ "))
            cur = cur[cut:].lstrip("（ ")
            cur += ch
        if cur:
            lines.append(cur)
        return lines or [txt]

    _cols = max(1, min(a.cols, len(states)))   # 状态不足三态时不留黑格
    sheet = Image.new("RGB", (_cols * W + pad * (_cols + 1), W + bar + pad * 2 + 44 + 34), (18, 20, 26))
    dr = ImageDraw.Draw(sheet)
    f1, f2 = load_font(24), load_font(21)
    f0 = load_font(16)
    # 抬头一行：哪件/哪个动作、判词、gate、工具版本、时间——图离开会话也能对回台账
    _meta, _leg = header_lines(rep, a.tag, a.dir)
    dr.text((pad, 8), _meta, fill=(196, 202, 212), font=f0)
    top = 34
    for i, s in enumerate(states):
        im = Image.open(os.path.join(a.dir, "%s_%s_%s.png" % (a.tag, s, a.view))).convert("RGB").resize((W, W))
        x = pad + i * (W + pad)
        sheet.paste(im, (x, pad + top))
        cap = label[s] if s == "rest" else caps.get(s, label[s])
        for li, line in enumerate(wrap(cap, W - 8)):
            dr.text((x, pad + top + W + 8 + li * 32), line, fill=(238, 238, 242), font=f1)
    leg = _leg
    dr.text((pad, W + bar + pad + 10 + top), leg, fill=(180, 186, 196), font=f2)
    out = a.out or os.path.join(a.dir, a.tag + "_sheet.png")
    sheet.save(out)
    print("SHEET %s %dx%d states=%s" % (out, sheet.width, sheet.height, ",".join(states)))


if __name__ == "__main__":
    main()
