# AI生成
"""eye_diag_draw.py — 把 eyediag.py 的读数画成「带颜色/描边/数值」的诊断图。

分工（docs/1007 目视判定规范）：AI 只渲不判。
  - 图 = 现象（件轮廓、逐点深度色标、覆盖百分比、骨通道位移）
  - 判 = 人工三态（没问题 / 有嫌疑 / 不确定），图右栏只列待判项，不给结论

用法：
  python eyediag_draw.py --json diag.json --shot diag.png --out diag_sheet.png
  python eyediag_draw.py --selftest
"""
from __future__ import annotations
import tempfile
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

import argparse
import json
import math
import sys
from pathlib import Path

import os

from PIL import Image, ImageDraw, ImageFont

from proc_io import read_json, write_json  # noqa: E402
import rigcheck_util  # noqa: E402

rigcheck_util.ensure_utf8_stdio()
from eye.eye_diag_core import hull2d  # noqa: E402  单源：凸包不与工具各写一份
from core import shot_meta as SMETA    # noqa: E402  抬头信息行（资产/判词/sha/rev/时间；2026-12-20 下沉 core）

FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
DOTS = ((40, 110, 220), (0, 170, 235), (225, 55, 35))


def _font(size: int):
    for f in FONT_CANDIDATES:
        if Path(f).exists():
            try:
                return ImageFont.truetype(f, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _cmap(v: float, lo: float, hi: float):
    t = max(0.0, min(1.0, (v - lo) / (hi - lo)))
    if t < 0.55:
        k = t / 0.55
        return (int(40 + (0 - 40) * k), int(110 + (170 - 110) * k), int(220 + (235 - 220) * k))
    k = (t - 0.55) / 0.45
    return (int(225 * k), int(170 + (55 - 170) * k), int(235 + (35 - 235) * k))


def _coverage(part_pts, px_per_mm_hint: float | None):
    """件在屏上占的像素框（保守近似，不用栅格）。"""
    mw = max(p["px"][0] for p in part_pts) - min(p["px"][0] for p in part_pts)
    mh = max(p["px"][1] for p in part_pts) - min(p["px"][1] for p in part_pts)
    return mw, mh


def draw(json_path: str, shot_path: str, out_path: str, panel: int = 470) -> str:
    data = read_json(Path(json_path))
    base = Image.open(shot_path).convert("RGB")
    cw, ch = base.size
    sheet = Image.new("RGB", (cw + panel, ch), (248, 248, 246))
    sheet.paste(base, (0, 0))
    d = ImageDraw.Draw(sheet)

    f, fb, fs = _font(14), _font(16), _font(12)
    rs = data["readings"]
    agg = [v for r in rs for v in (r.get("gap_min"), r.get("gap_max")) if v is not None]
    lo, hi = (min(agg) - 0.3, max(agg) + 0.3) if agg else (-1.0, 1.0)
    if hi - lo < 0.6:
        hi = lo + 0.6

    for r in rs:
        pts = [p["px"] for p in r["pts"]]
        hull = hull2d(pts)
        if len(hull) >= 2:
            d.line(hull + [hull[0]], fill=(15, 15, 15), width=2)
        for p in r["pts"]:
            if p.get("gap_mm") is None:
                continue
            x, y = p["px"]
            c = _cmap(p["gap_mm"], lo, hi)
            d.ellipse([x - 2.4, y - 2.4, x + 2.4, y + 2.4], fill=c, outline=(35, 35, 35))
        if hull:
            d.text((hull[0][0], hull[0][1] - 17),
                   f"{r['part']} {r['verts']}v/{r['faces']}f", font=fs, fill=(15, 15, 15))

    x0, y = cw + 14, 14

    def line(txt, tf=None, col=(30, 30, 30), gap=19):
        nonlocal y
        d.text((x0, y), txt, font=tf or f, fill=col)
        y += gap

    line("眼部闭合件 · 深度/骨通道诊断", fb, gap=24)
    _src = str(data.get("file") or "")
    _meta = SMETA.meta_line(asset=os.path.basename(_src) or "eyediag",
                            verdict=str(data.get("verdict") or ""),
                            sha=SMETA.sha8(_src) if os.path.exists(_src) else "",
                            tool="eyediag")   # rev 已在下一行「正交 … rev」里，不重复占宽
    _parts = [t.strip() for t in _meta.split(" · ")]
    _lines = [_meta]
    if d.textlength(_meta, font=fs) > panel - 28 and len(_parts) >= 3:
        cut = min(range(1, len(_parts)), key=lambda i: max(
            d.textlength(" · ".join(_parts[:i]), font=fs),
            d.textlength(" · ".join(_parts[i:]), font=fs)))
        _lines = [" · ".join(_parts[:cut]), " · ".join(_parts[cut:])]
    for _ln in _lines:
        line(_ln, fs, col=(110, 110, 110), gap=17)
    cam = data["stats"]["cam"]
    line(f"正交 {cam['ortho']} / {cam['res'][0]}×{cam['res'][1]} / front(+Y) / rev {data['rev']}",
         fs, gap=21)
    line(f"头件 {data['stats']['head']} / 骨 {data['stats']['armature']} / 件 {data['stats']['parts']}",
         fs, gap=21)

    line(f"状态：件按 +{cam.get('shift_mm')}mm 推出算覆盖；底图=无卡版", fs, col=(120, 60, 180), gap=21)
    line("深度色标（负=埋在脸壳内）", fb)
    bx, by, bw, bh = x0, y, 210, 13
    for i in range(bw):
        v = lo + (hi - lo) * i / bw
        d.line([(bx + i, by), (bx + i, by + bh)], fill=_cmap(v, lo, hi))
    d.rectangle([bx, by, bx + bw, by + bh], outline=(20, 20, 20))
    d.text((bx, by + bh + 2), f"{lo:.1f}", font=fs, fill=(30, 30, 30))
    d.text((bx + bw - 20, by + bh + 2), f"{hi:.1f}", font=fs, fill=(30, 30, 30))
    y += bh + 24

    line("量值（同口径，mm / px）", fb)
    for r in rs:
        mw, mh = _coverage(r["pts"], None)
        line(f"{r['part']}: min {r['gap_min']} / max {r['gap_max']} / 均 {r['gap_mean']}（None=没量到）", fs, gap=17)
        line(f"  骨 {r['bone']} 转 {data['stats']['pose_deg']}° → {r['bone_move_px']}px / "
             f"{r['bone_move_mm']}mm；推 {r.get('shift_mm')}mm；屏框 {mw:.0f}×{mh:.0f}px", fs, gap=18)
        cov = r.get("cover")
        hit = r.get("hit") or {}
        top = next(iter(hit)) if hit else "—"
        line(f"  可见变化 {cov if cov is not None else '—'}（{r.get('cover_px')}/{r.get('hull_px')}px）"
             f"；最近面主要是 {top} {hit.get(top, '')}", fs, gap=18)

    fails = [c for c in data["codes"] if c["level"] == "FAIL"]
    warns = [c for c in data["codes"] if c["level"] != "FAIL"]
    def wrap(txt, width=33):
        out, cur = [], ""
        for ch in txt:
            if len(cur) >= width:
                out.append(cur)
                cur = ""
            cur += ch
        if cur:
            out.append(cur)
        return out

    if fails:
        line("红字=缺陷项（读数判，不替代目视）", fb, col=(190, 30, 30))
        for c in fails:
            for j, seg in enumerate(wrap(f"{c['code']}: {c['msg']}")):
                line(seg, fs, col=(190, 30, 30), gap=16)
    if warns:
        line("黄字=提示项", fb, col=(165, 120, 20))
        for c in warns:
            for seg in wrap(f"{c['code']}: {c['msg']}"):
                line(seg, fs, col=(165, 120, 20), gap=16)

    sweeps = [r for r in rs if r.get("sweep")]
    if sweeps:
        line("起效行程曲线（覆盖 vs 行程）", fb)
        r = sweeps[0]                    # 拿左眼当代表，右眼数值已在上面逐件列出
        line(f"{r['part']} 起效 {r.get('onset_mm')}mm（其余件见上列）", fs, gap=15)
        bw, bh2 = 118, 7
        for pt in r["sweep"]:
            x = x0 + 34
            wpx = int(round(bw * (pt["cover"] or 0)))
            col = (0, 160, 90) if (pt["cover"] or 0) >= 0.05 else (185, 185, 185)
            d.text((x0, y - 1), f"{pt['offset_mm']:g}", font=fs, fill=(60, 60, 60))
            d.rectangle([x, y, x + bw, y + bh2], outline=(205, 205, 205))
            d.rectangle([x, y, x + wpx, y + bh2], fill=col)
            d.text((x + bw + 6, y - 2), f"{pt['cover']:.2f}", font=fs, fill=(80, 80, 80))
            y += bh2 + 9
        y += 2
    line(f"判读 {data['verdict']}", fb)
    y += 4
    line("待人工三态判定（只列现象，不下结论）", fb)
    for t in ("睑缘接缝", "左右睑色差", "闭眼阴影厚度", "眉毛是否参与"):
        line(f"□ {t}：没问题 / 有嫌疑 / 不确定", fs, col=(55, 55, 55), gap=16)
    y += 4
    line("注：深度=到最近头壳顶点的有符号距离，≤1mm 内偏保守，", fs, col=(150, 80, 20), gap=15)
    line("     绝对值不当公差，只做同类件之间相对比较。", fs, col=(150, 80, 20))

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    return out_path


def selftest() -> int:
    h = hull2d([[0, 0], [10, 0], [0, 10], [5, 5]])
    assert len(h) == 3, f"凸包应 3 点，得 {len(h)}"
    assert hull2d([[1, 1], [2, 2]]) == [(1.0, 1.0), (2.0, 2.0)], "两点应原样"
    lo, hi = -2.0, 2.0
    c = _cmap(-2.0, lo, hi)
    assert c[2] > c[0], f"负值应偏蓝，得 {c}"
    c2 = _cmap(2.0, lo, hi)
    assert c2[0] > c2[2], f"正值应偏红，得 {c2}"
    # 落盘冒烟：合成一张 200×140
    tmp = Path(os.path.join(tempfile.gettempdir(), "eyediag_selftest"))
    tmp.mkdir(parents=True, exist_ok=True)
    fake = {
        "rev": "selftest", "ok": True, "verdict": "EYEDIAG_OK", "codes": [],
        "stats": {"head": "h", "armature": "a", "parts": 1, "pose_deg": 20,
                  "cam": {"ortho": 0.28, "res": [200, 140], "z": 0.9}},
        "readings": [{"part": "p", "bone": "b", "faces": 2, "verts": 4,
                      "gap_min": -2.0, "gap_max": 0.0, "gap_mean": -1.0,
                      "bone_move_mm": 0.0, "bone_move_px": 0.0,
                      "pts": [{"gap_mm": -1.0, "px": [60, 70]}]}],
    }
    j = tmp / "d.json"
    write_json(j, fake)
    Image.new("RGB", (200, 140), (230, 230, 230)).save(tmp / "s.png")
    p = draw(str(j), str(tmp / "s.png"), str(tmp / "o.png"), panel=200)
    im = Image.open(p)
    assert im.size == (400, 140), im.size
    print("eyediag_draw selftest OK (5 断言)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    ap.add_argument("--shot", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--panel", type=int, default=470)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.json and a.shot and a.out):
        print("用法：--json diag.json --shot diag.png --out sheet.png", file=sys.stderr)
        return 2
    p = draw(a.json, a.shot, a.out, a.panel)
    print(f"→ 诊断图 {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
