# -*- coding: utf-8 -*-
"""tools/gate/image_metrics.py — 判据的**纯读数层**（无 bpy / 无 CLI / 无判词编排）

从 `view_selfcheck.py` 拆出来的第一层（2026-12-08 T4）：掩膜/几何/配色三类纯函数。
这一层只负责「量出数」——`load_mask`、`view_stats`、`row_profile`、`pixel_mad`、
`palette_*`、`rgb_to_lab`/`deltae2000`、`*_deltae`；**判级**（warn/fail）在 gate 层，
`view_selfcheck` 只做编排与判词。拆的这一层是可被 `shot_diff` / `view_compare` /
未来 spec 引擎直接复用的最小公约数。

约束：本文件不 `import bpy`，可以拿系统 python 直接跑（Blender 内置 python 无 PIL 同理不适用）。
"""
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter  # noqa: F401  (load_mask 读 PNG)

from tools.part import pixlib as P  # bbox / components / iou 的单一实现（本层不再自己算）

# 判级阈值（C6 侧由 CLI 覆盖时走参数默认值，不在此处 global 改写）
PALETTE_WARN = 0.45       # 量化色集合 Jaccard 只记录（2026-12-08 起不判级，仅作 gate 门控）
C6_DE_WARN = 3.0          # C6 判级：配色 ΔE2000 max ≥ 此值 → warn
C6_DE_FAIL = 6.0          # C6 判级：配色 ΔE2000 max ≥ 此值 → fail
C6_GATE_JACCARD = PALETTE_WARN
COMP_MIN_FRAC = 0.002     # 连通块计数只算 ≥0.2% 前景像素的块（噪点不算碎片）
NEAR_PX = 20              # C4：碎块 bbox 与主体 bbox 间隔 ≥ 此值才算「远端」
SPECK_PX = 40             # C4：碎块面积下限（像素）

def load_mask(path: str | Path, bg_tol: int = 12) -> np.ndarray:
    """把一张视图读成前景掩膜。透明底用 alpha；不透明底用四角中位色做背景。"""
    im = Image.open(path)
    alpha = None
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        a = np.asarray(im.convert("RGBA"))[..., 3]
        if int(a.min()) < 250:          # 真透明底
            alpha = a > 8
    rgb = np.asarray(im.convert("RGB")).astype(np.int16)
    if alpha is not None:
        return alpha
    h, w, _ = rgb.shape
    corners = np.array([rgb[0, 0], rgb[0, w - 1], rgb[h - 1, 0], rgb[h - 1, w - 1]])
    bg = np.median(corners, axis=0)
    return np.abs(rgb - bg).max(axis=2) > int(bg_tol)


def _dilate(mask: np.ndarray, r: int) -> np.ndarray:
    """二值膨胀（方形核，PIL MaxFilter，C 速度）。用于「离主体 ≥r 像素」的近似。"""
    m = (np.asarray(mask, bool) * 255).astype(np.uint8)
    im = Image.fromarray(m)
    im = im.filter(ImageFilter.MaxFilter(int(r) * 2 + 1))
    return np.asarray(im) > 0


def view_stats(mask: np.ndarray) -> dict:
    m = np.asarray(mask, bool)
    bb = P.bbox(m)
    total = int(m.sum())
    h, w = m.shape
    comp = P.components(m, min_px=max(8, int(total * COMP_MIN_FRAC)))
    return {"size": [int(w), int(h)], "bbox": bb, "fg_px": total,
            "fg_frac": round(total / float(w * h), 4),
            "ncomp": int(comp["n"]),
            "components": [{"px": c["px"], "bbox": c["bbox"]} for c in comp["components"][:4]]}


def row_profile(mask: np.ndarray, bins: int = 128) -> np.ndarray:
    """逐行前景宽度，重采样到固定段数：两视图高度不同也能比。"""
    m = np.asarray(mask, bool)
    bb = P.bbox(m)
    if bb is None:
        return np.zeros(bins)
    y0, y1 = bb[1], bb[3]
    widths = []
    for y in range(y0, y1 + 1):
        xs = np.where(m[y])[0]
        widths.append(int(xs.max() - xs.min() + 1) if len(xs) else 0)
    if not widths:
        return np.zeros(bins)
    idx = np.linspace(0, len(widths) - 1, bins).round().astype(int)
    return np.array(widths, float)[idx]


def pixel_mad(rgb_a, rgb_b, overlap) -> float:
    """两视图在**共同前景**区域的平均绝对色差（0-255）；无交集返回 255（未比）。"""
    m = np.asarray(overlap, bool)
    if not m.any():
        return 255.0
    a = np.asarray(rgb_a, np.int16)[m]
    b = np.asarray(rgb_b, np.int16)[m]
    return float(np.abs(a - b).mean())


def palette_set(mask: np.ndarray, rgb: np.ndarray, min_frac: float = 0.002) -> set:
    """前景的量化色集合（每通道 4bit）；只收占比 ≥min_frac 的桶。"""
    px = rgb[np.asarray(mask, bool)].astype(np.uint8)
    if not len(px):
        return set()
    q = (px >> 4).astype(np.int64)
    code = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    u, cnt = np.unique(code, return_counts=True)
    keep = cnt >= max(1, int(len(px) * min_frac))
    return {int(x) for x in u[keep]}


def _body_mask(mask: np.ndarray) -> np.ndarray:
    """最大块单独成掩膜：连通块互不相交，按 bbox 抠掉其余块即可。"""
    m = np.asarray(mask, bool)
    comp = P.components(m, min_px=max(8, int(m.sum() * COMP_MIN_FRAC)))
    body = m.copy()
    for c in comp["components"][1:]:
        x0, y0, x1, y1 = c["bbox"]
        body[y0:y1 + 1, x0:x1 + 1] = False
    return body


def _bbox_gap(a, b) -> int:
    """两 bbox 的曼哈顿间隔（接触或重叠 = 0）。"""
    dx = max(0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0, max(a[1], b[1]) - min(a[3], b[3]))
    return dx + dy


def _level(ok: bool, warn: bool = False) -> str:
    return "pass" if ok else ("warn" if warn else "fail")


def c6_level(palette_de: float, mean_de: float | None, jaccard: float | None,
             warn: float = C6_DE_WARN, fail: float = C6_DE_FAIL,
             gate: float = C6_GATE_JACCARD) -> tuple:
    """C6 判级：palette ΔE 主判据；仅当 Jaccard 崩了（<gate），才让均值色 ΔE 抬级。
    返回 (level, side)；side ∈ {"palette", "mean_gated", None}，供表里区分触发路径。
    裸 max(palette, mean) 会被「材质构成不同」的均值差假红（shots_制服 4.36），故加门控。"""
    if palette_de >= fail:
        return "fail", "palette"
    if palette_de >= warn:
        return "warn", "palette"
    if jaccard is not None and jaccard < gate and mean_de is not None:
        # 均值色混入材质构成，单独越过 fail 线也只 warn；C6 的 fail 只由 palette 判据给出
        if mean_de >= warn:
            return "warn", "mean_gated"
    return "pass", None






def _far_match(c: dict, approved: list, h: int) -> bool:
    """当前远端块是否命中基线已审批签名（中心近 + 面积同量级）。"""
    x0, y0, x1, y1 = c["bbox"]; cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    tol = max(4.0, h * 0.01)
    for a in approved:
        if not (a.get("px") and 0.5 <= c["px"] / a["px"] <= 2.0):
            continue
        if abs(cx - a.get("cx", 1e9)) <= tol and abs(cy - a.get("cy", 1e9)) <= tol:
            return True
    return False


def far_component_signatures(mask: np.ndarray) -> list:
    """C4 可审批的远端块签名：bbox/px/中心。用于基线白名单，避免每个发型都靠阈值放行。"""
    st = view_stats(mask)
    comps = st["components"]
    if len(comps) < 2:
        return []
    body = comps[0]["bbox"]
    db = _dilate(_body_mask(mask), NEAR_PX)
    out = []
    for c in comps[1:]:
        x0, y0, x1, y1 = c["bbox"]
        if c["px"] < SPECK_PX or db[y0:y1 + 1, x0:x1 + 1].any():
            continue
        out.append({"bbox": c["bbox"], "px": c["px"],
                    "cx": round((x0 + x1) / 2, 1), "cy": round((y0 + y1) / 2, 1)})
    return out




def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """sRGB(0–255) → CIELab(D65)。输入 (N,3)，输出 (N,3)。"""
    c = np.asarray(rgb, float) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = c @ m.T
    white = np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz / white > 0.008856, (xyz / white) ** (1 / 3), 7.787 * xyz / white + 16 / 116)
    lab = np.stack([116 * f[:, 1] - 16,
                    500 * (f[:, 0] - f[:, 1]),
                    200 * (f[:, 1] - f[:, 2])], axis=1)
    return lab


def deltae2000(lab1: np.ndarray, lab2: np.ndarray) -> np.ndarray:
    """CIEDE2000（kL=kC=kH=1）。向量化，输入 (N,3)。"""
    l1, a1, b1 = lab1[:, 0], lab1[:, 1], lab1[:, 2]
    l2, a2, b2 = lab2[:, 0], lab2[:, 1], lab2[:, 2]
    c1, c2 = np.hypot(a1, b1), np.hypot(a2, b2)
    cm = (c1 + c2) / 2.0
    g = 0.5 * (1 - np.sqrt(cm ** 7 / (cm ** 7 + 25.0 ** 7))) if np.any(cm) else np.zeros_like(cm)
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1p, c2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360
    dl = l2 - l1
    dc = c2p - c1p
    dh = h2p - h1p
    dh = np.where(dh > 180, dh - 360, np.where(dh < -180, dh + 360, dh))
    dh = np.where(c1p * c2p == 0, 0, 2 * np.sqrt(c1p * c2p) * np.sin(np.radians(dh / 2)))
    lm = (l1 + l2) / 2.0
    cmp_ = (c1p + c2p) / 2.0
    hp = np.where(np.abs(h1p - h2p) <= 180, (h1p + h2p) / 2,
                  np.where(h1p + h2p < 360, (h1p + h2p + 360) / 2, (h1p + h2p - 360) / 2))
    t = (1 - 0.17 * np.cos(np.radians(hp - 30)) + 0.24 * np.cos(np.radians(2 * hp))
         + 0.32 * np.cos(np.radians(3 * hp + 6)) - 0.20 * np.cos(np.radians(4 * hp - 63)))
    sl = 1 + 0.015 * (lm - 50) ** 2 / np.sqrt(20 + (lm - 50) ** 2)
    sc_ = 1 + 0.045 * cmp_
    sh = 1 + 0.015 * cmp_ * t
    rt = -2 * np.sqrt(cmp_ ** 7 / (cmp_ ** 7 + 25.0 ** 7)) * np.sin(np.radians(
        60 * np.exp(-(((hp - 275) / 25) ** 2))))
    return np.sqrt((dl / sl) ** 2 + (dc / sc_) ** 2 + (dh / sh) ** 2
                   + rt * (dc / sc_) * (dh / sh))


def palette_profile(mask: np.ndarray, rgb: np.ndarray, min_frac: float = 0.002) -> tuple:
    """前景量化色（4bit 桶中心 RGB）+ 占比；与 palette_set 同口径。"""
    px = rgb[np.asarray(mask, bool)].astype(np.uint8)
    if not len(px):
        return np.zeros((0, 3)), np.zeros(0)
    q = (px >> 4).astype(np.int64)
    code = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    u, cnt = np.unique(code, return_counts=True)
    keep = cnt >= max(1, int(len(px) * min_frac))
    u, cnt = u[keep], cnt[keep]
    cols = np.stack([((u >> 8) & 0xF) * 16 + 8, ((u >> 4) & 0xF) * 16 + 8, (u & 0xF) * 16 + 8], axis=1)
    return cols.astype(float), cnt / cnt.sum()


def palette_deltae(masks: dict, rgbs: dict) -> dict:
    """配色距离：每视图的每个主色取「到其他视图最近主色」的 ΔE，按占比加权。
    对覆盖面积/曝光不敏感——白毛在前景占比变了不算换色，色相偏了才算。"""
    prof = {k: palette_profile(m, rgbs[k]) for k, m in masks.items()}
    prof = {k: v for k, v in prof.items() if len(v[0])}
    if len(prof) < 2:
        return {}
    out = {}
    for k, (cols, frac) in prof.items():
        others = np.concatenate([v[0] for kk, v in prof.items() if kk != k])
        ol = rgb_to_lab(others)
        cl = rgb_to_lab(cols)
        d = np.array([[deltae2000(cl[i][None, :], ol[j][None, :])[0] for j in range(len(ol))]
                      for i in range(len(cl))])
        out[k] = float(np.sum(d.min(axis=1) * frac))
    return out


def mean_color_deltae(masks: dict, rgbs: dict) -> dict:
    """每视图前景均值色，跨视图两两 ΔE2000 取 max（供 C6 在 Jaccard 崩时抬级）。
    只补「整片/大面积同向漂移」；材质构成不同也会拉高（故必须门控）。
    跨视图一致偏移在互相之间不可见，属 reference_anchor 盲区，不归 C6。"""
    means = {}
    for k, m in masks.items():
        px = rgbs[k][np.asarray(m, bool)]
        if len(px):
            means[k] = np.mean(px, axis=0)
    if len(means) < 2:
        return {}
    keys = list(means)
    labs = rgb_to_lab(np.stack([means[k] for k in keys]))
    out = {k: 0.0 for k in keys}
    for i, a in enumerate(keys):
        for j in range(i + 1, len(keys)):
            b = keys[j]
            d = float(deltae2000(labs[i][None, :], labs[j][None, :])[0])
            out[a] = max(out[a], d)
            out[b] = max(out[b], d)
    return out


def cast_deltae(masks: dict, rgbs: dict) -> dict:
    """每视图前景中位色 vs 跨视图中位色 的 ΔE2000（只看色偏，不看色集合成员）。"""
    med = {}
    for k, m in masks.items():
        px = rgbs[k][np.asarray(m, bool)]
        if len(px):
            med[k] = np.median(px, axis=0)
    if len(med) < 2:
        return {}
    arr = np.stack([med[k] for k in med])
    labs = rgb_to_lab(arr)
    base = rgb_to_lab(np.median(arr, axis=0)[None, :])[0]
    return {k: float(deltae2000(labs[i][None, :], base[None, :])[0]) for i, k in enumerate(med)}


def _canon(v):
    """幂等用的确定性序列化：float 统一 round 4，容器递归（docs/1126 §四）。"""
    if isinstance(v, bool) or isinstance(v, int) or isinstance(v, str) or v is None:
        return v
    if isinstance(v, float):
        return round(v, 4)
    if isinstance(v, dict):
        return {k: _canon(v[k]) for k in sorted(v)}
    if isinstance(v, (list, tuple)):
        return [_canon(x) for x in v]
    return v
