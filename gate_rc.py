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
