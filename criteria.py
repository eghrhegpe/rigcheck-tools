# -*- coding: utf-8 -*-
"""criteria.py — 判据外置：把「阈值」从 if 链里搬进可替换的 criteria.json。

为什么要拆（2026-12-12 对照 hello-3dneko）：
    `anim_clip_suite.py` 原来把 5.0/35.0/3.0/12.0/1.2 全写死在 if 链里，
    全仓 `criteria.get(` 命中 0——判据说改就得改代码 + 重推，按件标定无从谈起。
    参考仓 `ClothRigCriteria` → `criteria.json` → validator 取值，同一份校验器
    可以按件/按批次换口径。这里把同一形状搬过来，但保持纯 Python（不依赖 bpy/Blender）。

结构：
    Criteria { name, pass_score, rules[] }
    Rule     { id, op, terms[], verdict?, unit?, hard?, weight?, margin?, why? }
      op ∈ max / min / all / any / delta_max
      all/any 的每个 term 自带 cmp（> >= < <=）

判法（与参考仓同构）：
    · hard 规则违反 → blocking，passed=False（分数再高也拦）
    · soft 规则违反 → 扣分 weight × max(0, excess − margin)
    · score = 100 − Σpenalty；passed 还要 score ≥ pass_score
    · 每个读数都带 unit / op / limit / excess / penalty，criteria 有指纹

用法：
    crit = load(Path(__file__).parent / "criteria" / "anim_clip.json")
    r = evaluate(crit, metrics)          # → passed / score / verdict / failure_classes
    r = evaluate(crit, metrics, baseline=旧读数)   # 顺带算 delta，并支持 delta_max 门
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402

import hashlib
import json
import math
import os
from pathlib import Path

CMP = {
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
}


def _nan(v) -> bool:
    return isinstance(v, float) and math.isnan(v)


class Rule:
    __slots__ = ("id", "op", "terms", "verdict", "unit", "hard", "weight", "margin",
                 "why", "on_nan", "only_if", "warn_limit", "max_level")

    def __init__(self, doc: dict):
        self.id = doc["id"]
        self.op = doc.get("op", "max")
        if self.op not in ("max", "min", "all", "any", "delta_max"):
            raise ValueError(f"rule {self.id}: 不认识的 op={self.op}")
        self.terms = doc["terms"]
        if not self.terms:
            raise ValueError(f"rule {self.id}: terms 为空")
        self.verdict = doc.get("verdict", "FAIL")
        self.unit = doc.get("unit", "")
        self.hard = bool(doc.get("hard", True))
        self.weight = float(doc.get("weight", 0.0))
        self.margin = float(doc.get("margin", 0.0))
        self.why = doc.get("why", "")
        self.on_nan = doc.get("on_nan", "fail")   # NaN 读数：fail=响，skip=该条不适用
        # 旧 if 链是「顺序改判词」，不是优先级排序：float 只在 verdict=="OK" 时生效，
        # foot_slip/jerk 在 ("OK","WARN") 时生效。only_if 保住这个进入条件。
        self.only_if = list(doc.get("only_if", []))
        # 三档判据（裙/权重）：limit 是 FAIL 线，warn_limit 是 WARN 线；
        # max_level 把某项封顶（例如「静止违背」只许 WARN，不许判死）。
        self.warn_limit = doc.get("warn_limit")
        self.max_level = doc.get("max_level", "FAIL")

    def to_doc(self) -> dict:
        d = {"id": self.id, "op": self.op, "terms": self.terms,
             "verdict": self.verdict, "hard": self.hard}
        if self.unit:
            d["unit"] = self.unit
        if not self.hard:
            d["weight"] = self.weight
            d["margin"] = self.margin
        if self.why:
            d["why"] = self.why
        if self.on_nan != "fail":
            d["on_nan"] = self.on_nan
        if self.only_if:
            d["only_if"] = self.only_if
        if self.warn_limit is not None:
            d["warn_limit"] = self.warn_limit
        if self.max_level != "FAIL":
            d["max_level"] = self.max_level
        return d

    def need_keys(self) -> list[str]:
        return [t["key"] for t in self.terms]


class Criteria:
    def __init__(self, name: str, rules: list[Rule], pass_score: float = 95.0,
                 source: str = "", params: dict | None = None):
        self.name = name
        self.rules = rules
        self.pass_score = float(pass_score)
        self.source = source
        self.params = params or {}

    def rule(self, rid: str) -> Rule:
        for r in self.rules:
            if r.id == rid:
                return r
        raise KeyError(rid)

    def set_limit(self, rid: str, limit: float) -> None:
        """换口径的唯一入口：改 limit，规则其余部分不动。"""
        rule = self.rule(rid)
        for t in rule.terms:
            t["limit"] = float(limit)

    def metric_keys(self) -> list[str]:
        out = []
        for r in self.rules:
            for k in r.need_keys():
                if k not in out:
                    out.append(k)
        return out

    def to_doc(self) -> dict:
        d = {"name": self.name}
        if self.params:
            d["params"] = self.params
        d["pass_score"] = self.pass_score
        d["rules"] = [r.to_doc() for r in self.rules]
        return d


def load_json(doc: dict, source: str = "<dict>") -> Criteria:
    return Criteria(doc.get("name", "criteria"),
                    [Rule(r) for r in doc["rules"]],
                    doc.get("pass_score", 95.0), source, doc.get("params"))


def load(path) -> Criteria:
    path = Path(path)
    if not path.is_file() and path.suffix == "":      # 允许只写名字：skirt_gt → criteria/skirt_gt.json
        alt = Path(__file__).resolve().parent / "criteria" / (str(path) + ".json")
        if alt.is_file():
            path = alt
    return load_json(json.loads(path.read_text(encoding="utf-8")), str(path))


def load_cached(path, cache: dict) -> Criteria:
    """按 (路径, mtime_ns, size) 缓存加载 —— 同进程里改完判据再读不会拿回旧对象。

    2026-12-13 的坑：只按路径记缓存，测试「改阈值再验」变成假绿。
    `skirt_eval` / `skirt_gt` 原来各抄一份 12 行 loader，现在共用这里。
    """
    p = str(path)
    try:
        st = os.stat(p)
        key = (p, st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    if key is not None and key in cache:
        return cache[key]
    v = load(p)
    if key is not None:
        cache[key] = v
    return v


def dump(crit: Criteria, path) -> None:
    write_json(Path(path), crit.to_doc(), indent=2, newline=True)


def fingerprint(crit: Criteria) -> str:
    raw = json.dumps(crit.to_doc(), sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


ORDER = {"PASS": 0, "N/A": 0, "WARN": 1, "FAIL": 2}


def _cap(state: str, cap: str) -> str:
    return state if ORDER[state] <= ORDER[cap] else cap


def state_of(rule: Rule, value) -> str:
    """单条规则 → PASS / WARN / FAIL。limit 是 FAIL 线，warn_limit 是 WARN 线。"""
    term = rule.terms[0]
    lim = float(term["limit"])
    cmp = term.get("cmp", ">")
    if cmp in (">", ">="):
        if value <= lim:
            return "PASS"
        if rule.warn_limit is not None and value <= float(rule.warn_limit):
            return "WARN"
        return _cap("FAIL", rule.max_level)
    if value >= lim:
        return "PASS"
    if rule.warn_limit is not None and value >= float(rule.warn_limit):
        return "WARN"
    return _cap("FAIL", rule.max_level)


def states(crit: Criteria, metrics: dict) -> list[dict]:
    """三档评估：不参与分数，只出每条的 state（缺 key → N/A，不判死）。"""
    out = []
    for rule in crit.rules:
        need = rule.need_keys()
        if any(k not in metrics or metrics[k] is None for k in need):
            out.append({"id": rule.id, "state": "N/A", "value": None})
            continue
        value = metrics[need[0]] if rule.op in ("max", "min") else \
            {k: metrics[k] for k in need}
        if not isinstance(value, dict) and _nan(value):
            out.append({"id": rule.id, "state": "N/A", "value": None})
            continue
        out.append({"id": rule.id, "state": state_of(rule, value) if not isinstance(value, dict)
                    else "N/A", "value": value})
    return out


# ── 判定 ──────────────────────────────────────────────────────
def _term_test(term: dict, value) -> bool:
    return CMP[term.get("cmp", ">")](value, float(term["limit"]))


def _evaluate_rule(rule: Rule, metrics: dict, baseline: dict | None):
    """→ (violated, value, excess, detail)。value 缺/NaN 由调用方先筛。"""
    if rule.op in ("max", "min", "delta_max"):
        term = rule.terms[0]
        v = metrics[term["key"]]
        lim = float(term["limit"])
        if rule.op == "delta_max":
            base_v = (baseline or {})[term["key"]]
            excess = (v - base_v) - lim
            return excess > 0, v, max(0.0, excess), {"baseline": base_v}
        if rule.op == "min":
            excess = lim - v
            return excess > 0, v, max(0.0, excess), {}
        excess = v - lim
        return excess > 0, v, max(0.0, excess), {}

    vals = {t["key"]: metrics[t["key"]] for t in rule.terms}
    hits = {k: _term_test(t, vals[k]) for t, k in zip(rule.terms, vals)}
    violated = all(hits.values()) if rule.op == "all" else any(hits.values())
    return violated, vals, 0.0, {"terms": hits}


def evaluate(crit: Criteria, metrics: dict, baseline: dict | None = None) -> dict:
    missing, rows, blocking, classes, penalties = [], [], [], [], 0.0
    verdict = "OK"
    for rule in crit.rules:
        if rule.only_if and verdict not in rule.only_if:
            continue
        need = rule.need_keys()
        gone = [k for k in need if k not in metrics or metrics[k] is None]
        nan = [k for k in need if k in metrics and metrics[k] is not None and _nan(metrics[k])]
        if gone:
            missing.extend(gone)
            continue
        if nan:
            if rule.on_nan == "skip":
                continue
            missing.extend(nan)
            continue
        violated, value, excess, detail = _evaluate_rule(rule, metrics, baseline)
        penalty = 0.0
        if violated:
            verdict = rule.verdict
        if violated and not rule.hard:
            penalty = rule.weight * max(0.0, excess - rule.margin) if excess else rule.weight
            penalties += penalty
        if violated and rule.hard:
            blocking.append(f"{rule.id}: {value} {rule.unit} 超过 {rule.terms[0]['limit']}"
                            if rule.op in ("max", "min") else f"{rule.id}: {detail}")
            classes.append(rule.id)
        rows.append({"id": rule.id, "op": rule.op,
                     "value": value if not isinstance(value, dict) else dict(value),
                     "unit": rule.unit, "limit": rule.terms[0].get("limit"),
                     "limit_cmp": rule.terms[0].get("cmp", ">"),
                     "excess": round(excess, 6), "penalty": round(penalty, 6),
                     "violated": violated, "hard": rule.hard, "why": rule.why, **detail})
    if missing:
        classes.append("missing_metric")
        verdict = "NO_DATA"

    score = round(max(0.0, 100.0 - penalties), 2)
    passed = (not blocking) and not missing and score >= crit.pass_score
    return {"criteria": crit.name, "criteria_hash": fingerprint(crit),
            "passed": passed, "score": score, "pass_score": crit.pass_score,
            "verdict": verdict, "verdict_class": _class_of(verdict),
            "blocking": blocking, "failure_classes": list(dict.fromkeys(classes)),
            "missing": list(dict.fromkeys(missing)), "rows": rows}


def _class_of(verdict: str) -> str:
    try:
        from verdicts import normalize
        return normalize(verdict)
    except Exception:                     # 判词模块不可用时按前缀兜底
        if verdict == "OK":
            return "PASS"
        return "FAIL"


# ── 改动前后 ──────────────────────────────────────────────────
def compare(current: dict, baseline: dict, crit: Criteria | None = None) -> dict:
    """→ {key: {value, baseline, delta, delta_pct, unit}}。delta_pct 在基线 0 时为 None。"""
    units = {}
    if crit is not None:
        for r in crit.rules:
            for t in r.terms:
                units.setdefault(t["key"], r.unit)
    out = {}
    for k in list(current):
        if k not in baseline:
            continue
        a, b = current[k], baseline[k]
        if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
            continue                      # bbox/枚举这类非数值列不比差
        if a is None or b is None or _nan(a) or _nan(b):
            out[k] = {"value": a, "baseline": b, "delta": None, "delta_pct": None,
                      "unit": units.get(k, "")}
            continue
        d = float(a) - float(b)
        out[k] = {"value": a, "baseline": b, "delta": d,
                  "delta_pct": (100.0 * d / b) if b else None,
                  "unit": units.get(k, "")}
    return out


# ── CLI：show / check / eval / delta ──────────────────────────
def validate(crit: Criteria) -> list[str]:
    """结构性检查：id 唯一、op 认、cmp 认、delta_max 之外必须有单一 limit。"""
    errs, seen = [], set()
    for r in crit.rules:
        if r.id in seen:
            errs.append(f"rule id 重复：{r.id}")
        seen.add(r.id)
        for t in r.terms:
            if "key" not in t:
                errs.append(f"{r.id}: term 缺 key")
            if t.get("cmp", ">") not in CMP:
                errs.append(f"{r.id}: 不认识的 cmp={t.get('cmp')}")
            if "limit" not in t:
                errs.append(f"{r.id}: term 缺 limit")
        if r.op == "delta_max" and len(r.terms) != 1:
            errs.append(f"{r.id}: delta_max 只接受一个 term")
        if not r.hard and r.weight <= 0:
            errs.append(f"{r.id}: soft 规则 weight 必须 > 0")
    if not crit.rules:
        errs.append("rules 为空")
    return errs


def main(argv=None) -> int:
    import argparse
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="criteria.py", description="判据外置层：查看 / 校验 / 试跑")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_show = sub.add_parser("show", help="打印归一化后的 criteria（含指纹）")
    p_show.add_argument("path")

    p_chk = sub.add_parser("check", help="结构性校验；有问题 rc=1")
    p_chk.add_argument("path")

    p_eval = sub.add_parser("eval", help="拿一份 metrics.json 试跑；PASS rc=0 / FAIL rc=1")
    p_eval.add_argument("--criteria", required=True)
    p_eval.add_argument("--metrics", required=True)
    p_eval.add_argument("--baseline", default="", help="可选：上一轮读数，顺带算 delta")
    p_eval.add_argument("--json", action="store_true", help="整个结果以 JSON 输出")

    p_delta = sub.add_parser("delta", help="只算改动前后差值")
    p_delta.add_argument("--current", required=True)
    p_delta.add_argument("--baseline", required=True)
    p_delta.add_argument("--criteria", default="", help="给单位用")

    a = ap.parse_args(argv)
    if a.cmd == "show":
        crit = load(a.path)
        print(json.dumps({**crit.to_doc(), "fingerprint": fingerprint(crit)},
                         ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "check":
        crit = load(a.path)
        errs = validate(crit)
        for e in errs:
            print(f"× {e}")
        print(f"criteria {crit.name}: {len(crit.rules)} 条规则，指纹 {fingerprint(crit)}"
              + ("，结构 OK" if not errs else f"，{len(errs)} 个问题"))
        return 0 if not errs else 1
    if a.cmd == "eval":
        crit = load(a.criteria)
        metrics = json.loads(Path(a.metrics).read_text(encoding="utf-8"))
        baseline = (json.loads(Path(a.baseline).read_text(encoding="utf-8"))
                    if a.baseline else None)
        r = evaluate(crit, metrics, baseline=baseline)
        if a.json:
            if baseline is not None:
                r["delta"] = compare(metrics, baseline, crit)
            print(json.dumps(r, ensure_ascii=False, indent=2))
        else:
            print(f"{r['verdict']}（{r['verdict_class']}） {r['score']}/100 "
                  f"pass≥{r['pass_score']} hash={r['criteria_hash']}")
            for row in r["rows"]:
                mark = "×" if row["violated"] else "·"
                print(f"  {mark} {row['id']:14s} {row['value']!s:>10} {row['unit']:6s} "
                      f"limit {row['limit_cmp']} {row['limit']}")
            if baseline is not None:
                for k, d in compare(metrics, baseline, crit).items():
                    if d["delta"]:
                        print(f"    Δ {k}: {d['delta']:+.4g} {d['unit']} "
                              f"({d['delta_pct']:+.1f}%)" if d["delta_pct"] is not None
                              else f"    Δ {k}: {d['delta']:+.4g} {d['unit']}")
        return 0 if r["passed"] else 1
    if a.cmd == "delta":
        cur = json.loads(Path(a.current).read_text(encoding="utf-8"))
        base = json.loads(Path(a.baseline).read_text(encoding="utf-8"))
        crit = load(a.criteria) if a.criteria else None
        print(json.dumps(compare(cur, base, crit), ensure_ascii=False, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
