# -*- coding: utf-8 -*-
"""判决的唯一词表与唯一出口。

**词表不新造**：六档沿用 `verdict_map.VERDICTS`（docs/1157，报告层早就定了）：
    pass / conditional pass / untested / na / fail / input_error
本模块是**发射侧**：工具怎么把结论说出来、用哪个退出码。词表本身在这里定义，
`verdict_map` 从这里 import —— 之前两份字面量各写一遍，改一处漏一处。

**迁移纪律（B4，小步）**：老工具的输出文本一律不动，只在**末行补** `RESULT {json}`；
退出码按 `RC` 走，与 `gate_rc` 的 rc→标签映射对齐（0=ok 放行 / 1=asset_fail 拒绝 / 2=未测·输入错）。
这样新消费者只读末行，老消费者（grep `VERDICT`、看 rc）行为不变。

为什么 `untested` 和 `input_error` 都是 2：两者对下游的动作相同（"这数不能用，去补条件/修输入"），
区分靠 `verdict` 字段而不是 rc——把 2 再拆成 3、4 会让所有老 `if rc == 2` 分支失效。
"""
from __future__ import annotations

import json
import sys as _sys

VERDICTS = ("pass", "conditional pass", "untested", "na", "fail", "input_error")

# 判决 → 退出码。与 gate_rc.RC_FIXED 交叉校验（probe_verdict_equiv.py）
RC = {
    "pass": 0,
    "conditional pass": 0,
    "na": 0,             # 判据不适用：没测但没有问题，不能算失败
    "untested": 2,
    "input_error": 2,
    "fail": 1,
}

RESULT_PREFIX = "RESULT "


def rc_of(verdict):
    """判决 → 退出码；未知判决直接报错，不静默给 0。"""
    try:
        return RC[verdict]
    except KeyError:
        raise ValueError("未知 verdict %r（合法值：%s）" % (verdict, ", ".join(VERDICTS)))


def line(verdict, **fields):
    """`RESULT {json}` 一行（不打印）。字段里 `verdict` / `rc` 由本函数填，传了会覆盖报错。"""
    clash = {"verdict", "rc"} & set(fields)
    if clash:
        raise ValueError("字段 %s 由 emit 填，别再传" % ", ".join(sorted(clash)))
    payload = {"verdict": verdict, "rc": rc_of(verdict)}
    payload.update(fields)
    return RESULT_PREFIX + json.dumps(payload, ensure_ascii=False, sort_keys=False)


def emit(verdict, stream=None, **fields):
    """打印 `RESULT {json}` 并返回退出码（调用方 `raise SystemExit(emit(...))`）。

    必须是**末行**：前面可以有任意人读文本，这条是机器读的。
    """
    (stream or _sys.stdout).write(line(verdict, **fields) + "\n")
    return rc_of(verdict)


def parse(text):
    """从输出里读回判决：取最后一条 `RESULT ` 行；没有则 None（老工具只印 VERDICT）。"""
    for raw in reversed((text or "").splitlines()):
        s = raw.strip()
        if s.startswith(RESULT_PREFIX):
            try:
                return json.loads(s[len(RESULT_PREFIX):]).get("verdict")
            except ValueError:
                return None
    return None


def verdict_of_rc(rc):
    """退出码 → 六档。`None` 按 Python 语义等价 0（`sys.exit(None)` 就是 0）。

    非 0/1/2 的数字（97/124/137…）→ `input_error`：那是工具自己崩了或被信号杀，
    既不是"资产不达标"也不是"条件缺"，归"输入/工具本身无效"最保守。
    """
    if rc is None:
        return "pass"
    if isinstance(rc, bool):
        return "pass" if not rc else "fail"
    if not isinstance(rc, int):
        return "input_error"
    return {0: "pass", 1: "fail", 2: "untested"}.get(rc, "input_error")


def emit_rc(rc, stream=None, **fields):
    """按**退出码**出 `RESULT {json}` 并原样返回该码。

    给"不想动老逻辑"的脚本用：原语句 `sys.exit(X)` 换成 `raise SystemExit(emit_rc(X))`，
    X 求值不变、rc 不变、人读文本不变，只是多一行机器读的结论。
    与 `emit()` 的分工：`emit` 由结论定 rc（严格），`emit_rc` 由 rc 定结论（保真）。
    """
    v = verdict_of_rc(rc)
    payload = {"verdict": v, "rc": 0 if rc is None else rc}
    payload.update(fields)
    (stream or _sys.stdout).write(RESULT_PREFIX + json.dumps(payload, ensure_ascii=False) + "\n")
    return payload["rc"]
