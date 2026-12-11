# AI生成
"""test_seam_null_sampling.py — 「零缝样本怎么取」本身是偏置源：三种取法各自把闸门带向哪边

**背景**：`test_seam_ratio_normalization.py` 证明「同资产零缝自校准 z 分」能压住 FPR，但它留了一个
没说清的前提——**同一件资产上，哪条缝算「无缺陷缝」**。取法不同，μ0/σ0 就不同，同一批缺陷会被
判成相反的结果。本测试把三种取法放在同一批合成件上量：

    N1 连续缝   同一块贴图内部相邻两列（"看起来肯定没问题"的缝）——方差被相关性压小
    N2 跨块同τ  两块同 τ 的不同区域之间的缝（与待测缝同分布）——**正确取法**
    N3 跨块高τ  拿另一件更花的资产做零样本（"保守一点"）——方差被放大

**预设的诚实答案**：
1. N1 会把 σ0 低估一个数量级，零缺陷缝的 z 分都在 20 以上 → **闸门对正常缝全红**；
2. N2 的 FPR 落在名义值附近，δ 明显大于 τ 时检出可靠；
3. N3 把灵敏度吞掉：δ=0.10 的缝在 τ=0.06 的资产上，z 只有 ~3σ 的一半。
   三种取法没有一种是"更安全"，只有一种是"同分布"。

**为什么这条要紧**：文档把 τ 登记成判据参数，却没说 μ0/σ0 从哪来；不写清取样规则，
「同资产自校准」会变成「同资产自欺」——换个零样本就能把任何闸门调成想要的结果。

用法：
    python _rigcheck/test_seam_null_sampling.py     # 退出码 0 = 形状断言全过
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

import numpy as np  # noqa: E402
from test_seam_ratio_normalization import ar1_2d, RHO, SIGMA, H, W, THR_Z  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

TAU = 0.06            # 被测资产的真实内容差
NULL_TAU_HI = 0.20    # "拿更花的资产做零样本"用的 τ
NULL_N = 160
TRIALS = 48
SEED = 20261208


def cont_field(rng, tau):
    return np.stack([ar1_2d(rng, RHO) for _ in range(3)], axis=-1) * tau + 0.5 + \
        rng.normal(0, SIGMA, (H, W, 3))


def cross_seam(rng, tau_left, tau_right, delta):
    """两块不同区域的缝；delta 只加在右块首列（缝局部缺陷）。"""
    a = cont_field(rng, tau_left)
    b = cont_field(rng, tau_right)
    b[:, 0, :] = b[:, 0, :] + delta
    return float(np.mean(np.abs(a[:, -1, :] - b[:, 0, :])))


def continuous_seam(rng, tau):
    """同一块贴图内部相邻两列——"看起来肯定没问题"的缝。"""
    c = cont_field(rng, tau)
    k = int(rng.integers(1, W - 1))
    return float(np.mean(np.abs(c[:, k, :] - c[:, k - 1, :])))


def null_stats(kind):
    rng = np.random.default_rng(SEED + {"continuous": 1, "cross_same": 2, "cross_high": 3}[kind])
    if kind == "continuous":
        s = np.array([continuous_seam(rng, TAU) for _ in range(NULL_N)])
    elif kind == "cross_same":
        s = np.array([cross_seam(rng, TAU, TAU, 0.0) for _ in range(NULL_N)])
    else:  # cross_high
        s = np.array([cross_seam(rng, NULL_TAU_HI, NULL_TAU_HI, 0.0) for _ in range(NULL_N)])
    return float(s.mean()), float(s.std(ddof=1))


def rates(mu0, sd0, delta):
    """待测缝永远是「跨块同 τ」分布；只换零样本。"""
    rng = np.random.default_rng(SEED + int(delta * 1000) + 3)
    hit = 0
    for _ in range(TRIALS):
        s = cross_seam(rng, TAU, TAU, delta)
        hit += ((s - mu0) / sd0) > THR_Z if sd0 > 0 else 0
    return hit / TRIALS


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    print("零样本三种取法（被测资产 τ=%.2f，ρ=%.1f，%d 轮/格）" % (TAU, RHO, TRIALS))
    cal = {k: null_stats(k) for k in ("continuous", "cross_same", "cross_high")}
    for k, (mu, sd) in cal.items():
        print(f"  {k:<11} μ0={mu:.3f}  σ0={sd:.4f}")

    print("\n同一批待测缝（跨块同 τ，δ 扫），只换零样本：")
    print("  零样本         FPR(δ=0)  TPR(δ=.06)  TPR(δ=.10)  TPR(δ=.12)")
    tbl = {}
    for k, (mu, sd) in cal.items():
        row = [rates(mu, sd, d) for d in (0.0, 0.06, 0.10, 0.12)]
        tbl[k] = row
        print(f"  {k:<11}   {row[0]:.3f}      {row[1]:.3f}       {row[2]:.3f}       {row[3]:.3f}")

    # ---------- 断言 ----------
    # 1. 连续缝做零样本 → σ0 严重低估，正常缝全红
    check(tbl["continuous"][0] >= 0.80,
          f"N1 连续缝：FPR={tbl['continuous'][0]:.2f} ≥0.80（零样本太干净，闸门对正常缝全红）")
    check(cal["continuous"][1] < cal["cross_same"][1] * 0.5,
          f"N1 的 σ0={cal['continuous'][1]:.4f} 不到同分布 σ0={cal['cross_same'][1]:.4f} 的一半（低估量级）")

    # 2. 同分布取法：FPR 可控
    check(tbl["cross_same"][0] <= 0.10,
          f"N2 跨块同 τ：FPR={tbl['cross_same'][0]:.2f} ≤0.10（唯一正确的取法）")

    # 3. 高 τ 零样本：灵敏度被吞
    check(tbl["cross_high"][2] < tbl["cross_same"][2],
          f"N3 跨块高 τ：δ=.10 检出 {tbl['cross_high'][2]:.2f} < 同分布 {tbl['cross_same'][2]:.2f}（保守取法吞灵敏度）")
    check(tbl["cross_high"][0] <= 0.05,
          f"N3 的 FPR={tbl['cross_high'][0]:.2f} 很低，但那是用召回换来的")

    # 4. 同分布取法在 δ=0.12 仍可检
    check(tbl["cross_same"][3] >= 0.70,
          f"N2 在 δ=.12 检出 {tbl['cross_same'][3]:.2f} ≥0.70（=.2τ，有效域内）")

    print("\n判读：零样本不是「越干净越安全」，也不是「越保守越安全」——只有「同分布」这一条。")
    print("  取样规则必须写死三件事：缝位来自同一资产的跨岛/跨块缝、与待测缝同 τ、取样数进参数表。")
    print("  三项任一没写，z 分就可以被换个零样本调成任意结论——这不是判据，是旋钮。")

    if bad:
        print(f"\nFAIL：{len(bad)} 条断言不成立")
        return 1
    print("\nPASS：三种取样偏置均被量出（合成件，~1s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
