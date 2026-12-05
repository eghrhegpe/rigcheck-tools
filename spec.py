# -*- coding: utf-8 -*-
"""spec.py — 判据口径的唯一出口（纯 stdlib，不开 Blender）

为什么有它：文档里手抄「0.45 / 0.60 / 150mm」会在脚本改阈值那天变成假话
（docs/794 就是这本账：报告键名换了，文档还写着旧数）。所以阈值不写进散文，
只从脚本的模块级常量里读，文档只引用本命令的输出。

    python3 _rigcheck/run.py spec            # 人读
    python3 _rigcheck/run.py spec --md       # markdown 表（贴进 docs/795）
    python3 _rigcheck/run.py spec --check    # 查「谁在非权威文档里复述阈值」
"""
import ast
import json
import re
import sys
from pathlib import Path

from rigcheck_util import ensure_utf8_stdio

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

# 判据 → 权威文档。一个判据只有一份权威；其余文档只能引用，不许复述阈值。
AUTHORITY = {
    "split_gate":   {"doc": "793", "what": "拆件门禁：G1–G6，任一 ERROR 即非零退出"},
    "split_audit":  {"doc": "793", "what": "split_gate 的读数视图（薄封装，不自带判据）"},
    "bone_cover":   {"doc": "782", "what": "骨方位覆盖：圆柱 12 桶，判 EXPOSED/PARTIAL"},
    "bone_solid":   {"doc": "778", "what": "立体角：骨在不在闭合面内（GWN）"},
    "bone_inside":  {"doc": "776", "what": "骨到最近表面距离（**已降级为参考**，会假绿）"},
    "weight_probe": {"doc": "774", "what": "形变探针：转控制骨 20°，量谁跟着动（LEAK）"},
    "normals_audit": {"doc": "780", "what": "法线朝外性：FLIPPED 计数"},
    "rig_task":     {"doc": "792", "what": "任务卡：只读盘上事实，判当前阶段"},
    "status_scan":  {"doc": "790", "what": "首屏判词优先级：SPLIT_BLOCKED > 形变 > PASS"},
}

# 只把这些当「口径常数」抽（避免把路径/颜色/名单也算进来）
SKIP = {"PART_WORDS", "EYE_TOKENS", "AUX_PREFIXES", "SIDE_L", "SIDE_R", "ROOT", "HERE"}


def _consts(path: Path):
    """AST 读模块级 UPPER_CASE 常量，literal_eval 得值。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return {}
    out = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for t in node.targets:
            if not isinstance(t, ast.Name) or not t.id.isupper() or t.id in SKIP:
                continue
            try:
                v = ast.literal_eval(node.value)
            except (ValueError, SyntaxError, TypeError):
                continue   # 非常量表达式（如 tuple 拼接/函数调用）——不是本命令目标，跳过是对的
            if isinstance(v, (int, float, str)) and not isinstance(v, bool):
                out[t.id] = v
    return out


def collect():
    rows = []
    for tool, meta in AUTHORITY.items():
        p = HERE / f"{tool}.py"
        rows.append({
            "tool": tool,
            "doc": meta["doc"],
            "what": meta["what"],
            "exists": p.exists(),
            "consts": _consts(p) if p.exists() else {},
        })
    return rows


def render_md(rows):
    lines = ["| 判据 | 权威文档 | 当前阈值 | 职责 |", "|---|---|---|---|"]
    for r in rows:
        kv = "、".join(f"`{k}={v}`" for k, v in r["consts"].items() if k.endswith(("_REV", "_MIN", "_MAX", "_COVER", "_MM", "_W", "_FACTOR", "_BINS", "_SHARE", "_TOLERANCE", "_MOVED")) or k.startswith(("MIN_", "MAX_")))
        lines.append(f"| `{r['tool']}` | `docs/{r['doc']}` | {kv or '—'} | {r['what']} |")
    return "\n".join(lines)


def check_drift(rows):
    """非权威文档里出现某工具阈值字面量 → 视为复述，报出来供收敛。"""
    scope = sorted((ROOT / "docs").glob("*.md"))
    scope += list((ROOT / ".agents" / "skills").rglob("*.md"))
    issues = []
    for r in rows:
        vals = [str(v) for k, v in r["consts"].items()
                if isinstance(v, (int, float)) and v not in (0, 1, 2, 12) and k not in ("PROBE_REV",)]
        if not vals:
            continue
        for d in scope:
            num = d.name[:3] if d.parent.name == "docs" else ""
            if num == r["doc"] or num == "795":
                continue
            s = d.read_text(encoding="utf-8", errors="ignore")
            if r["tool"] not in s and "run.py spec" not in s:
                continue
            hit = []
            for v in vals:
                for m in re.finditer(r"(?<![\d.A-Za-z])" + re.escape(v) + r"(?![\d])", s):
                    ctx = s[max(0, m.start() - 14):m.start()]
                    if "--" in ctx:      # 命令行参数（--deg 20 / --thr 2），不是阈值复述
                        continue
                    hit.append(v)
                    break
            if hit:
                issues.append((r["tool"], d.relative_to(ROOT).as_posix(), hit))
    return issues


def main(argv=None):
    ensure_utf8_stdio()
    argv = argv or sys.argv[1:]
    rows = collect()
    if "--check" in argv:
        iss = check_drift(rows)
        strict=[x for x in iss if any("." in h for h in x[2])]
        weak=[x for x in iss if x not in strict]
        print(f"口径常数 {sum(len(r['consts']) for r in rows)} 个 / 复述点 {len(iss)} 处（数值 {len(strict)} / 计数 {len(weak)}）")
        for t, f, hit in strict:
            print(f"  [数值] {t:14s} {f:52s} {','.join(hit)}")
        for t, f, hit in weak:
            print(f"  [计数] {t:14s} {f:52s} {','.join(hit)}")
        return 0 if not strict else 1
    if "--md" in argv:
        print(render_md(rows))
        return 0
    for r in rows:
        print(f"{r['tool']:14s} docs/{r['doc']}  {len(r['consts'])} 项  {r['what']}")
        if not r["exists"]:
            print("  ! 脚本不存在")
    return 0


if __name__ == "__main__":
    sys.exit(main())
