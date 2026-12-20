# -*- coding: utf-8 -*-
"""script_audit.py — 工具仓「大统一」用的现状盘点（纯 python，不需要 Blender）

数的是四件事，别猜：
1. **规模**：脚本数 / LOC / 有无 docstring / 是否要 bpy（能不能离开 Blender 跑）
2. **重复实现**：把每个函数体规范化（去注释、去 docstring、压空白、抹掉局部变量名）
   后做哈希；同哈希跨文件出现 = 真副本，不是"看着像"
3. **入口方言**：`sys.argv.index("--")` / argparse / 自定义 / 无入口 各多少种；
   判决输出（VERDICT/PASS/FAIL/JSON/RESULT）有多少种写法——这是能不能统一收口的硬指标
4. **账实一致性**：台账 TOOLS 里登记了但文件不在、文件在但没登记

用法：
    python3 _rigcheck/script_audit.py [--json reports/script_unify.json] [--top 20]
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from pathlib import Path
import argparse
import ast
import io
import json
import os
import subprocess
import re
import sys
from collections import Counter, defaultdict

ROOT = str(TOOL_REPO_ROOT)
from proc_io import write_json, run_capture, git_argv  # noqa: E402
from paths_hash import REPORTS_DIRNAME, VOLUME_DIST, text_digest, reports_root  # noqa: E402  摘要/报告根唯一实现
# archive/ 是墓地（archive/dead_tools/<日期>/）：归档的件不该继续算进"盘上脚本数"，
# 否则归档等于没减量。_archive 是历史口径，一并留着。
SKIP_DIRS = {REPORTS_DIRNAME, ".git", "__pycache__", ".work", "_archive", "archive", VOLUME_DIST}


def _git_ignored(paths):
    """仓库自己 ignore 掉的文件不参与审计（`_b4old_*.py` 这类 A/B 旧体基线是现落盘的 scratch）。

    批31 发现：`_b4old_script_snapshot.py` 明明在 `.gitignore` 里，审计照样把它和
    `script_snapshot.py` 配成一组 DUP —— 台账数的是「仓库」，不是「工作区垃圾」。
    """
    if not paths:
        return set()
    try:
        p = run_capture(git_argv(ROOT, "check-ignore", "--stdin"), input="\n".join(paths), timeout=60)
        return {l.strip() for l in p.stdout.splitlines() if l.strip()}
    except Exception:
        return set()


def walk(root):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for f in filenames:
            if f.endswith(".py"):
                out.append(os.path.join(dirpath, f))
    ign = _git_ignored(out)
    for p in out:
        if p in ign:
            continue
        yield p


def norm_body(node):
    """函数体规范化：抹掉名字/常量细节，只留结构 + 调用，用于跨文件比对"同一段逻辑" """
    def dump(n):
        if isinstance(n, ast.Name):
            return "ID"
        if isinstance(n, ast.Constant):
            # 常量必须保留：否则所有「阈值分类器」都被判成同一段代码
            return "C:%r" % (n.value,)
        if isinstance(n, ast.Attribute):
            return dump(n.value) + "." + n.attr      # 属性名保留：o.scale 与 o.rotation 不是一回事
        if isinstance(n, ast.Call):
            # 关键字实参必须留名：`snap(o)` 与 `snap(o, world=False)` 是两段逻辑，
            # 早先 keywods 统一掉成 `keyword()`，这类差异被抹平成了"同一段代码"。
            return ("CALL(" + dump(n.func) + "," + ",".join(dump(a) for a in n.args)
                    + ("," + ",".join("KW:%s=%s" % (k.arg, dump(k.value)) for k in n.keywords)
                       if n.keywords else "") + ")")
        if isinstance(n, ast.Assert):
            # 断言必须带载荷：否则「四条 assert 的测试」全部塌成 ASSERT()，
            # 互不相干的两个测试会被判成一份副本（2026-12-11 实证：8 个测试并成一组）。
            return "ASSERT(" + dump(n.test) + (("," + dump(n.msg)) if n.msg else "") + ")"
        if isinstance(n, ast.JoinedStr):
            return "F(" + ",".join(dump(v) for v in n.values) + ")"
        if isinstance(n, ast.FormattedValue):
            return "FV(" + dump(n.value) + ")"
        if isinstance(n, ast.BinOp):
            return "B(" + dump(n.left) + type(n.op).__name__ + dump(n.right) + ")"
        if isinstance(n, ast.Compare):
            return "CMP(" + ",".join(dump(x) for x in [n.left] + n.comparators) + ")"
        if isinstance(n, ast.Subscript):
            # 下标要留：a["head"] 与 a["tail"] 不是同一处取值
            return "SUB(" + dump(n.value) + "," + dump(n.slice) + ")"
        if isinstance(n, (ast.For, ast.While)):
            return type(n).__name__ + "(" + ",".join(dump(x) for x in n.body) + ")"
        if isinstance(n, ast.If):
            return "IF(" + ",".join(dump(x) for x in n.body) + "|" + ",".join(dump(x) for x in n.orelse) + ")"
        if isinstance(n, ast.Assign):
            return "ASG(" + ",".join(dump(t) for t in n.targets) + "=" + dump(n.value) + ")"
        if isinstance(n, ast.AugAssign):
            return "AASG(" + dump(n.target) + type(n.op).__name__ + dump(n.value) + ")"
        if isinstance(n, ast.AnnAssign):
            return "NASG(" + dump(n.target) + (("=" + dump(n.value)) if n.value else "") + ")"
        if isinstance(n, ast.Expr):
            return "E(" + dump(n.value) + ")"
        if isinstance(n, ast.With):
            return "WITH(" + dump(n.items[0].context_expr) + "," + ",".join(dump(x) for x in n.body) + ")"
        if isinstance(n, ast.Try):
            return ("TRY(" + ",".join(dump(x) for x in n.body) + "|"
                    + ",".join(dump(h) for h in n.handlers) + ")")
        if isinstance(n, ast.ExceptHandler):
            return "EXC(" + ",".join(dump(x) for x in n.body) + ")"
        if isinstance(n, ast.BoolOp):
            return "BOOL(" + ",".join(dump(v) for v in n.values) + ")"
        if isinstance(n, ast.UnaryOp):
            return "UN(" + dump(n.operand) + ")"
        if isinstance(n, ast.Lambda):
            return "LAMBDA"
        if isinstance(n, ast.Return):
            return "RET(" + (dump(n.value) if n.value else "") + ")"
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return "DEF(" + ",".join(dump(x) for x in n.body) + ")"
        if isinstance(n, (ast.List, ast.Tuple, ast.Set)):
            return "SEQ(" + ",".join(dump(x) for x in n.elts) + ")"
        if isinstance(n, ast.Dict):
            return "DICT(" + ",".join(dump(v) for v in n.values) + ")"
        if isinstance(n, ast.comprehension):
            return "COMP"
        if isinstance(n, ast.arguments):
            return "ARGS"
        body = []
        for field in ("body", "orelse", "finalbody", "handlers"):
            v = getattr(n, field, None)
            if isinstance(v, list):
                for x in v:
                    body.append(dump(x))
        return type(n).__name__ + "(" + ",".join(body) + ")"
    return dump(node)


def analyse(path):
    src = Path(path).read_text(encoding="utf-8", errors="replace")
    info = dict(file=os.path.relpath(path, ROOT), loc=len(src.splitlines()), ok=True)
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        info.update(ok=False, err=str(e))
        return info, []
    info["doc"] = (ast.get_docstring(tree) or "").strip().split("\n")[0][:120]
    info["bpy"] = bool(re.search(r"^\s*import bpy|^\s*from bpy", src, re.M))
    info["argparse"] = "argparse" in src
    info["dashdash"] = 'sys.argv.index("--")' in src or 'sys.argv.index(\'--\')' in src
    info["argv"] = "sys.argv" in src
    info["main"] = any(isinstance(n, ast.FunctionDef) and n.name == "main" for n in tree.body)
    info["verdict_words"] = sorted(set(re.findall(r"\b(VERDICT|PASS|FAIL|SKIP|OK|RESULT|JSON|GATE|RISK)\b", src)))
    info["writes"] = bool(re.search(r"open\([^)]*[\"']w|write_text|save_as_mainfile|export_scene", src))
    # BVH 建树点：FromPolygons 是「炸三角+建树」的统一动作，各处自己写一份闭包
    # （`def tr(...)`）就会分叉。这里只清点"还有多少处、多少种体"，不判红。
    sites = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and "FromPolygons" in ast.unparse(n.func):
            owner = None
            for m in ast.walk(tree):
                if isinstance(m, ast.FunctionDef) and m.lineno <= n.lineno <= m.end_lineno:
                    if owner is None or m.lineno > owner.lineno:
                        owner = m
            sites.append((owner.name if owner else "<module>",
                          text_digest(re.sub(r"\s+", "", ast.unparse(owner)), "md5", short=8)
                          if owner else "-"))
    info["bvh_sites"] = sites
    funcs = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and len(n.body) >= 4:
            funcs.append((n.name, hash(norm_body(n)), len(n.body), n.lineno))
    info["nested"] = nested_closure(tree)
    info["dead"] = dead_after_terminal(tree)
    return info, funcs


def _bound_names(fn):
    """函数绑定的名字：参数 + 体内赋值/for/with/except 目标（用于判自由变量）。"""
    b = {a.arg for a in list(getattr(fn.args, "posonlyargs", [])) + fn.args.args + fn.args.kwonlyargs}
    for a in (fn.args.vararg, fn.args.kwarg):
        if a is not None:
            b.add(a.arg)
    for n in ast.walk(fn):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            b.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n is not fn:
            b.add(n.name)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            b.add(n.name)
    return b


def nested_closure(tree):
    """{(name, lineno): [被闭包捕获的外层名]} —— 只记嵌在别的函数里、且真的读外层局部量的函数。

    为什么要分这一档：嵌套函数若读外层变量，它就不是"可以搬走的一份副本"——
    搬到 core 里要么加参数（改调用约定），要么失败。不做这个区分，台账会把
    "闭包里的临时工具"和"真副本"混成一个数字，收敛方向就变模糊了。
    """
    out = {}
    def visit(node, stack):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                own = _bound_names(ch)
                loads = {n.id for n in ast.walk(ch) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
                outer = set().union(*stack) if stack else set()
                cap = sorted((loads - own) & outer)
                out[(ch.name, ch.lineno)] = cap
                visit(ch, stack + [own])
            else:
                visit(ch, stack)
    visit(tree, [])
    return out


def dead_after_terminal(tree):
    """函数体顶层里 `return`/`raise` 之后还有语句 → 死代码。

    收敛时代的典型副作用：把一份实现搬进 core，删了定义却留下函数体（缩进没动，
    于是变成别人 `return` 之后的尸体）。语法合法、`py_compile` 全绿、跑起来也不报错，
    只有 AST 看得见。只查函数体顶层语句，不下探分支——`if/else` 各带 return 是正常多出口。
    """
    out = []
    for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        for i, st in enumerate(fn.body[:-1]):
            if isinstance(st, (ast.Return, ast.Raise)):
                out.append((fn.name, fn.lineno, fn.body[i + 1].lineno))
                break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="reports/script_unify.json")
    ap.add_argument("--top", type=int, default=15)
    a = ap.parse_args()

    # 收敛期最容易犯的错：删了本地副本、忘了补 import（NameError 只在跑到那行才炸）
    CORE_API = ("seg_dist", "dseg", "sole_z", "skirt_pairs", "_skirt_pairs",
                "evald", "evald_full", "_evald", "load_rig", "load_rig_dom", "dominants")
    import_guard = []
    infos, fhash = [], defaultdict(list)
    for p in sorted(walk(ROOT)):
        info, funcs = analyse(p)
        try:
            _src = Path(p).read_text(encoding="utf-8", errors="replace")
        except OSError:
            _src = ""
        if _src:
            _defined = set(re.findall(r"^\s*(?:def|class)\s+(\w+)", _src, re.M))
            _defined |= set(re.findall(r"^\s*(\w+)\s*=", _src, re.M))
            _imported = set()
            try:
                for _n in ast.walk(ast.parse(_src)):      # 用 AST，多行括号 import 才认得出
                    if isinstance(_n, ast.ImportFrom):
                        _imported.update(a.asname or a.name for a in _n.names)
                    elif isinstance(_n, ast.Import):
                        _imported.update((a.asname or a.name).split(".")[0] for a in _n.names)
            except SyntaxError:
                pass
            for name in CORE_API:
                if re.search(r"(?<![\w.])%s\s*\(" % re.escape(name), _src) \
                        and name not in _defined and name not in _imported:
                    import_guard.append(dict(file=info["file"], name=name))
        infos.append(info)
        for name, h, n, ln in funcs:
            cap = info["nested"].get((name, ln))
            fhash[h].append((info["file"], name, n, bool(cap)))   # 末位 = 闭包（读外层局部量）

    files = [i for i in infos if i["ok"]]
    dead_code = [dict(file=i["file"], func=d[0], def_line=d[1], dead_line=d[2])
                 for i in infos for d in i.get("dead") or []]
    total_loc = sum(i["loc"] for i in files)
    all_groups = {h: v for h, v in fhash.items() if len({x[0] for x in v}) >= 2}
    # 闭包档：组内每一处都读外层局部量 ⇒ 不是"能搬走的一份副本"，搬走就得改调用约定。
    # 单列出来，不混进"可收敛"的数字里（2026-12-11 口径 v4）。
    closure_groups = {h: v for h, v in all_groups.items() if all(x[3] for x in v)}
    dup_groups = {h: v for h, v in all_groups.items() if h not in closure_groups}
    dup_files = {x[0] for v in dup_groups.values() for x in v}
    dup_loc = sum(i["loc"] for i in files if i["file"] in dup_files)

    # 台账读 registry，不读源码文本。此前这里是正则 `TOOLS["x"] = {...}`，
    # 只认「追加式」写的那 200 条，dict 字面量里的 165 条全漏 —— 于是「台账 200 条 /
    # 未登记 961」这个数一直是错的（真实 365 / 712）。同一个台账被两份代码各解释一遍，必错。
    try:
        import registry
        ledger = {k: (m.get("file") or "") for k, m in registry.tools().items()}
    except Exception as e:                              # noqa: BLE001
        print("WARN 台账读不到（registry/rigcheck_tools）: %s" % e)
        ledger = {}
    led_files = {v for v in ledger.values()}
    on_disk = {i["file"] for i in files}
    unregistered = sorted(on_disk - led_files)
    # 「登记了但文件不在」要按**盘上存在性**判，不能拿审计解析集合作差：
    # parse_fail 的脚本（rig_build_lian.py）和非 .py（spring_node/penetrate.mjs）本来就不在解析集里，
    # 那样会报成"台账指向不存在的文件"，其实是审计自己没读它。
    missing = sorted(f for f in led_files if not os.path.exists(os.path.join(ROOT, f)))

    # 同名函数跨文件出现（能力重复的直接证据）
    same_name = defaultdict(set)
    for h, v in fhash.items():
        for f, n, *_ in v:
            same_name[n].add(f)
    # 类别划分：测试 / 渲染 / probe / 动画 / 文档台账 / 核心库(无 main)
    def cat(f):
        b = os.path.basename(f)
        if b.startswith("test_") or "/tests/" in f:
            return "test"
        if re.match(r"(render|shot|view|draw|viz|sheet)", b):
            return "render"
        if re.match(r"(probe|diag|dbg|scan|inspect|dump|audit|check|chk)", b):
            return "probe"
        if re.match(r"(anim|ik|walk|run_|pose|fk)", b):
            return "anim"
        if re.match(r"(doc|ledger|table|index|archive|skill|adr)", b):
            return "docs"
        return "tool"
    bycat = Counter(cat(i["file"]) for i in files)
    loc_cat = Counter()
    for i in files:
        loc_cat[cat(i["file"])] += i["loc"]
    prefix = Counter(os.path.basename(i["file"]).split("_")[0] for i in files)

    # 核心几何/权重函数的副本（真正该合的那批，排除测试脚手架）
    CORE = ("seg_dist", "nearest_bone", "point_seg", "dist_seg", "bone_segs", "bone_A0",
            "world_co", "evald", "eval_verts", "ramp", "pick", "skirt_pairs", "sole_of",
            "wmat", "bone_available", "dom_group", "ownership")
    core_dup = {}
    for h, v in fhash.items():
        fs = sorted({x[0] for x in v})
        nm = v[0][1]
        if nm in CORE and len(fs) >= 2:
            core_dup.setdefault(nm, set()).update(fs)
    hot = sorted(((n, len(fs)) for n, fs in same_name.items() if len(fs) >= 3),
                 key=lambda x: -x[1])[:a.top]

    rep = dict(
        files=len(files), parse_fail=len(infos) - len(files), loc=total_loc,
        no_doc=sum(1 for i in files if not i.get("doc")),
        need_bpy=sum(1 for i in files if i["bpy"]),
        pure_python=sum(1 for i in files if not i["bpy"]),
        dashdash=sum(1 for i in files if i["dashdash"]),
        argparse=sum(1 for i in files if i["argparse"]),
        has_main=sum(1 for i in files if i["main"]),
        verdict_vocab=dict(Counter(w for i in files for w in i["verdict_words"]).most_common()),
        dup_func_groups=len(dup_groups),
        dup_closure_groups=len(closure_groups),
        dup_closure_names=sorted(Counter(x[1] for v in closure_groups.values() for x in v).items(), key=lambda kv: -kv[1])[:10],
        dup_files=len(dup_files),
        dup_loc=dup_loc,
        dup_ratio=round(dup_loc / max(1, total_loc), 3),
        dead_code=dead_code,
        unregistered=len(unregistered),
        ledger_missing_files=len(missing),
        hot_same_name=[dict(name=n, files=k) for n, k in hot],
        by_category=dict(bycat), loc_by_category=dict(loc_cat),
        prefix_top=dict(prefix.most_common(18)),
        core_dup={k: sorted(v) for k, v in core_dup.items()},
        import_guard=import_guard,
    )
    print("SCALE files=%d loc=%d need_bpy=%d pure_python=%d no_doc=%d parse_fail=%d" % (
        rep["files"], rep["loc"], rep["need_bpy"], rep["pure_python"], rep["no_doc"], rep["parse_fail"]))
    print("ENTRY dashdash=%d argparse=%d has_main=%d（口径互不覆盖，说明至少有 %d 种入口写法）" % (
        rep["dashdash"], rep["argparse"], rep["has_main"],
        len({(i["dashdash"], i["argparse"], i["main"]) for i in files})))
    print("DUP 函数级真副本组=%d 涉及文件=%d 这些文件共 %d 行（占 %.0f%%）；另有闭包档 %d 组（读外层局部量，搬不走）" % (
        rep["dup_func_groups"], rep["dup_files"], rep["dup_loc"], rep["dup_ratio"] * 100,
        rep.get("dup_closure_groups", 0)))
    print("LEDGER 台账 %d 条，盘上 %d 个脚本（递归，含 core/probe/tests）：未登记 %d，台账指向不存在的文件 %d" % (
        len(ledger), len(on_disk), rep["unregistered"], rep["ledger_missing_files"]))
    print("IMPORT_GUARD 用了 core API 但没 import 的：%d %s" % (
        len(import_guard), import_guard[:6]))
    sites = [x for i in files if i["file"] != "core/skirt_bvh.py" for x in i.get("bvh_sites", [])]
    tr_like = [x for x in sites if x[0] in ("tr", "_tr", "bvh", "_bvh")]
    print("BVH_BUILD 建树点 %d 处 / %d 种函数体（不含唯一实现 core/skirt_bvh.py）；其中叫 tr 的 %d 处（%d 个不同体）" % (
        len(sites), len({h for _, h in sites}), len(tr_like), len({h for _, h in tr_like})))
    print("DEAD_CODE return/raise 之后还有语句的函数：%d %s" % (
        len(dead_code), [(d["file"], d["func"]) for d in dead_code[:6]]))
    print("CATEGORY %s（行数 %s）" % (rep["by_category"], rep["loc_by_category"]))
    print("PREFIX %s" % rep["prefix_top"])
    print("CORE_DUP " + ", ".join("%s×%d" % (k, len(v)) for k, v in sorted(core_dup.items(), key=lambda x: -len(x[1]))[:10]))
    print("VOCAB 判决词频：%s" % rep["verdict_vocab"])
    print("HOT 同名函数跨文件出现 top：")
    for n, k in hot:
        print("   %-24s %d 个文件" % (n, k))
    print("TOP 副本组（同一段函数体出现在多个文件）")
    rows = sorted(dup_groups.values(), key=lambda v: -len(v))
    for g in rows[:8]:
        names = Counter(x[1] for x in g).most_common(1)[0][0]
        print("   %-22s × %d 处：%s" % (names, len(g), ", ".join(sorted({x[0] for x in g})[:4])))
    os.makedirs(reports_root(), exist_ok=True)
    out = os.path.join(ROOT, a.json)
    write_json(out, dict(report=rep, unregistered=unregistered, ledger_missing=missing,
                         dup_groups=[dict(func=(_nm := Counter(x[1] for x in g).most_common(1)[0][0]),
                                          n=len(g), names=[k for k, _ in Counter(x[1] for x in g).most_common(4)],
                                          files=sorted({x[0] for x in g}))
                                     for g in rows[:200]]), indent=1)
    print("JSON", out)


if __name__ == "__main__":
    main()
