# -*- coding: utf-8 -*-
"""script_snapshot.py — 重构前的"现状快照"，防大统一改坏东西

锁两样东西：
1. **结构快照**：每个文件里每个函数的（签名, 函数体规范化哈希, 行数）。任何搬迁/合并只要
   函数体变了，--check 就报 CHANGED；纯搬家（同名同体）报 MOVED，可以接受。
2. **读取快照**：把 reports/ 下关键 JSON 里的数值字段抽成扁平 map，重构后读数必须逐位一致。

用法：
    python3 _rigcheck/script_snapshot.py --write            # 建快照（改动前跑）
    python3 _rigcheck/script_snapshot.py --check            # 验收（改动后跑，退出码=差异数上限1）
    python3 _rigcheck/script_snapshot.py --check --allow-move
"""
from pathlib import Path
import argparse
import ast
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import text_digest  # noqa: E402  摘要唯一实现
from infrastructure.inventory.script_audit import norm_body, walk, ROOT  # noqa: E402
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

SNAP = os.path.join(str(reports_root()), "script_snapshot.json")
# 默认只锁本任务链条上的文件：别人随手改的 1000 个脚本不该天天把闸门刷红
SCOPE = re.compile(r"^(core/|rigcheck_util\.py|hand_gate\.py"        # 核心层与共享层：改动影响面最大
                   r"|body_|anim_|rig_parts2|hip_|ref_proportions|hand_region|unify|proportion_)"
                   r"|^parts/")
ALL = False


def struct_snapshot():
    files, imports = _parse_all()
    stems = {}
    for rel in files:
        stems.setdefault(os.path.basename(rel)[:-3], []).append(rel)
    # 被 import 的本地模块：改它影响的是别人，不能因为"不在主链正则里"就不锁。
    used = set()
    for rel, names in imports.items():
        here = os.path.dirname(rel)
        for name in names:
            cands = stems.get(name.split(".")[-1], ())
            same = [q for q in cands if os.path.dirname(q) == here] or list(cands)
            for q in same:
                if q != rel:
                    used.add(q)
    out = {rel: v for rel, v in files.items()
           if ALL or SCOPE.search(rel) or rel in used}
    return out


def _parse_all():
    """一次遍历解析全仓：返回 ({rel: funcs}, {rel: 该文件 import 的模块点名})。

    分两趟做（先全量、再按范围裁）是因为范围里现在有"被谁 import"这一条，
    而它只能从全量的 import 表里反查——原先边遍历边过滤，物理上做不到。
    """
    files, imports = {}, {}
    for p in sorted(walk(ROOT)):
        rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
        if os.path.basename(rel) in ("script_audit.py", "script_snapshot.py"):
            continue
        try:
            tree = ast.parse(Path(p).read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            files[rel] = {"__parse__": "ERR"}
            continue
        funcs = {}
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                body = norm_body(n)
                h = text_digest(body, "sha1", short=12)
                # 原文哈希：与规范化口径无关。CHANGED 时用它归因——
                # src 同、body 变 ⇒ 是 norm_body 改了（口径变更），不是有人动了代码。
                src = text_digest(ast.unparse(n), "sha1", short=12)
                args = ",".join(a.arg for a in n.args.args)
                funcs[n.name] = [h, len(n.body), args, src]
        files[rel] = funcs
        names = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                names.update(a.name for a in n.names)
            elif isinstance(n, ast.ImportFrom) and n.module:
                names.add(n.module)
            elif isinstance(n, ast.ImportFrom) and n.level and not n.module:
                names.update(a.name for a in n.names)
        imports[rel] = names
    return files, imports


def readout_snapshot():
    """reports/*.json 里的标量读数，键 = 相对路径::点路径"""
    flat = {}

    def rec(prefix, v):
        if isinstance(v, dict):
            for k, x in v.items():
                rec(prefix + "." + str(k), x)
        elif isinstance(v, list):
            if len(v) > 60:      # 大表不逐项锁，锁长度 + 首尾各 3 项
                flat[prefix + ".__len__"] = len(v)
                v = v[:3] + v[-3:]
                for i, x in enumerate(v):
                    rec(prefix + "[%d]" % i, x)
                return
            for i, x in enumerate(v):
                rec(prefix + "[%d]" % i, x)
        elif isinstance(v, (int, float, str)) and not isinstance(v, bool):
            flat[prefix] = v

    rdir = str(reports_root())
    KEEP = ("unify_audit", "gauge_", "ref_proportions", "bind_gate",
            "verdict", "ledger", "baseline")
    for f in sorted(os.listdir(rdir)):
        if not f.endswith(".json") or f in ("script_snapshot.json",):
            continue
        if not any(k in f for k in KEEP):
            continue
        try:
            d = read_json(os.path.join(rdir, f))
        except (OSError, ValueError) as e:
            print("SKIP %s 读不了: %s" % (f, e))
            continue
        before = len(flat)
        rec(f, d)
        if len(flat) - before > 600:      # 单文件最多锁 600 个标量
            keep = list(flat.items())[:before + 600]
            flat.clear()
            flat.update(keep)
    return flat


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--allow-move", action="store_true")
    ap.add_argument("--all", action="store_true", help="锁全仓 1048 个文件（默认只锁主链）")
    a = ap.parse_args()
    global ALL
    ALL = a.all
    cur = dict(struct=struct_snapshot(), readout=readout_snapshot(), scope="all" if ALL else "mainchain")

    if a.write or not os.path.exists(SNAP):
        write_json(SNAP, cur)
        print("SNAPSHOT_WRITE files=%d funcs=%d readouts=%d" % (
            len(cur["struct"]), sum(len(v) for v in cur["struct"].values()), len(cur["readout"])))
        return

    old = read_json(SNAP)
    # 函数体哈希 → 位置索引，识别"搬家"
    old_body = {}
    for f, funcs in old["struct"].items():
        for name, t in funcs.items():
            h = t[0]
            old_body.setdefault(h, set()).add(f + "::" + name)
    changed, moved, missing, added, respec = [], [], [], [], []
    for f, funcs in cur["struct"].items():
        of = old["struct"].get(f)
        if of is None:
            added.append(f)
            continue
        for name, (h, n, args, src) in funcs.items():
            if name not in of:
                added.append(f + "::" + name)
            elif of[name][0] != h:
                osrc = (list(of[name]) + [None])[3]
                if osrc is not None and osrc == src:
                    # 原文一模一样、只有规范化哈希变了 ⇒ 是 norm_body 口径变更，不是有人改代码。
                    # 这类不算红，但必须显式列出来并重设基线（否则等于闸门悄悄失效）。
                    respec.append("%s::%s (body %s→%s, 原文未变)" % (f, name, of[name][0], h))
                elif old_body.get(h) and a.allow_move:
                    moved.append(f + "::" + name)
                else:
                    changed.append("%s::%s (body %s→%s)" % (f, name, of[name][0], h))
        for name in of:
            if name not in funcs:
                missing.append(f + "::" + name)
    for f in old["struct"]:
        if f not in cur["struct"]:
            missing.append(f)

    ro = []
    for k, v in old["readout"].items():
        cv = cur["readout"].get(k, "<gone>")
        if isinstance(v, float):
            if not isinstance(cv, float) or abs(cv - v) > 1e-9:
                ro.append("%s %s→%s" % (k, v, cv))
        elif cv != v:
            ro.append("%s %s→%s" % (k, v, cv))

    print("SNAPSHOT_CHECK changed=%d respec=%d missing=%d added=%d moved=%d readout_drift=%d" % (
        len(changed), len(respec), len(missing), len(added), len(moved), len(ro)))
    for tag, rows in (("RESPEC", respec), ("CHANGED", changed), ("MISSING", missing), ("READOUT", ro)):
        for r in rows[:12]:
            print("  %-8s %s" % (tag, r))
    if added:
        print("  ADDED(不判红) %d，例：%s" % (len(added), ", ".join(added[:3])))
    # ADDED 只提示不判红：其他会话随时在抽入新脚本，新件不该把闸门打开
    if respec:
        print("  RESPEC 是规范化口径变更（原文未变）；确认后跑 --write 重设基线")
    bad = len(changed) + len(missing) + len(ro)
    print("VERDICT", "PASS" if bad == 0 else "FAIL")
    raise SystemExit(emit_rc(0 if bad == 0 else 1))


if __name__ == "__main__":
    main()
