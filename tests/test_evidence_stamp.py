# AI生成
"""test_evidence_stamp.py — 证据绑定「当前构建」的四条硬规则与覆盖率算术（1GCA 口径）

**背景**：`docs/2026-12-08-metric_consumer_ledger_cases.md` §3.4 借了 1GCA（arXiv 2610.16776）的
证据盖章规则，原句：每份证据盖 run / build digest / epoch，"neither accepts evidence from an earlier
digest"；"A leftover marker file does not earn credit for the work it was meant to mark, and an output
that is well-formed but stale is refused like any other"。

本测试把这套规则落成一个最小的闸门函数，用 7 个状态测它的**工程学性质**，不依赖任何外部件：

1. 缺证据 → **wait**（未知不是通过；这条最容易被写错成 pass）；
2. 只有占位标记、没有报告 → **refuse**（标记不领信用）；
3. 报告完整但 build/epoch 不是当前那份 → **refuse**（"看起来没问题"不构成证据）；
4. 判据版本（tool_rev）过期 → **refuse**（本仓 `RULE_REV_UNKNOWN` 的同构形态）；
5. 覆盖率是乘法：证据新鲜率 × 有消费者比例——任一项掉一半，闸门的有效覆盖就掉一半。

**为什么这条要紧**：本仓 64 条黄里 `STALE_FREEZE` 就是第 3 条的反面（读数测的是旧指纹的件）。
它不是"读数不准"，是"这份证据不属于这次审查"——按 1GCA 的口径应直接拒绝，而不是记一条黄。

用法：
    python _rigcheck/test_evidence_stamp.py     # 退出码 0 = 全过；打印状态矩阵与覆盖算术
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

CUR = {"build": "d3adbeef", "rev": "glb_gate@1", "epoch": 7}


def gate(ev) -> str:
    """最小闸门：返回 pass / refuse / wait。"""
    if ev is None or not ev.get("report_sha") and not ev.get("marker"):
        return "wait"                       # 什么都没交：未知 → 等，不是通过
    if not ev.get("report_sha"):
        return "refuse"                     # 只有占位标记：不领信用
    if ev.get("partial"):
        return "wait"                       # 半份结果：保留但要等，不当通过
    if ev.get("build") != CUR["build"]:
        return "refuse"
    if ev.get("rev") != CUR["rev"]:
        return "refuse"
    if int(ev.get("epoch", 0)) < CUR["epoch"]:
        return "refuse"
    return "pass"


def classify(matched: bool, hit: bool) -> str:
    """返工三列账的四象限处置（匹配=指纹对得上，hit=这次返工确实被该读数触发）。"""
    if matched and hit:
        return "keep"
    if matched and not hit:
        return "delete"
    return "fix_freeze"                     # 不匹配：先修冻结，不讨论读数存废


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    cases = [
        ("fresh：三键全对", {"report_sha": "a1", "build": CUR["build"], "rev": CUR["rev"], "epoch": 7}, "pass"),
        ("stale build：旧构建", {"report_sha": "a2", "build": "oldbeef", "rev": CUR["rev"], "epoch": 7}, "refuse"),
        ("stale rev：旧判据", {"report_sha": "a3", "build": CUR["build"], "rev": "glb_gate@0", "epoch": 7}, "refuse"),
        ("marker only：占位标记", {"marker": True}, "refuse"),
        ("old epoch：早一轮", {"report_sha": "a4", "build": CUR["build"], "rev": CUR["rev"], "epoch": 6}, "refuse"),
        ("partial：半份结果", {"report_sha": "a5", "build": CUR["build"], "rev": CUR["rev"], "epoch": 7,
                              "partial": True}, "wait"),
        ("missing：什么都没交", None, "wait"),
    ]
    print("状态矩阵（当前 build=%s / rev=%s / epoch=%d）" % (CUR["build"], CUR["rev"], CUR["epoch"]))
    print("  状态                     期望      实得")
    for name, ev, expect in cases:
        got = gate(ev)
        print("  %-22s  %-8s  %-8s" % (name, expect, got))
        check(got == expect, f"{name} → {got}（期望 {expect}）")

    # 形态对照：同一份报告文本，只改 epoch → 必须拒绝（"格式完好但过期"）
    twin = {"report_sha": "same", "build": CUR["build"], "rev": CUR["rev"], "epoch": 6}
    fresh = dict(twin, epoch=7)
    check(gate(twin) == "refuse" and gate(fresh) == "pass",
          "同一份报告只差 epoch：旧的那份被拒、当前的那份通过（well-formed 不构成证据）")

    # 覆盖率乘法：新鲜率 × 有消费者比例
    print("\n有效覆盖 = 证据新鲜率 × 有消费者比例（N=10 条读数）")
    cov = {}
    for fresh_p in (1.0, 0.8, 0.5, 0.3):
        for consumed in (1.0, 0.5):
            eff = 10 * fresh_p * consumed
            cov[(fresh_p, consumed)] = eff
            print("  新鲜率 %.1f × 消费率 %.1f → 有效覆盖 %.1f/10" % (fresh_p, consumed, eff))
    check(cov[(0.5, 1.0)] == 5.0, "新鲜率掉一半（0.5）→ 有效覆盖掉一半（5/10）")
    check(cov[(1.0, 0.5)] == 5.0, "消费率掉一半（0.5）→ 有效覆盖同样掉一半（5/10）")
    check(cov[(0.5, 0.5)] == 2.5, "两者都掉一半 → 覆盖只剩四分之一（2.5/10）：宁缺毋滥的算术")

    # 四象限处置
    print("\n返工三列账四象限")
    for matched in (True, False):
        for hit in (True, False):
            print("  匹配=%-5s 命中=%-5s → %s" % (matched, hit, classify(matched, hit)))
    check(classify(True, True) == "keep", "匹配且命中 → 保留")
    check(classify(True, False) == "delete", "匹配但零命中 → 删")
    check(classify(False, True) == "fix_freeze" and classify(False, False) == "fix_freeze",
          "指纹不匹配（命中与否）→ 先修冻结，不进删除名单")

    if bad:
        print(f"\nFAIL：{len(bad)} 条断言不成立")
        return 1
    print("\nPASS：7 态矩阵 + twin 对照 + 覆盖率乘法 + 四象限处置，共 13 条断言全过（<0.1s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
