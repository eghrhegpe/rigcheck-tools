# -*- coding: utf-8 -*-
"""shot_diff.py — 两张同帧 PNG 的数值差报告（改前/改后；不判好坏；细长条记 SEAM，质心差 ≥0.5px 记疑漂）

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

import pixlib as P   # 纯 numpy 掩膜判据（bbox / IoU / 连通块 / 裂缝候选），与 shotlib 共用一份

BG_TOL = 8          # 无 alpha 时，离边框中位色多远算前景
LAP_MASK_MIN = 50   # 分区 mask 至少这么多像素才做 Laplacian，否则标未测
HOT_COMP_MAX = 20000  # 超阈值像素超过这个数就不做连通块（噪点成片时没有裂缝可言）

# 帧漂疑似门槛（只看「整体平移」，不看面积）：真实 1px 机位漂移 = 质心 1.000px，
# 抗锯齿翻转 ~1e-4px，同日实测 1px 裂缝 0.02px。0.5px 是把两类分开的中线。
MOMENT_DRIFT_PX = 0.5
MOMENT_AREA_PCT = 1.0   # 面积变化 >1% 只作提示（改衣摆是真的会动面积，不能当帧漂）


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
    """[x0,y0,x1,y1] / None —— 委托 pixlib（本模块不再维护第二份）。"""
    return P.bbox(mask)


def moment(mask):
    """前景的面积与质心（亚像素）：整幅平移改的是质心，局部改形状改的是面积。

    为什么不用 bbox 四边：bbox 本身按整像素量化，1px 漂移与抗锯齿翻转都只差 1
    （2026-12-07 实测：同机复现 bbox 差 0，但另一张 1px 平移也只差 1，默认门槛放过）；
    质心是连续量，同日实测 1px 平移 = 1.000px、1px 裂缝 = 0.022px。
    """
    m = np.asarray(mask, bool)
    ys, xs = np.where(m)
    if not len(xs):
        return None
    return {"cx": float(xs.mean()), "cy": float(ys.mean()), "area": int(len(xs))}


def iou(a, b):
    """**前景** IoU：任一为空返回 None（未测），空并集不返回 1.0。

    2026-12-07 改口径：旧实现在两张空掩膜时返回 1.0，等于「整件衣料/整条袖子
    离开画面」也报 iou=1.0（实测 fg_px=[0,0] 仍判 OK）。几何互比要 0.0 口径的
    去用 `pixlib.iou_geom`（shotlib 那边就是它）。
    """
    return P.iou_fg(a, b)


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
    no_subject = False
    ma, mb = moment(fa), moment(fb)
    if max(cov) > 0.9:                   # 贴图渲染/渐变底：抠像退化成全画幅，同帧**未测**
        frame_check = "degenerate"
        dmax = P.bbox_delta(ba, bb)
    elif ba is not None and bb is not None:
        dmax = P.bbox_delta(ba, bb)
        same = dmax <= same_frame_px
    elif ba is None and bb is None:
        # 2026-12-07 改口径：两张都检不出前景 = **无从比**，不是「同帧」。
        # 旧实现判 same=True + iou=1.0，白布暗面贴近底色时整件衣料消失也报 OK。
        no_subject = True
        dmax = 0
    else:
        same = False

    frame_moment, drift_suspect = None, False
    if ma and mb and frame_check != "degenerate":
        dcx, dcy = mb["cx"] - ma["cx"], mb["cy"] - ma["cy"]
        darea_pct = 100.0 * (mb["area"] - ma["area"]) / float(ma["area"])
        frame_moment = {"dcx": round(dcx, 3), "dcy": round(dcy, 3),
                        "darea_px": int(mb["area"] - ma["area"]),
                        "darea_pct": round(darea_pct, 3)}
        # 只把「整体平移」判疑似：面积变化是真的会改（衣摆/发型），不能当帧漂
        drift_suspect = abs(dcx) >= MOMENT_DRIFT_PX or abs(dcy) >= MOMENT_DRIFT_PX

    if frame_check == "degenerate":
        verdict = "REPORT_NO_FRAME_CHECK"
    elif no_subject:
        verdict = "NO_SUBJECT"
    else:
        verdict = "REPORT" if same else "INVALID_FRAME"

    hot = px_d > over
    hot_comp = {"n": 0, "px_total": int(hot.sum()), "components": []}
    seam_note = None
    if 0 < int(hot.sum()) <= HOT_COMP_MAX:
        hot_comp = P.components(hot, max_components=8)
    elif int(hot.sum()) > HOT_COMP_MAX:
        seam_note = "hot_px>%d，连通块不做（成片噪点无裂缝可言）" % HOT_COMP_MAX
    seams = P.seam_candidates(hot_comp)
    # 2026-12-07 实测（亚像素平移 0.5px）：双线性插值会把整条边抹成 2px 宽的长条，
    # 长宽比过门槛 → 被当「细缝」报出来（芳乃 h05 一次 4 处，而整像素平移 0 处）。
    # 整体已疑漂时这些是漂移的副作用，不是裂缝：打漂标记，闸门只数未标记的。
    if drift_suspect:
        for sd in seams:
            sd["drift_like"] = True

    # 退化（前景≈全画幅）时两侧掩膜都近全 True，IoU 必≈1 → 不给数；
    # 正常帧才问前景 IoU，且任一为空返回 None（不再是 1.0）。
    iou_val = P.iou_fg(fa, fb) if frame_check != "degenerate" else None

    rep = {
        "schema": "imgdiff/1", "a": a_path, "b": b_path,
        "size": list(A.shape[:2]),
        "same_frame": same,
        "frame_check": frame_check,
        "same_frame_px": same_frame_px,
        "bbox": {"a": ba, "b": bb, "dmax": dmax},
        "frame_moment": frame_moment,
        "frame_drift_suspect": drift_suspect,
        "fg_px": [int(fa.sum()), int(fb.sum())],
        "fg_ratio": [round(cov[0], 4), round(cov[1], 4)],
        "metrics": {
            "global_mean_abs_diff": round(float(rgb_d.mean()), 3),
            "p95_abs_diff": round(float(np.percentile(px_d, 95)), 3),
            "p99_abs_diff": round(float(np.percentile(px_d, 99)), 3),
            "over_ratio": round(float(hot.mean()), 5),
            "over_threshold": over,
            # 退化（前景≈全画幅）时 IoU 恒≈1，是假读数 → None；空前景同样 None
            "silhouette_iou": None if iou_val is None else round(iou_val, 4),
            "max_abs_diff": round(float(px_d.max()), 3),
            "hot_px": int(hot.sum()),
            "hot_bbox": bbox(hot),
            # 2026-12-07：hot_bbox 是全部热点的总包围盒，一个孤立噪点就能把它拉满；
            # 连通块 + 细长形状门槛才扛得住（`seam_candidates` 抓 1px 裂缝）。
            "hot_components_n": hot_comp.get("n", 0),
            "hot_components": hot_comp.get("components", []),
            "seam_candidates": seams,
        },
        "verdict": verdict,
    }
    if seam_note:
        rep["metrics"]["component_note"] = seam_note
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
    elif rep.get("verdict") == "NO_SUBJECT":
        state = "无主体（两侧都检不出前景，读数不采信）"
    elif rep["same_frame"]:
        state = "OK"
    else:
        state = "不同帧（对比无效）"
    iou_txt = "未测" if m.get("silhouette_iou") is None else "%.4f" % m["silhouette_iou"]
    lines = [
        "SIZE %dx%d" % (rep["size"][0], rep["size"][1]),
        "BBOX a=%s b=%s dmax=%s %s" % (rep["bbox"]["a"], rep["bbox"]["b"], rep["bbox"]["dmax"], state),
        "DIFF mean=%.3f p95=%.3f p99=%.3f over%d=%.2f%% iou=%s" % (
            m["global_mean_abs_diff"], m["p95_abs_diff"], m.get("p99_abs_diff", 0.0),
            m["over_threshold"], m["over_ratio"] * 100.0, iou_txt),
        "HOT max=%.0f px>%d=%d bbox=%s" % (
            m["max_abs_diff"], m["over_threshold"], m["hot_px"], m["hot_bbox"]),
    ]
    if m["p95_abs_diff"] == 0.0 and m["over_ratio"] > 0.005:
        lines.append("NOTE p95=0 是因为变化集中在 <5%% 像素（超线面积 %.2f%%）；看 p99=%.1f / max=%.0f"
                     % (m["over_ratio"] * 100.0, m.get("p99_abs_diff", 0.0), m["max_abs_diff"]))
    fm = rep.get("frame_moment") or {}
    if rep.get("frame_drift_suspect"):
        lines.append("MOMENT 质心 dx=%+.3f dy=%+.3f（≥%.1fpx → 疑似帧漂/输入变了，别把数值当形变读）" % (
            fm.get("dcx", 0.0), fm.get("dcy", 0.0), MOMENT_DRIFT_PX))
    seams = m.get("seam_candidates") or []
    if seams:
        lines.append("SEAM 细长条 %d 处：%s" % (
            len(seams), "; ".join("%s %dx%dpx @%s" % (s["axis"], s["len_px"], s["width_px"],
                                                      s["bbox"]) for s in seams[:4])))
    elif m.get("hot_components_n"):
        lines.append("HOT 连通块 %d 块（无细长条）" % m["hot_components_n"])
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
