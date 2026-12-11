# AI生成
"""test_seam_sampling_stats.py — 缝不连续判据（CGF 口径）的有效域：样本量压方差，压不掉偏差

**背景**：`docs/2026-12-08-metric_consumer_ledger_cases.md` §二 把「沿 UV 缝两侧采样、算 RGB
欧氏距离、沿边平均后与阈值比」列为可借的确定性读数（Maggiordomo 2023, CGF，阈值 0.1 / 0-1 强度）。
本测试用合成件把它**能救什么、救不了什么**测出来，三条结论：

1. **样本量只压方差**：缝边采样点 n 从 2 增到 256，同样 δ 的检出率显著上升（阈 0.1 附近尤其明显）。
2. **偏差压不掉**：缝两侧本来就是两块不同贴图（内容差 τ），零差也会越过阈值；把 n 加到大也**不降误报**
   ——因为平均掉的是随机噪声，不是「两块贴图本来就不一样」这个系统性偏差。
3. **判别力与校准是两件事**：τ=0.10 时 AUC 仍 1.0（分得开），但零差均值已越过阈值 → TPR 与 FPR
   同时为 1，闸门恒红、随后被判为噪音。这类失效加样本、调阈值都救不回来，只能换判据或按内容差分段校准。

**为什么这条要紧**：本仓 64 条黄里 `STALE_FREEZE` / `RULE_REV_UNKNOWN` 是偏差（测错件、判据过期），
不是方差；用「多测几次、多采几个点」去修它们，统计上无效——正是本文第 2 条。

用法：
    python _rigcheck/test_seam_sampling_stats.py     # 退出码 0 = 断言全过；表打印有效域
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

import numpy as np  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

THR = 0.1          # CGF 口径：0-1 强度下沿边平均 RGB 距离阈值
TRIALS = 200       # 每格试验数（固定种子）
SEED = 20261208
SIGMA = 0.04       # 像素噪声（抗锯齿 / 压缩 / 重采样）
NS = (2, 8, 64, 256)


def scores(n: int, delta: float, tau: float, trials: int = TRIALS) -> np.ndarray:
    """合成 n 个沿缝采样点，返回每轮的沿边平均 |left-right|（RGB 三通道）。"""
    rng = np.random.default_rng(SEED + int(n) * 1000 + int(delta * 1000) + int(tau * 100))
    base = 0.5 + 0.05 * np.sin(np.linspace(0, 2 * np.pi, n, endpoint=False))  # 低频底，不造缝
    shape = (trials, n, 3)
    left = base[None, :, None] + rng.normal(0, tau, shape) + rng.normal(0, SIGMA, shape)
    right = base[None, :, None] + delta + rng.normal(0, tau, shape) + rng.normal(0, SIGMA, shape)
    return np.mean(np.abs(left - right), axis=(1, 2))


def tpr(n: int, delta: float, tau: float) -> float:
    return float(np.mean(scores(n, delta, tau) > THR))


def fpr(n: int, tau: float) -> float:
    return tpr(n, 0.0, tau)


def dprime(n: int, delta: float, tau: float) -> float:
    """判别力 d′ = 均值差 / 合并标准差（0 = 完全不可分；阈值型判据还要看是否已越过阈值）。"""
    a, b = scores(n, 0.0, tau), scores(n, delta, tau)
    pooled = np.sqrt((a.var(ddof=1) + b.var(ddof=1)) / 2.0)
    return float((b.mean() - a.mean()) / pooled) if pooled > 0 else 1e9


def auc(n: int, delta: float, tau: float) -> float:
    """阈值无关的判别力：AUC = P(有缝分数 > 零差分数)。0.5 = 随机。"""
    a, b = scores(n, 0.0, tau), scores(n, delta, tau)
    allv = np.concatenate([a, b])
    order = np.argsort(allv, kind="mergesort")
    ranks = np.empty(len(allv), dtype=float)
    ranks[order] = np.arange(1, len(allv) + 1)
    rb = ranks[len(a):]   # 正类（有缝）的秩
    return float((rb.sum() - len(b) * (len(b) + 1) / 2.0) / (len(a) * len(b)))


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    # ---------- 表 1：τ=0.02（干净缝）下的 δ × n ----------
    print("表1 检出率：缝两侧内容差 τ=0.02（干净），像素噪声 σ=%.2f，阈值 %.2f" % (SIGMA, THR))
    print("  δ\\n " + "".join("%8d" % n for n in NS))
    t1 = {}
    for delta in (0.0, 0.06, 0.10, 0.12, 0.16, 0.20):
        row = []
        for n in NS:
            v = tpr(n, delta, 0.02)
            t1[(delta, n)] = v
            row.append("%8.3f" % v)
        print("  %.2f " % delta + "".join(row))

    # ---------- 表 2：内容差 τ 对零差误报的影响 ----------
    print("\n表2 零差误报率（δ=0）：内容差 τ 变大后，加长缝救不回来")
    print("  τ\\n  " + "".join("%8d" % n for n in NS))
    t2 = {}
    for tau in (0.02, 0.06, 0.10, 0.14):
        row = []
        for n in NS:
            v = fpr(n, tau)
            t2[(tau, n)] = v
            row.append("%8.3f" % v)
        print(f"  {tau:.2f} " + "".join(row))

    # ---------- 表 3：判别力 d′ ----------
    print("\n表3 校准表（n=64）：分布是否整段越过阈值——判别力还在，但闸门已不可用")
    print("  τ     零差均值    FPR      TPR(δ=.12)   AUC")
    cal = {}
    for tau in (0.02, 0.06, 0.10, 0.14):
        m0 = float(scores(64, 0.0, tau).mean())
        f0, t1_ = fpr(64, tau), tpr(64, 0.12, tau)
        a0 = auc(64, 0.12, tau)
        cal[tau] = (m0, f0, t1_, a0)
        print(f"  {tau:.2f}   {m0:.3f}     {f0:.3f}    {t1_:.3f}       {a0:.3f}")

    # ---------- 断言 ----------
    # 1. 样本量压方差：δ=0.10 时 n=2 明显低于 n=256
    check(t1[(0.10, 256)] - t1[(0.10, 2)] >= 0.20,
          "δ=0.10：n=256 比 n=2 检出率高 ≥0.20（缝边采样压方差，是真的）")

    # 2. 偏差压不掉：τ=0.10 时零差误报随 n 不降，且 >0.30
    check(t2[(0.10, 256)] >= 0.30,
          f"τ=0.10、δ=0：n=256 误报率 {t2[(0.10,256)]:.2f} ≥ 0.30（内容差是偏差，平均不掉）")
    check(t2[(0.10, 256)] >= t2[(0.10, 2)] - 0.05,
          f"τ=0.10 的误报率不随 n 增大而下降（{t2[(0.10,2)]:.2f}→{t2[(0.10,256)]:.2f}）：加采样点对偏差无效")

    # 3. 判别力没塌，是校准塌：τ=0.10 的 AUC 仍 ≥0.95，但零差均值已越过阈值
    check(cal[0.10][3] >= 0.95, f"τ=0.10 的 AUC={cal[0.10][3]:.3f} 仍 ≥0.95（分得开）")
    check(cal[0.10][0] >= THR + 0.02,
          f"τ=0.10 的零差均值 {cal[0.10][0]:.3f} 已越过阈值 {THR:.2f}（整段越线，闸门恒红）")
    check(cal[0.02][0] <= THR - 0.02,
          f"τ=0.02 的零差均值 {cal[0.02][0]:.3f} 在阈值以下（干净缝可校准）")

    # 4. 有效域：τ=0.02 下 δ≥0.16 在 n=8 上已可靠；δ=0.06 即使 n=256 也低
    check(t1[(0.06, 256)] < 0.30, f"δ=0.06、n=256 检出率 {t1[(0.06,256)]:.2f} < 0.30（低于阈值太多，采样救不了）")
    check(t1[(0.16, 8)] >= 0.90, f"δ=0.16、n=8 检出率 {t1[(0.16,8)]:.2f} ≥ 0.90（有效域内）")

    # ---------- 结论 ----------
    dmin = {}
    for tau in (0.02, 0.06, 0.10):
        for delta in (0.0, 0.06, 0.10, 0.12, 0.16, 0.20):
            if tpr(256, delta, tau) >= 0.90 and fpr(256, tau) <= 0.10:
                dmin[tau] = delta
                break
    print("\n有效域（n=256，TPR≥0.90 且零差误报≤0.10 的最小 δ）：")
    for tau in (0.02, 0.06, 0.10):
        v = dmin.get(tau)
        print(f"  τ={tau:.2f} → " + (f"δ≥{v:.2f}" if isinstance(v, float) else "无解"))
    print("  判读：内容差每涨一档，有效域右移；τ≥0.10 时零差已经越线，判据整段失效。")

    if bad:
        print(f"\nFAIL：{len(bad)} 条断言不成立")
        return 1
    print("\nPASS：方差可压、偏差不可压、判别力与校准分离——三条统计性质均成立（<1s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
