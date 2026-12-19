# -*- coding: utf-8 -*-
"""test_status_class.py — R33-F3 五态派生钉住（status_scan._status_class）。

判据全文见 docs/737 §三。五分支全部用合成 rec 钉住，防止后人改判据时
悄悄改语义（ENGINE_READY 的区分信号 = files.vrm 在盘，不是指针阶段；
VALIDATED_WITH_LIMITS / RIGGED_INTERMEDIATE 用指针 <S4 / >=S4 区分）。

R38-F65：断言收进 main() + `__main__` 守卫——原先模块顶层直接 `sys.exit(1)`，
任何 `import test_status_class`（如 `python -m unittest` 发现式收集）都会当场杀进程。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from infrastructure.registry.status_scan import _status_class   # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def rec(status, files=None, pointer=None):
    r = {"status": status, "files": files or {}, "pointer": pointer}
    return r


def files_with_vrm():
    return {"vrm": {"raw": "lian_tri_atlas_vrm.glb", "exists": True, "sha": "x"}}


def main():
    # ── NOT_EVALUATED：没 asset.json（data=None）或没 status ──
    check("no-data", _status_class(rec("PASS_WITH_LIMITS"), None), "NOT_EVALUATED")
    check("no-status", _status_class(rec(None), {}), "NOT_EVALUATED")

    # ── QUALITY_BLOCKED：闸门/绑定硬伤 ──
    check("blocked", _status_class(rec("BLOCKED"), {}), "QUALITY_BLOCKED")

    # ── ENGINE_READY：PASS_WITH_LIMITS + files.vrm 在盘（莲样板形态）──
    check("vrm-ready", _status_class(rec("PASS_WITH_LIMITS", files_with_vrm(), 4),
                                     files_with_vrm()), "ENGINE_READY")
    # vrm 槽存在但 raw 为空 = 没真件，不算就绪
    check("vrm-empty", _status_class(rec("PASS_WITH_LIMITS", {"vrm": {"raw": "", "exists": True}}, 4),
                                     {"vrm": {"raw": "", "exists": True}}), "VALIDATED_WITH_LIMITS")

    # ── VALIDATED_WITH_LIMITS：PASS_WITH_LIMITS + 无 vrm + 交付指针 >=S4 ──
    check("validated", _status_class(rec("PASS_WITH_LIMITS", {}, 4), {}), "VALIDATED_WITH_LIMITS")
    check("validated-p5", _status_class(rec("PASS_WITH_LIMITS", {}, 5), {}), "VALIDATED_WITH_LIMITS")

    # ── RIGGED_INTERMEDIATE：PASS_WITH_LIMITS + 无 vrm + 指针 <S4 ──
    check("rigged-inter", _status_class(rec("PASS_WITH_LIMITS", {}, 3), {}), "RIGGED_INTERMEDIATE")
    check("rigged-inter-noptr", _status_class(rec("PASS_WITH_LIMITS", {}, None), {}), "RIGGED_INTERMEDIATE")

    # ── PASS 原样透出 ──
    check("pass", _status_class(rec("PASS", {}, 4), {}), "PASS")

    # ── 判据顺序：vrm 优先于指针（莲 pointer=4 仍落 ENGINE_READY，钉住这个次序）──
    check("vrm-beats-pointer",
          _status_class(rec("PASS_WITH_LIMITS", files_with_vrm(), 4), files_with_vrm()),
          "ENGINE_READY")

    if FAILS:
        print("FAIL")
        for f in FAILS:
            print("  -", f)
        return 1
    print(f"PASS（{12} 项：五态分支 + vrm 空件 + 判据次序钉住）")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
