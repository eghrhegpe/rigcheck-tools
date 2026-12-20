#!/usr/bin/env python3
"""precommit_paths 的回归：清单匹配、越界提示、SKIP 放行、无清单不启用。"""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from infrastructure.ci import precommit_paths as P

# 钩子会在 GIT_DIR / GIT_INDEX_FILE / GIT_WORK_TREE 已导出的环境里跑测试：
# 那些变量会压过 `git -C <临时仓>`，把临时仓的 add 打到真仓索引上
# （2026-12-11 实测：钩子里跑本文件 → `invalid object ... for 'in.py'` + 2 失败）。
# 本文件全程只操作临时仓，起手就把这几个变量摘掉。
for _k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
           "GIT_COMMON_DIR", "GIT_PREFIX"):
    os.environ.pop(_k, None)
# 提交期这个变量是钩子给的（= 正在提交的那个会话名），会把「无身份 → 并集」这条
# 判据整段换掉（tier 2 认领口径），于是同一个 fixture 从「1 条越界」变成「2 条」。
# 本文件测的是清单匹配本身，不测会话归属，起手一律清掉（2026-12-15 实测：只有钩子里红）。
os.environ.pop("PRECOMMIT_SESSION", None)

FAIL = []


def ok(name, cond, detail=""):
    if not cond:
        FAIL.append(name)
        print(f"  × {name} {detail}")


def git(repo, *a):
    return subprocess.run(
        ["git", "-C", repo, *a],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )


with tempfile.TemporaryDirectory() as td:
    repo = os.path.join(td, "r")
    os.makedirs(repo)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@t")
    git(repo, "config", "user.name", "t")
    with open(os.path.join(repo, "in.py"), "w", encoding="utf-8") as f:
        f.write("x=1\n")
    with open(os.path.join(repo, "out.py"), "w", encoding="utf-8") as f:
        f.write("y=2\n")
    git(repo, "add", "in.py", "out.py")
    cached = P.staged_paths(repo)
    ok("读到 staged", cached == ["in.py", "out.py"], str(cached))

    ok("前缀匹配", P.violations(["in.py"], ["in.py"]) == [])
    ok("目录星号匹配", P.violations(["docs/a.md"], ["docs/*"]) == [])
    ok("越界命中", P.violations(["out.py"], ["in.py"]) == ["out.py"])

    with open(os.path.join(repo, ".session_paths"), "w", encoding="utf-8") as f:
        f.write("# 本会话\nin.py\n")
    os.environ.pop("SKIP_PRECOMMIT", None)
    utf8_calls = []
    _orig_utf8 = P.ensure_utf8_stdio
    P.ensure_utf8_stdio = lambda: utf8_calls.append(1)
    try:
        ok("有越界 → rc=1", P.main(repo) == 1)
    finally:
        P.ensure_utf8_stdio = _orig_utf8
    ok("main 启动统一 UTF-8 输出", len(utf8_calls) == 1)
    os.environ["SKIP_PRECOMMIT"] = "1"
    ok("SKIP=1 放行 → rc=0", P.main(repo) == 0)
    os.environ.pop("SKIP_PRECOMMIT")

    os.remove(os.path.join(repo, ".session_paths"))
    import contextlib
    import io
    first = io.StringIO()
    with contextlib.redirect_stdout(first):
        rc_off = P.main(repo)
    ok("无清单不启用 → rc=0", rc_off == 0)
    ok("无清单要显式说「未启用」，不许静默", "未启用" in first.getvalue(), first.getvalue())

    # 「安静」不等于「失明」：同仓库第二次起只落日志，但日志里必须有这一条。
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        P.main(repo)
    log = os.path.join(repo, "_rigcheck", ".gate_cache", "precommit_path_gate.log")
    logged = os.path.exists(log) and "未启用" in open(log, encoding="utf-8").read()
    ok("重复调用：终端安静但日志留痕（未启用）", buf.getvalue().strip() == "" and logged,
       buf.getvalue() + " log_ok=" + str(logged))

    # ── 多清单取并集（2026-12-11）：一人一份，互不覆盖 ──
    # 单文件时代：A 写完 B 再写 = 把 A 的整张清单换掉，闸看着在工作只记得一个人。
    with open(os.path.join(repo, ".session_paths"), "w", encoding="utf-8") as f:
        f.write("in.py\n")
    with open(os.path.join(repo, ".session_paths.b"), "w", encoding="utf-8") as f:
        f.write("out.py\n")
    lists = P.session_path_lists(repo)
    ok("读得到两份清单", sorted(lists) == ["b", "shared"], str(lists))
    ok("B 写清单不覆盖 shared", lists.get("shared") == ["in.py"] and lists.get("b") == ["out.py"], str(lists))
    ok("并集内两条都放行", P.violations(["in.py", "out.py"], [p for v in lists.values() for p in v]) == [])
    os.environ.pop("SKIP_PRECOMMIT", None)
    ok("并集内全部放行 → rc=0", P.main(repo) == 0)
    with open(os.path.join(repo, "third.py"), "w", encoding="utf-8") as f:
        f.write("z=3\n")
    git(repo, "add", "third.py")
    ok("新增无人认领的文件 → rc=1", P.main(repo) == 1)
    os.environ["SKIP_PRECOMMIT"] = "1"
    ok("多清单下 SKIP 仍可放行 → rc=0", P.main(repo) == 0)
    os.environ.pop("SKIP_PRECOMMIT")
    os.remove(os.path.join(repo, ".session_paths.b"))

    # 空清单不算一份：建个空文件不该把所有人堵死
    with open(os.path.join(repo, ".session_paths.empty"), "w", encoding="utf-8") as f:
        f.write("# 只有注释\n")
    ok("空/全注释清单不算一份", "empty" not in P.session_path_lists(repo), str(P.session_path_lists(repo)))
    os.remove(os.path.join(repo, ".session_paths.empty"))

# ── 术语歧义闸（2026-12-16）：只判新增行，规范写法放行 ──
    import shutil
    os.makedirs(os.path.join(repo, "_rigcheck"), exist_ok=True)
    src_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.makedirs(os.path.join(repo, "_rigcheck", "infrastructure", "lint"), exist_ok=True)
    shutil.copy(os.path.join(src_dir, "infrastructure", "lint", "term_lint.py"), os.path.join(repo, "_rigcheck", "infrastructure", "lint", "term_lint.py"))
    shutil.copy(os.path.join(src_dir, "proc_io.py"), os.path.join(repo, "_rigcheck", "proc_io.py"))
    os.makedirs(os.path.join(repo, "_rigcheck", "core"), exist_ok=True)
    shutil.copy(
        os.path.join(src_dir, "core", "__init__.py"),
        os.path.join(repo, "_rigcheck", "core", "__init__.py"),
    )
    shutil.copy(
        os.path.join(src_dir, "core", "docs_scope.py"),
        os.path.join(repo, "_rigcheck", "core", "docs_scope.py"),
    )
    with open(os.path.join(repo, "_rigcheck", "rigcheck_util.py"), "w", encoding="utf-8") as f:
        f.write("from proc_io import ensure_utf8_stdio\n")   # 临时仓只要启动壳，公共层本体不搬
    os.makedirs(os.path.join(repo, "docs"), exist_ok=True)
    with open(os.path.join(repo, "docs", "new.md"), "w", encoding="utf-8") as f:
        f.write("# 新页\n\n这里有岛，裸写。\n")
    git(repo, "add", "docs/new.md")
    tbad, tmsg = P.term_lint_gate(repo, P.staged_paths(repo))
    ok("术语闸：裸岛命中 → 拦", tbad and "裸「岛」" in tmsg, tmsg[:120])
    with open(os.path.join(repo, "docs", "new.md"), "w", encoding="utf-8") as f:
        f.write("# 新页\n\n这里写 UV 岛。\n")
    git(repo, "add", "docs/new.md")
    ok("术语闸：规范写法 → 放行", P.term_lint_gate(repo, P.staged_paths(repo))[0] is False)

# ── 退回判据（2026-12-18）：diff --cached 读不出 blob 时，index/HEAD 树项比对应给同一答案 ──
    with open(os.path.join(repo, "new.py"), "w", encoding="utf-8") as f:
        f.write("z=3\n")
    with open(os.path.join(repo, "in.py"), "w", encoding="utf-8") as f:
        f.write("x=99\n")
    os.remove(os.path.join(repo, "out.py"))
    git(repo, "add", "-A")
    primary = sorted(P.staged_paths(repo))
    fallback = sorted(P._staged_by_tree_compare(repo))
    ok("退回判据 == diff --cached（改/增两态）", primary == fallback and "new.py" in fallback and "in.py" in fallback,
       f"primary={primary} fallback={fallback}")

print(f"{len(FAIL)} 失败" if FAIL else "precommit_paths 全部通过")
sys.exit(1 if FAIL else 0)
