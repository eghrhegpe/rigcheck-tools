# -*- coding: utf-8 -*-
"""拉伸退化判据：绝对伸长主判 + 比值辅助 + 超阈边佐证（2026-12-13，Task #8 重构）

背景（用户裁决，2026-12-13）：
    60° 两版本读数：拉伸比值 3.060× → 3.232×（+5.6%），而绝对伸长 p95 11.34 → 11.14mm（-1.8%）。
    旧口径拿「1.5× 比值」当独立硬失败门 —— 于是「比值涨了」被直接读成「几何变差了」，
    实际上绝对量反而略降。这是把测量刻度变化误当质量恶化。

新口径（三层）：
    绝对伸长 p95  主判据   决定是否实际恶化
    伸长比值      辅助判据  判断相对 rest 的基准变化
    超阈边+跨度   佐证      判断异常是否在空间上扩散（条数增但跨度缩 ⇒ 不算扩散）

状态（五态，INCOMPARABLE 优先于一切）：
    INCOMPARABLE              口径不一致（同批边/rest/采样/单位/统计口径任一不同）→ 不得判 PASS
    REGRESSION                绝对与比值同时恶化，且扩散佐证成立
    WARNING                   绝对与比值同时恶化，但扩散佐证未成立
    MEASUREMENT_SENSITIVE     比值恶化、绝对未恶化 → 刻度敏感，不是质量退化
    NO_CONFIRMED_REGRESSION   其余（含「绝对恶化但比值未动」，flags 里单独标出 absolute_only）

硬约束：
    · abs_margin_mm / ratio_margin 一律外置到 configs/stretch_gate.json，代码里不写默认数字；
      缺配置或键 → 抛错，不猜。
    · 旧 1.5× 口径保留 legacy_ratio_verdict()，只用于并列展示与历史复现，不参与新判词。
"""
from __future__ import annotations
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402

import json
from pathlib import Path

STATES = ("INCOMPARABLE", "LEGACY_READONLY", "REGRESSION", "WARNING",
          "MEASUREMENT_SENSITIVE", "NO_CONFIRMED_REGRESSION")

# 读数契约版本：v2 = 带齐口径字段；缺失/写 v1 = 历史数据，只读提示。
# 过渡期（Expand-and-Contract 的 Expand 期）：v1 不阻断、也不许冒充新判词。
SCHEMA_CURRENT = "v2"

# 一组读数必须带的字段：少一个就无法证明「两个读数可比」，也无法给主判/辅助判读数
READING_KEYS = ("absolute_p95_mm", "ratio_p95",
                "rest_sha", "edge_set_sha", "stat", "unit", "sample")

# 佐证维度（空间扩散）：缺失不算不可比，但缺失时不许升到 REGRESSION ——「佐证只佐证」
EVIDENCE_KEYS = ("over_threshold_edges", "affected_span_mm")

# 配置必须显式给出的键（数值不许写死在代码里）
CONFIG_KEYS = ("abs_margin_mm", "ratio_margin")

# 口径一致性的比对项：任一不同 → INCOMPARABLE
COMPARABILITY_KEYS = ("rest_sha", "edge_set_sha", "stat", "unit", "sample")


class ConfigError(ValueError):
    """配置缺键 / 读不到 —— 不降级、不猜默认值。"""


def load_config(path=None) -> dict:
    p = Path(path) if path else Path(__file__).resolve().parent.parent / "configs" / "stretch_gate.json"
    if not p.is_file():
        raise ConfigError(f"缺拉伸判据配置：{p}（abs_margin_mm / ratio_margin 必须外置，不许写死在代码里）")
    cfg = read_json(p)
    missing = [k for k in CONFIG_KEYS if k not in cfg]
    if missing:
        raise ConfigError(f"配置缺键：{missing}（{p}）")
    for k in CONFIG_KEYS:
        if not isinstance(cfg[k], (int, float)) or isinstance(cfg[k], bool):
            raise ConfigError(f"配置 {k} 必须是数字，实际 {type(cfg[k]).__name__}（{p}）")
    return cfg


def _missing(r: dict) -> list:
    return [k for k in READING_KEYS if k not in r]


def _schema(r: dict) -> str:
    """缺省按 v1（历史）：没写版本号的数据一律当旧契约，别让它悄悄混进新判词。"""
    return str(r.get("schema_version") or "v1")


def incomparable_reasons(baseline: dict, current: dict) -> list:
    """口径不一致的原因清单；空列表 = 可比。

    五项缺一不可（用户第三点）：同一批边/可追溯对应边、相同 rest 基准、相同采样方式、
    相同单位与坐标变换、相同统计口径。少了任何一项，11.34 与 11.14 就不是严格可比的读数。
    """
    why = []
    for src, r in (("baseline", baseline), ("current", current)):
        miss = _missing(r)
        if miss:
            why.append(f"{src} 缺读数键：{miss}")
    if why:
        return why
    for k in COMPARABILITY_KEYS:
        if baseline.get(k) != current.get(k):
            why.append(f"{k} 不一致：baseline={baseline.get(k)!r} current={current.get(k)!r}")
    return why


def classify(baseline: dict, current: dict, cfg: dict) -> dict:
    """唯一判词入口。返回 {verdict, flags, deltas, legacy, why}。

    config 只接受 load_config() 的产物或同形 dict；数值门槛不从代码默认值兜底。
    """
    for k in CONFIG_KEYS:
        if k not in cfg:
            raise ConfigError(f"classify() 收到缺键配置：{k}（先 load_config()）")

    # 契约层先判：历史数据（v1）只读提示，新契约（v2）缺字段才阻断。
    v_b, v_c = _schema(baseline), _schema(current)
    if v_b != SCHEMA_CURRENT or v_c != SCHEMA_CURRENT:
        legacy_note = legacy_ratio_verdict(current.get("ratio_p95") or 0.0) \
            if current.get("ratio_p95") is not None else None
        return {"verdict": "LEGACY_READONLY", "why": [],
                "flags": {"schema_baseline": v_b, "schema_current": v_c,
                          "missing": {"baseline": _missing(baseline), "current": _missing(current)}},
                "deltas": {}, "legacy": legacy_note}

    why = incomparable_reasons(baseline, current)
    if why:
        return {"verdict": "INCOMPARABLE", "why": why, "flags": {}, "deltas": {},
                "legacy": None}

    abs_margin = float(cfg["abs_margin_mm"])
    ratio_margin = float(cfg["ratio_margin"])
    b, c = baseline, current
    flags = {
        # 主判据：绝对伸长 p95 是否超出裕度
        "absolute_worse": c["absolute_p95_mm"] > b["absolute_p95_mm"] + abs_margin,
        # 辅助判据：比值是否超出门槛倍数
        "ratio_worse": c["ratio_p95"] > b["ratio_p95"] * ratio_margin,
        # 佐证：条数增且跨度不减（条数增但跨度缩 = 局部尖刺，不算扩散）
        # 佐证缺字段 → 视为不成立，而不是拿 0 当读数（那会把「没测」读成「没扩散」）
        "edges_worse": bool(all(k in b and k in c for k in EVIDENCE_KEYS)
                            and c["over_threshold_edges"] > b["over_threshold_edges"]
                            and c["affected_span_mm"] >= b["affected_span_mm"]),
        "evidence_gap": [k for k in EVIDENCE_KEYS if k not in b or k not in c],
        # 单看绝对量恶化、比值没动：留标记，不升级判词（绝对为主判，但需第二证据）
        "absolute_only": (c["absolute_p95_mm"] > b["absolute_p95_mm"] + abs_margin)
                         and not (c["ratio_p95"] > b["ratio_p95"] * ratio_margin),
    }
    deltas = {
        "absolute_p95_mm": round(c["absolute_p95_mm"] - b["absolute_p95_mm"], 4),
        "ratio_p95": round(c["ratio_p95"] - b["ratio_p95"], 4),
        "ratio_pct": round((c["ratio_p95"] / b["ratio_p95"] - 1) * 100, 2) if b["ratio_p95"] else None,
        "over_threshold_edges": (c["over_threshold_edges"] - b["over_threshold_edges"]
                                 if "over_threshold_edges" in b and "over_threshold_edges" in c else None),
        "affected_span_mm": (round(c["affected_span_mm"] - b["affected_span_mm"], 4)
                             if "affected_span_mm" in b and "affected_span_mm" in c else None),
    }

    if flags["absolute_worse"] and flags["ratio_worse"] and flags["edges_worse"]:
        verdict = "REGRESSION"
    elif flags["absolute_worse"] and flags["ratio_worse"]:
        verdict = "WARNING"
    elif flags["ratio_worse"] and not flags["absolute_worse"]:
        verdict = "MEASUREMENT_SENSITIVE"
    else:
        verdict = "NO_CONFIRMED_REGRESSION"

    return {"verdict": verdict, "why": [], "flags": flags, "deltas": deltas,
            "legacy": legacy_ratio_verdict(c["ratio_p95"])}


def legacy_ratio_verdict(ratio_p95: float, gate: float = 1.5) -> str:
    """旧口径：比值 ≥ gate 即 FAIL。只用于并列展示与历史复现，不再决定新判词。

    gate 依旧写死 1.5 是刻意的：它是「被废弃的旧门」，不是可调参数——
    调它等于偷偷改历史结论。
    """
    return "FAIL" if ratio_p95 >= gate else "PASS"


def report(result: dict) -> str:
    """人读：新判词在前，旧判词并列在后（用户验收第 2 条）。"""
    v = result["verdict"]
    lines = [f"stretch_gate：{v}"]
    if v == "INCOMPARABLE":
        lines += [f"  · 不可比：{w}" for w in result["why"]]
        return "\n".join(lines)
    if v == "LEGACY_READONLY":
        f = result["flags"]
        lines.append(f"  · 历史读数（baseline {f['schema_baseline']} / current {f['schema_current']}）："
                     "只读提示，不参与新判词")
        for side in ("baseline", "current"):
            if f["missing"][side]:
                lines.append(f"  · {side} 缺口径字段：{f['missing'][side]}（重跑回填后才能比）")
        if result["legacy"]:
            lines.append(f"  · 旧 1.5× 比值门口径：{result['legacy']}（这条历史结论可复现，仅供参考）")
        return "\n".join(lines)
    d, f = result["deltas"], result["flags"]
    lines.append(f"  · 绝对伸长 p95 {d['absolute_p95_mm']:+.3f}mm"
                 f"（{'恶化' if f['absolute_worse'] else '未超裕度'}）")
    lines.append(f"  · 伸长比值 {d['ratio_p95']:+.3f}×（{d['ratio_pct']:+.2f}%）"
                 f"（{'恶化' if f['ratio_worse'] else '未超门槛'}）")
    if d["over_threshold_edges"] is None or d["affected_span_mm"] is None:
        lines.append(f"  · 空间扩散：佐证缺 {f['evidence_gap']}（缺佐证不许升 REGRESSION）")
    else:
        lines.append(f"  · 超阈边 {d['over_threshold_edges']:+d}"
                     f"，跨度 {d['affected_span_mm']:+.2f}mm"
                     f"（{'扩散' if f['edges_worse'] else '不算扩散'}）")
    if f["absolute_only"]:
        lines.append("  · 只有绝对量恶化、比值未动：按新口径不升级判词，但需第二证据再判")
    lines.append(f"  · 旧 1.5× 比值门口径：{result['legacy']}（仅复现，不参与判词）")
    return "\n".join(lines)


def main(argv=None) -> int:
    """CLI：并列输出新旧判据。读数文件是扁平 JSON（含 READING_KEYS）。"""
    import argparse
    ap = argparse.ArgumentParser(prog="stretch_gate", description="拉伸退化判据（绝对主判/比值辅助/双门确认）")
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--current", required=True)
    ap.add_argument("--config", default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    base = json.loads(Path(a.baseline).read_text(encoding="utf-8"))
    cur = json.loads(Path(a.current).read_text(encoding="utf-8"))
    res = classify(base, cur, load_config(a.config))
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(report(res))
    # INCOMPARABLE 与 REGRESSION 都返回 2 的不同语义：INCOMPARABLE=没判成，REGRESSION=判成坏
    return {"NO_CONFIRMED_REGRESSION": 0, "MEASUREMENT_SENSITIVE": 0, "LEGACY_READONLY": 0,
            "WARNING": 1, "REGRESSION": 1, "INCOMPARABLE": 2}[res["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())
