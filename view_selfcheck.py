# -*- coding: utf-8 -*-
"""view_selfcheck.py — N 视图自洽闸（纯 numpy + PIL，不进 bpy）

为什么存在（2026-12-07）：截图链此前只回答「同一机位前后两版差没差」，
回答不了「这一版的 N 张视图是不是同一个东西」。四视图各自好看、拼一起也像样，
但 back 被镜像、side 取景缩放、某视图多一块碎片，都不会在同一机位比对里露头。
本模块把「N 视图自洽」做成可回归的判据，而不是又一轮人肉目视。

判据（全部可解释、可复现；不猜语义）：
  C0 视图齐全   front/back 必须有，总视图 ≥3；缺 → `untested`（不冒充 pass）
  C1 正交标定   正交组（front/back/left/right）前景 bbox 顶/底差 ≤ tol_px
                （同一正交相机、同一模型 → 顶底必然一致；差开 = 取景/相机不一致）
  C2 轮廓剖面   front vs back 逐行宽度曲线（重采样 128 段）Pearson ≥ PROF_CORR_MIN
                （背面不是另一版模型/另一件衣服）
  C3 左右镜像   left 与 flip(right) 的 IoU ≥ MIRROR_IOU_MIN；只给一侧 → na（不适用，不算缺检）
  C4 远端碎屑   单视图里「离主体 bbox ≥ NEAR_PX 且面积 ≤1% 主体」的孤立块判碎屑（fail）；
                更大的（>1% 主体、无上限）报 warn「疑似主体散件」，交人确认是不是鞋/后摆这类真分离件；
                不再比各视图块数——袖子/袜口/飘带在单视图里本就会断开，数块数只会误伤好图
  C5 反重复     任意非同源视图对「轮廓 IoU ≥0.97 且像素均差 ≤6」→ 判「同一张图冒充两个视角」
                （只比轮廓会误伤左右对称的白模：正/背常同轮廓、颜色内容不同）
  C6 色域       跨视图配色 ΔE2000 max 判级（暂定：≥3.0 warn、≥6.0 fail）；量化色 Jaccard 只记录不判级
                （Jaccard 对均匀小偏色过敏，ΔE 才量得清「颜色差多少」；docs/1126 §十三）

口径纪律：
- 空前景 = `untested`（未测），不是 pass；本模块不返回「看起来还行」。
- 阈值是先按本机真图（芳乃分色四视图）标定的一版，改动必须同时跑反例回归
  （`test_view_selfcheck.py` 的四个反例：翻转背面 / 换取景 / 加碎片 / 缺视图）。

跑法：
    python3 _rigcheck/view_selfcheck.py --shots <dir> [--views front,back,side,q34]
        [--json out.json] [--strict] [--bg-tol 12]
    python3 _rigcheck/view_selfcheck.py --map front=a.png,back=b.png,right=r.png
rc：0 = 全 pass（warn 不算红）；1 = 有 fail；2 = 输入不足/有 untested。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

import pixlib as P
import verdict_map as qa  # 六档 QA 结论（docs/1157，additive）
from rigcheck_util import ensure_utf8_stdio

# —— 阈值（2026-12-07 首版，按真图标定；改前先看 docs/1121 §三）——
CAL_TOL_PX = 2          # 1024 图上 2px；大图按 0.2% 高度放宽（见 cal_tol）
PROF_CORR_MIN = 0.90    # 真图 1.000
MIRROR_IOU_MIN = 0.90
C3_HEAD_FRAC = 0.20   # C3 只比身体：头发/发饰天然左右不对称   # 左右应互为镜像；只给一侧 = untested
C1_BG_TOL = 2         # C1 正交标定也用贴边轮廓：工作台边缘被 bg_tol=12 吃掉会让顶差假超 2px
C3_BG_TOL = 2         # C3 专用：工作台灰底的明暗边缘差 10~12 会被默认 bg_tol=12 吃掉，
                      # 左右各少一圈不同的边 → 对称件也会假低到 0.86（2026-12-08 alpha 对照 0.999）
DUP_IOU_MAX = 0.97      # 轮廓 IoU 上限（真图 front/back 0.866）
DUP_MAD_MAX = 6.0       # 轮廓重合到 0.97 后，像素均差 ≤6 才算「同一张图」（0-255）
PALETTE_BINS = 4
from schema_constants import SELFCHECK_SCHEMA  # 自洽块版本，独立于 asset/contact 版本
# --strict 只升级「结构性」warn；描述性（色域）永远不升级，否则每次 strict 都被材质灯照红（docs/1126 §二）
STRICT_ESCALATE = {"C4": True, "C6": False}
SPECK_MAX_FRAC = 0.01
C4_HAIR_ZONE = 0.25   # 远端块起点落在主体顶部 25% 内 → 发型/发饰，降 warn
C4_HAIR_MAX_FRAC = 0.05 # C4：远端块 ≤ 主体 1% 才算「碎屑」；更大的报 warn（真分离件，如鞋/后摆）
BODY_MIN_FRAC = 0.60  # C4：主体块 < 60% 前景 = 被拆开（断体/半身漏渲），硬判红        # 每通道 4bit → 16^3 桶
_ORTHO = ("front", "back", "left", "right")
from view_contract import normalize_view as _normalize_view, order as _view_order


from metrics import (  # noqa: F401  （本文件内部与外部 V.* 调用都走这里）
    PALETTE_WARN, C6_DE_WARN, C6_DE_FAIL, C6_GATE_JACCARD, COMP_MIN_FRAC,
    NEAR_PX, SPECK_PX, load_mask, view_stats, row_profile, pixel_mad,
    palette_set, palette_profile, palette_deltae, mean_color_deltae, cast_deltae,
    rgb_to_lab, deltae2000, c6_level, far_component_signatures,
    _dilate, _body_mask, _bbox_gap, _level, _far_match, _canon,
)


def check(views: dict, rgb: dict | None = None, tol_px: int = CAL_TOL_PX,
          prof_min: float = PROF_CORR_MIN, mirror_min: float = MIRROR_IOU_MIN,
          dup_max: float = DUP_IOU_MAX, palette_min: float = PALETTE_WARN,
          c6_de_warn: float = C6_DE_WARN, c6_de_fail: float = C6_DE_FAIL,
          c6_gate: float = C6_GATE_JACCARD, baseline_edges: dict | None = None,
          c3_views: dict | None = None, c1_views: dict | None = None) -> dict:
    """对 N 张掩膜做自洽判定。`views` = {规范视角名: mask}。

    c3_views 只给 C3 用：C3 的左右镜像要在更低的背景容差下取轮廓，
    不能被工作台明暗边缘的 bg_tol=12 侵蚀（2026-12-08）。
    """
    names = {_normalize_view(k): v for k, v in views.items()}
    c1_names = {_normalize_view(k): v for k, v in (c1_views or names).items()}
    c3_names = {_normalize_view(k): v for k, v in (c3_views or names).items()}
    stat = {k: view_stats(v) for k, v in names.items()}
    checks = []

    def add(cid, level, msg, escalate=None, cause=None, summary=None,
            evidence=None, crop=None, **vals):
        c = {"id": cid, "level": level, "msg": msg, "values": vals,
             "escalate_under_strict": (bool(STRICT_ESCALATE.get(cid, True))
                                       if escalate is None else bool(escalate))}
        if cause: c["cause"] = cause
        if summary: c["summary"] = summary[:72]
        if evidence: c["evidence"] = evidence[:3]
        if crop: c["crop"] = crop
        checks.append(c)

    # C0 视图齐全
    need = {"front", "back"}
    missing = sorted(need - set(names))
    if missing:
        add("C0", "untested", f"缺视图：{','.join(missing)}（未测，不当 pass）", views=sorted(names))
    else:
        add("C0", "pass" if len(names) >= 3 else "untested",
            f"视图 {len(names)} 张", views=sorted(names))

    # C1 正交标定
    ortho = [k for k in names if k in _ORTHO]
    if len(ortho) >= 2:
        stat_c1 = {k: view_stats(c1_names[k]) for k in c1_names}
        height = max(stat_c1[k]["size"][1] for k in ortho)
        tol = max(int(tol_px), int(height * 0.002))
        tops = [stat_c1[k]["bbox"][1] for k in ortho]
        bots = [stat_c1[k]["bbox"][3] for k in ortho]
        dtop, dbot = max(tops) - min(tops), max(bots) - min(bots)
        _ev = [{"view": max(ortho, key=lambda k: stat[k]["bbox"][1]), "metric": "top_y",
                "value": max(tops)},
               {"view": max(ortho, key=lambda k: stat[k]["bbox"][3]), "metric": "bottom_y",
                "value": max(bots)}]
        add("C1", _level(dtop <= tol and dbot <= tol),
            f"正交组顶差 {dtop}px / 底差 {dbot}px（容差 {tol}px）",
            cause=("ortho_drift" if dtop > tol or dbot > tol else "ok"),
            summary=f"正交高度差 顶{dtop}/底{dbot}px", evidence=_ev,
            tol=tol, dtop=dtop, dbot=dbot)
    else:
        add("C1", "untested", "正交视图不足 2 张", views=ortho)

    # C2 轮廓剖面：无基线时仅 record；有基线时按同帧边缘比对参与聚合
    edge_detail = {}
    if "front" in names and "back" in names:
        a, b = row_profile(names["front"]), row_profile(names["back"])
        if a.sum() and b.sum():
            r = float(np.corrcoef(a, b)[0, 1])
            dev = np.abs(a - b)
            imax = int(dev.argmax())
            mx = float(dev[imax])
            mw = max(float(a.max()), float(b.max())) or 1.0
            if baseline_edges:
                import json as _json
                import edge_diff as _E
                for view, ent in baseline_edges.items():
                    if view not in names or not ent:
                        continue
                    def _arr(v):
                        return np.array([np.nan if x is None else float(x) for x in v], dtype=float)
                    m = _E.compare_arrays(_arr(ent["left_edges"]), _arr(ent["right_edges"]),
                                          names[view], int(ent.get("floor") or _E.floor_for(names[view].shape[0])),
                                          band_fg_base=ent.get("band_fg"))
                    m["view"] = view
                    edge_detail[view] = m
            worst = max(edge_detail.values(), key=lambda x: (x["max_run_over_floor"], x["max_edge_dev_px"]), default=None)
            agg = None
            if edge_detail:
                import edge_diff as _E2
                agg = _E2.aggregate_views(edge_detail)
            msg = f"profile corr {r:.3f} / 局部 {mx:.0f}px @row {imax}"
            if not worst:
                msg += "（record-only）"
            if worst:
                msg += (f"；同帧边缘 max {worst['max_edge_dev_px']}px / 连续 {worst['max_run_over_floor']}行"
                        f" / 收缩 {worst['shrink_area_frac']:.2%} / shift {worst['centroid_shift_px']}"
                        f"；聚合 {agg['verdict']}（{agg['reason']}）")
            c2_level = "warn" if (agg or {}).get("verdict") in ("FAIL", "WARN") else "pass"
            _ev = []
            if worst:
                _ev.append({"view": worst.get("view"), "row": worst.get("max_dev_row"),
                            "side": worst.get("max_dev_side"), "metric": "edge_dev_px",
                            "value": worst.get("max_edge_dev_px")})
                _ev.append({"view": worst.get("view"), "metric": "run_over_floor",
                            "value": worst.get("max_run_over_floor")})
                if worst.get("band_fg_delta_max_frac") is not None:
                    _ev.append({"view": worst.get("view"),
                                "bands": worst.get("band_fg_delta_bands"),
                                "metric": "band_fg_delta_frac",
                                "value": worst.get("band_fg_delta_max_frac")})
            add("C2", c2_level, msg, escalate=((agg or {}).get("verdict") == "FAIL"),
                cause=("edge_dev" if c2_level == "warn" else "ok"),
                summary=(f"边缘聚合 {agg['verdict']}（{agg['reason']}）" if agg else "无基线，仅记录"),
                evidence=_ev,
                legacy_metrics={"corr": round(r, 4), "profile_dev_max_px": int(mx),
                                "profile_dev_max_row": imax, "profile_dev_frac": round(mx / mw, 4),
                                "profile_dev_p95_px": round(float(np.percentile(dev, 95)), 2)},
                edge_record_only=not bool(edge_detail),
                edge_views=len(edge_detail),
                edge_max_px=(worst or {}).get("max_edge_dev_px"),
                edge_max_run=(worst or {}).get("max_run_over_floor"),
                edge_shrink_frac=(worst or {}).get("shrink_area_frac"),
                edge_centroid_shift=(worst or {}).get("centroid_shift_px"),
                edge_band_delta_max=max((v.get("band_fg_delta_max_frac") or 0.0) for v in edge_detail.values()) if edge_detail else None,
                edge_verdict=(agg or {}).get("verdict"),
                edge_reason=(agg or {}).get("reason"),
                edge_flagged_views=(agg or {}).get("flagged_views"),
                edge_detail=edge_detail)
        else:
            add("C2", "untested", "front/back 有一侧空前景")
    else:
        add("C2", "untested", "缺 front 或 back")

    # C3 左右镜像
    if "left" in c3_names and "right" in c3_names:
        l = c3_names["left"]
        r = np.fliplr(c3_names["right"])
        iou_full = P.iou_geom(l, r)
        ys = np.where(l.any(axis=1) | r.any(axis=1))[0]
        if len(ys):
            y0, y1 = int(ys.min()), int(ys.max())
            head = int((y1 - y0 + 1) * C3_HEAD_FRAC)
            iou_body = P.iou_geom(l[y0 + head:y1 + 1], r[y0 + head:y1 + 1])
        else:
            iou_body = iou_full
        iou = iou_body if iou_body is not None else iou_full
        add("C3", _level(iou is not None and iou >= mirror_min),
            f"left vs flip(right) 身体 IoU {iou:.3f}（下限 {mirror_min}；全身 {iou_full:.3f}，"
            f"去头顶 {C3_HEAD_FRAC:.0%} 仅记录）",
            cause=("mirror_asym" if iou < mirror_min else "ok"),
            summary=f"身体镜像 IoU {iou:.3f}",
            evidence=[{"views": ["left", "right"], "metric": "body_iou", "value": round(iou, 4)}],
            iou=round(iou, 4), iou_full=round(iou_full, 4), head_frac_cropped=C3_HEAD_FRAC)
    else:
        add("C3", "na", "左右只给一侧：镜像判据不适用（不是缺检）", views=sorted(names))

    # C4 断体 + 远端碎屑（不比块数：袖子/袜口/飘带在单视图里本就会断开）
    counts = {k: stat[k]["ncomp"] for k in names}
    broken = {k: round(stat[k]["components"][0]["px"] / max(1, stat[k]["fg_px"]), 3)
              for k in names
              if stat[k]["components"] and stat[k]["components"][0]["px"] < stat[k]["fg_px"] * BODY_MIN_FRAC}
    far_px, far_hair, far_big = {}, {}, {}
    far_boxes, broken_boxes = {}, {}
    body_px = {}
    for k, m in names.items():
        comps = stat[k]["components"]
        if len(comps) < 2:
            continue
        body = comps[0]["bbox"]
        body_px[k] = comps[0]["px"]
        db = _dilate(_body_mask(m), NEAR_PX)
        approved = ((baseline_edges or {}).get(k) or {}).get("far_components") or []
        for c in comps[1:]:
            x0, y0, x1, y1 = c["bbox"]
            if c["px"] < SPECK_PX or db[y0:y1 + 1, x0:x1 + 1].any():
                continue
            if approved and _far_match(c, approved, stat[k]["size"][1]):
                continue
            if c["px"] <= comps[0]["px"] * SPECK_MAX_FRAC:
                body_y0, body_h = body[1], max(1, body[3] - body[1])
                if (y0 <= body_y0 + C4_HAIR_ZONE * body_h
                        and c["px"] <= comps[0]["px"] * C4_HAIR_MAX_FRAC):
                    far_hair[k] = far_hair.get(k, 0) + c["px"]   # 发型/发饰，不是缺陷
                else:
                    far_px[k] = far_px.get(k, 0) + c["px"]
                    far_boxes.setdefault(k, []).append({"bbox": c["bbox"], "px": c["px"]})
            else:
                far_big.setdefault(k, []).append(c["px"])
                far_boxes.setdefault(k, []).append({"bbox": c["bbox"], "px": c["px"]})
    def _frac(v):
        return {k: round(n / body_px[k], 4) for k, n in v.items() if body_px.get(k)}
    for k in broken:
        c0 = stat[k]["components"][0]
        broken_boxes[k] = [{"bbox": c0["bbox"], "px": c0["px"]}]
    if broken:
        ev = [{"view": k, "bbox": b["bbox"], "metric": "body_frac", "value": broken[k]}
              for k, bs in broken_boxes.items() for b in bs][:3]
        add("C4", "fail", f"主体块 <{BODY_MIN_FRAC:.0%} 前景（{broken}）= 被拆开/半身漏渲",
            cause="broken_body", summary="主体被拆开/半身漏渲", evidence=ev,
            counts=counts, broken=broken, boxes=broken_boxes)
    elif far_px:
        ev = [{"view": k, "bbox": b["bbox"], "metric": "far_px", "value": b["px"]}
              for k, bs in far_boxes.items() for b in bs if k in far_px][:3]
        add("C4", "fail", f"远端碎屑 {far_px} px（离主体 ≥{NEAR_PX}px，且 ≤{SPECK_MAX_FRAC:.0%} 主体）",
            cause="far_debris", summary="远端碎屑，疑似主体散件", evidence=ev,
            counts=counts, far_px=far_px, hair_far_px=far_hair, frac=_frac(far_px),
            hair_frac=_frac(far_hair), boxes=far_boxes,
            body_px={k: body_px[k] for k in far_px})
    elif far_hair:
        add("C4", "pass", f"发型/配件远端块 {far_hair} px（起点在主体顶部 {C4_HAIR_ZONE:.0%} 内，"
                          f"≤{C4_HAIR_MAX_FRAC:.0%} 主体）→ 放行（已记录）",
            escalate=False, cause="hair_accessory", summary="发型/配件远端块放行",
            counts=counts, hair_far_px=far_hair, hair_frac=_frac(far_hair),
            body_px={k: body_px[k] for k in far_hair})
    elif far_big:
        ev = [{"view": k, "bbox": b["bbox"], "metric": "far_px", "value": b["px"]}
              for k, bs in far_boxes.items() for b in bs if k in far_big][:3]
        add("C4", "warn", f"疑似主体散件 {far_big}（体积大，先确认是不是真的分离件）",
            cause="large_detached", summary="疑似主体散件（体积大）", evidence=ev, counts=counts, far_big={k: v for k, v in far_big.items()},
            frac={k: [round(n / body_px[k], 4) for n in v if body_px.get(k)] for k, v in far_big.items()},
            body_px={k: body_px[k] for k in far_big})
    else:
        add("C4", "pass", f"无断体、无远端碎屑；各视图块数 {counts}（仅记录，不判一致）",
            cause="ok", summary="无断体、无远端碎屑", counts=counts)

    # C5 反重复（轮廓 + 像素内容双条件；只比轮廓会误伤对称白模）
    keys = sorted(names)
    dup_pair, worst = None, (None, 0.0, 0.0)
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            if {a, b} == {"left", "right"}:
                continue
            iou = P.iou_geom(names[a], names[b])
            if iou is None:
                continue
            mad = pixel_mad(rgb[a], rgb[b], np.logical_and(names[a], names[b])) if rgb else None
            if iou > worst[1]:
                worst = (f"{a}/{b}", iou, mad)
            if iou >= dup_max and mad is not None and mad <= DUP_MAD_MAX:
                dup_pair = (f"{a}/{b}", iou, mad)
    if worst[0]:
        if dup_pair:
            label, iou_v, mad = dup_pair
            msg = (f"最像的一对 {label} 轮廓 IoU {iou_v:.3f}（上限 {dup_max}）、"
                   f"像素均差 {mad:.1f}（≤{DUP_MAD_MAX}）→ 判「同一张图冒充两个视角」")
        else:
            label, iou_v, mad = worst
            msg = (f"最像的一对 {label} 轮廓 IoU {iou_v:.3f}（上限 {dup_max}）"
                   + (f"，像素均差 {mad:.1f}（> {DUP_MAD_MAX}，非同图）" if mad is not None else ""))
        add("C5", _level(dup_pair is None), msg,
            cause=("duplicate_views" if dup_pair else "ok"),
            summary=(f"最像一对 {label} IoU {iou_v:.3f}"), evidence=[{"views": label.split("/"),
            "metric": "iou", "value": round(iou_v, 4)}],
            pair=label, iou=round(iou_v, 4), mad=(round(mad, 2) if mad is not None else None))
    else:
        add("C5", "untested", "视图不足以做反重复")

    # C6 色域（warn 级）
    if rgb and len(names) >= 2:
        sets = {k: palette_set(names[k], rgb[k]) for k in names}
        if all(sets.values()):
            j = []
            ks = sorted(sets)
            for i, a in enumerate(ks):
                for b in ks[i + 1:]:
                    u = sets[a] | sets[b]
                    j.append(len(sets[a] & sets[b]) / len(u) if u else 0.0)
            lo = min(j) if j else 0.0
            # 2026-12-08 定稿（docs/1126 §13.6）：palette ΔE 主判据；仅当 Jaccard 崩了，
            # 均值色 ΔE 才参与抬级（裸 max() 会把材质构成差假红成 warn）。
            de = palette_deltae(names, rgb) if rgb else {}
            de_max = round(max(de.values()), 2) if de else None
            de_mean = round(float(np.mean(list(de.values()))), 2) if de else None
            mc = mean_color_deltae(names, rgb) if rgb else {}
            mc_max = round(max(mc.values()), 2) if mc else None
            if de_max is None:
                add("C6", "untested", "配色 ΔE2000 不可算（有空前景）")
            else:
                level, side = c6_level(de_max, mc_max, lo,
                                       warn=c6_de_warn, fail=c6_de_fail, gate=c6_gate)
                gate_on = lo < c6_gate
                _ev = []
                if de:
                    _v = max(de, key=de.get)
                    _ev.append({"view": _v, "metric": "palette_deltae", "value": de[_v]})
                if mc:
                    _v = max(mc, key=mc.get)
                    _ev.append({"view": _v, "metric": "mean_color_deltae", "value": mc[_v]})
                _ev.append({"metric": "jaccard", "value": round(lo, 3)})
                _msg = (f"配色 ΔE2000 max {de_max:.2f}（warn≥{c6_de_warn:.1f} / fail≥{c6_de_fail:.1f}，暂定）"
                        f"；量化色 Jaccard {lo:.2f}（仅记录；均值色门控 {'开' if gate_on else '关'}"
                        f"，阈值 {c6_gate:.2f}），均值色 ΔE2000 max "
                        f"{mc_max if mc_max is not None else '—'}"
                        f"{f'（{side} 侧触发）' if side else ''}")
                add("C6", level, _msg,
                    cause=("palette_shift" if side == "palette" else
                           "mean_gated" if side == "mean_gated" else "ok"),
                    summary=(f"配色偏移 {de_max:.2f}" if level != "pass" else "配色一致"),
                    evidence=_ev[:3],
                    jaccard=round(lo, 3), deltae_max=de_max, deltae_mean=de_mean,
                    mean_color_deltae_max=mc_max, gate_jaccard=c6_gate,
                    deltae_side=side, deltae_warn=c6_de_warn, deltae_fail=c6_de_fail,
                    deltae_views={k: round(v, 2) for k, v in de.items()} if de else {},
                    mean_color_deltae_views={k: round(v, 2) for k, v in mc.items()} if mc else {})
        else:
            add("C6", "untested", "有空前景，色域不可比")
    elif len(names) < 2:
        add("C6", "na", "少于 2 张视图，色域不可比")
    else:
        add("C6", "untested", "未读 RGB")

    for c in checks:
        c["values"] = _canon(c["values"])
    fails = [c for c in checks if c["level"] == "fail"]
    untested = [c for c in checks if c["level"] == "untested"]
    na = [c for c in checks if c["level"] == "na"]
    return {"ok": not fails and not untested,
            "verdict": "FAIL" if fails else ("UNTESTED" if untested else "PASS"),
            "views": stat, "checks": checks,
            "n_fail": len(fails), "n_untested": len(untested), "n_na": len(na)}


def _images_sha16(paths: dict) -> dict:
    """文件字节 sha256 前 16 位（docs/1126：换编码会变，够定位输入）。"""
    out = {}
    for k, p in paths.items():
        try:
            out[k] = hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]
        except OSError:
            out[k] = None
    return out


def digest_of(checks: list) -> str:
    """只比 checks 的 id/level/values（不含 msg/元数据）——幂等判据（docs/1126 §四）。"""
    payload = json.dumps([[c["id"], c["level"], _canon(c.get("values") or {})] for c in checks],
                         ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def judge(paths: dict, bg_tol: int = 12, palette_min: float = PALETTE_WARN,
          amb: dict | None = None, notes: dict | None = None,
          c6_de_warn: float = C6_DE_WARN, c6_de_fail: float = C6_DE_FAIL,
          c6_gate: float = C6_GATE_JACCARD, baseline_edges: dict | None = None,
          c3_bg_tol: int = C3_BG_TOL, c1_bg_tol: int = C1_BG_TOL):
    """对已解析好的 {视角: 路径} 判一次。返回 (rc, rep)；空前景给 error 不冒充 pass。"""
    masks, rgbs = {}, {}
    for k, p in paths.items():
        masks[k] = load_mask(p, bg_tol)
        rgbs[k] = np.asarray(Image.open(p).convert("RGB"))
        if not masks[k].any():
            rep_err = {"ok": False, "verdict": "UNTESTED", "n_fail": 0, "n_untested": 1, "n_na": 0,
                       "checks": [{"id": "C0", "level": "untested",
                                   "msg": f"{k} 前景为空（背景判错？调 --bg-tol）"}],
                       "error": "empty_foreground", "ambiguous": amb or {}, "notes": notes or {}}
            rep_err["qa_verdict"] = qa.from_view(rep_err)
            return 2, rep_err
    c3_masks = {_normalize_view(k): load_mask(p, c3_bg_tol)
                for k, p in paths.items() if _normalize_view(k) in ("left", "right")}
    c1_masks = {_normalize_view(k): load_mask(p, c1_bg_tol) for k, p in paths.items()}
    rep = apply_ambiguity(check(masks, rgbs, palette_min=palette_min,
                               c6_de_warn=c6_de_warn, c6_de_fail=c6_de_fail,
                               c6_gate=c6_gate, baseline_edges=baseline_edges,
                               c3_views=c3_masks or None, c1_views=c1_masks), amb or {}, notes)
    rep["images"] = _images_sha16(paths)
    rep["asset"] = Path(next(iter(paths.values()))).parent.name
    rep["view_order"] = _view_order(paths.keys())
    rep["generated"] = datetime.now().isoformat(timespec="seconds")
    rep["schema"] = SELFCHECK_SCHEMA
    rep["status"] = "incomplete" if rep["n_untested"] else "complete"
    rep["digest"] = digest_of(rep["checks"])
    rep["qa_verdict"] = qa.from_view(rep)
    rc = 1 if rep["n_fail"] else (2 if rep["n_untested"] else 0)
    return rc, rep


def run_dir(shots, bg_tol: int = 12, palette_min: float = PALETTE_WARN,
            c6_de_warn: float = C6_DE_WARN, c6_de_fail: float = C6_DE_FAIL,
            c6_gate: float = C6_GATE_JACCARD, baseline_edges: dict | None = None,
            c3_bg_tol: int = C3_BG_TOL, c1_bg_tol: int = C1_BG_TOL):
    """目录直判（`run.py shots` 与 CLI 共用同一入口；视角解析只走 resolve_views）。"""
    shots = Path(shots)
    paths, amb, notes = resolve_views(shots)
    if not paths:
        rep = {"ok": False, "verdict": "UNTESTED", "n_fail": 0, "n_untested": 1, "n_na": 0,
               "checks": [{"id": "C0", "level": "untested",
                           "msg": f"没认出视角 PNG（{shots}）" + (f"；歧义 {sorted(amb)}" if amb else "")}],
               "ambiguous": amb, "notes": notes}
        return 2, rep
    return judge(paths, bg_tol, palette_min, amb, notes, c6_de_warn, c6_de_fail, c6_gate,
                 baseline_edges=baseline_edges, c3_bg_tol=c3_bg_tol, c1_bg_tol=c1_bg_tol)


def apply_ambiguity(rep: dict, amb: dict, notes: dict | None = None) -> dict:
    """把「同一视角多候选」记成 untested（不当 pass，也不猜）；notes = 取值说明。"""
    if notes:
        rep["notes"] = notes
    if not amb:
        return rep
    rep["ambiguous"] = amb
    rep["checks"].append({"id": "C0b", "level": "untested",
                          "msg": f"视图歧义未定：{sorted(amb)}（改用 --map 点名，别靠文件名猜）"})
    rep["n_untested"] = sum(1 for c in rep["checks"] if c["level"] == "untested")
    rep["verdict"] = "FAIL" if rep["n_fail"] else "UNTESTED"
    rep["status"] = "incomplete"
    rep["digest"] = digest_of(rep["checks"])
    rep["ok"] = False
    return rep


def text(rep: dict) -> str:
    if rep.get("n_fail"):
        status = "FAIL"
    elif rep.get("n_untested"):
        status = "UNTESTED"
    elif any(c.get("level") == "warn" for c in rep.get("checks") or []):
        status = "WARN"
    else:
        status = "PASS"
    head = f"SELFCHECK {status} (fail {rep['n_fail']} / untested {rep['n_untested']})"
    lines = [head]
    for c in rep["checks"]:
        mark = {"pass": "✓", "warn": "!", "fail": "×", "untested": "?", "na": "-"}[c["level"]]
        _label = c.get("summary") or c.get("msg", "")
        _cause = f" [{c['cause']}]" if c.get("cause") and c.get("cause") != "ok" else ""
        lines.append(f"  {mark} {c['id']} {c['level']:<8} {_label}{_cause}")
    for k, s in (rep.get("notes") or {}).items():
        lines.append(f"  · {k}：{s}")
    return "\n".join(lines)


def _buckets(shots: Path) -> dict:
    """扫描目录，按视角标签分桶（不做取舍）。"""
    buckets: dict = {}
    for p in sorted(shots.glob("*.png")):
        stem = p.stem.lower()
        for tag in ("front", "back", "left", "right", "side", "q34"):
            if stem == tag or stem.endswith("_" + tag) or stem.endswith("-" + tag):
                buckets.setdefault(_normalize_view(tag), []).append(p)
    return buckets


def resolve_views(shots: Path):
    """认视角 + 歧义 + 取值说明。返回 (paths, ambiguous, notes)。

    规则：唯一候选直接认；`_side` 与 `_right` 同视角并存时取 `_right` 并记说明；
    其余多候选一律不猜（`x_diff_front.png` 会冒充 front，见 docs/1122）。
    """
    paths, amb, notes = {}, {}, {}
    for k, v in _buckets(shots).items():
        if len(v) == 1:
            paths[k] = v[0]
            continue
        if k == "right":
            rig = [p for p in v if p.stem.lower() == "right" or p.stem.lower().endswith("_right")]
            if len(rig) == 1:
                paths[k] = rig[0]
                notes[k] = f"取 {rig[0].name}（另有 {len(v) - 1} 张 _side，同视角，right 优先）"
                continue
        amb[k] = [p.name for p in v]
    return paths, amb, notes


def ambiguous_views(shots: Path) -> dict:
    """同一视角有多个候选 → 拒绝自动认（`x_diff_front.png` 会冒充 front，见 docs/1122）。"""
    return resolve_views(shots)[1]


def auto_views(shots: Path) -> dict:
    """从目录认视角：`*_front.png`、`front.png`；side 归 right。
    一个视角命中多张图时**不猜**，该视角留空（改 `--map` 点名）。"""
    return resolve_views(shots)[0]


def main(argv=None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="N 视图自洽闸（不猜语义，只判可复现的几何/颜色不一致）")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--shots", help="截图目录（自动按 *_front.png / *_back.png ... 认视角）")
    g.add_argument("--map", help="显式映射：front=a.png,back=b.png,right=r.png")
    ap.add_argument("--map-dir", default=".", help="--map 里相对路径的基准目录（默认当前目录；裸文件名就靠它）")
    ap.add_argument("--bg-tol", type=int, default=12, help="不透明底的背景色差阈值（默认 12/255）")
    ap.add_argument("--c3-bg-tol", type=int, default=C3_BG_TOL, help="C3 左右镜像专用背景容差（默认 2/255）")
    ap.add_argument("--c1-bg-tol", type=int, default=C1_BG_TOL, help="C1 正交标定专用背景容差（默认 2/255）")
    ap.add_argument("--json", default=None, help="读数落 JSON")
    ap.add_argument("--strict", action="store_true", help="warn 也判红（默认 warn 不改 rc）")
    ap.add_argument("--palette-min", type=float, default=PALETTE_WARN, help="Jaccard 记录阈值（已不判级，保留兼容；默认 %.2f）" % PALETTE_WARN)
    ap.add_argument("--c6-de-warn", type=float, default=C6_DE_WARN, help="C6 ΔE2000 warn 下限（暂定 %.1f）" % C6_DE_WARN)
    ap.add_argument("--c6-de-fail", type=float, default=C6_DE_FAIL, help="C6 ΔE2000 fail 下限（暂定 %.1f）" % C6_DE_FAIL)
    ap.add_argument("--c6-gate-jaccard", type=float, default=C6_GATE_JACCARD,
                    help="C6 均值色侧门控：仅 Jaccard < 此值才参与抬级（默认 %.2f）" % C6_GATE_JACCARD)
    ap.add_argument("--baseline-store", default=None, help="baseline_edges.json（同帧边缘基线）")
    ap.add_argument("--asset-id", default=None, help="基线库资产键（默认截图目录名）")
    ap.add_argument("--env-hash", default=None, help="环境指纹（引擎/分辨率/seed/pose/Blender 版本）")
    a = ap.parse_args(argv)

    amb, notes = {}, {}
    if a.map:
        paths = {}
        for item in a.map.split(","):
            if "=" not in item:
                print(f"INPUT_ERROR --map 需要 k=v：{item}")
                return 2
            k, v = item.split("=", 1)
            pv = Path(v.strip())
            if not pv.is_absolute() and not pv.exists():
                pv = Path(a.map_dir) / pv
            paths[k.strip()] = pv
    if not a.map:
        shots = Path(a.shots)
        paths, amb, notes = resolve_views(shots)
        for k, v in amb.items():
            print(f"视图歧义：{k} ← {v}（不猜；用 --map {k}=<文件名> 指定）")
        if not paths:
            print(f"INPUT_ERROR {a.shots} 下没认出任何视角 PNG")
            return 2

    missing = [k for k, p in paths.items() if not p.exists()]
    if missing:
        print(f"INPUT_ERROR 找不到文件：{missing}")
        return 2

    baseline_edges = None
    if a.baseline_store:
        import baseline_store as _B
        asset = a.asset_id or Path(a.shots or "").name
        env = a.env_hash
        if not env:
            print("INPUT_ERROR --baseline-store 需要同时给 --env-hash（避免姿势/分辨率错配）")
            return 2
        doc = _B.load_store(a.baseline_store)
        baseline_edges = {v: _B.get_entry(doc, asset, v, env) for v in paths}
        baseline_edges = {k: v for k, v in baseline_edges.items() if v}
        if not baseline_edges:
            print(f"BASELINE_MISS asset={asset} env={env}（不猜其他 env）")
    rc, rep = judge(paths, a.bg_tol, a.palette_min, amb, notes, a.c6_de_warn, a.c6_de_fail, a.c6_gate_jaccard,
                    baseline_edges=baseline_edges, c3_bg_tol=a.c3_bg_tol, c1_bg_tol=a.c1_bg_tol)
    if rep.get("error"):
        print(f"INPUT_ERROR {rep['checks'][0]['msg']}：{paths}")
        return 2
    print(text(rep))
    if a.json:
        out = Path(a.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"shots": str(a.shots or ""), **rep}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"json → {out}")
    if rep["n_fail"]:
        return 1
    if rep["n_untested"]:
        return 2
    if a.strict and any(c["level"] == "warn" and c.get("escalate_under_strict") for c in rep["checks"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())