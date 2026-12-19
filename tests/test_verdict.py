# -*- coding: utf-8 -*-
"""test_verdict.py — 首屏判定（status_scan._verdict / _deform_summary）钉住。

背景（docs/1005 §一、本轮锐评）：交付件 `status` 只有 PASS / PASS_WITH_LIMITS 两档，
8/8 交付件都是 PASS_WITH_LIMITS，而形变闸门实测 32%~76% 单骨姿态超线——`PASS` 前缀
把「缺陷已登记」读成了「通过」。本测试钉住两件事：

1. `_deform_summary` 只从 checks.deform_probe 取数，算 fail_ratio，缺读数返回 None；
2. `_verdict` 的判定**不允许裸 PASS**：未交付 → NOT_DELIVERED，S1~S3 → S3_*，
   交付且形变超线 → DEFORM_FAIL_KNOWN，交付且形变有读数全绿 → PASS，
   交付但形变没测 → PASS_NO_DEFORM。

风格照 test_status_class.py：FAILS 列表 + check() + main() 守卫。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from infrastructure.registry.status_scan import _deform_summary, _verdict  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def ledger(status="PASS_WITH_LIMITS", poses=438, failed=268, gate=9.11, peak=95.35):
    return {
        "status": status,
        "checks": {"deform_probe": {
            "poses_run": poses, "failed_poses": failed,
            "gate_mm": gate, "peak_mm": peak, "over_total": 53281,
        }},
        "files": {},
    }


def rec(status=None, data=None, pointer=5, cls=None, split=None):
    return {"status": status, "pointer": pointer, "status_class": cls, "split": split}


def main():
    # ── 1. 形变摘要 ──
    d = _deform_summary(ledger())
    check("summary-ratio", round(d["fail_ratio"], 4), 0.6119)
    check("summary-failed", d["failed_poses"], 268)
    check("summary-gate", d["gate_mm"], 9.11)
    check("summary-verdict", d["verdict"], "DEFORM_FAIL_KNOWN")
    check("summary-clean", _deform_summary(ledger(failed=0))["verdict"], "DEFORM_CLEAN")
    check("summary-nodata", _deform_summary(None), None)
    check("summary-noprobe", _deform_summary({"checks": {}}), None)

    # ── 2. 未交付：不许 PASS ──
    check("no-ledger", _verdict(rec(None, None, 1, "NOT_EVALUATED"), None), "NOT_DELIVERED")

    # ── 3. S1~S3：S3 白模闸的 PASS 不能冒充资产 PASS ──
    check("s3-pass", _verdict(rec("PASS", ledger("PASS"), 1, "RIGGED_INTERMEDIATE"),
                              ledger("PASS")), "S3_PASS")
    check("s3-limits", _verdict(rec("PASS_WITH_LIMITS", ledger("PASS"), 1, "RIGGED_INTERMEDIATE"),
                                ledger("PASS")), "S3_PASS_WITH_LIMITS")

    # ── 4. 交付件：形变超线 → 可读失败态 ──
    check("delivered-fail", _verdict(rec("PASS_WITH_LIMITS", ledger(), 5, "VALIDATED_WITH_LIMITS"),
                                     ledger()), "DEFORM_FAIL_KNOWN")
    check("delivered-fail-vrm", _verdict(rec("PASS_WITH_LIMITS", ledger(), 4, "ENGINE_READY"),
                                         ledger()), "DEFORM_FAIL_KNOWN")

    # ── 5. 交付件：形变全绿 / 没测 ──
    ok_split = ledger(failed=0)
    ok_split["split"] = {"verdict": "SPLIT_OK", "parts": 5, "materials": 3,
                         "max_shell_share": 0.2, "named_parts": 4}
    check("delivered-clean", _verdict(rec("PASS", ok_split, 5, "VALIDATED_WITH_LIMITS",
                                          split=ok_split["split"]), ok_split), "PASS")
    check("delivered-no-split", _verdict(rec("PASS", ledger(failed=0), 5, "VALIDATED_WITH_LIMITS"),
                                         ledger(failed=0)), "SPLIT_UNKNOWN")
    check("delivered-unmeasured", _verdict(rec("PASS", {"checks": {}}, 5, "VALIDATED_WITH_LIMITS"),
                                           {"checks": {}}), "PASS_NO_DEFORM")

    # ── 5b. 阶段指针缺失：不许冒充「已交付但没测」 ──
    check("no-pointer", _verdict(rec("PASS", {"checks": {}}, None, "NOT_EVALUATED"),
                                 {"checks": {}}), "STAGE_UNKNOWN")
    check("no-pointer-with-bad-deform",
          _verdict(rec("PASS_WITH_LIMITS", ledger(), None, "NOT_EVALUATED"), ledger()),
          "DEFORM_FAIL_KNOWN")
    check("no-pointer-limit-status",
          _verdict(rec("PASS_WITH_LIMITS", {"checks": {}}, None, "NOT_EVALUATED"),
                   {"checks": {}}), "STAGE_UNKNOWN")

    # ── 6. BLOCKED 优先 ──
    check("blocked", _verdict(rec("BLOCKED", ledger(), 5, "QUALITY_BLOCKED"), ledger()), "BLOCKED")

    if FAILS:
        print("FAIL")
        for f in FAILS:
            print("  -", f)
        return 1
    print(f"PASS（{12} 项：摘要 6 + 未交付/S3/交付失败/全绿/未测/BLOCKED）")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
