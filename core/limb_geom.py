"""limb_geom.py — 部位探针的纯几何/纯命名函数（L0，不依赖 bpy；tools/geometry/limb_geom.py 仅转发）

从 diagnostics/probes/limb_probe.py 抽出：骨名归一、侧别判据、热力色带、正交投影、重心采样网格。
抽出来的理由：`diagnostics/probes/limb_probe.py` 顶部就 `import bpy`，单测跑不起来；而这些函数恰恰是最容易
悄悄错的地方（`DEF-shin.L.001` 被当成没有侧别 → 对侧骨被算成「污染」）。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/geometry)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import numpy as np
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import seg_dist as _seg_dist

# 手指必须在列：Rigify 的 `DEF-f_index.01.L` 起头是 f_index，不在表里就等于「手没有骨」
LIMB_STEMS = ("thigh", "shin", "calf", "foot", "toe", "leg", "ankle", "heel",
              "upper_arm", "forearm", "hand", "palm", "f_index", "f_middle", "f_ring",
              "f_pinky", "thumb", "shoulder", "head", "neck", "jaw")
FOCUS = {
    "foot": ("foot", "toe", "ankle", "heel"),
    "toe": ("toe", "foot"),
    "ankle": ("ankle", "foot", "toe"),
    "shin": ("shin", "calf", "foot", "toe"),
    "calf": ("shin", "calf", "foot", "toe"),
    # Rigify 的手不是一根 hand 骨：手指叫 `DEF-f_index.01.L` / `DEF-thumb.01.L`，
    # 光写 "finger" 一个都匹配不上 → 丛雨件 hand 段选区 0 点（NO_REGION_VERTEX）。
    "hand": ("hand", "palm", "wrist", "finger", "f_index", "f_middle", "f_ring",
             "f_pinky", "thumb"),
    "forearm": ("forearm", "hand", "wrist", "finger"),
    "head": ("head", "neck", "jaw"),
}


from rigcheck_util import side_of  # noqa: E402,F401  （唯一口径）
def bare(name):
    """去掉 DEF-/ORG-/MCH- 前缀与 _fk/_ik/_tweak 尾巴、.L 尾巴，只留词干"""
    n = name.lower()
    for pre in ("def-", "org-", "mch-", "vis_"):
        if n.startswith(pre):
            n = n[len(pre):]
    n = n.split(".")[0]                      # 先切掉 .L / .001 这类尾巴
    changed = True
    while changed:                            # 再反复剥 _ik_pole / _tweak 这类中间标记
        changed = False
        for suf in ("_pole", "_tweak", "_parent", "_fk", "_ik", "_def"):
            if n.endswith(suf):
                n = n[: -len(suf)]
                changed = True
    return n


def split_bone(name):
    for sep in (".", "_"):
        if sep in name:
            head, tail = name.rsplit(sep, 1)
            if tail in ("L", "R", "l", "r"):
                return head, tail
    return name, None


def heat(t):
    """0→蓝 0.33→青 0.66→黄 1→红"""
    stops = np.array([[0.15, 0.35, 0.95], [0.10, 0.80, 0.85], [0.98, 0.85, 0.10], [0.95, 0.15, 0.10]])
    t = np.clip(np.asarray(t, dtype=np.float64), 0, 1)
    if t.ndim == 0:
        t = t.reshape(1)
    idx = t * (len(stops) - 1)
    i0 = np.clip(np.floor(idx).astype(int), 0, len(stops) - 2)
    f = (idx - i0)[:, None]
    return stops[i0] * (1 - f) + stops[i0 + 1] * f


def project(pts, center, horiz, up, scale, res):
    """世界点 → 像素坐标（正交）；返回 (x, y, inside)"""
    d = np.asarray(pts, dtype=np.float64) - np.asarray(center, dtype=np.float64)
    u = d @ np.asarray(horiz, dtype=np.float64) / scale + 0.5
    v = d @ np.asarray(up, dtype=np.float64) / scale + 0.5
    ok = (u >= 0) & (u <= 1) & (v >= 0) & (v <= 1)
    return u * (res - 1), v * (res - 1), ok


def bary_grid(n):
    """重心细分网格：n=1 → 3 点，n=12 → 91 点"""
    return np.array([(i / n, j / n, (n - i - j) / n) for i in range(n + 1) for j in range(n + 1 - i)])


def frame_scale(pts, horiz, up, pad=1.35):
    """按点云在视图平面上的跨度算正交尺度与中心"""
    p = np.asarray(pts, dtype=np.float64)
    center = (p.min(0) + p.max(0)) / 2
    ext_u = float((p @ np.asarray(horiz)).max() - (p @ np.asarray(horiz)).min())
    ext_v = float((p @ np.asarray(up)).max() - (p @ np.asarray(up)).min())
    return center, max(ext_u, ext_v, 1e-3) * pad


def seg_dist(pts, head, tail):
    """点到骨线段距离（旧签名转发；唯一实现在 rigcheck_util.seg_dist）。"""
    return _seg_dist(pts, head, tail)


def dominant_seg_dist(co, names, dom, segs):
    """每个顶点到其主导骨线段的距离；无权重/缺骨段保持 inf。"""
    dist = np.full(len(dom), np.inf)
    for gi, name in enumerate(names):
        idx = np.nonzero(dom == gi)[0]
        if len(idx) == 0 or name not in segs:
            continue
        h, t = segs[name]
        dist[idx] = seg_dist(co[idx], h, t)
    return dist

# ── 手腕/手高判据（rig_geo / part_split 共用；2026-12-20 下沉）──
WRIST_ABOVE_BAND = 0.10   # 腕在「臂段下缘」上方多少身高：长袖和服的袖摆会比手低一大截


def wrist_from_band(rel: float) -> float:
    """臂段下缘的相对高度 → 腕的相对高度（纯函数）。"""
    return min(0.78, max(0.45, float(rel) + WRIST_ABOVE_BAND))


def hand_level(co, bins=20, ratio=0.6, default=0.50) -> float:
    """量手的高度：**按 z 分带看宽度**，最下面那条「还够宽」的带的底边就是腕高。

    为什么不用「最远点」：Tripo 件常有细丝带/发梢甩到身侧最远处（card1 实测最远
    0.44m 只挂着 356 个点，z 全在 0.25 一带），拿最远点会把手判到胸口。
    逐带取 |x| 的 p90 当「这带有多宽」，宽度 > peak*ratio 的最底一条带 ≈ 袖/臂下缘。
    返回值是**世界 z**；量不出来时退回 `z_min + default*H`。纯函数，测试喂点云。
    """
    import numpy as np

    co = np.asarray(co, dtype=float)
    if len(co) < 2:
        return 0.0
    cx = 0.5 * (co[:, 0].min() + co[:, 0].max())
    z0, z1 = float(co[:, 2].min()), float(co[:, 2].max())
    h = z1 - z0
    if h <= 0 or len(co) < 50:
        return z0 + default * h
    ax = np.abs(co[:, 0] - cx)
    edges = np.linspace(z0, z1, bins + 1)
    idx = np.clip(np.digitize(co[:, 2], edges) - 1, 0, bins - 1)
    widths = np.zeros(bins)
    for b in range(bins):
        m = idx == b
        if m.sum() >= 10:
            widths[b] = float(np.percentile(ax[m], 90))
    peak = float(widths.max())
    if peak <= 0:
        return z0 + default * h
    wide = widths >= peak * ratio
    lo_b = int(np.argmax(wide))          # 从下往上第一条"够宽"的带
    if not wide.any() or lo_b >= bins - 2:
        return z0 + default * h
    return float(edges[lo_b])
