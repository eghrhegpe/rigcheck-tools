"""skirt_temporal_analysis.py — 判档 + 时间维度聚合。零 bpy。

逐帧判档（classify）与跨帧聚合（episodes）分开：前者每帧一次、向量化；后者只对
被标到的面做连续区间统计——不能因为某一帧出现一次 cos=-0.999 就判失败，也不能把
中间正常的帧算进「持续异常」。
"""
from __future__ import annotations

import numpy as np

try:
    from . import skirt_thresholds as TH
except ImportError:  # blender -P 单文件入口时是平铺模块
    import skirt_thresholds as TH

LABELS = (TH.SEVERE, TH.SUSPECT, TH.COLLAPSE_ONLY, TH.UNRELIABLE, TH.NONE)
CODE = {name: i for i, name in enumerate(LABELS)}
BAD = (CODE[TH.SEVERE], CODE[TH.SUSPECT])


def classify(ratio, cos_self_rest, neighbor_flip_frac, face_min_ratio, dc_now,
             unreliable_face, thr=TH.DEFAULT):
    """一帧 → 每面一个标签码。

    `cos_self_rest` 是面**相对自己 rest 朝向**的 cos（不是相对邻面）：
      面自己翻了 → 这个值变负；整条布一起滚 → 每个面都变负，但邻面同样在变负。
    `neighbor_flip_frac` = 1 环邻面里「自己也翻了」的比例；>= 0.5 时判为整体转动，
    不算局部反目——这正是 426 要走的档。

    `face_min_ratio` 是该面**全程**的最小面积比（面级属性）：反目那一帧面积往往已经
    开始恢复了，用当帧 ratio 会把真正的压穿判成「只翻没压」。

    `dc_now` 是该面 1 环边上 cos 相对 rest 的最负恶化量（当帧）。用来抓「过渡面」：
    自身还没翻过 90°（cos_self_rest 约 +0.05），但被相邻翻转带拽得站起来、面积已塌，
    1765 就是这种。这种只能给 SUSPECT（WARNING），不能给 SEVERE——它没真的翻过去。
    """
    f = len(ratio)
    out = np.full(f, CODE[TH.NONE], dtype=np.int8)

    unreliable = unreliable_face | (ratio < thr.normal_area_ratio_min) | ~np.isfinite(ratio)
    out[unreliable] = CODE[TH.UNRELIABLE]

    isolated = neighbor_flip_frac < 0.5
    flip_suspect = (cos_self_rest < thr.cos_suspect) & np.isfinite(cos_self_rest) & isolated & ~unreliable
    flip_severe = flip_suspect & (cos_self_rest < thr.cos_severe)
    if thr.severe_requires_collapse:
        flip_severe &= face_min_ratio < thr.area_high

    # 过渡面本来就夹在翻转带里，不能用 isolated 排除；用「自身没翻过 90°」来区分
    # 它与真正翻转的面。
    collar = ((dc_now <= thr.delta_c_min) & (cos_self_rest < thr.collar_cos_self_max)
              & np.isfinite(dc_now) & ~unreliable & ~flip_suspect & ~flip_severe)
    collar &= face_min_ratio < thr.area_mid  # 这段里确实塌过，不是纯朝向波动

    collapse = (ratio < thr.area_high) & ~unreliable & ~flip_suspect & ~flip_severe & ~collar

    out[collapse] = CODE[TH.COLLAPSE_ONLY]
    out[collar] = CODE[TH.SUSPECT]
    out[flip_suspect] = CODE[TH.SUSPECT]
    out[flip_severe] = CODE[TH.SEVERE]
    return out


def _runs(mask):
    """布尔序列里连续 True 的区间 [start, end]（闭区间，采样下标）。"""
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return []
    breaks = np.flatnonzero(np.diff(idx) > 1)
    starts = np.concatenate([[idx[0]], idx[breaks + 1]])
    ends = np.concatenate([idx[breaks], [idx[-1]]])
    return list(zip(starts.tolist(), ends.tolist()))


def episodes(codes, ratio, cos_new, frames, thr=TH.DEFAULT, motion=None):
    """跨帧聚合：只对出现过 SEVERE/SUSPECT 的面做连续区间统计。

    返回 [{face, label, start_frame, end_frame, n_samples, min_ratio, min_cos, ...}]。
    """
    bad_mask = (codes == CODE[TH.SEVERE]) | (codes == CODE[TH.SUSPECT])
    faces = np.flatnonzero(bad_mask.any(axis=0))
    out = []
    for f in faces:
        series = bad_mask[:, f]
        worst = TH.SEVERE if (codes[:, f] == CODE[TH.SEVERE]).any() else TH.SUSPECT
        for s, e in _runs(series):
            seg_ratio = ratio[s:e + 1, f]
            seg_cos = cos_new[s:e + 1, f]
            k = int(np.nanargmin(seg_cos)) if np.any(np.isfinite(seg_cos)) else 0
            out.append({
                "face": int(f),
                "label": worst,
                "start_frame": float(frames[s]),
                "end_frame": float(frames[e]),
                "n_samples": int(e - s + 1),
                "min_ratio": round(float(np.nanmin(seg_ratio)), 4),
                "face_min_ratio": round(float(np.nanmin(ratio[:, f])), 4),
                "min_cos": round(float(np.nanmin(seg_cos)), 3) if np.any(np.isfinite(seg_cos)) else None,
                "worst_frame": float(frames[s + k]) if len(seg_cos) else float(frames[s]),
                "motion_mm": (round(float(np.max(motion[s:e + 1])), 4)
                              if motion is not None else None),
                "static_frac": (round(float(np.mean(motion[s:e + 1] < 1e-6)), 3)
                                if motion is not None else None),
            })
    return out


def verdict(epi, thr=TH.DEFAULT):
    """把区间汇总成 PASSED / WARNING / FAILED。硬失败要同时满足「强烈反目 + 持续」。"""
    hard = [e for e in epi if e["label"] == TH.SEVERE and e["n_samples"] >= thr.persist_samples]
    warn = [e for e in epi if e["label"] == TH.SUSPECT and e["n_samples"] >= thr.persist_samples]
    collapse = [e for e in epi if e["label"] == TH.COLLAPSE_ONLY and e["min_ratio"] < thr.area_severe]
    if hard:
        return "FAILED", hard, warn, collapse
    if warn or collapse:
        return "WARNING", hard, warn, collapse
    return "PASSED", hard, warn, collapse
