"""体量测量内核：按 z 分带出轮廓（宽/深/中心）、尺度自检、两套数据同尺子对比。

存在的理由（2026-12-10）：头/颈/身比例此前是 `--python-expr` 一次性算的，不可复跑；
且仓库里同时存着 mm 与 m 两套导出物，读入不判尺度、混用不报错（静默差 1000 倍）。
这里把「怎么分带」「怎么算稳健宽深」「怎么判尺度」「两套怎么配对比」收敛成唯一实现。
纯 numpy，无 bpy 依赖 —— CI 可直接单测。
"""
from __future__ import annotations

import math
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

# —— 口径常量（唯一真源）——
BAND_M = 0.01          # 分带厚度 10 mm
DEV_MM = 5.0           # 两套轮廓逐带偏差告警线：宽或深差 > 5 mm 记 DIVERGED
SCALE_BIG = 20.0       # z 跨度 > 20 → 不是米（当毫米）
SCALE_SMALL = 0.02     # z 跨度 < 20 mm → 尺度不可信
Q = 1.0                # 稳健宽深取 p1..p99，剔掉单点飞刺（发梢、杂顶点）
TAPER_Q = (15, 50, 85)  # 头部锥度采样：头高的 15% / 50% / 85% 处


def detect_scale(V: np.ndarray):
    """顶点 (N,3) → (换算到米的系数, 判读标签, z 跨度原值)。标签 m|mm|unknown。"""
    if len(V) == 0:
        return 1.0, "unknown", 0.0
    h = float(V[:, 2].max() - V[:, 2].min())
    if h > SCALE_BIG:
        return 0.001, "mm", h
    if h >= SCALE_SMALL:
        return 1.0, "m", h
    return 1.0, "unknown", h


def robust_extent(a: np.ndarray, q: float = Q):
    """1D 数组 → (低端, 高端)，按 p(q)..p(100-q) 取，避免单点飞刺拉宽。"""
    if len(a) == 0:
        return float("nan"), float("nan")
    lo, hi = np.percentile(a, [q, 100.0 - q])
    return float(lo), float(hi)


def orient(V: np.ndarray):
    """把最宽的水平轴拧到 x。tripo 导出把臂展放在世界 y 上（Y-up 但 z 当宽度），
    不拧就会拿「交付的宽」去比「上游的深」，逐带差全是假的。返回 (V, 转过的角度)。"""
    if len(V) == 0:
        return V, 0
    if (np.ptp(V[:, 1]) > np.ptp(V[:, 0])):
        R = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
        return V @ R.T, 90
    return V, 0


def bbox(V: np.ndarray) -> dict:
    if len(V) == 0:
        return {}
    lo = V.min(axis=0)
    hi = V.max(axis=0)
    return {
        "x": [round(float(lo[0]), 4), round(float(hi[0]), 4)],
        "y": [round(float(lo[1]), 4), round(float(hi[1]), 4)],
        "z": [round(float(lo[2]), 4), round(float(hi[2]), 4)],
        "w": round(float(hi[0] - lo[0]), 4),
        "d": round(float(hi[1] - lo[1]), 4),
        "h": round(float(hi[2] - lo[2]), 4),
        "n": int(len(V)),
    }


def slice_profile(V: np.ndarray, band: float = BAND_M, q: float = Q):
    """按 z 分带，逐带报 顶点数 / 宽 / 深 / x 中心 / y 中心。

    「宽」用稳健分位而非 max-min：整件里一根发梢足以让某一带宽出 20 mm。
    最后一带含上边界（否则头顶点会漏在带外）。
    """
    if len(V) == 0:
        return []
    z = V[:, 2]
    z0, z1 = float(z.min()), float(z.max())
    nb = max(1, int(math.ceil((z1 - z0) / band)))
    out = []
    for i in range(nb):
        a = z0 + i * band
        b = a + band
        m = (z >= a) & ((z < b) if i < nb - 1 else (z <= b))
        if not m.any():
            continue
        S = V[m]
        xlo, xhi = robust_extent(S[:, 0], q)
        ylo, yhi = robust_extent(S[:, 1], q)
        out.append({
            "z0": round(a, 4), "z1": round(b, 4), "n": int(m.sum()),
            "w": round(xhi - xlo, 4), "d": round(yhi - ylo, 4),
            "xc": round((xhi + xlo) / 2, 4), "yc": round((yhi + ylo) / 2, 4),
        })
    return out


def compare_profiles(A, B, dev_mm: float = DEV_MM):
    """两套轮廓同带配对（以 z0 为键）→ 逐带差（mm）与越线带清单。

    返回 (rows, diverged, summary)。rows 里 dw/dd 为 B−A 的毫米差。
    """
    da = {round(p["z0"], 4): p for p in A}
    db = {round(p["z0"], 4): p for p in B}
    keys = sorted(set(da) & set(db))
    rows, diverged = [], []
    for k in keys:
        p, r = da[k], db[k]
        dw = round((r["w"] - p["w"]) * 1000, 1)
        dd = round((r["d"] - p["d"]) * 1000, 1)
        row = {"z": round(k, 3), "w_a": p["w"], "w_b": r["w"], "dw": dw,
               "d_a": p["d"], "d_b": r["d"], "dd": dd, "n_a": p["n"], "n_b": r["n"]}
        rows.append(row)
        if abs(dw) > dev_mm or abs(dd) > dev_mm:
            diverged.append(row)
    only_a = sorted(set(da) - set(db))
    only_b = sorted(set(db) - set(da))
    summary = {
        "bands_matched": len(keys), "bands_only_a": len(only_a), "bands_only_b": len(only_b),
        "diverged": len(diverged),
        "max_dw": max((abs(r["dw"]) for r in rows), default=0.0),
        "max_dd": max((abs(r["dd"]) for r in rows), default=0.0),
        "worst_z": (max(rows, key=lambda r: max(abs(r["dw"]), abs(r["dd"])))["z"] if rows else None),
    }
    return rows, diverged, summary


def region_metrics(V: np.ndarray, z_lo: float, z_hi: float, band: float = BAND_M, q: float = Q):
    """一段 z 区间的体量：高/宽/深、宽度峰值带、锥度采样。用于头、颈这类「局部段」。"""
    if len(V) == 0:
        return {}
    m = (V[:, 2] >= z_lo) & (V[:, 2] <= z_hi)
    S = V[m]
    if len(S) < 3:
        return {"n": int(len(S)), "empty": True}
    prof = slice_profile(S, band=band, q=q)
    peak = max(prof, key=lambda p: p["w"]) if prof else None
    z0, z1 = float(S[:, 2].min()), float(S[:, 2].max())
    taper = {}
    for pct in TAPER_Q:
        zz = z0 + (z1 - z0) * pct / 100.0
        m2 = np.abs(S[:, 2] - zz) <= band / 2
        if m2.any():
            lo, hi = robust_extent(S[m2, 0], q)
            ylo, yhi = robust_extent(S[m2, 1], q)
            taper[f"z{int(round(zz * 1000))}mm"] = {
                "w": round(hi - lo, 4), "d": round(yhi - ylo, 4), "xc": round((hi + lo) / 2, 4)}
    return {
        "n": int(len(S)), "z": [round(z0, 4), round(z1, 4)], "h": round(z1 - z0, 4),
        "w": round(robust_extent(S[:, 0], q)[1] - robust_extent(S[:, 0], q)[0], 4),
        "d": round(robust_extent(S[:, 1], q)[1] - robust_extent(S[:, 1], q)[0], 4),
        "peak_band_z": round(peak["z0"], 4) if peak else None,
        "peak_band_w": peak["w"] if peak else None,
        "taper": taper,
    }


NECK_LO, NECK_HI = 0.72, 0.95   # 颈点搜索窗（占身高的比例）


def ratios(profile, lo: float = NECK_LO, hi: float = NECK_HI, k: int = 3):
    """轮廓 → 头/颈比例。**启发式**，不是解剖学体征点。

    颈点 = [lo,hi]·H 内平滑后最窄的一带；头 = 颈点以上，头高算到顶，头宽取该段峰值。
    发量大的件（本资产即此类）会把「颈点」推到下颌/发际附近，所以这组数只当跨件对照的
    同一个尺子用，别当绝对值；有 head 对象的件要拿对象 bbox 复核（region_metrics）。
    """
    if len(profile) < 3:
        return {}
    z0 = profile[0]["z0"]
    top = profile[-1]["z1"]
    H = top - z0
    z = np.array([p["z0"] for p in profile])
    w = np.array([p["w"] for p in profile])
    h = k // 2
    pad = np.concatenate([np.repeat(w[0], h), w, np.repeat(w[-1], h)])
    ws = np.convolve(pad, np.ones(k) / k, mode="valid")
    m = (z >= z0 + lo * H) & (z <= z0 + hi * H)
    if not m.any():
        return {}
    idx = np.where(m)[0]
    i = int(idx[np.argmin(ws[m])])
    neck_z, neck_w = float(z[i]), float(w[i])
    up = z > neck_z
    head_w = float(w[up].max())
    peak_z = float(z[up][int(np.argmax(w[up]))])
    head_h = top - neck_z
    return {"H": round(H, 4), "neck_z": round(neck_z, 4), "neck_w": round(neck_w, 4),
            "head_h": round(head_h, 4), "head_w_max": round(head_w, 4),
            "head_peak_z": round(peak_z, 4),
            "r_head_h": round(head_h / H, 4), "r_head_wh": round(head_w / head_h, 4),
            "r_neck_w": round(neck_w / head_w, 4), "heuristic": True}


def verdict(scale_a: str, scale_b: str, summary: dict, dev_mm: float = DEV_MM):
    """CONSISTENT | DIVERGED(n带/最大Δ) | UNIT_MISMATCH。"""
    if scale_a != scale_b:
        return f"UNIT_MISMATCH({scale_a} vs {scale_b})"
    if summary.get("diverged", 0) == 0:
        return "CONSISTENT"
    d = summary["diverged"]
    return (f"DIVERGED({d}带 >{dev_mm:g}mm，最大 宽{summary['max_dw']:g}mm"
            f"/深{summary['max_dd']:g}mm @z={summary['worst_z']})")
