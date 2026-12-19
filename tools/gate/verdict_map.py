# -*- coding: utf-8 -*-
"""tools/gate/verdict_map.py — 把各工具的散装判词归一成六档 QA 结论（docs/1157）

六档是唯一对外词表：
    pass / conditional pass / untested / na / fail / input_error

设计边界：
  - **只做映射，不改 rc**。各工具现有的退出码契约不动；本模块给聚合层/报告层
    一个稳定的 `qa_verdict` 字段，避免同一个 `PASS` 在不同层级表示不同范围。
  - **输入不足不是 pass**：缺视图、空前景、缺文件 → `untested` 或 `input_error`。
  - **判据不适用不是缺检**：只在工具明确给出 `na` / `SKIP` 且原因是“不适用”时用 `na`。
  - `input_error` 只给“输入/工具本身无效”：坏文件、空前景、崩溃、超时、用法错。
  - scope 校验是硬校验：`validate_scope()` 缺字段直接 `ValueError`，不静默放行。

用法：
    from tools.gate.verdict_map import normalize, make_conclusion, validate_scope

    qa = normalize("view_selfcheck", report, rc=rc, text=stdout)
    conclusion = make_conclusion("view_selfcheck", report, rc=rc, text=stdout,
                                 scope={"asset":"B1", "views_sha256":"…", "date":"2026-12-08"},
                                 next_level="L2 语义复核")
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import datetime
import os
import re
from typing import Any, Mapping, Sequence

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
# 六档词表只有一份定义：core/verdict.py（发射侧）。这里 re-export，保持老 import 面不变。
from core.verdict import VERDICTS  # noqa: E402
from paths_hash import sha256_file  # noqa: E402

# 来源别名：工具名 / 报告名 / 简写都收在这里，避免调用方各写一套。
_ALIASES = {
    "contract": "contract",
    "asset_contract": "contract",
    "asset-contract": "contract",
    "view": "view",
    "view_selfcheck": "view",
    "selfcheck": "view",
    "gate": "gate",
    "gate_rc": "gate",
    "suite": "suite",
    "postbind_suite": "suite",
    "w0": "w0",
    "w0_final": "w0",
    "b1": "b1",
    "t3": "b1",
}

# 各来源的 scope 必填项。没有对应读数的来源不强行要求，避免为了“填表”造假。
SCOPE_REQUIRED = {
    "contract": ("asset", "asset_sha256", "date"),
    "view": ("asset", "views_sha256", "date"),
    "gate": ("asset", "asset_sha256", "date"),
    "suite": ("asset", "asset_sha256", "date"),
    "w0": ("asset", "texture_sha256", "date"),
    "b1": ("asset", "geometry_sha256", "texture_sha256", "date"),
}


def _s(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _u(value: Any) -> str:
    return _s(value).upper()


def _missing(scope: Mapping[str, Any] | None, keys: Sequence[str]) -> list[str]:
    if not isinstance(scope, Mapping):
        return list(keys)
    return [k for k in keys if not _s(scope.get(k))]


def validate_scope(scope: Mapping[str, Any] | None, source: str = "",
                   keys: Sequence[str] | None = None) -> dict:
    """硬校验 scope；缺字段直接 ValueError（不是 warning）。

    `keys` 显式给定时按它查；否则按来源的 SCOPE_REQUIRED 查。
    未知来源至少要求 asset + date，避免“无 scope 的 pass”流出去。
    """
    src = _source(source)
    required = tuple(keys) if keys else SCOPE_REQUIRED.get(src, ("asset", "date"))
    missing = _missing(scope, required)
    if missing:
        raise ValueError("scope 缺字段 %s（来源 %s；必填 %s）"
                         % (", ".join(missing), src or "?", ", ".join(required)))
    return dict(scope or {})


def _source(source: str) -> str:
    s = _s(source).lower().replace(" ", "_")
    return _ALIASES.get(s, s)


def from_contract(doc: Mapping[str, Any] | None) -> str:
    """asset_contract.py 的 JSON：blocking/warning/report_only。"""
    if not isinstance(doc, Mapping) or not ({"blocking", "warning"} & set(doc)):
        return "input_error"
    blocking = list(doc.get("blocking") or [])
    warning = list(doc.get("warning") or [])
    report_only = bool(doc.get("report_only"))
    if blocking and not report_only:
        return "fail"
    # report-only 的 blocking 是“已记录但不阻断”，属有条件可用。
    if blocking or warning:
        return "conditional pass"
    return "pass"


def from_view(doc: Mapping[str, Any] | None, rc: int = 0, text: str = "") -> str:
    """view_selfcheck.py 的 JSON：verdict / n_fail / n_untested / error。"""
    if "INPUT_ERROR" in _u(text):
        return "input_error"
    if not isinstance(doc, Mapping):
        return "input_error"
    if doc.get("error"):
        return "input_error"
    v = _u(doc.get("verdict"))
    if v == "FAIL" or int(doc.get("n_fail") or 0) > 0:
        return "fail"
    if v == "UNTESTED" or int(doc.get("n_untested") or 0) > 0:
        return "untested"
    if v == "PASS":
        return "pass"
    # 没有 verdict 的旧/坏报告：只能按 rc 保守归档，不能当 pass。
    if rc == 1:
        return "fail"
    if rc == 2:
        return "untested"
    return "input_error"


def from_gate(rc: int, text: str = "") -> str:
    """gate_rc / postbind_suite 的退出码与文本。rc=2 的二分靠文本。"""
    u = _u(text)
    if "UNTESTED" in u:
        return "untested"
    if "INPUT_ERROR" in u:
        return "input_error"
    if rc == 0:
        return "pass"
    if rc == 1 or rc == 3:
        return "fail"
    # 2/97/124/137/139/-9/-11/未知非零：工具或输入无效，不冒充资产失败。
    return "input_error"


def from_suite(doc: Mapping[str, Any] | None) -> str:
    """postbind_suite.py 的 suite.json：stages[].verdict / level。"""
    if not isinstance(doc, Mapping) or not isinstance(doc.get("stages"), list):
        return "input_error"
    stages = doc.get("stages") or []
    if not stages:
        return "input_error"
    for s in stages:
        if not isinstance(s, Mapping):
            return "input_error"
        v = _u(s.get("verdict"))
        if v in ("CRASH", "USAGE", "TIMEOUT", "INPUT_ERROR"):
            return "input_error"
        if s.get("level") == "critical" and v not in ("OK", "PASS", ""):
            return "fail"
        if v in ("UNTESTED", "??"):
            return "untested"
        if v in ("SKIP", "NA", "N/A"):
            # Suite 的 SKIP 多为“单件无件距”这类不适用；没有原因时保守记未测。
            return "na" if "不适用" in _s(s.get("reason")) else "untested"
    for s in stages:
        if s.get("level") != "critical" and _u(s.get("verdict")) not in ("OK", "PASS", ""):
            return "conditional pass"
    return "pass"


def from_w0(doc: Mapping[str, Any] | None) -> str:
    """W0 三态：Pass / Fail-Check1 / Fail-Check2。"""
    if not isinstance(doc, Mapping):
        return "input_error"
    v = _u(doc.get("verdict"))
    if "W0-PASS" in v:
        return "pass"
    if "CHECK2" in v or "CHECK_2" in v:
        return "fail"
    if "CHECK1" in v or "CHECK_1" in v:
        # Check1 是 mip 可见性边界；Check2 仍可作为后续路径，归有条件可用。
        return "conditional pass"
    if "UNTESTED" in v:
        return "untested"
    if "NA" in v:
        return "na"
    return "input_error"


def normalize(source: str, doc: Mapping[str, Any] | None = None,
              rc: int = 0, text: str = "") -> str:
    """统一入口；未知来源返回 input_error，绝不默认 pass。"""
    src = _source(source)
    if src == "contract":
        return from_contract(doc)
    if src == "view":
        return from_view(doc, rc=rc, text=text)
    if src in ("gate", "suite"):
        return from_gate(rc, text) if src == "gate" else from_suite(doc)
    if src == "w0":
        return from_w0(doc)
    if src == "b1":
        return from_w0(doc)  # B1 报告沿用 W0 三态词；具体来源由 scope 区分
    return "input_error"


def file_scope(path: str, date: str | None = None, sha256: str | None = None) -> dict:
    """Reporter 的最小 scope：asset 名 + 文件 sha256 + 日期。

    `sha256` 已算过时直接传入，避免大 blend 重复读一遍。
    """
    return {
        "asset": os.path.basename(path),
        "asset_sha256": sha256 or sha256_file(path),
        "date": date or datetime.date.today().isoformat(),
    }


# 旧词表（bind_contract / 各 gate 的历史出口）到新六档的映射：不映射的话
# `FAIL_NO_BIND` 这类值会直接 ValueError 打断整条 bind_flow（2026-12-10 实测）。
_LEGACY_VERDICT = {
    "PASS": "pass",
    "OK": "pass",
    "WARN": "conditional pass",
    "OBSERVE": "conditional pass",
    "SKIP": "na",
    "FAIL": "fail",
    "FAIL_NO_BIND": "fail",
    "FAIL_CONTRACT": "fail",
    "FAIL_XTALK": "fail",
    "FAIL_STRETCH": "fail",
    "FAIL_WEIGHT_SUM": "fail",
    "INPUT_ERROR": "input_error",
    # bind_contract / bind_priority 的判词（2026-12-19）：影子日志拿到它们不许抛 ValueError
    "UNTESTED": "untested",                  # 零样本探针
    "PASS_WITH_LIMITS": "conditional pass",  # 部分探针缺失/零样本
    "SKIP_NO_DEFORM": "na",                  # 摆骨不动任何形变骨 → 该探针不适用
    "SKIP_NO_BONE": "na",                    # 骨架没这根骨 → 该探针不适用
    "PRIORITY_OK": "pass",
    "PRIORITY_NEEDS_SPLIT": "conditional pass",
    "PRIORITY_BLOCKED": "fail",
    "PRIORITY_FAIL": "fail",
    "PRIORITY_UNTESTED": "untested",
}


def canonical_verdict(verdict: str) -> str:
    """旧词/大小写/空格差异一律折到六档；未知值原样返回（由调用方报错）。"""
    if not isinstance(verdict, str):
        return verdict
    v = verdict.strip()
    if v in VERDICTS:
        return v
    if v.lower() in VERDICTS:          # 大小写差异（UNTESTED → untested）
        return v.lower()
    return _LEGACY_VERDICT.get(v) or _LEGACY_VERDICT.get(v.upper()) or v


def projected_rc(verdict: str, old_rc: int = 0) -> int:
    """影子模式：如果启用新策略，这条结论对应的 rc 应该是多少。

    - untested / na / pass / conditional pass -> 0（合法跳过或可用）
    - fail -> 1（资产不达标）
    - input_error -> 2（输入/工具无效，必须中止）
    这是**预测值**，调用方在阶段一只打印、不返回它。
    """
    verdict = canonical_verdict(verdict)
    if verdict not in VERDICTS:
        raise ValueError("未知 verdict %r（合法：%s）" % (verdict, ", ".join(VERDICTS)))
    if verdict in ("pass", "conditional pass", "untested", "na"):
        return 0
    if verdict == "fail":
        return 1
    return 2


def shadow_line(source: str, old_rc: int, verdict: str) -> str:
    """阶段一的影子日志：只打印，不改变调用方返回的 rc。"""
    verdict = canonical_verdict(verdict)
    new_rc = projected_rc(verdict, old_rc)
    strict = "严格开关=开" if strict_verdict_enabled() else "严格开关=关（影子）"
    return ("[影子拦截] %s old_rc=%d qa=%s → 新策略 rc=%d（%s）"
            % (source, old_rc, verdict, new_rc, strict))


def strict_verdict_enabled() -> bool:
    """阶段二的环境变量开关；默认关，保证现在只跑影子日志。"""
    return os.environ.get("RIGCHECK_STRICT_VERDICT", "0").strip() == "1"


_HEX8 = re.compile(r"^[0-9a-fA-F]{8,128}$")


def scope_issues(scope: Mapping[str, Any] | None, source: str = "",
                 keys: Sequence[str] | None = None) -> list[dict]:
    """过渡期分级告警（不阻断）：

    - 缺字段 -> WARN_MISSING_SCOPE（保留原结论，先补数据）
    - 字段非空但格式不像 hash -> ERROR_INVALID_SCOPE（这才是真错）
    等各工具的 sha256 产出点统一、并跑完缓冲期后，调用方再把 WARN 升成硬拦。
    """
    src = _source(source)
    required = tuple(keys) if keys else SCOPE_REQUIRED.get(src, ("asset", "date"))
    out = []
    if not isinstance(scope, Mapping):
        return [{"level": "WARN_MISSING_SCOPE", "key": k, "value": None, "reason": "no scope"}
                for k in required]
    for k in required:
        v = _s(scope.get(k))
        if not v:
            out.append({"level": "WARN_MISSING_SCOPE", "key": k, "value": v,
                        "reason": "missing"})
        elif k.endswith(("sha", "sha256", "hash")) and not _HEX8.match(v):
            out.append({"level": "ERROR_INVALID_SCOPE", "key": k, "value": v,
                        "reason": "not hex 8–128"})
    return out


def positive_sentence(verdict: str, source: str = "", next_level: str = "",
                      detail: str = "") -> str:
    """按 docs/1157 §七 的三个句式生成一句正向收束。"""
    if verdict not in VERDICTS:
        raise ValueError("未知 verdict %r（合法：%s）" % (verdict, ", ".join(VERDICTS)))
    name = source or "本级"
    tail = ("；边界移交 %s" % next_level) if next_level else ""
    if verdict == "pass":
        return "%s已完成职责：当前 scope 内通过%s。" % (name, tail)
    if verdict == "conditional pass":
        return "%s已完成职责：当前 scope 内可用，已知限制已记录%s。" % (name, tail)
    if verdict == "untested":
        return "%s未作出结论：输入/视图不足，本轮不冒充 pass%s。" % (name, tail)
    if verdict == "na":
        return "%s不适用：该判据对本资产/视图不适用，不算缺检%s。" % (name, tail)
    if verdict == "fail":
        return "%s已完成保护：本级 critical 已拦住，下游不应继续；修复后重跑%s。" % (name, tail)
    return "%s输入无效：先修输入，后续判定无意义%s。" % (name, tail)


def make_conclusion(source: str, doc: Mapping[str, Any] | None = None,
                     rc: int = 0, text: str = "", scope: Mapping[str, Any] | None = None,
                     next_level: str = "", detail: str = "") -> dict:
    """生成可落到 JSON 的结论对象：六档 + scope + 正向句。"""
    verdict = normalize(source, doc, rc=rc, text=text)
    valid_scope = validate_scope(scope, source)
    return {
        "qa_verdict": verdict,
        "source": _source(source),
        "scope": valid_scope,
        "detail": detail,
        "next_level": next_level,
        "positive": positive_sentence(verdict, source=_source(source),
                                      next_level=next_level, detail=detail),
    }
