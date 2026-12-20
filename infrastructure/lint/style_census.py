# -*- coding: utf-8 -*-
"""style_census.py — 优雅度普查（只读，不出判词）。同一把尺子可量外来树。

    python3 _rigcheck/style_census.py                  # 本仓 _rigcheck 根级
    python3 _rigcheck/style_census.py --tree <dir>     # 外来树（递归）
    python3 _rigcheck/style_census.py --json out.json

为什么是"普查"不是"判据"：这里每个指标都能刷分（把函数拆碎、把注释灌满），
一进钩子就会有人为了绿去刷。它的用途是**看形状**：哪个文件是象、哪类重复在长。
真正的判据是行为层的（fuzz_census / toollint），不是这里的数字。
"""
from __future__ import annotations

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
from paths_hash import text_digest  # noqa: E402  摘要唯一实现

import argparse
import ast
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]


def files_of(root: Path, recursive: bool):
    if recursive:
        it = root.rglob("*.py")
        return [p for p in it if p.name != "__init__.py" and ".git" not in p.parts]
    try:
        import registry
        paths = registry.script_paths(root)
    except Exception:  # noqa: BLE001
        paths = sorted(root.glob("*.py"))
    return [p for p in paths if p.name != "__init__.py" and ".git" not in p.parts]


def norm_body(node):
    body = [n for n in node.body
            if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                    and isinstance(n.value.value, str))]
    return text_digest(ast.dump(ast.Module(body=body, type_ignores=[])), "sha1", short=12)


def depth(node, d=0):
    best = d
    for ch in ast.iter_child_nodes(node):
        if isinstance(ch, (ast.If, ast.For, ast.While, ast.With, ast.Try,
                           ast.AsyncFor, ast.AsyncWith)):
            best = max(best, depth(ch, d + 1))
        else:
            best = max(best, depth(ch, d))
    return best


def branches(node):
    return sum(1 for n in ast.walk(node) if isinstance(n, (ast.If, ast.For, ast.While, ast.Try, ast.BoolOp, ast.IfExp)))


def toks(node):
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            out.append("N")
        elif isinstance(n, ast.Attribute):
            out.append("A." + n.attr if len(n.attr) < 12 else "A")
        elif isinstance(n, ast.Constant):
            out.append("C:" + type(n.value).__name__)
        else:
            out.append(type(n).__name__)
    return out


def jac(a, b):
    sa, sb = set(a), set(b)
    return len(sa & sb) / max(1, len(sa | sb))


IO_CALLS = {"read_text", "read_bytes", "write_text", "write_bytes", "mkdir", "glob", "rglob",
            "open", "run", "Popen", "check_output", "load", "dump", "loads", "dumps", "iterdir",
            "listdir", "scandir", "unlink", "rename", "copy", "copyfile", "makedirs", "urlopen",
            "system", "popen"}
SKIP_NAMES = {"main", "__init__", "setUp", "tearDown"}
MAGIC_SKIP = {0, 1, 2, 3, -1, 10, 100, 0.0, 1.0, 0.5}


def census(root: Path, recursive: bool) -> dict:
    srcs = files_of(root, recursive)
    rows, trees = [], {}
    for p in srcs:
        try:
            s = p.read_text(encoding="utf-8", errors="replace")
            t = ast.parse(s)
        except SyntaxError:
            continue
        trees[p] = t
        fns = []
        for n in ast.walk(t):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fns.append({
                    "name": n.name, "line": n.lineno, "len": (n.end_lineno or n.lineno) - n.lineno + 1,
                    "args": len([a for a in n.args.args if a.arg != "self"]) + len(n.args.kwonlyargs),
                    "depth": depth(n), "branch": branches(n), "body_hash": norm_body(n),
                    "toks": toks(n),
                })
        rows.append({"file": p.name, "lines": s.count("\n") + 1,
                     "code": sum(1 for l in s.splitlines() if l.strip() and not l.strip().startswith("#")),
                     "comments": sum(1 for l in s.splitlines() if l.strip().startswith("#")),
                     "long120": sum(1 for l in s.splitlines() if len(l) > 120),
                     "fns": fns})

    allfn = [(r["file"], f) for r in rows for f in r["fns"]]
    # 近重复函数体（≥12 行，归一化逐字相同）
    bodies = defaultdict(list)
    for r in rows:
        for f in r["fns"]:
            if f["len"] >= 12:
                bodies[f["body_hash"]].append((r["file"], f["name"], f["line"], f["len"]))
    dups = {h: v for h, v in bodies.items() if len(v) > 1}

    # 同名 + 结构相似（≥10 行，Jaccard ≥0.75）
    byname = defaultdict(list)
    for r in rows:
        for f in r["fns"]:
            if f["len"] >= 10 and f["name"] not in SKIP_NAMES:
                byname[f["name"]].append((r["file"], f))
    name_clusters = []
    for name, group in byname.items():
        if len(group) < 3:
            continue
        used, cl = set(), []
        for i, (pf, fa) in enumerate(group):
            if i in used:
                continue
            cur = [f"{pf}:{fa['line']}({fa['len']})"]
            used.add(i)
            for j in range(i + 1, len(group)):
                if j not in used and jac(fa["toks"], group[j][1]["toks"]) >= 0.75:
                    cur.append(f"{group[j][0]}:{group[j][1]['line']}({group[j][1]['len']})")
                    used.add(j)
            if len(cur) > 1:
                cl.append(cur)
        if cl:
            name_clusters.append({"name": name, "copies": len(group),
                                  "similar": sum(len(c) for c in cl), "clusters": cl[:3]})
    name_clusters.sort(key=lambda x: -x["similar"])

    # import 期真 I/O（只算被 import 的文件）
    stems = {p.stem for p in srcs}
    imported = set()
    for p, t in trees.items():
        for n in ast.walk(t):
            if isinstance(n, ast.Import):
                for al in n.names:
                    if al.name.split(".")[0] in stems:
                        imported.add(al.name.split(".")[0])
            elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
                if n.module.split(".")[0] in stems:
                    imported.add(n.module.split(".")[0])
    side = []
    for p, t in trees.items():
        if p.stem not in imported:
            continue
        for n in t.body:
            if isinstance(n, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
                continue
            if isinstance(n, ast.If) and "__main__" in ast.dump(n.test):
                continue
            for c in ast.walk(n):
                if isinstance(c, ast.Call):
                    f = c.func
                    nm = f.attr if isinstance(f, ast.Attribute) else (getattr(f, "id", ""))
                    if nm in IO_CALLS:
                        side.append((p.name, n.lineno, nm))
                        break

    # 数值字面量散布
    c = Counter()
    for t in trees.values():
        for n in ast.walk(t):
            if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
                if n.value not in MAGIC_SKIP:
                    c[n.value] += 1

    pub = doc = 0
    for t in trees.values():
        for n in ast.walk(t):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("_"):
                pub += 1
                b = n.body[0] if n.body else None
                if isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant) and isinstance(b.value.value, str) and len(b.value.value) > 30:
                    doc += 1

    return {
        "files": len(rows),
        "lines": sum(r["lines"] for r in rows),
        "median_file": _pct([r["lines"] for r in rows], .5),
        "p90_file": _pct([r["lines"] for r in rows], .9),
        "big_files": sorted(((r["lines"], r["file"]) for r in rows), reverse=True)[:10],
        "fns": len(allfn),
        "median_fn": _pct([f["len"] for _, f in allfn], .5),
        "p90_fn": _pct([f["len"] for _, f in allfn], .9),
        "p99_fn": _pct([f["len"] for _, f in allfn], .99),
        "big_fns": sorted(((f["len"], f"{pf}:{f['line']} {f['name']}", f["args"], f["depth"], f["branch"])
                           for pf, f in allfn), reverse=True)[:10],
        "deep4": sum(1 for _, f in allfn if f["depth"] >= 4),
        "args6": sum(1 for _, f in allfn if f["args"] >= 6),
        "dup_bodies": {k: v for k, v in sorted(dups.items(), key=lambda kv: -len(kv[1]))[:6]},
        "dup_body_groups": len(dups),
        "dup_body_fns": sum(len(v) for v in dups.values()),
        "name_clusters": name_clusters[:10],
        "side_effects": side,
        "imported_files": len(imported),
        "magic": c.most_common(10),
        "doc_cov": (doc, pub),
        "long120": sum(r["long120"] for r in rows),
        "comment_ratio": round(sum(r["comments"] for r in rows) / max(1, sum(r["code"] for r in rows)), 3),
        "mains": sum(1 for _, f in allfn if f["name"] == "main"),
        "big_mains": sum(1 for _, f in allfn if f["name"] == "main" and f["len"] > 80),
    }


def _pct(vals, q):
    vals = sorted(vals)
    return vals[min(len(vals) - 1, int(len(vals) * q))] if vals else 0


def show(label, d):
    print(f"\n## {label}")
    print(f"文件 {d['files']} / {d['lines']} 行；中位 {d['median_file']} / p90 {d['p90_file']}")
    print("最大文件：" + "，".join(f"{n}({L})" for L, n in d["big_files"][:6]))
    print(f"函数 {d['fns']}；中位 {d['median_fn']} / p90 {d['p90_fn']} / p99 {d['p99_fn']}")
    for L, tag, a, dp, br in d["big_fns"][:6]:
        print(f"  {L:4d} 行 {tag}  args={a} depth={dp} branch={br}")
    print(f"嵌套≥4 {d['deep4']}（{100*d['deep4']/max(1,d['fns']):.1f}%）｜参数≥6 {d['args6']}"
          f"（{100*d['args6']/max(1,d['fns']):.1f}%）｜main>80 行 {d['big_mains']}/{d['mains']}")
    print(f"近重复函数体 {d['dup_body_groups']} 组 / {d['dup_body_fns']} 个函数")
    for nc in d["name_clusters"][:6]:
        print(f"  同名簇 {nc['name']}: {nc['copies']} 份中 {nc['similar']} 份结构相似")
    print(f"import 期真 I/O：{len(d['side_effects'])} 处 / 被 import 的 {d['imported_files']} 个文件 {d['side_effects'][:4]}")
    print(f"数值字面量 Top：{d['magic'][:6]}")
    print(f"公开函数 docstring>30 字：{d['doc_cov'][0]}/{d['doc_cov'][1]}"
          f"（{100*d['doc_cov'][0]/max(1,d['doc_cov'][1]):.1f}%）｜行长>120 {d['long120']} 行｜注释/代码 {d['comment_ratio']}")


def main(argv=None):
    sys.path.insert(0, str(HERE))
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()   # GBK 控制台/管道下 ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    ap = argparse.ArgumentParser(description="优雅度普查（只读）")
    ap.add_argument("--tree", metavar="DIR", help="外来树（递归扫）")
    ap.add_argument("--json", metavar="PATH")
    a = ap.parse_args(argv)
    if a.tree:
        d = census(Path(a.tree), recursive=True)
        show(Path(a.tree).name, d)
    else:
        d = census(HERE, recursive=False)
        show("本仓 _rigcheck 规范脚本", d)
    if a.json:
        write_json(Path(a.json), d, indent=1, default=str)
        print(f"→ {a.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
