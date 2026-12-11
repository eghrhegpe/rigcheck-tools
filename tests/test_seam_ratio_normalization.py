# AI生成
"""test_seam_ratio_normalization.py — 归一化能不能救活接缝判据？三种分母同台实测

**背景**：`test_seam_sampling_stats.py` 测出「绝对阈值」在内容差 τ 大时恒红（FPR 与 TPR 同时为 1）。
常见修法是换分母。本测试把三种判据放在同一批合成件上比，且**合成件按真纹理的样子造**：

- 内容二维相关（ρ=0.8，横竖都相关）——真贴图相邻像素不是白噪声；
- 缺陷只发生在缝上（B 岛首列偏移 δ），不是整块颜色漂移——否则「内容差」与「缝」在数学上分不开。

三种分母：

    A 绝对阈值      seam > 0.10
    B 内部比值      seam / interior_adjacent > 1.6        （流传口径）
    C 零缝自校准 z   (seam − μ0) / σ0 > 3，μ0/σ0 由**同一资产零缝样本**现场标定

**要证伪的三句话**：
1. 「换成比值就好了」——比值把 τ 的偏置换成了 ρ 的偏置：内部相邻差被相关性压小，零缝比值就很高，
   固定 1.6 在本合成件上 FPR 接近 1，比绝对阈值更糟。
2. 「z 分能全救」——零缝自校准确实压住 FPR，但 TPR 随 δ/τ 衰减；τ=0.10 时中等缝仍抓不住。
   这不是 bug，是**像素色差判据的物理下限**（缺陷幅度低于内容起伏就不该被看见）。
3. 「因此该换阈值」——不对。正确处置是把 τ 登记为判据参数、按 δ/τ 定档；δ/τ 小的缝改走 UV/几何证据。

**边界**：合成件 ≠ 真资产；ρ、τ 是假设值，真值要靠 §四 D2 的受控扰动标定。本测试只证伪「换分母即万能」。

用法：
    python _rigcheck/test_seam_ratio_normalization.py     # 退出码 0 = 形状断言全过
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

THR_ABS = 0.10
THR_RATIO = 1.6
THR_Z = 3.0
RHO = 0.8            # 内容二维相关（横 + 竖）
SIGMA = 0.02         # 像素噪声
H, W = 32, 32
NULL_TRIALS = 160    # 零缝标定轮数
TRIALS = 48          # 每格检出测试轮数
SEED = 20261208


def ar1_2d(rng, rho):
    """二维 AR(1)：横竖都相关，sd≈1。"""
    x = rng.normal(0, 1, (H, W))
    for i in range(1, W):
        x[:, i] = rho * x[:, i - 1] + np.sqrt(1 - rho ** 2) * x[:, i]
    for j in range(1, H):
        x[j, :] = rho * x[j - 1, :] + np.sqrt(1 - rho ** 2) * x[j, :]
    return x


def block(rng, tau, delta):
    """左块 A、右块 B；B 只在首列偏移 delta（缝局部缺陷，不是整块漂移）。"""
    a = np.stack([ar1_2d(rng, RHO) for _ in range(3)], axis=-1) * tau + 0.5
    b = np.stack([ar1_2d(rng, RHO) for _ in range(3)], axis=-1) * tau + 0.5
    a = a + rng.normal(0, SIGMA, a.shape)
    b = b + rng.normal(0, SIGMA, b.shape)
    b[:, 0, :] = b[:, 0, :] + delta
    return a, b


def measures(a, b):
    """seam = 缝两侧差；interior = 各自内部相邻差（不含跨块）。"""
    seam = float(np.mean(np.abs(a[:, -1, :] - b[:, 0, :])))
    interior = float(np.mean(np.concatenate([
        np.abs(np.diff(a, axis=1)).ravel(), np.abs(np.diff(b, axis=1)).ravel()])))
    return seam, interior


def calibrate(tau):
    """同一资产、零缝样本 → μ0/σ0（判据的「内容自身尺度」）。"""
    rng = np.random.default_rng(SEED + int(tau * 1000) + 7)
    s = np.array([measures(*block(rng, tau, 0.0))[0] for _ in range(NULL_TRIALS)])
    return float(s.mean()), float(s.std(ddof=1))


def rates(tau, delta, mu0, sd0):
    rng = np.random.default_rng(SEED + int(tau * 1000) + int(delta * 100))
    hit = {"abs": 0, "ratio": 0, "z": 0}
    for _ in range(TRIALS):
        seam, interior = measures(*block(rng, tau, delta))
        hit["abs"] += seam > THR_ABS
        hit["ratio"] += (seam / interior) > THR_RATIO if interior > 0 else 0
        hit["z"] += ((seam - mu0) / sd0) > THR_Z if sd0 > 0 else 0
    return {k: v / TRIALS for k, v in hit.items()}


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    taus = (0.02, 0.06, 0.10)
    deltas = (0.0, 0.06, 0.10, 0.20)
    cal = {t: calibrate(t) for t in taus}
    print("零缝自校准（%d 轮/τ）：μ0 与 σ0 就是这条读数在「同一资产、无缺陷缝」上的分布" % NULL_TRIALS)
    for t in taus:
        print(f"  τ={t:.2f}  μ0={cal[t][0]:.3f}  σ0={cal[t][1]:.4f}")

    print("\n三种判据同台（ρ=%.1f 二维相关，σ=%.2f，%d×%d，%d 轮/格）" % (RHO, SIGMA, H, W, TRIALS))
    print("  τ     δ     A 绝对(>0.10)  B 比值(>1.6)  C z分(>3)")
    tbl = {}
    for tau in taus:
        for delta in deltas:
            r = rates(tau, delta, *cal[tau])
            tbl[(tau, delta)] = r
            print(f"  {tau:.2f}  {delta:.2f}   {r['abs']:.3f}        {r['ratio']:.3f}        {r['z']:.3f}")

    # ---------- 断言 ----------
    # 1. 绝对阈值：τ 大、零差 → 误报明显
    check(tbl[(0.10, 0.0)]["abs"] >= 0.30,
          f"τ=0.10 零差：绝对判据 FPR={tbl[(0.10,0.0)]['abs']:.2f} ≥0.30（内容差把零缝推过绝对阈值）")

    # 2. 比值：相关性压小分母 → 零缝比值高，固定 1.6 近乎全红
    check(tbl[(0.10, 0.0)]["ratio"] >= 0.80,
          f"τ=0.10 零差：比值判据 FPR={tbl[(0.10,0.0)]['ratio']:.2f} ≥0.80（换成 ρ 的偏置，不是修好）")

    # 3. z 分：零缝 FPR 被自校准压住
    for tau in taus:
        v = tbl[(tau, 0.0)]["z"]
        check(v <= 0.10, f"τ={tau:.2f} 零差：z 分 FPR={v:.2f} ≤0.10（同资产零缝自校准有效）")

    # 4. z 分在干净内容上不损失灵敏度
    check(tbl[(0.02, 0.10)]["z"] >= 0.80,
          f"τ=0.02、δ=0.10：z 分 TPR={tbl[(0.02,0.10)]['z']:.2f} ≥0.80（干净内容上抓得住）")

    # 5. 物理下限：τ=0.10、δ=0.10 时抓不住（缺陷幅度≈内容起伏）
    check(tbl[(0.10, 0.10)]["z"] <= 0.50,
          f"τ=0.10、δ=0.10：z 分 TPR={tbl[(0.10,0.10)]['z']:.2f} ≤0.50（δ/τ≈1，硬抓只能靠误报换召回）")

    # 6. 大缺陷仍抓得住
    check(tbl[(0.10, 0.20)]["z"] >= 0.80,
          f"τ=0.10、δ=0.20：z 分 TPR={tbl[(0.10,0.20)]['z']:.2f} ≥0.80（2 倍内容起伏，稳定可检）")

    print("\n判读：")
    print("  A 绝对阈值：τ 大 → 零缝就过线，闸门恒红（或半红）。")
    print("  B 内部比值：分母被二维相关性压小，零缝比值本身就高，固定 1.6 更糟——传说常数依赖 ρ。")
    print("  C 零缝自校准 z：FPR 可控、干净内容灵敏度不丢；衰减点出现在 δ/τ≈1，这是物理下限。")
    print("  处置：τ 进判据参数表；δ/τ<1.5 的缝不交颜色判据，改走 UV/几何（缝两侧拓扑断裂、岛短边）。")

    if bad:
        print(f"\nFAIL：{len(bad)} 条断言不成立")
        return 1
    print("\nPASS：三种分母的偏置源均被量出（合成件，~2s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
