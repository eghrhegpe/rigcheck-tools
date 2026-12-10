# -*- coding: utf-8 -*-
"""verdict_plan.py — B4 第三批：谁该接 `RESULT` 末行，**跑出来**再决定，不靠猜。

背景：`verdictify.py` 能改文件，但"该不该改"上一批判据只有静态的（唯一 sys.exit）。
`sys.exit(main())` 这种 362 个，静态看不出 main 会返什么、下游有没有人 grep 它的 stdout。
所以这里换个顺序：**先在隔离副本里把脚本跑两遍**，能稳定给出 0/1/2 的才进候选。

隔离：`git worktree`（只含 tracked 文件，22M）。代价是缺资产的那批在这里必然失败——
那不是缺陷，正是"跑不起来的先不动"的筛子。

用法：
    python3 verdict_plan.py --worktree /tmp/b4w            # 建 worktree 并跑两遍，出 reports/verdict_plan.json
    python3 verdict_plan.py --worktree /tmp/b4w --ab <file...>   # 已转换的文件做真 A/B

判定"可接"（全满足）：
    rc ∈ {0,1,2}（97/124/137 那种自己崩了的不算，跑不稳的不算）
    两遍 rc 与 stdout 完全一致（否则这脚本本身就不可复现，接出口只会放大噪声）
    stdout 里没有现成 `RESULT ` 行
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import io
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.abspath(__file__))
SKIP_DIRS = {"core", "probe", "gate", "pipeline", "legacy", "docs", "reports", "tools",
             ".git", "__pycache__", "assets", "shots"}

ENV = dict(os.environ, PYTHONHASHSEED="0", TZ="UTC", LC_ALL="C.UTF-8", LANG="C.UTF-8",
           PYTHONDONTWRITEBYTECODE="1")


def exit_calls(tree):
    out = []
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "exit" and isinstance(n.func.value, ast.Name)
                and n.func.value.id == "sys"):
            out.append(n)
        elif (isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call)
              and getattr(n.exc.func, "id", "") == "SystemExit"):
            out.append(n)
    return out


def write_risk(src, tree):
    """静态判"可能写盘"：命中就不跑（宁可漏，不可误伤仓库）。"""
    flags = []
    if "sys.argv" in src:
        flags.append("argv")
    if "import bpy" in src or "bpy." in src:
        flags.append("bpy")
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            name = getattr(f, "attr", None) or getattr(f, "id", None)
            if name in ("write_text", "write_bytes", "mkdir", "makedirs", "rename",
                        "replace", "remove", "unlink", "rmtree", "copy", "copy2", "move",
                        "save", "save_png", "savefig", "to_csv", "to_json"):
                flags.append("write:%s" % name)
            if name == "open" and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant) \
                    and isinstance(n.args[1].value, str) and set(n.args[1].value) & set("wax+"):
                flags.append("write:open")
            if name in ("run", "check_output", "call", "Popen"):
                flags.append("subprocess")
    return sorted(set(flags))


def candidates(root):
    rows = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        rel_dir = os.path.relpath(dirpath, root)
        for fn in sorted(filenames):
            if not fn.endswith(".py"):
                continue
            p = os.path.join(dirpath, fn)
            rel = os.path.normpath(os.path.join(rel_dir, fn))
            try:
                src = open(p, encoding="utf-8", errors="replace").read()
                tree = ast.parse(src)
            except SyntaxError:
                continue
            calls = exit_calls(tree)
            if len(calls) != 1:
                continue
            c = calls[0]
            arg = (c.args[0] if isinstance(c, ast.Call) and c.args
                   else (c.exc.args[0] if isinstance(c, ast.Raise) and c.exc.args else None))
            if arg is None:
                continue
            if "emit_rc(" in src or "emit(" in src and "core.verdict import" in src:
                continue
            rows.append({"file": rel, "exit": ast.unparse(arg)[:70],
                         "flags": write_risk(src, tree)})
    return rows


def run_one(root, rel, timeout):
    """跑两遍，回 (rc1, out1, rc2, out2)。"""
    res = []
    for _ in range(2):
        try:
            p = subprocess.run([sys.executable, rel], cwd=root, env=ENV,
                               capture_output=True, timeout=timeout, text=True, errors="replace")
            res.append((p.returncode, p.stdout))
        except subprocess.TimeoutExpired:
            return None
        except Exception as e:                                    # noqa: BLE001
            res.append((-999, str(e)))
    return res


def md5(s):
    return hashlib.md5(s.encode("utf-8", "replace")).hexdigest()[:12]


def build_worktree(path):
    if os.path.isdir(os.path.join(path, ".git")) or os.path.isfile(os.path.join(path, ".git")):
        return path
    subprocess.run(["git", "-C", ROOT, "worktree", "add", "--detach", path, "HEAD"],
                   check=True, capture_output=True)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--worktree", default="/tmp/b4w")
    ap.add_argument("--timeout", type=float, default=25)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--ab", nargs="+", default=None, help="已转换文件做 A/B（在 worktree 里）")
    ap.add_argument("--apply", action="store_true", help="对 reports 里 ready 的做真 A/B 后落地")
    ap.add_argument("--tail", nargs="+", default=None,
                    help="给「出口只在部分路径」的脚本在末尾补成功出口（要真 A/B）")
    ap.add_argument("--json", default=os.path.join(ROOT, "reports", "verdict_plan.json"))
    a = ap.parse_args(argv)

    wt = build_worktree(a.worktree)

    if a.ab:
        return ab(wt, a.ab, a.timeout)
    if a.apply:
        return apply_ready(wt, a.json, a.timeout, a.jobs)
    if a.tail:
        return apply_ready(wt, a.json, a.timeout, a.jobs, files=a.tail, mode="tail")

    rows = candidates(ROOT)
    runnable = [r for r in rows if not r["flags"]]

    def task(r):
        out = run_one(wt, r["file"], a.timeout)
        r["ran"] = out is not None
        if out is None:
            r["why"] = "超时/异常"
            return r
        (rc1, o1), (rc2, o2) = out
        r["rc"] = rc1
        r["stable"] = (rc1 == rc2 and o1 == o2)
        r["stdout_md5"] = md5(o1)
        r["stdout_lines"] = len(o1.splitlines())
        r["ok"] = (r["stable"] and rc1 in (0, 1, 2) and "RESULT " not in o1)
        if not r["stable"]:
            r["why"] = "两遍不一致"
        elif rc1 not in (0, 1, 2):
            r["why"] = "rc=%d（工具自身崩/信号）" % rc1
        return r

    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        done = list(ex.map(task, runnable))

    good = sorted([r for r in done if r.get("ok")], key=lambda r: r["file"])
    print("候选(唯一出口、未接): %d   静态无副作用可跑: %d   跑通且稳定: %d"
          % (len(rows), len(runnable), len(good)))
    from collections import Counter
    print("被挡原因:", Counter(r.get("why", "静态副作用") for r in done).most_common(8))
    print("rc 分布:", Counter(r.get("rc") for r in done if r.get("ran")).most_common(6))

    os.makedirs(os.path.dirname(a.json), exist_ok=True)
    json.dump({"candidates": len(rows), "runnable": len(runnable),
               "ready": [r["file"] for r in good], "detail": done},
              open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("→ %s" % os.path.relpath(a.json, ROOT))
    for r in good[:40]:
        print("  %-42s rc=%d  %-24s lines=%d" % (r["file"], r["rc"], r["exit"], r["stdout_lines"]))
    if len(good) > 40:
        print("  … 共 %d 个" % len(good))
    return 0


def apply_ready(wt, plan_json, timeout, jobs, files=None, mode="exit"):
    """逐个：基线跑 → 转换 → 在同一棵树里再跑 → 逐行比。不过就回滚。

    mode="exit"：换出口（sys.exit→emit_rc）；mode="tail"：模块末尾补成功出口。
    """
    sys.path.insert(0, ROOT)
    import verdictify

    ready = files if files is not None else json.load(open(plan_json, encoding="utf-8"))["ready"]
    convert = verdictify.convert if mode == "exit" else verdictify.convert_tail
    keep, drop = [], []
    # 每线程一个 worktree：并发跑同一个树会互相踩（共享 reports/、__pycache__），
    # 首版 5 线程同树跑出 89 个假"rc 0→1"，串行复测全绿——那不是代码问题，是测试台的问题。
    local = threading.local()

    def tree(slot):
        """线程独占的隔离树；slot 由线程名里的序号决定。"""
        if not hasattr(local, "wt"):
            n = int(threading.current_thread().name.split("_")[-1]) if "_" in threading.current_thread().name else 0
            path = wt if n == 0 else "%s%d" % (wt, n)
            local.wt = build_worktree(path)
        return local.wt

    def one(f):
        try:
            return _one(f)
        except Exception as e:                       # noqa: BLE001  单个文件炸不能带走整批
            subprocess.run(["git", "-C", tree(0), "checkout", "--", f], capture_output=True)
            return (f, False, "异常: %s: %s" % (type(e).__name__, str(e)[:80]))

    def _one(f):
        t = tree(0)
        p = os.path.join(ROOT, f)
        if "emit_rc(" in io.open(p, encoding="utf-8", errors="replace").read():
            return (f, False, "工作区这份已接过（不重复包）")
        tp = os.path.join(t, f)
        # 在隔离树里改、在隔离树里验，验过了再原样落到工作区。
        # 首版是"改工作区 → 把工作区文件拷进树"，但 verdictify.ROOT 是模块级常量，
        # 它改的永远是工作区那份：验的和改的不是同一个对象，还留下 31 个没回滚的转换。
        base = run_one(t, f, timeout)
        if not base:
            return (f, False, "基线跑不起来")
        ok, why = verdictify.classify(tp)
        if mode == "tail":
            ok, why = True, "tail"
        if not ok:
            return (f, False, "classify: " + why)
        if why.lstrip("sys.exit(")[:1] in ("'", '"', 'f"', "f'"):
            # sys.exit("用法说明") 这种：字符串实参走 stderr、rc 记 1，emit_rc 会把它当 rc 塞进 JSON
            return (f, False, "实参是字符串（消息型退出），不接")
        old_root = verdictify.ROOT
        verdictify.ROOT = t
        try:
            convert(tp)
        finally:
            verdictify.ROOT = old_root
        cc = subprocess.run([sys.executable, "-m", "py_compile", tp], capture_output=True)
        if cc.returncode != 0:
            subprocess.run(["git", "-C", t, "checkout", "--", f], capture_output=True)
            return (f, False, "编译失败")
        new = run_one(t, f, timeout)
        subprocess.run(["git", "-C", t, "checkout", "--", f], capture_output=True)
        if not new:
            return (f, False, "转换后跑不起来")
        (brc, bout), _ = base
        nrc, nout = new[0]
        kept = "\n".join(l for l in nout.splitlines() if not l.startswith("RESULT "))
        res = [l for l in nout.splitlines() if l.startswith("RESULT ")]
        try:
            selfc = bool(res) and json.loads(res[-1][7:]).get("rc") == nrc
        except ValueError:
            selfc = False
        if brc == nrc and kept == "\n".join(bout.splitlines()) and (selfc or mode == "tail"):
            convert(p)                                  # 同样的转换落到工作区
            return (f, True, "rc %d / stdout 逐行同 / 末行自洽" % nrc)
        if kept == "\n".join(bout.splitlines()) and nrc == brc and not res:
            return (f, False, "出口只在部分路径（成功路径不出口），RESULT 时有时无")
        return (f, False, "rc %d→%d stdout %s" % (brc, nrc, "同" if kept == "\n".join(bout.splitlines()) else "异"))

    with ThreadPoolExecutor(max_workers=jobs) as ex:
        for f, ok, why in ex.map(one, ready):
            (keep if ok else drop).append((f, why))
            print("%s %-42s %s" % ("KEEP" if ok else "DROP", f, why))
    print("APPLY 接上 %d，回滚/跳过 %d" % (len(keep), len(drop)))
    json.dump({"keep": keep, "drop": drop},
              open(os.path.join(ROOT, "reports", "verdict_apply.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return 0


def ab(wt, files, timeout):
    """基线=worktree 里的原文件；新=workspace 里已转换的版本。比 rc 与 stdout（去 RESULT 行）。"""
    bad = 0
    for f in files:
        base = run_one(wt, f, timeout)
        shutil.copy2(os.path.join(ROOT, f), os.path.join(wt, f))
        new = run_one(wt, f, timeout)
        subprocess.run(["git", "-C", wt, "checkout", "--", f], capture_output=True)
        if not base or not new:
            print("SKIP %-40s 跑不起来" % f); bad += 1; continue
        (brc, bout), _ = base
        (nrc, nout) = new[0]
        kept = [l for l in nout.splitlines() if not l.startswith("RESULT ")]
        same_txt = "\n".join(kept) == "\n".join(bout.splitlines())
        res = [l for l in nout.splitlines() if l.startswith("RESULT ")]
        selfc = bool(res) and json.loads(res[-1][7:]).get("rc") == nrc
        # 判等价只看 rc 与人读 stdout：参数解析阶段的退出（argparse 用法错）本来就不走自己的出口，
        # 那里没有 RESULT 是应然，不是缺陷。selfc 只作信息，不作判据。
        ok = (brc == nrc) and same_txt
        bad += 0 if ok else 1
        print("%s %-40s rc %d vs %d  stdout %s  末行rc自洽 %s"
              % ("PASS" if ok else "FAIL", f, brc, nrc,
                 "逐行相同" if same_txt else "有差异", "是" if selfc else "否"))
    print("VERDICT %s %d/%d" % ("PASS" if not bad else "FAIL", len(files) - bad, len(files)))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
