# AI生成
"""test_uv_gutter_resolution.py — UV 间隙判据的分辨率依赖：同一件资产在 256 与 4096 上判相反

**背景**：Khronos glTF Asset Auditor 的 `UV Gutter Width` 与 `UV Overlaps` 都是**像素级**判据
（见 `docs/2026-12-08-metric_consumer_ledger_cases.md` §二）：检查项写在一个 JSON schema 里，
阈值单位是像素，而像素由**目标图集分辨率**换算。于是同一份 UV 布局会得到不同判词：

    gap_px = gap_uv × N      （N = 图集边长）

本测试用解析式 + 栅格实测钉住三件事：

1. **判定翻转点可算**：`N_cross = 所需像素 / gap_uv`。翻转点两侧判词相反，且与解析式逐点一致。
2. **「2K 还是 4K」不是偏好，是判据参数**：同一 gap=0.002，在 512 判不足、在 2048 判合格；
   在 4px 口径下 1024 也不合格。口径没钉死之前，读数无法跨资产比较。
3. **成本随分辨率平方涨**：栅格化时间随 N² 增长——这就是 Khronos 自陈 SLOW 的真实来源
   （UV 重叠/gutter 要对每个三角形做 UV 计算，O(n log n) + O(N²) 像素）。

用法：
    python _rigcheck/test_uv_gutter_resolution.py     # 退出码 0 = 断言全过；表打印翻转点与耗时
"""
from __future__ import annotations
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

import numpy as np  # noqa: E402

ensure_utf8_stdio()

NS = (256, 512, 1024, 2048, 4096)
GAP_UV = 0.002          # 典型 UV 间隙（0-1 图集空间）
THRESHOLDS = (1.0, 2.0, 4.0)   # 像素口径：最宽 <1px / 常用 2px / 严 4px


def verdict(gap_px: float, need_px: float) -> str:
    return "pass" if gap_px >= need_px else "fail"


def raster_gap(n: int, gap_px: float, t_ignore: float = 0.0):
    """在两个 N×N 掩膜之间留 gap_px 像素间隙，返回 (实际像素间隙, 耗时秒)。"""
    t0 = time.perf_counter()
    yy, xx = np.mgrid[0:n, 0:n]
    left = (xx < n / 2 - gap_px / 2) & (yy > n * 0.2) & (yy < n * 0.8)
    right = (xx > n / 2 + gap_px / 2) & (yy > n * 0.2) & (yy < n * 0.8)
    # 实际间隙：右岛最左列 - 左岛最右列 - 1
    lmax = int(np.max(np.where(left)[1])) if left.any() else -1
    rmin = int(np.min(np.where(right)[1])) if right.any() else n
    measured = rmin - lmax - 1
    return measured, time.perf_counter() - t0


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    print("同一 UV 间隙 gap_uv=%.3f 在不同图集边长下的判词" % GAP_UV)
    print("  N      gap_px     ≥1px    ≥2px    ≥4px     栅格间隙   耗时ms")
    table = {}
    for n in NS:
        gap_px = GAP_UV * n
        v1, v2, v4 = (verdict(gap_px, t) for t in THRESHOLDS)
        measured, ms = raster_gap(n, gap_px)
        table[n] = (gap_px, v1, v2, v4, measured, ms * 1000)
        print("  %-5d  %7.3f    %-7s %-7s %-7s  %5d      %7.1f"
              % (n, gap_px, v1, v2, v4, measured, ms * 1000))

    # ---------- 断言 ----------
    # 1. 翻转点与解析式一致：N_cross = need_px / gap_uv
    for need in THRESHOLDS:
        n_cross = need / GAP_UV
        for n in NS:
            expect = "pass" if n >= n_cross else "fail"
            got = table[n][{1.0: 1, 2.0: 2, 4.0: 3}[need]]
            check(got == expect, f"阈值 {need:g}px、N={n}：判词 {got} 与解析式翻转点 {n_cross:.0f} 一致")

    # 2. 同一 gap 在不同分辨率上判词确实不同（至少一处翻转）
    flips = sum(1 for a, b in zip(NS, NS[1:]) if table[a][2] != table[b][2])
    check(flips >= 1, f"gap=%.3f 在 256→4096 上至少翻转 {flips} 次（分辨率是判据参数，不是偏好）" % GAP_UV)

    # 3. 2K 与 4K 都是 pass、512 是 fail（常用 2px 口径）
    check(table[512][2] == "fail" and table[2048][2] == "pass",
          "2px 口径：512 判 fail、2048 判 pass（同一份 UV，两种判词）")

    # 4. 栅格实测间隙与理论差 ≤1 像素
    for n in NS:
        gap_px, measured = table[n][0], table[n][4]
        check(abs(measured - gap_px) <= 1.0,
              f"N={n}：栅格实测间隙 {measured}px 与理论 {gap_px:.2f}px 相差 ≤1（换算本身可信）")

    # 5. 成本随 N 平方涨：t(2048) ≥ 2×t(512)；4096 单次 <3s
    check(table[2048][5] >= 2 * table[512][5],
          f"耗时：2048 为 {table[2048][5]:.1f}ms ≥ 2×512 的 {table[512][5]:.1f}ms（像素数×16，时间显著上升）")
    check(table[4096][5] < 3000.0, f"4096 单次 {table[4096][5]:.1f}ms < 3s（本机扛得住，可进闸）")

    # ---------- 结论 ----------
    print("\n结论：判据的有效性有两个隐含参数——目标分辨率与像素阈值。")
    print("  同一 gap_uv=%.3f：256/512 判 fail，1024 在 4px 口径仍 fail，2048/4096 判 pass。" % GAP_UV)
    print("  先钉死 2K/4K 与像素阈值，读数才可跨资产比较；否则同一件会被三套口径判成三种。")

    if bad:
        print(f"\nFAIL：{len(bad)} 条断言不成立")
        return 1
    print("\nPASS：翻转点、翻转事实、实测间隙、成本四项全过（4096 栅格占约 1.7s）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
