# -*- coding: utf-8 -*-
"""limits.py — 门限读取器（L0，唯一实现在 core；infrastructure/registry/limits.py 仅转发）。

为什么单开一层，而不是每处都 `evaluate()`：
    闸门里的用法几乎都是「一个读数 vs 一个限值 → 一句话」，
    真跑完整评分（weight/penalty/pass_score）反而绕。这里只提供三件事：
        limit(name, rule)        取限值（含单位），给需要自己比较的地方
        over(name, rule, value)  越线了吗（按 rule.op 的 max/min 方向）
        state(name, rule, value) 三档（PASS/WARN/FAIL），给会打判词的门

约定：criteria 文件在 criteria/<name>.json；op=max 表示「不得超过」，op=min 表示「不得低于」。
未知 name/rule 一律抛错——门限写错名字必须是硬错，不能静默放行。
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__)))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import os
from pathlib import Path

from core import criteria as C

DIR = Path(os.environ.get("RIGCHECK_CRITERIA_DIR")
           or TOOL_REPO_ROOT / "criteria")
_CACHE: dict = {}


def crit(name: str, path=None) -> C.Criteria:
    # 同 anim_verdict：key 带 mtime+size，避免「改判据再读」拿回旧对象。
    p = str(path or (DIR / (name + ".json")))
    try:
        _st = os.stat(p)
        key = (p, _st.st_mtime_ns, _st.st_size)
    except OSError:
        key = None
    if key is not None and key in _CACHE:
        return _CACHE[key]
    _v = C.load(p)
    if key is not None:
        _CACHE[key] = _v
    return _v


def rule(name: str, rule_id: str, path=None) -> C.Rule:
    try:
        return crit(name, path).rule(rule_id)
    except KeyError:
        raise KeyError("criteria/%s.json 里没有规则 %r（拼错名字会静默放行，所以这里硬错）"
                       % (name, rule_id))


def limit(name: str, rule_id: str, path=None) -> float:
    return rule(name, rule_id, path).terms[0]["limit"]


def over(name: str, rule_id: str, value, path=None, inclusive: bool | None = None) -> bool:
    """按 op 判越线：max → value > limit；min → value < limit。

    inclusive=True 时用 >= / <=（term 里写 `"incl": true` 也是这个效果）——
    旧代码里 `share >= 0.90` 这类含边界的判法必须能如实复现，否则 0.90 整点会翻。
    """
    r = rule(name, rule_id, path)
    term = r.terms[0]
    lim = term["limit"]
    inc = term.get("incl", False) if inclusive is None else inclusive
    if r.op == "max":
        return float(value) >= float(lim) if inc else float(value) > float(lim)
    if r.op == "min":
        return float(value) <= float(lim) if inc else float(value) < float(lim)
    raise ValueError("limits.over 只认 op=max/min，%s 是 %r" % (rule_id, r.op))


def param(name: str, key: str) -> float:
    """判据文件里的标量参数（非规则阈值，如 DENS_P5_MIN 这类系数）。

    与 limit() 分开：limit 是「判词用哪个界」，param 是「算法用哪个系数」，
    混在一起会让"改一个系数"看起来像"改一个判词"。
    """
    ps = crit(name).params
    if key not in ps:
        raise KeyError("%s.params 没有 %r（现有 %s）" % (name, key, ", ".join(sorted(ps))))
    return float(ps[key])


def tol(key: str, name: str = "tolerance") -> float:
    """浮点容差（criteria/tolerance.json 的 params）。不是判词，是量具精度。"""
    return float(crit(name).params[key])


def state(name: str, rule_id: str, value, path=None) -> str:
    return C.state_of(rule(name, rule_id, path), value)
