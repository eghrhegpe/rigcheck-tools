# -*- coding: utf-8 -*-
"""test_proc_io_git.py — git argv 构造与 git_text/git_bytes/git_status/git_text_raw 口径。"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

# hook 里跑测试时外层 git 会导出 GIT_DIR / GIT_INDEX_FILE（= `--only` 的临时索引）。
# 本文件在 import 期就建临时仓，继承这些变量会把临时仓的 add 写进外层索引
# （2026-12-18 实测：hook 内 `git diff --cached` 报 unable to read <blob>，提交被闸挡死）。
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    os.environ.pop(_k, None)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from proc_io import git_argv, git_bytes, git_text_raw, git_run, git_status, git_text  # noqa: E402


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

    # git_text_raw：失败给空串、成功保留尾部换行（老口径，调用方常自己 strip/split）
    assert git_text_raw(td, "rev-parse", "--verify", "nope") == ""
    assert git_text_raw(td, "rev-parse", "--short", "HEAD").strip() == sha
    assert git_text_raw(td, "ls-files") == "中 文.json\n"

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

# ---------------- 守卫：git 命令只能由 git_argv 构造，且捕获口径只能走 run_capture
import ast as _ast

SKIP_PARTS = {".git", "tests", "archive", "reports", "probes", "probe", "__pycache__"}


def _active_py():
    for p in sorted(ROOT.rglob("*.py")):
        rel = p.relative_to(ROOT)
        if any(x in SKIP_PARTS for x in rel.parts):
            continue
        if p.name.startswith("probe") or p.name == "proc_io.py":
            continue
        yield p, p.read_text(encoding="utf-8")


def _git_list_nodes(tree):
    for n in _ast.walk(tree):
        if (isinstance(n, _ast.List) and n.elts
                and isinstance(n.elts[0], _ast.Constant) and n.elts[0].value == "git"):
            yield n


def test_no_handbuilt_git_argv():
    """活跃脚本里不许再出现 `["git", …]` 字面量——构造点只有 git_argv。

    探针目录（probe/、probes/、probe_*.py）是冻结的对照实验，改它们反而毁证据，故豁免。
    """
    bad = []
    for p, src in _active_py():
        for n in _git_list_nodes(_ast.parse(src, filename=str(p.relative_to(ROOT)))):
            bad.append("%s:%d" % (p.relative_to(ROOT), n.lineno))
    assert not bad, "手拼 git 命令列表：" + ", ".join(bad[:10])


def test_git_calls_use_run_capture():
    """`subprocess.run/Popen(git_argv(...), capture_output=/stdout=/stderr=)` 等于绕开 run_capture。

    只判包装 git 的调用：Popen 流式读 GLB 头那种不是捕获，别处非 git 的 subprocess 也不归这条管。
    """
    bad = []
    for p, src in _active_py():
        for n in _ast.walk(_ast.parse(src, filename=str(p.relative_to(ROOT)))):
            if not isinstance(n, _ast.Call):
                continue
            name = getattr(n.func, "attr", getattr(n.func, "id", ""))
            if name not in {"run", "Popen", "popen", "check_output"}:
                continue
            args = list(n.args) + [k.value for k in n.keywords if k.arg in {"args"}]
            wraps_git = any(isinstance(a, _ast.Call)
                            and getattr(a.func, "id", "") in {"git_argv", "git_run"}
                            for a in args)
            if not wraps_git:
                continue
            kws = {k.arg for k in n.keywords if k.arg}
            if name in {"Popen", "popen"} and "capture_output" not in kws:
                continue          # 流式读（GLB 头/大 blob）不是捕获：不进内存就不该用 run_capture
            if kws & {"capture_output", "stdout", "stderr"} or name == "check_output":
                bad.append("%s:%d" % (p.relative_to(ROOT), n.lineno))
    assert not bad, "git 调用绕开 run_capture：" + ", ".join(bad[:10])
