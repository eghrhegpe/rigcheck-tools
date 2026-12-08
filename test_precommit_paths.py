#!/usr/bin/env python3
"""precommit_paths 的回归：清单匹配、越界提示、SKIP 放行、无清单不启用。"""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import precommit_paths as P

FAIL = []


def ok(name, cond, detail=""):
    if not cond:
        FAIL.append(name)
        print(f"  × {name} {detail}")


def git(repo, *a):
    return subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, check=True)


with tempfile.TemporaryDirectory() as td:
    repo = os.path.join(td, "r")
    os.makedirs(repo)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@t")
    git(repo, "config", "user.name", "t")
    with open(os.path.join(repo, "in.py"), "w") as f:
        f.write("x=1\n")
    with open(os.path.join(repo, "out.py"), "w") as f:
        f.write("y=2\n")
    git(repo, "add", "in.py", "out.py")
    cached = P.staged_paths(repo)
    ok("读到 staged", cached == ["in.py", "out.py"], str(cached))

    ok("前缀匹配", P.violations(["in.py"], ["in.py"]) == [])
    ok("目录星号匹配", P.violations(["docs/a.md"], ["docs/*"]) == [])
    ok("越界命中", P.violations(["out.py"], ["in.py"]) == ["out.py"])

    with open(os.path.join(repo, ".session_paths"), "w") as f:
        f.write("# 本会话\nin.py\n")
    os.environ.pop("SKIP_PRECOMMIT", None)
    ok("有越界 → rc=1", P.main(repo) == 1)
    os.environ["SKIP_PRECOMMIT"] = "1"
    ok("SKIP=1 放行 → rc=0", P.main(repo) == 0)
    os.environ.pop("SKIP_PRECOMMIT")

    os.remove(os.path.join(repo, ".session_paths"))
    ok("无清单不启用 → rc=0", P.main(repo) == 0)

    # 三种状态要能分开读：没装（无清单）/ 跳过（SKIP_PRECOMMIT）/ 真触发。
    # 没有这一行，「闸整天没触发」与「闸放行了」在终端上是同一个结局。
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        P.main(repo)
    ok("无清单要显式说「未启用」，不许静默", "未启用" in buf.getvalue(), buf.getvalue())

print(f"{len(FAIL)} 失败" if FAIL else "precommit_paths 全部通过")
sys.exit(1 if FAIL else 0)
