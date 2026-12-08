#!/usr/bin/env python3
"""clayqa.py — 白模图的可量化项（轮廓/对称/占比/细节能量），不猜「好不好看」。

为什么存在（2026-12-08）：白模的价值在「形态」，但现有流程只产图、不产数，
看图的人只能给出「哦」。这里把白模图能稳定回答的几件事算成数：
  · 占画幅比例、包围盒长宽比、是否贴边（裁掉手脚）
  · 正面左右镜像 IoU —— 站姿/比例是否对称（不对称姿势会正常变低）
  · 正/背/侧轮廓面积比 —— 三视图是否同一件（换错文件、漏渲）
  · 轮廓紧致度（4πA/P²）与连通块数 —— 肢体是否分开、有没有碎块飘着
  · 灰度均值/对比度 —— 白模是否过曝（过曝会把形体压平，见 Morphic 的 mid-grey 建议）
  · 细节能量（轮廓内梯度均值）—— 同一机位下白模 vs 贴图版：差值大 = 细节主要来自贴图

边界：白模图**回答不了** UV 拉伸、贴图色差、水密/壁厚、内部穿模（不出轮廓时）。
这些必须走几何读数（s3gate / defect_inv），不能拿图替代。

用法：
    python3 clayqa.py --front a_front.png --side a_side.png --back a_back.png [--json out.json]
"""
import argparse
import json
import os
import sys

import numpy as np
from PIL import Image

BG_TOL = 18          # 与角落背景色的 RGB 距离阈值
EDGE_PX = 3          # 包围盒离画幅边缘多少像素内算「贴边被裁」


def _mask(path):
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(np.int16)
    corners = np.concatenate([a[:8, :8].reshape(-1, 3), a[:8, -8:].reshape(-1, 3),
                              a[-8:, :8].reshape(-1, 3), a[-8:, -8:].reshape(-1, 3)])
    bg = np.median(corners, axis=0)
    d = np.abs(a - bg).max(axis=2)
    return a, d > BG_TOL


def _bbox(m):
    ys, xs = np.where(m)
    if not len(ys):
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _metrics(path):
    a, m = _mask(path)
    h, w = m.shape
    box = _bbox(m)
    if box is None:
        return dict(image=os.path.basename(path), empty=True)
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    area = int(m.sum())
    # 轮廓周长（4 邻域边界像素计数，近似）
    er = ((m != np.roll(m, 1, 0)) | (m != np.roll(m, -1, 0))
          | (m != np.roll(m, 1, 1)) | (m != np.roll(m, -1, 1)))
    per = int(er.sum())
    compact = round(4 * np.pi * area / (per ** 2), 3) if per else None
    # 连通块（8 邻域洪水，纯 numpy 逐个种子太慢 → 用 scipy）
    try:
        from scipy import ndimage
        ncomp = int(ndimage.label(m, structure=np.ones((3, 3)))[1])
    except Exception:
        ncomp = None
    flip = m[:, ::-1]
    inter = int((m & flip).sum()); union = int((m | flip).sum())
    gray = a.mean(axis=2)[m]
    lum = dict(mean=round(float(gray.mean()), 1), std=round(float(gray.std()), 1),
               blown=round(float((gray > 245).mean()) * 100, 1))
    # 细节能量：轮廓内灰度梯度（用整图梯度后掩码）
    g = np.hypot(*np.gradient(a.mean(axis=2).astype(np.float32)))
    detail = round(float(g[m].mean()), 2) if area else None
    return dict(image=os.path.basename(path), px_area=area,
                coverage=round(area / (w * h) * 100, 1),
                bbox=[bw, bh], aspect=round(bw / bh, 3) if bh else None,
                mirror_iou=round(inter / union, 3) if union else None,
                compactness=compact, components=ncomp,
                clipped=bool(x0 <= EDGE_PX or y0 <= EDGE_PX or x1 >= w - EDGE_PX or y1 >= h - EDGE_PX),
                luminance=lum, detail_energy=detail)


def measure(front="", side="", back=""):
    out = {"views": {}}
    for tag, p in (("front", front), ("side", side), ("back", back)):
        if p and os.path.exists(p):
            out["views"][tag] = _metrics(p)
        elif p:
            out["views"][tag] = {"image": os.path.basename(p), "error": "missing"}
    v = out["views"]
    f, b, s = v.get("front", {}), v.get("back", {}), v.get("side", {})
    checks = []
    if f.get("coverage") is not None and f["coverage"] < 25:
        checks.append("占画幅过小：主体在画面里不到 1/4，形态细节看不清（重设取景）")
    if f.get("clipped") or b.get("clipped") or s.get("clipped"):
        checks.append("主体贴边被裁：四视图取景过紧，手脚可能缺")
    if f.get("mirror_iou") is not None and f["mirror_iou"] < 0.80:
        checks.append(f"正面左右镜像 IoU {f['mirror_iou']}：不对称姿势/单侧道具会正常降低，没姿势说明时先当真")
    if f.get("luminance") and f["luminance"]["blown"] > 8:
        checks.append(f"白模过曝（{f['luminance']['blown']}% 像素贴近 255）：形体被压平，换中灰")
    if f.get("components") and f["components"] > 6:
        checks.append(f"轮廓 {f['components']} 个连通块：可能有碎块/飘件")
    out["checks"] = checks
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--front", default="")
    ap.add_argument("--side", default="")
    ap.add_argument("--back", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    r = measure(a.front, a.side, a.back)
    for tag, v in r["views"].items():
        print(f"{tag}: {v}")
    for c in r["checks"]:
        print("  ⚠ " + c)
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
        print(f"json → {a.json}")
    return 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    sys.exit(main())
