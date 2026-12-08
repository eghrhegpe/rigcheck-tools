"""单尺度量内核：边过滤、p99.9、尖刺占比、候选打分排序。

存在的理由（2026-12-08，ADR §二十.6）：同一批权重在 A/B 与闸门上曾读出 1.712 / 1.819，
根因是两处各写了一套边过滤与打分。这里把「什么算一条有效边」「什么算尖刺」「怎么排序候选」
收敛成唯一实现，任何测量脚本只能调这里，不许自带一份。
纯 numpy，无 bpy 依赖 —— 所以可以在 CI 里直接单测。
"""
from __future__ import annotations

import numpy as np

# —— 口径常量（唯一真源，别在别处再写字面量）——
MIN_EDGE = 0.002          # 只认原始边长 ≥ 2 mm 的边：退化边会把比值放大成噪声
P999_Q = 0.999            # 判词看 p99.9，不看单边最大
SPIKE_RATIO = 2.5         # 尖刺：拉伸比 > 2.5
SPIKE_ABS_MM = 10.0       # 且 绝对伸长 > 10 mm（单看比值会误伤细长件）
SPIKE_RATE_MAX = 0.005    # 尖刺占比上限 0.5%
ABS_P999_MAX = 3.0        # 绝对通过线（与 G6/G6t cloth 阈值一致）


def edge_lengths(V: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """顶点坐标 (N,3) + 边索引 (E,2) → 边长 (E,)。"""
    if len(edges) == 0:
        return np.zeros(0)
    return np.linalg.norm(V[edges[:, 0]] - V[edges[:, 1]], axis=1)


def keep_mask(l0: np.ndarray, min_edge: float = MIN_EDGE) -> np.ndarray:
    """有效边掩码。相对阈（0.02×中位）会让 p99.9 系统性偏高，已被 ADR §二十.6 否决。"""
    return l0 >= min_edge


def ratios(l0: np.ndarray, l1: np.ndarray, keep: np.ndarray | None = None) -> np.ndarray:
    """拉伸比 = 变形后边长 / 原始边长，只取有效边。"""
    if keep is None:
        keep = keep_mask(l0)
    return l1[keep] / l0[keep]


def spike_rate(l0: np.ndarray, l1: np.ndarray, keep: np.ndarray | None = None) -> float:
    """尖刺占比：比值 > 2.5 且 绝对伸长 > 10 mm 的边所占比例。"""
    if keep is None:
        keep = keep_mask(l0)
    r = l1[keep] / l0[keep]
    d = l1[keep] - l0[keep]
    return float(((r > SPIKE_RATIO) & (d > SPIKE_ABS_MM * 1e-3)).mean()) if len(r) else 0.0


def score(l0: np.ndarray, l1: np.ndarray, keep: np.ndarray | None = None) -> tuple[float, float]:
    """(p99.9, 尖刺占比)。空边集返回 (0,0)，与 breadth_ab 旧行为一致。"""
    if len(l0) == 0:
        return 0.0, 0.0
    r = ratios(l0, l1, keep)
    if len(r) == 0:
        return 0.0, 0.0
    return float(np.quantile(r, P999_Q)), spike_rate(l0, l1, keep)


def rank_score(p999: float, rate: float) -> float:
    """候选排序分：p99.9 + 3×尖刺占比（单条退化边不该赢过整体形变）。"""
    return float(p999) + 3.0 * float(rate)


def abs_pass(p999: float, rate: float) -> bool:
    """绝对通过（与相对最优分开存字段，见 ADR §二十.8 的 abs_pass）。"""
    return bool(p999 <= ABS_P999_MAX and rate <= SPIKE_RATE_MAX)
