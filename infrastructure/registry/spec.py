# -*- coding: utf-8 -*-
"""spec.py — 判据口径的唯一出口（纯 stdlib，不开 Blender）

为什么有它：文档里手抄「0.45 / 0.60 / 150mm」会在脚本改阈值那天变成假话
（docs/794 就是这本账：报告键名换了，文档还写着旧数）。所以阈值不写进散文，
只从脚本的模块级常量里读，文档只引用本命令的输出。

    python3 _rigcheck/run.py spec            # 人读
    python3 _rigcheck/run.py spec --md       # markdown 表（贴进 docs/795）
    python3 _rigcheck/run.py spec --check    # 查「谁在非权威文档里复述阈值」
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import ast
import json
import re
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT

from rigcheck_util import ensure_utf8_stdio, REPO_ROOT, follow_compat_alias  # noqa: E402
ROOT = REPO_ROOT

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
    "status_scan":  {"doc": "790", "what": "首屏判词优先级：BLOCKED > SPLIT_BLOCKED > 形变 > 阶段未知 > PASS"},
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


def tool_path(tool: str) -> Path:
    """工具源码路径：根 → 族目录 → 分层目录（台账是「键 → 文件」的唯一真源）。

    为什么改用 registry.script_file：族目录是**一级**子目录（mesh/ rig/ uv/ …），
    但分层后还有 tools/<类>/ 这种两级目录（tools/geometry/normals_audit.py）——
    只按 family_dirs 找会漏掉它们，于是该工具「没有阈值可复述」被 --check 判成合格
    （恒真空转的盲区）。script_file 走台账 + 族目录 + 分层目录，命中才认。
    """
    p = HERE / f"{tool}.py"
    if p.exists():
        return p
    try:
        import registry
        hit = registry.script_file(HERE, tool)
        if hit is not None and Path(hit).exists():
            # 族目录优先会命中兼容垫片（无 module 级常量）；AST 读阈值前跟到唯一实现
            return follow_compat_alias(Path(hit))
    except ImportError:                                  # 单文件拷出去跑时没有 registry
        return p
    return p


def collect():
    rows = []
    for tool, meta in AUTHORITY.items():
        p = tool_path(tool)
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


def strip_index_rows(text: str) -> str:
    """README 收录表行（`| [编号-标题](…) |`）不参与复述检查：索引摘要在讲「那篇讲了什么」。"""
    return "\n".join("" if l.startswith("| [`") else l for l in text.splitlines())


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


CONST_NAME = re.compile(r"\b([A-Z][A-Z0-9_]{2,})\b")
NUM = re.compile(r"(?<![\d.])(-?\d+(?:\.\d+)?)(?![\d])")


def named_consts(consts):
    """阈值型常量（与 --check 的取值口径一致）。"""
    return {k: v for k, v in consts.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
            and (k.endswith(THRESH_SUFFIX) or k.startswith(("MIN_", "MAX_")))}


def mismatches_in_text(text, consts, tool):
    """同一行写了常量名、又写了数字，但数字 ≠ 当前值 → 错值。

    这是「复述」之外的第二个维度：`hits_in_text` 只能发现「和当前值一样」的数字，
    文档里存着旧值（0.45 改成 0.46 之后还写 0.45）它看不见。常量名锚定补这一维：
    改常量 +1 后，任何写着 `MAX_VERT_SHARE=0.45` 的行会立刻被抓。
    """
    out = []
    for line in text.splitlines():
        # 常量名本身就够唯一（MAX_VERT_SHARE 全仓只有 split_gate 有），不要求同行点名工具
        for name in CONST_NAME.findall(line):
            if name not in consts:
                continue
            i = line.find(name)
            tail = line[i + len(name): i + len(name) + 32]
            m = NUM.search(tail)
            if not m:
                continue
            try:
                got = float(m.group(1))
            except ValueError:
                continue
            if abs(got - float(consts[name])) > 1e-9:
                out.append((name, consts[name], m.group(1), line.strip()[:60]))
                break
    return out


def selfcheck(rows):
    """自检：把每个判据的一个阈值 +1，必须被 mismatches_in_text 抓出来。

    返回 (bad, skipped)。

    不做这一步，「检查器坏了」和「文档干净」在输出里长得一样（都是 0）——
    R19-F4 的老账：恒真的判定比没有判定更坏。
    """
    bad, skipped = [], []
    for r in rows:
        consts = named_consts(r["consts"])
        if not consts:
            skipped.append(r["tool"])   # 判词型工具（rig_task/status_scan）本来就没有数值阈值
            continue
        name, val = next(iter(consts.items()))
        ok_txt = f"{r['tool']} {name} {val}"
        bump_txt = f"{r['tool']} {name} {val + 1}"
        if mismatches_in_text(ok_txt, r["consts"], r["tool"]):
            bad.append(f"{r['tool']}: 正确值 {name}={val} 被误报")
        if not mismatches_in_text(bump_txt, r["consts"], r["tool"]):
            bad.append(f"{r['tool']}: 常量改 +1（{val + 1}）未被检出——检查器不跟常量走")
    return bad, skipped


def check_mismatch(rows):
    """全库扫「常量名 + 错值」。返回 [(tool, file, detail)]。"""
    scope = sorted((ROOT / "docs").glob("*.md"))
    scope += list((ROOT / ".agents" / "skills").rglob("*.md"))
    out = []
    for r in rows:
        consts = named_consts(r["consts"])
        if not consts:
            continue
        for d in scope:
            num = d.name[:3] if d.parent.name == "docs" else ""
            if num == r["doc"] or num == "795":
                continue
            s = d.read_text(encoding="utf-8", errors="ignore")
            for name, want, got, snippet in mismatches_in_text(s, consts, r["tool"]):
                out.append((r["tool"], d.relative_to(ROOT).as_posix(),
                            f"{name}={got} 应为 {want} · {snippet}"))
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
            if d.name == "README.md":
                # README 是目录索引，它的收录行是「某篇讲了什么」的摘要，必然复述历史结论。
                # 拿它当判据表管会死循环：改一次摘要 → 并行会话重写 README 又覆盖回去。
                # 规则正文在 795，索引摘要不在管辖范围。
                s = strip_index_rows(s)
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
    if "--selfcheck" in argv:
        bad, skipped = selfcheck(rows)
        if skipped:
            print(f"· 无数值阈值、自检跳过：{', '.join(skipped)}")
        for b in bad:
            print(f"× {b}")
        print(f"spec 自检：{'OK' if not bad else 'FAIL'}（{len(rows)} 个判据，每个抽一个阈值 +1 必须被检出）")
        return 0 if not bad else 2
    if "--check" in argv:
        bad, _sk = selfcheck(rows)          # 自检先跑：检查器自己坏了，后面的 0 是假合格
        if bad:
            for b in bad:
                print(f"× 自检失败：{b}")
            print("× 检查器不可信 → rc=2，拒绝给出「文档干净」的结论")
            return 2
        iss = check_drift(rows)
        mis = check_mismatch(rows)
        rc, missing, broken, strict, weak = verdict(rows, iss)
        if mis:
            rc = max(rc, 1)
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
        for t, f, det in mis:
            print(f"  [错值] {t:14s} {f:52s} {det}")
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
