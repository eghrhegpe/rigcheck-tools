"""bind="na"（静态展示件）的判词口径（2026-12-06）。

背景：百万面静态件（雕像/道具/展示模型）走 deliver 链时，check_bind 只会给
no-weights，旧口径直接 BLOCKED——把人堵在「必须绑」这条错路上。na 的语义是
「本件不打算绑定」，不是「绑定算过」：结构闸门照判，绑定/形变/动作三条不参与。

跑法：python3 _rigcheck/test_bind_na.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from tools.asset import manifest  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

CASES = 0


def eq(got, want, label):
    global CASES
    CASES += 1
    if got != want:
        raise AssertionError(f"{label}: got={got!r} want={want!r}")


def verdict(bind_val, rec=None, probe=None, anim=None, checks=None, kept_deform=None, kept_anim=None, kept_gate=None):
    return manifest._verdict(rec, bind_val, probe, anim, checks or {},
                             kept_deform or {}, kept_anim or {}, kept_gate)


def test_na_passes_gate_only():
    st, why = verdict("na", rec={"verdict": "PASS"})
    eq(st, "PASS", "na + 结构 PASS → PASS")
    eq(any("静态件" in w for w in why), True, "na 要留下「不适用」的判词")


def test_na_still_blocked_by_gate():
    st, _ = verdict("na", rec={"verdict": "FAIL"})
    eq(st, "BLOCKED", "na 不豁免结构闸门")


def test_na_ignores_deform_and_anim():
    st, _ = verdict("na", rec={"verdict": "PASS"}, probe={"failed_poses": 3})
    eq(st, "PASS", "na 不吃形变读数")
    st, _ = verdict("na", rec={"verdict": "PASS"},
                    anim={"gate_mm": 5.0},
                    checks={"anim_probe": {"by_action": {"walk": {"max_mm": 9.0}}}})
    eq(st, "PASS", "na 不吃动作读数")


def test_na_ignores_stale_kept_readings():
    st, _ = verdict("na", rec={"verdict": "PASS"},
                    kept_deform={"failed_poses": 4},
                    kept_anim={"by_action": {"walk": {"max_mm": 9.0}}}, kept_gate=5.0)
    eq(st, "PASS", "na 不吃上一轮残留读数")


def test_no_weights_still_blocked():
    st, why = verdict("no-weights", rec={"verdict": "PASS"})
    eq(st, "BLOCKED", "无权重仍 BLOCKED（na 只给显式声明用）")
    eq("静态件（bind=na）" in " ".join(why), False, "非 na 不得出现 na 判词")


def test_ok_unchanged():
    st, why = verdict("ok", rec={"verdict": "PASS"})
    eq(st, "PASS", "ok 口径未变")
    eq(why, [], "ok 无判词")


def main():
    ensure_utf8_stdio()   # 文案里有 →，直跑件要兜底编码（docs/143 修复 #6）
    test_na_passes_gate_only()
    test_na_still_blocked_by_gate()
    test_na_ignores_deform_and_anim()
    test_na_ignores_stale_kept_readings()
    test_no_weights_still_blocked()
    test_ok_unchanged()
    return 0


if __name__ == "__main__":
    rc = emit_rc(main())                # 失败靠 AssertionError 抛，这里把成功明确成 0
    if rc == 0:
        print(f"PASS {CASES} 项")
    raise SystemExit(rc)
