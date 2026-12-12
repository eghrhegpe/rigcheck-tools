# -*- coding: utf-8 -*-
"""test_shot_diff.py — 像素差报告的算术与同帧前提（系统 python + PIL，不需要 Blender）

钉住四件容易漂的事：
  同帧门槛（bbox 差 >1px 必须 INVALID，不许照报数值）
  均值口径（逐通道 vs 逐像素会差 1/3）
  p95 用逐像素跨通道最大差
  面积读数只算 >阈值 的像素
"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import numpy as np
from PIL import Image
from shot import shot_diff as D

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


def save(path, rgba):
    Image.fromarray(np.asarray(rgba, dtype=np.uint8), "RGBA").save(path)
    return str(path)


def sd_bbox(mask):
    ys, xs = np.where(mask)
    return None if not len(xs) else [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]


def eq(name, got, want, tol=1e-3):
    ok(name, abs(float(got) - float(want)) <= tol, f"{got!r} != {want!r}")


with tempfile.TemporaryDirectory() as td:
    td = Path(td)

    # 1) 全同图：零差、iou=1、同帧
    black = np.zeros((8, 8, 4), np.uint8)
    black[..., 3] = 255
    p0 = save(td / "a.png", black)
    r = D.report(p0, p0)
    eq("identical mean", r["metrics"]["global_mean_abs_diff"], 0.0)
    eq("identical p95", r["metrics"]["p95_abs_diff"], 0.0)
    # 空掩膜（纯色底无可抠主体）按新口径是「未测」None，不是 1.0（旧口径会把整件离画报成 iou=1）
    ok("identical empty iou is None", r["metrics"]["silhouette_iou"] is None)
    ok("identical no-subject same_frame is None", r["same_frame"] is None)

    # 1b) 同图但确有主体：iou 必须 1.0
    sq = black.copy()
    sq[2:6, 2:6, :3] = 255
    ps = save(td / "sq.png", sq)
    rsq = D.report(ps, ps)
    eq("subject identical iou", rsq["metrics"]["silhouette_iou"], 1.0)

    # 2) 一像素白：均值 = 3×255/(8×8×3)，p95 仍是 0（只有一个像素）
    b2 = black.copy()
    b2[3, 3, :3] = 255
    p1 = save(td / "b1.png", b2)
    r = D.report(p0, p1)
    eq("mean one-pixel", r["metrics"]["global_mean_abs_diff"], 3 * 255.0 / (8 * 8 * 3))
    eq("p95 one-pixel", r["metrics"]["p95_abs_diff"], 0.0, tol=0.0)
    eq("over one-pixel", r["metrics"]["over_ratio"], 1.0 / 64.0, tol=1e-5)

    # 3) 十像素差 100 灰阶：over32 只数这十个
    b3 = black.copy()
    b3[6, :5, :3] = 100
    b3[7, :5, :3] = 100
    p2 = save(td / "b2.png", b3)
    r = D.report(p0, p2, over=32)
    eq("over ten-px", r["metrics"]["over_ratio"], 10.0 / 64.0, tol=1e-5)

    # 3b) 1px 竖裂缝（20px 长）：均值/面积≈0，但 max 与 hot_bbox 必须指出来
    big0 = np.zeros((200, 200, 4), np.uint8)
    big0[..., 3] = 255
    pbig0 = save(td / "crack_a.png", big0)
    big1 = big0.copy()
    big1[10:30, 5, :3] = 255
    pbig1 = save(td / "crack_b.png", big1)
    r = D.report(pbig0, pbig1)
    eq("crack mean", r["metrics"]["global_mean_abs_diff"], 60 * 255.0 / (200 * 200 * 3), tol=1e-3)
    eq("crack max", r["metrics"]["max_abs_diff"], 255.0)
    ok("crack hot_px", r["metrics"]["hot_px"] == 20, str(r["metrics"]["hot_px"]))
    ok("crack hot_bbox", r["metrics"]["hot_bbox"] == [5, 10, 5, 29],
       str(r["metrics"]["hot_bbox"]))

    # 3c) 红图：数字抓不住的 20px 裂缝，红像素必须正好 20 个且落在原坐标
    hp = str(td / "crack_heat.png")
    h = D.heatmap(pbig0, pbig1, hp, over=32)
    rgb = np.asarray(Image.open(hp).convert("RGB"))
    red = np.all(rgb == np.array([255, 32, 32], np.uint8), axis=2)
    eq("heatmap hot count", h["hot_px"], 20.0, tol=0)
    eq("heatmap red pixels", int(red.sum()), 20.0, tol=0)
    ok("heatmap red bbox", sd_bbox(red) == [5, 10, 5, 29], str(sd_bbox(red)))


    # 4) 前景整体移 2px：px 门槛 1 → 不同帧（数值不采信）
    s = np.zeros((6, 6, 4), np.uint8)
    s[1:4, 1:3, :3] = 255
    s[1:4, 1:3, 3] = 255
    q0 = save(td / "s0.png", s)
    s2 = np.zeros_like(s)
    s2[1:4, 3:5, :3] = 255
    s2[1:4, 3:5, 3] = 255
    q2 = save(td / "s2.png", s2)
    r = D.report(q0, q2, same_frame_px=1)
    ok("shift2 invalid", r["same_frame"] is False and r["verdict"] == "INVALID_FRAME",
       str(r["bbox"]))
    ok("shift2 dmax", r["bbox"]["dmax"] == 2, str(r["bbox"]))

    # 5) 移 1px：px 门槛 1 → 同帧；iou=3/9
    s1 = np.zeros_like(s)
    s1[1:4, 2:4, :3] = 255
    s1[1:4, 2:4, 3] = 255
    q1 = save(td / "s1.png", s1)
    r = D.report(q0, q1, same_frame_px=1)
    ok("shift1 same_frame", r["same_frame"] is True)
    eq("shift1 iou", r["metrics"]["silhouette_iou"], 3.0 / 9.0)
    # bbox 只差 1px 被默认门槛放过，但质心差 1.000px → 必须标「疑似帧漂」
    ok("shift1 drift suspect", r["frame_drift_suspect"] is True, r.get("frame_moment"))
    eq("shift1 moment dcx", r["frame_moment"]["dcx"], 1.0)

    # 6) 尺寸不符 → INVALID，且不崩
    big = np.zeros((10, 10, 4), np.uint8)
    big[..., 3] = 255
    pbig = save(td / "big.png", big)
    r = D.report(p0, pbig)
    ok("size mismatch invalid", r["same_frame"] is False and r["verdict"] == "INVALID_FRAME")
    ok("size mismatch text", "INVALID" in D.text(r))

    # 7) 分区 Laplacian：给 mask 才算；未给小图 mask 标未测
    r = D.report(p0, p2, mask=p0)
    ok("mask too small = 未测", r["metrics"]["region_laplacian_ratio"] is None,
       str(r["metrics"].get("region_laplacian_ratio")))

    # 8) 贴图渲染/渐变底：抠像退化成全画幅 → 同帧未测，但不判 INVALID
    rnd = np.random.default_rng(7).integers(60, 200, size=(20, 20, 3), dtype=np.uint8)
    rnd4 = np.dstack([rnd, np.full((20, 20), 255, np.uint8)])
    ptex = save(td / "tex.png", rnd4)
    r = D.report(ptex, ptex)
    ok("degenerate frame_check", r["frame_check"] == "degenerate", str(r["frame_check"]))
    ok("degenerate same=None", r["same_frame"] is None, str(r["same_frame"]))
    ok("degenerate verdict", r["verdict"] == "REPORT_NO_FRAME_CHECK", r["verdict"])
    # 退化时两侧掩膜都近全 True，IoU 恒≈1 是假读数 → 必须给 None（2026-12-07）
    ok("degenerate iou is None", r["metrics"]["silhouette_iou"] is None,
       str(r["metrics"]["silhouette_iou"]))

    # 9) 近底色目标：整块衣料离画（差 4 灰阶），两侧都抠不出前景 → NO_SUBJECT，不许报 OK
    base = np.full((200, 200, 3), 204, np.uint8)
    g0 = base.copy()
    g0[40:160, 60:140] = 208
    g1 = base.copy()
    g1[40:160, 140:200] = 208          # 整块右移 80px（“袖子飞了”）
    op = np.full((200, 200), 255, np.uint8)
    rs = D.report(save(td / "subj_a.png", np.dstack([g0, op])),
                  save(td / "subj_b.png", np.dstack([g1, op])))
    ok("near-bg no_subject", rs["verdict"] == "NO_SUBJECT", rs["verdict"])
    ok("near-bg fg empty", rs["fg_px"] == [0, 0], str(rs["fg_px"]))
    ok("near-bg iou none", rs["metrics"]["silhouette_iou"] is None)

    # 10) 细裂缝 + 远处孤立热点：hot_bbox 被拉满，但 seam_candidates 仍只指裂缝
    bgc = np.full((200, 200, 3), 33, np.uint8)
    sc = bgc.copy()
    sc[40:160, 60:140] = 150
    sc2 = sc.copy()
    sc2[50:111, 100] = 255             # 1px × 61 竖裂缝
    sc2[45, 65] = 255                  # 主体内远处孤立噪点
    rseam = D.report(save(td / "seam_a.png", np.dstack([sc, op])),
                     save(td / "seam_b.png", np.dstack([sc2, op])))
    ok("seam same frame", rseam["same_frame"] is True, str(rseam["bbox"]))
    ok("seam hot_bbox polluted by speck",
       rseam["metrics"]["hot_bbox"] == [65, 45, 100, 110], str(rseam["metrics"]["hot_bbox"]))
    ok("seam components two", rseam["metrics"]["hot_components_n"] == 2,
       str(rseam["metrics"]["hot_components_n"]))
    seams = rseam["metrics"]["seam_candidates"]
    ok("seam candidates one", len(seams) == 1, str(seams))
    if seams:
        ok("seam bbox", seams[0]["bbox"] == [100, 50, 100, 110], str(seams[0]))
        ok("seam axis/len", seams[0]["axis"] == "v" and seams[0]["len_px"] == 61
           and seams[0]["width_px"] == 1, str(seams[0]))
    ok("seam in text", "SEAM" in D.text(rseam), D.text(rseam))
    # 缝只挪质心 0.02px 量级，不能被判成帧漂
    ok("seam no drift suspect", rseam["frame_drift_suspect"] is False, rseam.get("frame_moment"))
    ok("真缝不标 drift_like", all(not x.get("drift_like") for x in seams), str(seams))

    # 7b) 亚像素整帧平移：双线性把边抹成 2px 宽长条 → 细缝候选取到的是漂移副作用，
    #     必须打 drift_like，闸门不再重复计（芳乃 h05 实跑 4 处、h1 0 处，2026-12-07）
    base = np.zeros((80, 80, 4), np.uint8)
    base[..., 3] = 255
    base[10:70, 20:50, :3] = 255
    a_img = Image.fromarray(base, "RGBA")
    a_arr = np.asarray(a_img).astype(np.float32)
    pad = np.pad(a_arr, ((0, 0), (2, 2), (0, 0)), mode="edge")
    x = np.arange(80) + 0.5 + 2
    i0 = np.floor(x).astype(int); w = (x - i0)[None, :, None]
    shifted = pad[:, i0] * (1 - w) + pad[:, i0 + 1] * w
    pa = save(td / "sub_a.png", base)
    pb = save(td / "sub_b.png", shifted.round().astype(np.uint8))
    rsub = D.report(pa, pb)
    ok("亚像素->疑漂", rsub["frame_drift_suspect"] is True, str(rsub.get("frame_moment")))
    ok("亚像素细缝全带 drift_like",
       all(x.get("drift_like") for x in rsub["metrics"]["seam_candidates"]),
       str(rsub["metrics"]["seam_candidates"])[:200])


def main() -> int:
    for f in FAIL:
        print("FAIL " + f)
    print("%d/%d" % (N[0] - len(FAIL), N[0]))
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
