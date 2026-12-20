# -*- coding: utf-8 -*-
"""阈值散落扫描：同一批数字在几个地方各写一遍，改一个漏几个。

背景（docs/1031 §八）：`0.9%` 在代码里至少 6 处各算一遍、`0.35×骨长` 与 `60mm`
曾同名不同物。docs 里抄了 142 次，但它们只是引用；**真正会漂的是代码**——
一处改了、另一处没改，两条判据就悄悄分叉，而两边都"看起来对"。

本脚本只做一件事：扫源码里这些阈值的出现，按**四类**拆开计数，它不改代码，只报散落：

    def   —— 权威常量定义行（`NAME = 0.009`），每阈值只该有 1 行
    ref   —— 引用了常量名（`NAME`），正常，越多越好
    literal —— 既没定义也没引用常量名，自己把数字写了一遍 ← **要收敛的就是它**
    comment —— 纯注释里提到，不计风险

判读（卡门禁用）：
· CLEAN          —— 定义 1 + 引用 N + 字面量 0
· LITERAL_SPREAD —— 有权威常量，但仍有地方绕开它写裸数字（rc=1）
· DUP_DEF        —— 同名常量定义了不止一处
· MISSING_CONST  —— 本该有权威常量却没找到定义
· UNDEFINED_SPREAD —— 无权威常量，两处以上各算一遍（rc=1）
· CONST_ONLY     —— 数字太通用无法自动判定字面量，只查常量引用（note 会说明）
· SINGLE / NO_HIT

用法：
    python3 infrastructure/lint/check_thresholds.py          # 人读
    python3 infrastructure/lint/check_thresholds.py --json   # 机读
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, write_json  # noqa: E402

import argparse

from infrastructure.ci import gate_cache
import json
import os
import pathlib
import re
import sys

ROOT = TOOL_REPO_ROOT

# 阈值清单：名字 → {const, literal, hint, note}
#   const   —— 权威常量名（None = 该阈值尚无权威常量）
#   literal —— 裸字面量正则，**必须带上下文**（60.0/150.0/200/1e-3 在角度、分辨率里遍地都是）
#   hint    —— 等价写法提示：命中了不算失败，只打印出来供人工确认
THRESHOLDS = {
    "gate_pct": {
        "const": "GATE_HEIGHT_RATIO",
        "literal": r"0\.009\s*\*|\*\s*0\.009",
        "hint": r"9\.0\s*\*\s*max\(1e-6",
        "note": "gate 线 = 身高 × 0.9%；probe_deform 的 docstring 明写「两处不许各算一套」",
    },
    # 0.35 在仓库里至少四种语义共用，必须分开数，否则「31 处散落」是假警报：
    "bone_len_far_ratio": {
        "const": "BONE_LEN_FAR_RATIO",
        "literal": r"0\.35\s*\*\s*(?:bone_len|骨长|blen|len_mm)",
        "note": "骨离顶点的允许距离 = max(60mm, 0.35×骨长)；真身只在 fit_probe",
    },
    "long_bone_share": {
        "const": "SUSPECT_BONE_SHARE",
        "literal": r"limit\s*=\s*0\.35\b|(?:\.length|\bL)\s*/\s*(?:height|\bH\b|\bh\b)\s*>\s*0\.35",
        "note": "长骨判定：骨长/身高 > 0.35 = 跨半身废骨（与骨长系数是两个语义）",
    },
    "leg_face_weight": {
        "const": "LEG_FACE_W",
        "literal": r"wt\[i\]\s*>\s*0\.35",
        "note": "腿面判定：thigh+shin 权重 > 0.35 的顶点算腿皮（蒙皮权重阈值，第三种语义）",
    },
    "far_mm_60": {
        "const": "PROBE_FAR_MM",
        "literal": None,
        "note": "fit_probe 骨到顶点预警距离；60.0 太通用，只查常量引用",
    },
    "cover_far_mm": {
        "const": "COVER_FAR_MM",
        "literal": None,
        "note": "bone_cover 覆盖判定远距；150.0 与膝屈角度撞值，只查常量引用",
    },
    "uv_island_gate": {
        "const": "UV_ISLAND_GATE",
        "literal": None,
        "note": "UV 岛数闸门；200 太通用，只查常量引用",
    },
    "crop_min_w": {
        "const": "CROP_MIN_W",
        "literal": None,
        "note": "权重裁剪下限；1e-3 遍地是 epsilon，只查常量引用",
    },
    "probe_min_w": {
        "const": "PROBE_MIN_W",
        "literal": None,
        "note": "权重探针下限；1e-4 同上，只查常量引用",
    },
}

SKIP_DIRS = {"archive", "legacy", "reports", ".git", "__pycache__", "tests", "probes",
             "probe", "fixtures", "testdata", "shots", "b1probe", "quad_out", "_tmp_pmx_band",
             "patches", "parts", "papers"}

# 权威常量定义文件的候选（const_value 只读这几个，不读全仓）
CONST_FILES = ("rigcheck_util.py", "bone/bone_cover.py", "diagnostics/probes/fit_probe.py",
               "tools/weight/weight_probe.py", "tools/weight/weight_smooth.py",
               "tools/rig/rig_armpit_constraint_probe.py")


def _compile() -> dict:
    """一次编译所有阈值正则，避免每个阈值各遍历一遍仓库。"""
    out = {}
    for name, m in THRESHOLDS.items():
        const = m.get("const")
        out[name] = (
            re.compile(rf"\b{re.escape(const)}\b") if const else None,
            re.compile(m["literal"]) if m.get("literal") else None,
            re.compile(m["hint"]) if m.get("hint") else None,
        )
    return out


def scan_all() -> dict[str, list[dict]]:
    """单次遍历仓库，返回 {阈值名: [命中行]}。"""
    rxs = _compile()
    rows: dict[str, list[dict]] = {n: [] for n in THRESHOLDS}
    for root, dirs, files in os.walk(ROOT):
        rel_root = pathlib.Path(root).relative_to(ROOT)
        # 归位后的诊断探针树是权威常量承载者（fit_probe），不能因目录名像旧探针而被跳过。
        dirs[:] = sorted(d for d in dirs
                         if d not in SKIP_DIRS or str(rel_root / d) == "diagnostics/probes")
        for fn in sorted(files):
            if not fn.endswith(".py"):
                continue
            p = pathlib.Path(root) / fn
            rel = str(p.relative_to(ROOT))
            try:
                st = p.stat()
            except OSError:
                continue
            sig = (st.st_mtime_ns, st.st_size)
            # 按文件缓存命中：这份扫描是「逐行 × 每条阈值 × 3 条正则」的纯 CPU 活，
            # 2026-12-15 实测全仓 5s；一次提交改不了几个 .py，命中率接近 100%。
            hit = gate_cache.facts_get("thresholds", rel, sig)
            if hit is None:
                hit = _scan_file(p, rel, rxs)
                gate_cache.facts_put("thresholds", rel, sig, hit)
            for name, items in hit.items():
                if items:
                    rows[name].extend(items)
    gate_cache.facts_flush()
    return rows


def _scan_file(p: pathlib.Path, rel: str, rxs) -> dict:
    """单文件逐行套阈值正则，返回 {阈值名: [命中行]}（空名也留着，缓存才有意义）。"""
    out: dict[str, list[dict]] = {n: [] for n in rxs}
    try:
        lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return out
    for i, raw in enumerate(lines, 1):
        if not raw.strip():
            continue
        for name, (crx, lrx, hrx) in rxs.items():
            hc = bool(crx and crx.search(raw))
            hl = bool(lrx and lrx.search(raw))
            hh = bool(hrx and hrx.search(raw))
            if hc or hl or hh:
                out[name].append({"file": rel, "line": i, "raw": raw,
                                  "text": raw.strip()[:96],
                                  "has_const": hc, "has_lit": hl, "has_hint": hh})
    return out


def const_value(name: str):
    """从已知定义文件读常量值（只扫权威文件，不扫全仓）。"""
    if not name:
        return None
    cands = [ROOT / "rigcheck_util.py", *sorted((ROOT / "core").glob("*.py")),
             *(ROOT / f for f in CONST_FILES[1:])]
    for cand in cands:
        if not cand.exists():
            continue
        body = cand.read_text(encoding="utf-8", errors="ignore")
        m = re.search(rf"^{re.escape(name)}\s*=\s*([0-9.eE+-]+)", body, re.M)
        if m:
            return m.group(1)
    return None


def summarize(name: str, hits: list[dict]) -> dict:
    meta = THRESHOLDS[name]
    const = meta.get("const")
    def_rx = re.compile(rf"^{re.escape(const)}\s*=") if const else None
    defs, refs, lits, comments, hints = [], [], [], [], []
    for h in hits:
        if const and h["has_const"]:
            (defs if def_rx.match(h["raw"]) else refs).append(h)
        elif h["text"].startswith("#"):
            comments.append(h)
        elif h["has_lit"]:
            lits.append(h)
        elif h["has_hint"]:
            hints.append(h)
        elif h["has_const"]:
            refs.append(h)

    if const:
        if not defs:
            status = "MISSING_CONST"
        elif len(defs) > 1:
            status = "DUP_DEF"
        elif lits:
            status = "LITERAL_SPREAD"
        elif meta.get("literal") is None:
            status = "CONST_ONLY"
        else:
            status = "CLEAN"
    else:
        status = "UNDEFINED_SPREAD" if len(lits) >= 2 else ("SINGLE" if len(lits) == 1 else "NO_HIT")

    return {"name": name, "status": status, "const": const, "const_value": const_value(const),
            "counts": {"def": len(defs), "ref": len(refs), "literal": len(lits),
                       "comment": len(comments), "hint": len(hints)},
            "defs": defs, "lits": lits, "hints": hints, "note": meta["note"]}


FAILING = {"LITERAL_SPREAD", "DUP_DEF", "MISSING_CONST", "UNDEFINED_SPREAD"}
BASE = ROOT / "baselines" / "thresholds.json"


def _load_base() -> dict:
    if BASE.exists():
        return read_json(BASE)
    return {}


def judge(rows: list[dict], base=None) -> dict:
    """把读数翻成闸：FAILING 状态 + 字面量总数/逐项棘轮（只减不增）。

    棘轮存在的理由：状态是离散的——9 条阈值里 5 条注定 CONST_ONLY（数字太通用，
    无法自动判字面量），再散落几处状态也不会变。可数的只有「字面量总数」，
    所以它才是能冻结的那一维。
    """
    base = _load_base() if base is None else base
    per_name = {r["name"]: r["counts"]["literal"] for r in rows}
    total = sum(per_name.values())
    failing = [r["name"] for r in rows if r["status"] in FAILING]
    violations = []
    if failing:
        violations.append(f"判据失败 {len(failing)} 项：{', '.join(failing)}"
                          "（LITERAL_SPREAD=有权威常量仍写裸数字；DUP_DEF=同名两处定义）")
    b_total = base.get("literal_total")
    if b_total is not None and total > b_total:
        growth = {k: v for k, v in per_name.items()
                  if v > (base.get("per_name") or {}).get(k, 0)}
        detail = ", ".join(f"{k}+{v - (base.get('per_name') or {}).get(k, 0)}"
                           for k, v in growth.items()) or "未知"
        violations.append(f"阈值字面量 {b_total} → {total}（只减不增；新增在 {detail}）")
    return {"rows": len(rows), "per_name": per_name, "literal_total": total,
            "failing": failing, "violations": violations}


def main() -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true", help="判据失败或字面量增长 → rc=1（CI 用）")
    ap.add_argument("--write", action="store_true", help="把当前字面量读数写成基线（收敛后下调）")
    a = ap.parse_args()

    raw = scan_all()
    rows = [summarize(n, raw[n]) for n in THRESHOLDS]

    if a.json:
        slim = [{k: r[k] for k in ("name", "status", "const", "const_value", "counts", "note")}
                | {"defs": [f"{h['file']}:{h['line']}" for h in r["defs"]],
                   "literals": [{"at": f"{h['file']}:{h['line']}", "text": h["text"]} for h in r["lits"]],
                   "hints": [{"at": f"{h['file']}:{h['line']}", "text": h["text"]} for h in r["hints"]]}
                for r in rows]
        print(json.dumps(slim, ensure_ascii=False, indent=1))
        return 1 if any(r["status"] in FAILING for r in rows) else 0

    print("阈值散落扫描（只报不改）\n")
    for r in rows:
        c = r["counts"]
        head = (f"{'×' if r['status'] in FAILING else '·'} {r['name']:<16}{r['status']:<17}"
                f"定义{c['def']} 引用{c['ref']} 字面量{c['literal']}")
        if r["const"]:
            head += f"   权威 {r['const']}={r['const_value']}"
        print(head)
        for h in r["lits"]:
            print(f"    ✗ {h['file']}:{h['line']}  {h['text']}")
        for h in r["defs"][:1]:
            print(f"    · 定义在 {h['file']}:{h['line']}  {h['text']}")
        if len(r["defs"]) > 1:
            for h in r["defs"][1:]:
                print(f"    ✗ 重复定义 {h['file']}:{h['line']}  {h['text']}")
        if c["hint"]:
            print(f"    · 等价写法 {c['hint']} 处（提示，不算失败）：")
            for h in r["hints"]:
                print(f"        {h['file']}:{h['line']}  {h['text']}")

    rep = judge(rows)
    if a.write:
        write_json(BASE, {"literal_total": rep["literal_total"],
                          "per_name": rep["per_name"]}, indent=1, newline=True)
        print(f"基线已写：字面量 {rep['literal_total']} 处 / {len(rows)} 条阈值")
        return 0
    for v in rep["violations"]:
        print("× " + v)

    bad = [r["name"] for r in rows if r["status"] in FAILING]
    print(f"\n失败 {len(bad)} 项" + (f"：{', '.join(bad)}" if bad else "（无）")
          + f"；字面量合计 {rep['literal_total']} 处")
    if a.check and rep["violations"]:
        return 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
