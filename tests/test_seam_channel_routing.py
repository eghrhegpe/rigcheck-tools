# AI生成
"""test_seam_channel_routing.py — 分流不是放行：颜色判据不适用时，几何证据必须到位

**背景**：`test_seam_ratio_normalization.py` 给出分流规则——δ/τ < 1.5 的缝不交颜色判据。
分流成立的前提是**换独立通道补**，不是**豁免**：颜色通道在 δ≈τ 时 ROC 退化，UV/几何信号
（缝两侧拓扑断裂、岛短边、缝走向）的误报源与颜色不相关，联合收益来自误报不相关。

本测试把分流落成一个闸门函数，用 8 个状态把两种失败模式钉死：

1. **逃逸口**：被判去几何的缝，若几何证据缺失 → `wait`，绝不能因为"颜色不适用"就 pass；
2. **通道顶替**：颜色适用的缝，几何通过也不能翻案；几何适用的缝，颜色通过也不能翻案
   （与 1GCA「确定性检查与模型判断分开」同源，证据不许跨通道借用）。

另测一条覆盖率：每个缝位必须有且只有一个适用通道（路由是全序，不是可选）。

用法：
    python _rigcheck/test_seam_channel_routing.py     # 退出码 0 = 8 态全过
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

RATIO_CUT = 1.5        # δ/τ 分界：低于它颜色通道退化（见 test_seam_ratio_normalization.py）


def route(ratio) -> str:
    if ratio is None:
        return "unknown"
    return "color" if ratio >= RATIO_CUT else "geometry"


def gate(ratio, color=None, geo=None) -> str:
    """color/geo: None（没交）=missing；"stale"=旧构建；"pass"/"fail"=结果。
    返回 pass / refuse / wait。"""
    r = route(ratio)
    if r == "unknown":
        return "wait"                      # 分流依据缺失：等，不通过
    ev = color if r == "color" else geo
    if ev is None:
        return "wait"                      # 适用通道没有证据：等（逃逸口就死在这里）
    if ev == "stale":
        return "refuse"                    # 旧构建的证据与其他失败同等拒绝
    if ev == "fail":
        return "refuse"
    # 适用通道 pass 即通过；不适用的通道**连否决权都没有**——否则分流名存实亡
    return "pass"


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    cases = [
        ("颜色适用(δ/τ=2)，颜色 pass", 2.0, "pass", None, "pass"),
        ("颜色适用，颜色 fail", 2.0, "fail", None, "refuse"),
        ("颜色适用，颜色 fail 但几何 pass（顶替尝试）", 2.0, "fail", "pass", "refuse"),
        ("颜色适用，颜色 missing、几何 pass（逃逸尝试）", 2.0, None, "pass", "wait"),
        ("颜色适用，颜色 stale", 2.0, "stale", None, "refuse"),
        ("几何适用(δ/τ=0.8)，几何 pass", 0.8, "pass", "pass", "pass"),
        ("几何适用，几何 missing（分流变逃逸）", 0.8, "pass", None, "wait"),
        ("几何适用，几何 pass、颜色 fail（不适用通道应被忽略）", 0.8, "fail", "pass", "pass"),
        ("几何适用，几何 stale", 0.8, "pass", "stale", "refuse"),
        ("δ/τ 未知", None, "pass", "pass", "wait"),
    ]

    print("分流闸门 10 态（分界 δ/τ=%.1f）" % RATIO_CUT)
    print("  状态                                          期望     实得")
    for name, ratio, color, geo, expect in cases:
        got = gate(ratio, color, geo)
        print(f"  {name:<45} {expect:<8} {got}")
        check(got == expect, f"{name} → {got}（期望 {expect}）")

    # 覆盖率：路由是全序——每个缝位都有且只有一个通道，不存在"两边都不管"
    print("\n路由覆盖（δ/τ 全域）")
    ratios = [0.0, 0.5, 0.8, 1.49, 1.5, 2.0, 5.0]
    for r in ratios:
        print(f"  δ/τ={r:<5} → {route(r)}")
    check(all(route(r) in ("color", "geometry") for r in ratios),
          "所有已知 δ/τ 都落到 color 或 geometry 之一（没有缝位被漏掉）")
    check(route(1.49) == "geometry" and route(1.5) == "color",
          "分界两侧严格切换（1.49→几何、1.50→颜色，不留灰带）")

    # 关键不变式：只要适用通道没交证据，10 种组合里不可能出现 pass
    leaked = 0
    for r in (0.5, 2.0):
        for c in (None, "stale", "pass", "fail"):
            for g in (None, "stale", "pass", "fail"):
                if gate(r, c, g) == "pass":
                    applicable = c if route(r) == "color" else g
                    if applicable in (None, "stale", "fail"):
                        leaked += 1
    check(leaked == 0, f"适用通道缺证/过期/失败时，组合里没有任何 pass（漏放 {leaked} 例）")

    print("\n判读：分流的两条死路——缺证据就放行（逃逸口）、换通道过关（顶替）——都被闸门挡死。")
    print("  几何侧要真有一条可执行的判据（拓扑断裂/岛短边/缝走向），否则 wait 会永远等下去，")
    print("  那时该修的是几何判据，不是把颜色判据的阈值调松。")

    if bad:
        print(f"\nFAIL：{len(bad)} 条断言不成立")
        return 1
    print("\nPASS：10 态 + 覆盖 + 不变式，共 13 条断言全过（<0.1s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
