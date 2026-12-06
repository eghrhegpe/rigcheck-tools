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

# 只有这些后缀的常量算「阈值」：`NO_GEOM_MOVED=20` 这种计数不该按数字去散文里搜（20 行/20 死兜底全是噪音）
THRESH_SUFFIX = ("_MIN", "_MAX", "_COVER", "_SHARE", "_W", "_FACTOR", "_MM", "_TOLERANCE", "_BINS", "_RATIO")

# 只把这些当「口径常数」抽（避免把路径/颜色/名单也算进来）
SKIP = {"PART_WORDS", "EYE_TOKENS", "AUX_PREFIXES", "SIDE_L", "SIDE_R", "ROOT", "HERE"}

# 「复述」不是看见数字就算：同一行必须有判据语义词，才算在讲阈值。
# 12-06 实测 20 处命中里 18 处是「8 项」「3D」「20 行」「0.5mm 焊」这类普通数字——
# 没有这层，--check 会长期红着没人看（狼来了）。
SEMANTIC = re.compile(
    r"(口径|阈值|判据|门禁|闸门|闸|判定|G[1-6]|EXPOSED|PARTIAL|COVERED|THIN|FAR|LEAK|"
    r"MAX_|MIN_|R_FACTOR|R\s*=\s*len|纯权重|错绑率|覆盖率)")


def _consts(path: Path):
    """AST 读模块级 UPPER_CASE 常量，literal_eval 得值。

    语法坏不再静默返回 {}（2026-12-06，docs/1033）：那会让该工具看起来「没有阈值可复述」，
    `--check` 于是判合格——检查器自己看不见脚本坏了，正是 P4 要收的那类假绿。
    这里让 SyntaxError 冒出去，由 collect() 记进 parse_err，verdict() 判 rc=2（拒绝执行）。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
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
        row = {"tool": tool, "doc": meta["doc"], "what": meta["what"],
               "exists": p.exists(), "consts": {}, "parse_err": ""}
        if p.exists():
            try:
                row["consts"] = _consts(p)
            except (SyntaxError, UnicodeDecodeError) as e:
                row["parse_err"] = f"{type(e).__name__}: {e}"
        rows.append(row)
    return rows


def verdict(rows, issues):
    """把「行 + 复述问题」判成 (rc, 分档)。纯函数：喂假 rows 就能测（test_regression）。

    rc 语义按仓库铁律：2 = 拒绝执行（规格表本身不可信，没资格判别人是否复述），
    1 = 有 authorize 性红线（数值型复述），0 = 通过。
    """
    missing = [r["tool"] for r in rows if not r["exists"]]
    broken = [(r["tool"], r["parse_err"]) for r in rows if r.get("parse_err")]
    strict = [x for x in issues if any("." in h for h in x[2])]
    weak = [x for x in issues if x not in strict]
    rc = 2 if (missing or broken) else (1 if strict else 0)
    return rc, missing, broken, strict, weak


def render_md(rows):
    lines = ["| 判据 | 权威文档 | 当前阈值 | 职责 |", "|---|---|---|---|"]
    for r in rows:
        kv = "、".join(f"`{k}={v}`" for k, v in r["consts"].items() if k.endswith(("_REV", "_MIN", "_MAX", "_COVER", "_MM", "_W", "_FACTOR", "_BINS", "_SHARE", "_TOLERANCE", "_MOVED")) or k.startswith(("MIN_", "MAX_")))
        lines.append(f"| `{r['tool']}` | `docs/{r['doc']}` | {kv or '—'} | {r['what']} |")
    return "\n".join(lines)


def hits_in_text(text: str, vals, tool: str) -> list:
    """在一段文本里找「阈值复述」。规则：数字命中 + 同行有判据语义词 + 不在命令行参数位。

    纯函数，给假文本就能测（test_regression 的 spec 段）。
    """
    out = []
    for v in vals:
        for m in re.finditer(r"(?<![\d.A-Za-z])" + re.escape(v) + r"(?![\d])", text):
            ctx = text[max(0, m.start() - 14):m.start()]
            if "--" in ctx:                      # 命令行参数（--deg 20 / --thr 2），不是复述
                continue
            ls = text.rfind("\n", 0, m.start()) + 1
            le = text.find("\n", m.end())
            line = text[ls: le if le >= 0 else len(text)]
            # 行首序号「3.」不是阈值（"### 3." / "3. xxx" / "- 3."）
            if text[m.end():m.end() + 1] == "." and re.fullmatch(r"\s*(?:[-*#]+\s*)?", text[ls:m.start()]):
                continue
            if re.match(r"\s*(?:mm|cm|°|度|%|％|倍|ms|帧)", text[m.end():m.end() + 3]):
                continue                          # 带单位的参数示例（0.1mm 焊 / 20° / 40%），不是阈值
            named = (tool in line or "run.py spec" in line
                     or (tool == "split_gate" and re.search(r"G[1-6]", line)))
            if not named:
                continue                          # 这一行根本没在讲这个工具 → 数字是别的事
            if not SEMANTIC.search(line):        # 同一行没有判据语义词 → 普通数字
                continue
            out.append(v)
            break
    return out


def check_drift(rows):
    """非权威文档里出现某工具阈值字面量 → 视为复述，报出来供收敛。"""
    scope = sorted((ROOT / "docs").glob("*.md"))
    scope += list((ROOT / ".agents" / "skills").rglob("*.md"))
    issues = []
    for r in rows:
        vals = [str(v) for k, v in r["consts"].items()
                if isinstance(v, (int, float)) and v not in (0, 1, 2, 12)
                and k != "PROBE_REV"
                and (k.endswith(THRESH_SUFFIX) or k.startswith(("MIN_", "MAX_")))]
        if not vals:
            continue
        for d in scope:
            num = d.name[:3] if d.parent.name == "docs" else ""
            if num == r["doc"] or num == "795":
                continue
            s = d.read_text(encoding="utf-8", errors="ignore")
            if r["tool"] not in s and "run.py spec" not in s:
                continue
            hit = hits_in_text(s, vals, r["tool"])
            if hit:
                issues.append((r["tool"], d.relative_to(ROOT).as_posix(), hit))
    return issues


def main(argv=None):
    ensure_utf8_stdio()
    argv = argv or sys.argv[1:]
    rows = collect()
    if "--check" in argv:
        iss = check_drift(rows)
        rc, missing, broken, strict, weak = verdict(rows, iss)
        # 先报「检查器自己不可信」——它比复述问题更严重：没有它，后面的 0 是假合格。
        for tool, err in broken:
            print(f"× 判据脚本语法坏，{tool}.py 解析不了（{err}）——rc=2，拒绝执行")
        for tool in missing:
            print(f"× 判据脚本不存在：{tool}.py——rc=2，拒绝执行（AUTHORITY 指向的是盘上事实）")
        print(f"口径常数 {sum(len(r['consts']) for r in rows)} 个 / 复述点 {len(iss)} 处（数值 {len(strict)} / 计数 {len(weak)}）")
        for t, f, hit in strict:
            print(f"  [数值] {t:14s} {f:52s} {','.join(hit)}")
        for t, f, hit in weak:
            print(f"  [计数] {t:14s} {f:52s} {','.join(hit)}")
        return rc
    if "--md" in argv:
        print(render_md(rows))
        return 0
    for r in rows:
        print(f"{r['tool']:14s} docs/{r['doc']}  {len(r['consts'])} 项  {r['what']}")
        if not r["exists"]:
            print("  ! 脚本不存在（--check 会判 rc=2）")
        if r.get("parse_err"):
            print(f"  ! 解析失败：{r['parse_err']}（--check 会判 rc=2）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
