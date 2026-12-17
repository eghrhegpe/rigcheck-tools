"""core.metrics — 应变度量内核（边过滤 / p99.9 / 尖刺 / 候选排序）的唯一实现。

批20 前住在根级 `measure_metrics.py`；它自己的 docstring 已写明「任何测量脚本只能调这里，
不许自带一份」（ADR §二十.6：同一批权重曾读出 1.712 / 1.819，根因就是两处各写一套边过滤）。
可是仓里仍有 3 份 `edge_lengths`（本文件 / core/topo / riglib）与 4 份 `ratios`
（本文件 / body_meter_core / pmx_proportions / weight_slot_fix）——批21 把边长这一层收掉。

纯 numpy，无 bpy 依赖 —— 所以能在 CI 里直接单测。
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


def quantile(values, q: float) -> float:
    """linear 分位数的快速实现（与 `np.quantile(values, q)` 默认口径一致）。

    为什么：pose_sweep 在 103 件 × 多姿态下每轮 5280 次 `np.quantile`，实测评测里
    平均 0.36ms/次、合计 ~1.9s，绝大部分是 numpy Python 包装/参数校验；对 100 条边
    的数组做两次 `partition` 足够。空输入返回 NaN（调用方照旧自行判空）。
    """
    a = np.asarray(values).ravel()
    n = a.size
    if n == 0:
        return float("nan")
    qf = float(q)
    if qf <= 0.0:
        return float(a.min())
    if qf >= 1.0:
        return float(a.max())
    if n == 1:
        return float(a[0])
    pos = (n - 1) * qf
    lo = int(pos)
    g = pos - lo
    if g == 0.0:
        return float(np.partition(a, lo)[lo])
    hi = lo + 1
    if hi >= n:
        return float(np.partition(a, lo)[lo])
    part = np.partition(a, (lo, hi))
    v0 = float(part[lo])
    v1 = float(part[hi])
    return v0 + g * (v1 - v0)


def edge_lengths(V, edges, dtype=None) -> np.ndarray:
    """顶点坐标 (N,3) + 边索引 (E,2) → 边长 (E,)。

    `dtype`：
      None（默认）——保持输入精度。旧 `measure_metrics` 与 `riglib` 两份都不做强转，
        float32 进来 float32 出去；强转会让 p99.9 末位变，属另一套口径。
      np.float64 —— 旧 `core/topo` 那份的口径（先升 float64 再算），由它显式传。
    边索引一律 reshape(-1,2)：旧 `core/topo` 支持扁平数组，另两份不支持；
    统一后是**放宽**（原本会崩的输入现在能跑），不改变任何原本能跑的输入。
    空边集返回 float64 零长数组（旧 `measure_metrics` 的行为，不看 V 的 dtype）。
    """
    if dtype is not None:
        V = np.asarray(V, dtype=dtype)
    else:
        V = np.asarray(V)
    e = np.asarray(edges, dtype=np.int64).reshape(-1, 2)
    if len(e) == 0:
        return np.zeros(0)
    return np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1)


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
    return float(quantile(r, P999_Q)), spike_rate(l0, l1, keep)


def els(l0: np.ndarray, l1: np.ndarray, keep: np.ndarray | None = None) -> float:
    """Edge Length Score（本仓口径，2026-12-09）：|Δl|/l0 的均值，越低越好。

    与论文同名不同式：这里不做归一化裁剪，直接把「平均相对边长偏差」当平滑度读数。
    存在的理由（ADR §二十.45）：p99.9 只看最坏 0.1%，短边被 1mm 分母放大后能顶掉整件判词；
    ELS 是均值口径，对单条退化边不敏感，适合回答「整体形变有没有塌」。
    """
    if keep is None:
        keep = keep_mask(l0)
    r = l1[keep] / l0[keep]
    return float(np.abs(r - 1.0).mean()) if len(r) else 0.0


def abs_stretch_mm(l0: np.ndarray, l1: np.ndarray, keep: np.ndarray | None = None) -> np.ndarray:
    """每条有效边的绝对伸长（毫米，正=拉伸）。"""
    if keep is None:
        keep = keep_mask(l0)
    return (l1[keep] - l0[keep]) * 1000.0


def report(l0: np.ndarray, l1: np.ndarray, min_edge: float = MIN_EDGE) -> dict:
    """一把尺出全列读数：比值 p99.9（历史判词）+ ELS + 绝对毫米 + 尖刺。

    存在的理由（ADR §二十.45）：判词要能回答「这条边到底伸了几毫米」，
    而不是只给一个被短边分母放大的比值。旧字段保留，新字段并列，调用方自己选。
    """
    k = keep_mask(l0, min_edge)
    r = l1[k] / l0[k] if k.any() else np.zeros(0)
    d = (l1[k] - l0[k]) * 1000.0 if k.any() else np.zeros(0)
    sp = int(((r > SPIKE_RATIO) & (d > SPIKE_ABS_MM)).sum()) if len(r) else 0
    return {
        "n": int(k.sum()),
        "p999": float(quantile(r, P999_Q)) if len(r) else 0.0,
        "max": float(r.max()) if len(r) else 0.0,
        "els": float(np.abs(r - 1.0).mean()) if len(r) else 0.0,
        "abs_p999_mm": float(quantile(d, P999_Q)) if len(d) else 0.0,
        "abs_max_mm": float(d.max()) if len(d) else 0.0,
        "spike_rate": float(sp) / len(r) if len(r) else 0.0,
        "spikes": sp,
    }


def union_metrics(pairs, min_edge: float = MIN_EDGE) -> dict:
    """多件 (l0, l1) 合成一套读数：账不分件，只问「这条边伸了多少」。

    存在的理由（ADR §二十.24）：拆件后 per-part 百分位按件分组，小件会把
    全局分位数抬高（matsuri 3.256→3.45），拆件前后的判词因此不可比。并集口径
    与件数、分件边界无关，是拓扑/拆件改动前后唯一稳定的尺。
    """
    l0s, l1s = [], []
    for l0, l1 in pairs:
        k = keep_mask(l0, min_edge)
        if k.any():
            l0s.append(l0[k])
            l1s.append(l1[k])
    if not l0s:
        return {"p999": 0.0, "max": 0.0, "spike_rate": 0.0, "spikes": 0, "n": 0}
    l0 = np.concatenate(l0s)
    l1 = np.concatenate(l1s)
    r = l1 / l0
    d = l1 - l0
    sp = int(((r > SPIKE_RATIO) & (d > SPIKE_ABS_MM * 1e-3)).sum())
    dmm = d * 1000.0
    return {"p999": float(quantile(r, P999_Q)), "max": float(r.max()),
            "els": float(np.abs(r - 1.0).mean()),
            "abs_p999_mm": float(quantile(dmm, P999_Q)),
            "abs_max_mm": float(dmm.max()),
            "spike_rate": float(sp) / len(r), "spikes": sp, "n": int(len(r))}


def rank_score(p999: float, rate: float) -> float:
    """候选排序分：p99.9 + 3×尖刺占比（单条退化边不该赢过整体形变）。"""
    return float(p999) + 3.0 * float(rate)


def abs_pass(p999: float, rate: float) -> bool:
    """绝对通过（与相对最优分开存字段，见 ADR §二十.8 的 abs_pass）。"""
    return bool(p999 <= ABS_P999_MAX and rate <= SPIKE_RATE_MAX)
