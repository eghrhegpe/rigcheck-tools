# -*- coding: utf-8 -*-
"""shot_diff.py — 两张同帧 PNG 的数值差报告（改前/改后；只报变了多少、变在哪，不判好坏）

    python _rigcheck/shot_diff.py --a before.png --b after.png [--json out.json]
        [--same-frame-px 1] [--over 32] [--mask region.png]

为什么（docs/1007 §5.1）：UV 重排/重烘/retopo 之后，「变了多少」此前只有一次性脚本
（0607 眼片 0.94 / 0.73%）。候选卡里的指标没有 CLI，`view_compare` 只出对照图、
`pose_proof` 只出红块图。本工具把「同帧前提 + 四项报告数」固化成一条命令。

口径（照 visual-regression-probe §三）：
- 先判同帧：前景包围盒四边差 ≤ `--same-frame-px` 且尺寸一致；否则标 INVALID，
  不给通过线（不同帧的像素差没有意义）。
- `global_mean_abs_diff` 全图逐通道 |a-b| 均值 0–255（会掩盖局部变软）；
- `p95_abs_diff` 逐像素跨通道最大差 p95（看局部大变化）；
- `over_ratio`  差 > `--over` 灰阶的像素占比（「变了多大面积」）；
- `silhouette_iou` 前景轮廓 IoU（有 alpha 用 alpha，否则按边框中位色抠像）；
- `max_abs_diff` 单点最大差 + `hot_px`/`hot_bbox` 超阈值像素的个数与包围盒——
  面积读数看不见 1px 裂缝（60px 只占 0.01%），单点最大与位置能看见（2026-12-07 PK 结论）；
- `region_laplacian_ratio` 可选：给了稳定 `--mask` 才算（新/旧锐度比，无绝对阈值）；
- `--heatmap out.png` 可选：红=超阈值、黄=可见但未超线，底图压暗到 35% 保留位置感。
  数字抓不住 1px 裂缝（PK：面积只 +0.01%），红图能一眼看见——这是给人看的定位图，不是判据。

**不进闸门、不产 PASS/FAIL**：报告只说整体变了多少、局部最大在哪、是否同帧；
改善/回归/可接受由用户裁定（docs/1007 §5.4）。退出码：0 出报告（含「同帧未测」）、
3 不同帧（INVALID）、2 输入错误。
"""
from __future__ import annotations

import argparse
import json
import sys

import numpy as np
from PIL import Image

BG_TOL = 8          # 无 alpha 时，离边框中位色多远算前景
LAP_MASK_MIN = 50   # 分区 mask 至少这么多像素才做 Laplacian，否则标未测


def load(path):
    im = Image.open(path).convert("RGBA")
    return np.asarray(im, dtype=np.float32)


def fg_mask(rgba):
    """前景：alpha **确实带透明**时优先（silhouette/透明底渲染）；整幅不透明就按边框抠像。

    坑：透明底图边缘可能留 0.5 alpha，`any(alpha<250)` 会把整幅当前景、bbox 变全画幅，
    同帧判据形同虚设。用「透光面积占比」判才算数。
    """
    al = rgba[..., 3]
    trans = float((al < 128).mean())
    if trans > 0.005:
        return al > 128
    rgb = rgba[..., :3]
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bg = np.median(border, axis=0)
    return np.abs(rgb - bg).max(axis=2) > BG_TOL


def bbox(mask):
    ys, xs = np.where(mask)
    if not len(xs):
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]


def iou(a, b) -> float:
    u = np.logical_or(a, b).sum()
    if not u:
        return 1.0
    return float(np.logical_and(a, b).sum() / u)


def laplacian(lum):
    return np.abs(4.0 * lum[1:-1, 1:-1] - lum[:-2, 1:-1] - lum[2:, 1:-1]
                  - lum[1:-1, :-2] - lum[1:-1, 2:])


def heatmap(a_path, b_path, out_path, over=32, mild=8):
    """差异红图：红=差>over，黄=差>mild（可见但未超线），底图压暗 35%。尺寸不符直接抛错。"""
    A, B = load(a_path), load(b_path)
    if A.shape != B.shape:
        raise ValueError("尺寸不符 %s vs %s" % (A.shape, B.shape))
    d = np.abs(A[..., :3] - B[..., :3]).max(axis=2)
    base = (A[..., :3].mean(axis=2) * 0.35).astype(np.uint8)
    rgb = np.stack([base, base, base], axis=2)
    rgb[(d > mild) & (d <= over)] = (255, 200, 0)
    rgb[d > over] = (255, 32, 32)
    Image.fromarray(rgb).save(out_path)
    return {"heatmap": out_path, "hot_px": int((d > over).sum()),
            "mild_px": int(((d > mild) & (d <= over)).sum())}


def report(a_path, b_path, same_frame_px=1, over=32, mask=None) -> dict:
    A, B = load(a_path), load(b_path)
    if A.shape != B.shape:
        return {"schema": "imgdiff/1", "a": a_path, "b": b_path,
                "size": [list(A.shape[:2]), list(B.shape[:2])],
                "same_frame": False, "reason": "SIZE_MISMATCH", "verdict": "INVALID_FRAME"}

    rgb_d = np.abs(A[..., :3] - B[..., :3])
    px_d = rgb_d.max(axis=2)
    fa, fb = fg_mask(A), fg_mask(B)
    ba, bb = bbox(fa), bbox(fb)
    cov = (float(fa.mean()), float(fb.mean()))
    frame_check, dmax, same = "bbox", None, None
    if max(cov) > 0.9:                   # 贴图渲染/渐变底：抠像退化成全画幅，同帧**未测**
        frame_check = "degenerate"
        if ba is not None and bb is not None:
            dmax = int(max(abs(ba[i] - bb[i]) for i in range(4)))
    elif ba is not None and bb is not None:
        dmax = int(max(abs(ba[i] - bb[i]) for i in range(4)))
        same = dmax <= same_frame_px
    elif ba is None and bb is None:      # 两张都是空图（黑底/透明）：同帧
        dmax = 0
        same = True
    else:
        same = False

    if frame_check == "degenerate":
        verdict = "REPORT_NO_FRAME_CHECK"
    else:
        verdict = "REPORT" if same else "INVALID_FRAME"

    rep = {
        "schema": "imgdiff/1", "a": a_path, "b": b_path,
        "size": list(A.shape[:2]),
        "same_frame": same,
        "frame_check": frame_check,
        "same_frame_px": same_frame_px,
        "bbox": {"a": ba, "b": bb, "dmax": dmax},
        "fg_px": [int(fa.sum()), int(fb.sum())],
        "fg_ratio": [round(cov[0], 4), round(cov[1], 4)],
        "metrics": {
            "global_mean_abs_diff": round(float(rgb_d.mean()), 3),
            "p95_abs_diff": round(float(np.percentile(px_d, 95)), 3),
            "over_ratio": round(float((px_d > over).mean()), 5),
            "over_threshold": over,
            "silhouette_iou": round(iou(fa, fb), 4),
            "max_abs_diff": round(float(px_d.max()), 3),
            "hot_px": int((px_d > over).sum()),
            "hot_bbox": bbox(px_d > over),
        },
        "verdict": verdict,
    }
    if mask:
        m = load(mask)
        mm = fg_mask(m)
        if mm.shape != fa.shape:
            rep["metrics"]["region_laplacian_ratio"] = None
            rep["metrics"]["region_note"] = "mask 尺寸不符"
        elif int(mm.sum()) < LAP_MASK_MIN:
            rep["metrics"]["region_laplacian_ratio"] = None
            rep["metrics"]["region_note"] = "mask px<%d" % LAP_MASK_MIN
        else:
            la = laplacian(A[..., :3].mean(axis=2))[1:-1, 1:-1][mm[1:-1, 1:-1]]
            lb = laplacian(B[..., :3].mean(axis=2))[1:-1, 1:-1][mm[1:-1, 1:-1]]
            old = float(np.mean(la)) if la.size else 0.0
            new = float(np.mean(lb)) if lb.size else 0.0
            rep["metrics"]["region_laplacian_ratio"] = (
                round(new / old, 4) if old > 1e-6 else None)
            rep["metrics"]["region_px"] = int(mm.sum())
    return rep


def text(rep) -> str:
    if not rep.get("same_frame") and rep.get("reason") == "SIZE_MISMATCH":
        return "SIZE_MISMATCH %s vs %s\nVERDICT INVALID_FRAME" % (rep["size"][0], rep["size"][1])
    m = rep["metrics"]
    if rep.get("frame_check") == "degenerate":
        state = "未测（前景≈全画幅，抠像退化）"
    elif rep["same_frame"]:
        state = "OK"
    else:
        state = "不同帧（对比无效）"
    lines = [
        "SIZE %dx%d" % (rep["size"][0], rep["size"][1]),
        "BBOX a=%s b=%s dmax=%s %s" % (rep["bbox"]["a"], rep["bbox"]["b"], rep["bbox"]["dmax"], state),
        "DIFF mean=%.3f p95=%.3f over%d=%.2f%% iou=%.4f" % (
            m["global_mean_abs_diff"], m["p95_abs_diff"], m["over_threshold"],
            m["over_ratio"] * 100.0, m["silhouette_iou"]),
        "HOT max=%.0f px>%d=%d bbox=%s" % (
            m["max_abs_diff"], m["over_threshold"], m["hot_px"], m["hot_bbox"]),
    ]
    if "region_laplacian_ratio" in m:
        r = m["region_laplacian_ratio"]
        lines.append("REGION laplacian_ratio=%s px=%s" % (
            "未测" if r is None else "%.4f" % r, m.get("region_px", "未测")))
    lines.append("VERDICT %s（只报变化，好坏由用户判；不进闸门）" % rep["verdict"])
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="两张同帧 PNG 的数值差报告（不进闸门）")
    ap.add_argument("--a", required=True, help="改前 PNG")
    ap.add_argument("--b", required=True, help="改后 PNG")
    ap.add_argument("--json", default=None, help="读数落盘（建议 reports/imgdiff/<名>.json）")
    ap.add_argument("--same-frame-px", type=int, default=1, help="同帧门槛：前景包围盒四边差上限")
    ap.add_argument("--over", type=int, default=32, help="面积读数阈值（灰阶）")
    ap.add_argument("--mask", default=None, help="分区 Laplacian 的稳定 mask（可选）")
    ap.add_argument("--heatmap", default=None, help="差异红图输出 PNG（红=超线，黄=可见未超线）")
    a = ap.parse_args(argv)
    try:
        rep = report(a.a, a.b, a.same_frame_px, a.over, a.mask)
    except Exception as e:          # 读图/尺寸异常 → 输入错误（不是"对比无效"）
        print("INPUT_ERROR %s" % e)
        return 2
    print(text(rep))
    if a.heatmap:
        try:
            h = heatmap(a.a, a.b, a.heatmap, a.over)
            print("HEATMAP %s hot=%d mild=%d" % (h["heatmap"], h["hot_px"], h["mild_px"]))
        except Exception as e:
            print("HEATMAP_ERROR %s" % e)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print("JSON", a.json)
    return 3 if rep["verdict"] == "INVALID_FRAME" else 0


if __name__ == "__main__":
    raise SystemExit(main())
