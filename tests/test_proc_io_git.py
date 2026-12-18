# -*- coding: utf-8 -*-
"""test_proc_io_git.py — git argv 构造与 git_text/git_bytes/git_status/git_out 口径。"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from proc_io import git_argv, git_bytes, git_out, git_run, git_status, git_text  # noqa: E402


def test_argv_construction():
    assert git_argv("/r", "status") == ["git", "-C", "/r", "status"]
    assert git_argv(None, "rev-parse", "HEAD") == ["git", "rev-parse", "HEAD"]
    assert git_argv(Path("/r"), "ls-files", "-z", quote_path=True) == [
        "git", "-c", "core.quotepath=false", "-C", "/r", "ls-files", "-z"]
    # -c 必须在 -C 之前（git 全局选项顺序），且参数统一转 str
    cmd = git_argv(Path("/r"), 1, Path("a b"), quote_path=True)
    assert cmd.index("-c") < cmd.index("-C") and cmd[-2:] == ["1", "a b"], cmd


def _repo(td):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "init", "-q", str(td)], check=True)
    (Path(td) / "中 文.json").write_text("{}", encoding="utf-8")
    subprocess.run(["git", "-C", str(td), "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", str(td), "commit", "-qm", "init"], check=True, env=env)
    return env


with tempfile.TemporaryDirectory() as td:
    _repo(td)
    sha = git_text(td, "rev-parse", "--short", "HEAD")
    assert sha and len(sha) <= 12 and "\n" not in sha, repr(sha)

    # 读文件名：quote_path + -z 拿到的是原样 UTF-8 名
    raw = git_bytes(td, "ls-files", "-z", quote_path=True)
    names = [n for n in raw.decode("utf-8").split("\0") if n]
    assert names == ["中 文.json"], names

    # 失败口径三种，各自显式
    assert git_text(td, "rev-parse", "--verify", "nope") is None
    assert git_text(td, "rev-parse", "--verify", "nope", default="") == ""
    assert git_bytes(td, "rev-parse", "--verify", "nope", default=b"") == b""

    rc, out = git_status(td, "rev-parse", "--verify", "nope")
    assert rc != 0 and out == "", (rc, out)
    rc2, out2 = git_status(td, "rev-parse", "--short", "HEAD")
    assert rc2 == 0 and out2 == sha

    # git_out：失败给空串、成功保留尾部换行（老口径，调用方常自己 strip/split）
    assert git_out(td, "rev-parse", "--verify", "nope") == ""
    assert git_out(td, "rev-parse", "--short", "HEAD").strip() == sha
    assert git_out(td, "ls-files") == "中 文.json\n"

    # git_run：CompletedProcess + check 语义透传
    cp = git_run(td, "rev-parse", "--short", "HEAD")
    assert cp.returncode == 0 and cp.stdout.strip() == sha
    try:
        git_run(td, "rev-parse", "--verify", "nope", check=True)
    except subprocess.CalledProcessError:
        pass
    else:
        raise AssertionError("check=True 应抛 CalledProcessError")

    # 非仓库目录：git 说不行（不是起不来），rc≠0 且不抛
    with tempfile.TemporaryDirectory() as empty:
        assert git_text(empty, "rev-parse", "--show-toplevel", default="") == ""
        assert git_status(empty, "rev-parse", "--show-toplevel")[0] != 0

print("proc_io git 全过")

# ---------------- 守卫：git 命令只能由 git_argv 构造
import ast as _ast

SKIP_DIRS = {".git", "tests", "archive", "reports", "probes", "__pycache__"}


def _active_py():
    for p in sorted(ROOT.rglob("*.py")):
        rel = p.relative_to(ROOT)
        if rel.parts[0] in SKIP_DIRS or any(x in rel.parts for x in SKIP_DIRS):
            continue
        if p.name.startswith("probe") or p.name in {"proc_io.py"}:
            continue
        yield p, p.read_text(encoding="utf-8")


def _git_list_nodes(tree):
    for n in _ast.walk(tree):
        if (isinstance(n, _ast.List) and n.elts
                and isinstance(n.elts[0], _ast.Constant) and n.elts[0].value == "git"):
            yield n


def test_no_handbuilt_git_argv():
    """活跃脚本里不许再出现 `["git", …]` 字面量——构造点只有 git_argv。"""
    bad = []
    for p, src in _active_py():
        for n in _git_list_nodes(_ast.parse(src)):
            bad.append("%s:%d" % (p.relative_to(ROOT), n.lineno))
    assert not bad, "手拼 git 命令列表：" + ", ".join(bad[:10])


def test_no_capture_without_run_capture():
    """git_argv 之后仍用 subprocess.run(capture_output=…) 的，等于绕开 run_capture 口径。"""
    bad = []
    for p, src in _active_py():
        tree = _ast.parse(src)
        for n in _ast.walk(tree):
            if not isinstance(n, _ast.Call):
                continue
            fn = n.func
            name = getattr(fn, "attr", getattr(fn, "id", ""))
            if name not in {"run", "popen", "Popen"}:
                continue
            kws = {k.arg for k in n.keywords if k.arg}
            if "capture_output" in kws or "stdout" in kws:
                bad.append("%s:%d" % (p.relative_to(ROOT), n.lineno))
    assert not bad, "仍手写捕获参数：" + ", ".join(bad[:10])
