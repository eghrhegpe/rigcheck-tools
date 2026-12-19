"""退出码语义（唯一事实源）：值 → 标签 → 下游动作。

| rc | 标签 | 下游动作 |
|---|---|---|
| 0 | ok | 放行 |
| 1 | asset_fail | 拒绝（资产不达标） |
| 2 | infra_crash / usage_error | 拒绝；崩溃看日志，用法错误改命令 |
| 97 | infra_crash | 拒绝并单独告警（脚本自身崩溃） |
| 124 | timeout | 拒绝；重跑或调时限 |
| 137/139/−9/−11 | infra_crash | 拒绝并告警（信号杀：OOM/SIGSEGV） |
| 其它非零 | infra_crash | 保守归工具错误 |

rc=2 的二分靠 stderr：有 Traceback / Segmentation fault / Killed / MemoryError /
Fatal Python error → infra_crash，否则 usage_error。

维护约定：新增 rc 或标签时，同步改三处 —— RC_FIXED（可确定的映射）、LEGAL（合法标签集）、
本表。classify/resolve 都从 RC_FIXED/LEGAL 派生，不再有第二份映射。
"""
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

LEGAL = ("ok", "asset_fail", "infra_crash", "usage_error", "timeout", "ok_report_only")

# rc 能直接确定标签的子集（与日志无关）；rc=2 需要日志，故不在此
RC_FIXED = {0: "ok", 1: "asset_fail", 97: "infra_crash", 124: "timeout",
            137: "infra_crash", 139: "infra_crash", -9: "infra_crash", -11: "infra_crash"}

CRASH_MARKS = ("Traceback (most recent call last)", "Segmentation fault",
               "Killed", "MemoryError", "Fatal Python error")


def classify(rc, log=""):
    log = log or ""
    if rc in RC_FIXED:
        return RC_FIXED[rc]
    if rc == 2:
        return "infra_crash" if any(m in log for m in CRASH_MARKS) else "usage_error"
    return "infra_crash"          # 未知非零 → 保守归工具错误


def resolve(manifest, rc, log=""):
    """manifest 优先读 rc_class 字段；非法值报错；可判 rc 上与字段交叉校验。

    字段缺失 → 回退 classify(rc, log)。回退必须带日志：rc=2 的二分靠 stderr。
    """
    v = (manifest or {}).get("rc_class")
    if v is None:
        return classify(rc, log)
    if v not in LEGAL:
        raise ValueError("未知 rc_class %r（合法值：%s）" % (v, ", ".join(LEGAL)))
    if v != "ok_report_only":      # report-only 允许 rc=0 但判词 FAIL
        want = RC_FIXED.get(rc)
        if want and v != want:
            raise ValueError("rc_class=%r 与 rc=%d 矛盾（应为 %r）" % (v, rc, want))
    return v


def label(rc, log=""):
    return {"ok": "OK", "asset_fail": "FAIL", "infra_crash": "CRASH",
            "usage_error": "USAGE", "timeout": "TIMEOUT"}[classify(rc, log)]

# ── 门禁工具（人读的那层）：0 合格 / 1 有违规 / 2 没判成 ─────────────────────────
# 与上面的 rc→标签 是**同一套语义**（1=asset_fail 拒绝、2=usage/infra 没判成），
# 只是门禁工具不产生 97/124 这些进程级码，所以不做日志二分。
GATE_OK = 0
GATE_VIOLATION = 1          # = asset_fail：判过了，有违规 → 去改被检查的代码
GATE_REFUSED = 2            # = usage_error/infra_crash：没判成 → 去修检查器/补依赖


class CheckUnavailable(RuntimeError):
    """判据缺前置（没装 bpy、台账 import 不进来、文件读不了）：据此拒判，不是"有违规"。"""


def refuse(msg):
    """打印「没判成」并给 rc=2。门禁工具里所有"我没法判"都走这里。"""
    print(f"× 判据无法执行（rc=2 —— 这是「没判」，不是「有违规」）：{msg}")
    return GATE_REFUSED


def run_guarded(fn, *args, **kwargs):
    """门禁工具的唯一出口：正常跑完原样返回；拒判与意外异常一律 2。

    为什么需要它：`except Exception: return 1` 这种写法会把"检查器崩了"记成"有违规"，
    人去改的正是被检查的代码（toollint 的 `run_fast` 3 元组解包崩过一次就是这样）。
    """
    import traceback
    try:
        rc = fn(*args, **kwargs)
    except CheckUnavailable as e:
        return refuse(str(e))
    except SystemExit as e:
        code = e.code
        if isinstance(code, str):
            return refuse(f"内部 SystemExit(字符串)={code!r}（退出码退成 1，会被读成有违规）")
        return GATE_OK if not code else (GATE_REFUSED if code >= 2 else GATE_VIOLATION)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        return refuse(f"内部异常 {type(e).__name__}: {e}")
    return GATE_OK if not rc else (GATE_REFUSED if rc >= 2 else rc)
