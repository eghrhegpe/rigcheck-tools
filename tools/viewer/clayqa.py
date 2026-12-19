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
这些必须走几何读数（g1gate / defect_inv），不能拿图替代。

两条读数分组（不混进同一判词）：
  gray_*       灰度均值/过曝/细节能量 —— 只答「受光与体积转折读不读得出」
  silhouette_* 剪影面积/画高占比/连通块/透光洞 —— 只答「外轮廓完不完整」
               holes = 剪影内部被背景包围的空洞数（网格破洞在图上直接透光，这是白模能看的少数真缺陷之一）
  aux          镜像 IoU —— 未校准，只做同件前后对比，不进判词、不跨件横比

所有读数带 framing_rev：换取景即换版本，跨版本不许横比（2026-12-08 critique 第一条）。

用法：
    python3 clayqa.py --front a_front.png --side a_side.png --back a_back.png \
        [--json out.json] [--write-silhouette outdir]
"""
import argparse
import json
import glob
import os
import sys

import numpy as np
from PIL import Image
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from proc_io import write_json  # noqa: E402

BG_TOL = 18          # 与角落背景色的 RGB 距离阈值
HOLE_MIN_PX = 100    # 剪影内「看得出」的透光洞下限（像素）
# 取景版本：shot_turnaround 是**正交相机**、ortho_scale = 最大跨度的 1.15 倍 → 画高占比 ≈87%。
# 改 margin / 改投影方式都会让剪影读数不可比，所以读数必须带 rev 冻结。
try:
    from tools.viewer.framing_rev import FRAMING_REV, ORTHO_MARGIN
except Exception:                     # 单文件搬运时不带模块也能跑
    FRAMING_REV, ORTHO_MARGIN = "v1-ortho-1.15", 1.15

# 每列「测什么 / 不能判什么」，跟着读数一起进 json，防止下一轮把列义读歪
COLUMNS = {
    "gray.mean": dict(group="gray", measures="主体内平均亮度（白模该是中灰）",
                      cannot="不判形体正确性", rev=FRAMING_REV, aux=False),
    "gray.blown": dict(group="gray", measures="贴近 255 的像素占比（过曝会压平明暗）",
                       cannot="不判是否过亮到丢失结构", rev=FRAMING_REV, aux=False),
    "gray.detail_energy": dict(group="gray", measures="主体内灰度梯度均值（形体细节量）",
                               cannot="不判细节好坏；贴图噪声也会抬高该值", rev=FRAMING_REV, aux=False),
    "silhouette.area_px": dict(group="silhouette", measures="剪影像素面积",
                               cannot="不判主体大小（人体本来就是窄条）", rev=FRAMING_REV, aux=False),
    "silhouette.fill_height_pct": dict(group="silhouette", measures="画高占比 = 剪影高/画幅高",
                                       cannot="不判宽度是否合适", rev=FRAMING_REV, aux=False),
    "silhouette.area_pct": dict(group="silhouette", measures="剪影面积/画幅面积（旧口径，人体天然偏低）",
                                cannot="不能当「主体太小」的判据，判大小用 fill_height_pct",
                                rev=FRAMING_REV, aux=False),
    "silhouette.components": dict(group="silhouette", measures="剪影连通块数（图上有几个分离块）",
                                  cannot="不判网格碎不碎——碎壳归 defect_inv.fragmentation",
                                  rev=FRAMING_REV, aux=True),
    "silhouette.holes": dict(group="silhouette", measures="剪影内部被背景包围的透光洞数（+洞面积占比）",
                             cannot="分不清是网格破洞还是两层壳之间的缝——只能证明「这里透光」",
                             rev=FRAMING_REV, aux=False),
    "silhouette.mirror_iou.calibration": dict(group="silhouette", measures="版本回归量：同件两版之间应稳定（Δ<0.02）",
                                              cannot="没有可用于校准的对称基准件（AI 角色几乎都有单侧辫/饰物），不得当质量阈值",
                                              rev=FRAMING_REV, aux=True),
    "silhouette.mirror_iou": dict(group="silhouette", measures="正面左右镜像重叠率",
                                  cannot="未校准：不对称姿势/单侧道具/碎发都会压低，只做同件对比",
                                  rev=FRAMING_REV, aux=True),
}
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
        lab, ncomp = ndimage.label(m, structure=np.ones((3, 3)))
        # 透光洞：背景连通域里不接触画幅边框的那些（外圈背景不算洞）
        bl, nb = ndimage.label(~m, structure=np.ones((3, 3)))
        border = set(np.unique(np.concatenate([bl[0], bl[-1], bl[:, 0], bl[:, -1]])))
        sizes = {i: int((bl == i).sum()) for i in range(1, nb + 1)}
        # 只数「看得出」的洞：≥100px（1024 画幅的 0.01%）。像素级碎点是抗锯齿/纹理噪，不是破洞
        holes = sum(1 for i, sz in sizes.items() if i not in border and sz >= HOLE_MIN_PX)
        hole_px = sum(sz for i, sz in sizes.items() if i not in border and sz >= HOLE_MIN_PX)
    except Exception:
        ncomp, holes, hole_px = None, None, None
    flip = m[:, ::-1]
    inter = int((m & flip).sum()); union = int((m | flip).sum())
    gray = a.mean(axis=2)[m]
    lum = dict(mean=round(float(gray.mean()), 1), std=round(float(gray.std()), 1),
               blown=round(float((gray > 245).mean()) * 100, 1))
    # 细节能量：轮廓内灰度梯度（用整图梯度后掩码）
    g = np.hypot(*np.gradient(a.mean(axis=2).astype(np.float32)))
    detail = round(float(g[m].mean()), 2) if area else None
    return dict(image=os.path.basename(path), framing_rev=FRAMING_REV,
                camera="ortho",
                framing=dict(canvas=[w, h], bbox=[bw, bh], bbox_xy=[x0, y0],
                             fill_height_pct=round(bh / h * 100, 1),
                             fill_width_pct=round(bw / w * 100, 1),
                             clipped=bool(x0 <= EDGE_PX or y0 <= EDGE_PX
                                          or x1 >= w - EDGE_PX or y1 >= h - EDGE_PX)),
                gray=dict(lum, detail_energy=detail),
                silhouette=dict(area_px=area, area_pct=round(area / (w * h) * 100, 1),
                                aspect=round(bw / bh, 3) if bh else None,
                                components=ncomp, mirror_iou=round(inter / union, 3) if union else None,
                                compactness=compact, holes=holes,
                                hole_area_pct=round(hole_px / (w * h) * 100, 2) if hole_px is not None else None),
                _mask=m)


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
    fh = (f.get("framing") or {}).get("fill_height_pct")
    if fh is not None and fh < 60:
        checks.append(f"画高占比 {fh}% <60%：主体没占满画高，形态细节浪费（改取景并同步升 framing_rev）")
    if fh is not None and fh > 98:
        checks.append(f"画高占比 {fh}% ≥98%：贴边风险，手脚可能被裁")
    if any((v.get("framing") or {}).get("clipped") for v in (f, b, s)):
        checks.append("主体贴边被裁：四视图取景过紧，手脚可能缺")
    if (f.get("gray") or {}).get("blown", 0) > 8:
        checks.append(f"白模过曝（{f['gray']['blown']}% 像素贴近 255）：形体被压平，换中灰")
    if (f.get("silhouette") or {}).get("components", 0) > 6:
        checks.append(f"剪影 {f['silhouette']['components']} 个连通块（aux，未校准）：图上破洞/碎块多，"
                      "只描述图像，不据此推断网格碎不碎")
    out["checks"] = checks
    return out


def measure_dir(dirpath):
    """按 <stem>_front/left/right/back.png 读一组四视图（shots 默认命名）。"""
    stem = os.path.basename(os.path.abspath(dirpath))
    # 目录名不一定等于文件 stem（`--outdir /tmp/x` 时 stem 是资产名、目录名是 x）：
    # 目录名对不上就退回扫 `<任意>_front.png` 反推，否则静默读空（2026-12-09 端到端抓到）。
    if not os.path.exists(os.path.join(dirpath, f"{stem}_front.png")):
        cands = sorted(glob.glob(os.path.join(dirpath, "*_front.png")))
        if cands:
            stem = os.path.basename(cands[0])[: -len("_front.png")]
    pick = {}
    for tag in ("front", "side", "back"):
        for name in (f"{stem}_{tag}.png", f"{stem}_{'left' if tag == 'side' else tag}.png"):
            p2 = os.path.join(dirpath, name)
            if os.path.exists(p2):
                pick[tag] = p2
                break
    r = measure(pick.get("front", ""), pick.get("side", ""), pick.get("back", ""))
    for v in r["views"].values():
        v.pop("_mask", None)
    return r


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="", help="四视图目录（按 <stem>_front/left/right/back.png）")
    ap.add_argument("--front", default="")
    ap.add_argument("--side", default="")
    ap.add_argument("--back", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--write-silhouette", default="", help="把剪影图（黑底白形）写到该目录")
    a = ap.parse_args(argv)
    r = measure_dir(a.dir) if a.dir else measure(a.front, a.side, a.back)
    masks = {t: v.pop("_mask", None) for t, v in r["views"].items()}
    for tag, v in r["views"].items():
        print(f"{tag}: {v}")
    if a.write_silhouette:
        os.makedirs(a.write_silhouette, exist_ok=True)
        for tag, m in masks.items():
            if m is not None:
                out = os.path.join(a.write_silhouette, f"{tag}_silhouette.png")
                Image.fromarray((~m * 255).astype(np.uint8)).save(out)
                print("silhouette →", out)
    for c in r["checks"]:
        print("  ⚠ " + c)
    r["columns"] = COLUMNS
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        write_json(a.json, r, indent=1)
        print(f"json → {a.json}")
    return 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    sys.exit(main())
