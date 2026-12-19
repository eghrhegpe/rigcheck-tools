#!/usr/bin/env python3
"""eye_ruler.py — 正视图量虹膜宽度/眼距/眼线高，输出**尺度无关**的比值。

来源说明：原 `measure_eye_width.py` 把眼框写死成像素矩形（L 250–410 / R 560–720、y 520–690）、
相机 ortho 写死 0.17634、verdict 还印着上一对图的固定结论。它只对那一张 1024² 渲染成立，
抽进共享等于把假尺子供起来。本件只继承它两条可迁移的东西：掩膜思想 + "最宽行"宽度定义，
其余全部重做：

- **掩膜**两种：`--mode dark`（默认，色相无关：亮度阈 + 形态学开运算去掉睫毛/眉毛细条，
  适配棕/黑/蓝各种瞳色）；`--mode blue`（原规则 `B > R+0.03 且 B > G+0.03 且 max < 0.60`，
  只对蓝紫瞳有效，留作复现旧读数）。
- **取眼不靠像素框**：自动在候选连通域里挑一对左右对称的（面积相近、y 相近、关于中心镜像），
  任何分辨率/取景都成立。
- 报的量全部尺度无关：`iris_over_dist`（虹膜宽/眼距）、`iris_per_mille_H`、`eye_y_from_top_per_mille_H`。
- `--overlay` 画检出框与宽度线，供肉眼验收（尺子必须先过眼睛，再谈结论）。

自检：`--selftest` 现搓两张同比例不同分辨率的合成图，比值必须一致。
"""
# architecture: 工具下沉到 tools/viewer 后，把工具仓根放回 sys.path 供根级公共层 import。
import os as _arch_os, sys as _arch_sys
_ARCH_ROOT = _arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.abspath(__file__))))
if _ARCH_ROOT not in _arch_sys.path:
    _arch_sys.path.insert(0, _ARCH_ROOT)
import argparse
import json
import sys

import numpy as np
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from PIL import Image, ImageDraw
from scipy import ndimage as ndi

BLUE_RULE = "B > R+0.03 且 B > G+0.03 且 max(R,G,B) < 0.60"
DARK_RULE = "亮度 < thr（默认 0.45）+ 开运算去细条，色相无关"


def load(path):
    im = Image.open(path).convert("RGBA")
    a = np.array(im)
    return a, (a[:, :, 3] > 128)


def mask_blue(rgb):
    a = rgb.astype(np.float32) / 255.0
    return ((a[:, :, 2] > a[:, :, 0] + 0.03) & (a[:, :, 2] > a[:, :, 1] + 0.03)
            & (a.max(2) < 0.60))


def mask_dark(rgb, sil, thr=0.45, open_r=3):
    L = (rgb.astype(np.float32) / 255.0).mean(2)
    m = (L < thr) & sil
    if open_r > 0:
        yy, xx = np.ogrid[-open_r:open_r + 1, -open_r:open_r + 1]
        m = ndi.binary_opening(m, structure=(yy * yy + xx * xx) <= open_r * open_r)
    return m


def blobs(m, min_px):
    lab, n = ndi.label(m)
    if n == 0:
        return []
    out = []
    for i in range(1, n + 1):
        mm = lab == i
        cnt = int(mm.sum())
        if cnt < min_px:
            continue
        ys, xs = np.where(mm)
        rows = mm.sum(1)
        width = int(rows.max())
        out.append({"cx": float(xs.mean()), "cy": float(ys.mean()), "w": width,
                    "h": int(ys.max() - ys.min() + 1), "px": cnt,
                    "x0": int(xs.min()), "x1": int(xs.max()), "y0": int(ys.min()), "y1": int(ys.max())})
    out.sort(key=lambda b: -b["px"])
    return out


def pick_pair(bs, img_w):
    """挑一对左右对称的眼：面积比 ≤1.6、y 差 ≤0.35×高、关于图心镜像、间距合理。"""
    best = None
    for i in range(len(bs)):
        for j in range(i + 1, len(bs)):
            A, B = bs[i], bs[j]
            if A["cx"] > B["cx"]:
                A, B = B, A
            ar = max(A["px"], B["px"]) / max(1, min(A["px"], B["px"]))
            dy = abs(A["cy"] - B["cy"])
            hmax = max(A["h"], B["h"])
            dist = B["cx"] - A["cx"]
            mid = (A["cx"] + B["cx"]) / 2.0
            if ar > 1.6 or dy > 0.35 * hmax or dist < 0.8 * hmax or dist > 0.6 * img_w:
                continue
            score = ar + dy / max(1.0, hmax) + abs(mid - img_w / 2.0) / img_w
            if best is None or score < best[0]:
                best = (score, A, B)
    return (best[1], best[2]) if best else (None, None)


def measure(path, mode="dark", min_px=150, thr=0.45, open_r=3, overlay=None,
            units_per_px=None, total_h_units=None, top_y=None):
    a, sil = load(path)
    rgb = a[:, :, :3]
    m = mask_blue(rgb) if mode == "blue" else mask_dark(rgb, sil, thr, open_r)
    bs = blobs(m, min_px)
    L, R = pick_pair(bs, a.shape[1])
    r = {"img": path, "mode": mode, "n_blobs": len(bs),
         "mask_rule": BLUE_RULE if mode == "blue" else DARK_RULE}
    if L is None:
        r["verdict"] = "NO_PAIR"
        r["why"] = "找不到左右对称的一对暗斑（调 --min-px/--thr/--open，或这张图没有彩色或暗色虹膜）"
    else:
        dist = R["cx"] - L["cx"]
        w = (L["w"] + R["w"]) / 2.0
        r.update({"verdict": "OK", "L": L, "R": R, "iris_w_px": round(w, 2),
                  "eye_dist_px": round(dist, 2), "iris_over_dist": round(w / dist, 4),
                  "eye_centroid_y_px": round((L["cy"] + R["cy"]) / 2.0, 2),
                  "lr_w_diff_px": round(abs(L["w"] - R["w"]), 2)})
        if units_per_px:
            r["units_per_px"] = units_per_px
            r["iris_w_units"] = round(w * units_per_px, 4)
            r["eye_dist_units"] = round(dist * units_per_px, 4)
            if total_h_units:
                r["iris_per_mille_H"] = round(w * units_per_px / total_h_units * 1000, 2)
                r["eye_dist_per_mille_H"] = round(dist * units_per_px / total_h_units * 1000, 2)
                ty = top_y if top_y is not None else int(np.where(sil.any(1))[0].min())
                r["top_y_px"] = ty
                r["eye_y_from_top_units"] = round((r["eye_centroid_y_px"] - ty) * units_per_px, 4)
                r["eye_y_from_top_per_mille_H"] = round(
                    (r["eye_centroid_y_px"] - ty) * units_per_px / total_h_units * 1000, 2)
    if overlay:
        im = Image.open(path).convert("RGB")
        d = ImageDraw.Draw(im)
        for b in bs[:6]:
            d.rectangle([b["x0"], b["y0"], b["x1"], b["y1"]], outline=(0, 255, 0))
        if L is not None:
            for b, col in ((L, (255, 0, 0)), (R, (255, 0, 0))):
                d.rectangle([b["x0"], b["y0"], b["x1"], b["y1"]], outline=col, width=2)
                d.line([b["x0"], b["cy"], b["x1"], b["cy"]], fill=(255, 255, 0), width=1)
            d.line([L["cx"], L["cy"], R["cx"], R["cy"]], fill=(0, 200, 255), width=2)
        im.save(overlay)
        r["overlay"] = overlay
    return r


def selftest():
    def synth(scale, iris=(60, 70, 140)):
        W = H = 400 * scale
        img = np.zeros((H, W, 4), dtype=np.uint8)
        img[:, :] = (235, 205, 190, 255)
        for cx in (140 * scale, 260 * scale):
            cy, rx, ry = 200 * scale, 18 * scale, 24 * scale
            yy, xx = np.ogrid[:H, :W]
            e = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1.0
            img[e] = (*iris, 255)
        return img

    import tempfile, os
    ok = True
    for mode, iris in (("blue", (60, 70, 140)), ("dark", (70, 45, 32))):
        res = []
        for s in (1, 2):
            p = os.path.join(tempfile.mkdtemp(), "s%d.png" % s)
            Image.fromarray(synth(s, iris)).save(p)
            res.append(measure(p, mode=mode, min_px=100 * s * s, open_r=2 * s))
        a, b = res
        print("  %s: scale1 w=%s d=%s ratio=%s | scale2 w=%s d=%s ratio=%s" % (
            mode, a.get("iris_w_px"), a.get("eye_dist_px"), a.get("iris_over_dist"),
            b.get("iris_w_px"), b.get("eye_dist_px"), b.get("iris_over_dist")))
        assert a["verdict"] == b["verdict"] == "OK", (a, b)
        assert abs(a["iris_over_dist"] - b["iris_over_dist"]) < 0.01, (a, b)
        assert abs(b["iris_w_px"] / a["iris_w_px"] - 2.0) < 0.1, (a, b)
        ok = ok and True
    print("selftest PASS" if ok else "selftest FAIL")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("img", nargs="?")
    ap.add_argument("--mode", choices=("dark", "blue"), default="dark")
    ap.add_argument("--min-px", type=int, default=150)
    ap.add_argument("--thr", type=float, default=0.45)
    ap.add_argument("--open", dest="open_r", type=int, default=3)
    ap.add_argument("--units-per-px", type=float, default=None)
    ap.add_argument("--total-h-units", type=float, default=None)
    ap.add_argument("--top-y", type=int, default=None)
    ap.add_argument("--overlay", default=None)
    ap.add_argument("--json", default=None)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        return 0
    if not a.img:
        ap.error("需要图片路径（或用 --selftest）")
    r = measure(a.img, a.mode, a.min_px, a.thr, a.open_r, a.overlay,
                a.units_per_px, a.total_h_units, a.top_y)
    print("EYE %s [%s] → %s  blob=%d 虹膜宽=%spx 眼距=%spx 比值=%s 左右差=%spx" % (
        a.img.split("/")[-1], a.mode, r["verdict"], r["n_blobs"],
        r.get("iris_w_px"), r.get("eye_dist_px"), r.get("iris_over_dist"), r.get("lr_w_diff_px")))
    if "iris_per_mille_H" in r:
        print("EYE ‰H 虹膜宽 %.1f 眼距 %.1f 眼线自顶 %.1f（%s 单位/px %.4f）" % (
            r["iris_per_mille_H"], r["eye_dist_per_mille_H"], r["eye_y_from_top_per_mille_H"],
            "H=%.3f" % r["total_h_units"] if "total_h_units" in r else "", r["units_per_px"]))
    if a.json:
        write_json(a.json, r, indent=1)
        print("EYE JSON", a.json)
    return 0


if __name__ == "__main__":
    from rigcheck_util import exit_cli
    sys.exit(exit_cli(main))
