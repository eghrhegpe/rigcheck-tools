# -*- coding: utf-8 -*-
"""GIT-ISOLATION-001：attrib_scope 的归属判定（清单/越界/被带走/drift）。

每条用例都在临时仓里跑真 git，不碰活仓。重点不是「工具能跑」，而是把它拦不住的
四种形状钉死：整树暂存越界、认领文件被别人的提交带走、提交后 HEAD 不含承诺路径、
历史里我方文件落在无身份标记的提交。
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tools.uv import attrib_scope as A
def _env():
    env = dict(os.environ)
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "SKIP_PRECOMMIT", "PRECOMMIT_SESSION"):
        env.pop(k, None)
    return env


def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                          env=_env(), check=True).stdout


def _repo(tmp, files=("a.py",)):
    repo = os.path.join(tmp, "r")
    os.makedirs(repo, exist_ok=True)
    _git(repo, "init", "-q", "-b", "master")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@t")
    for f in files:
        Path(repo, f).write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    return repo


def test_claim_show_and_dedupe():
    with tempfile.TemporaryDirectory() as tmp:
        repo = _repo(tmp)
        assert A.cmd_claim(repo, "me", ["a.py", "b.py"]) == 0
        assert A.cmd_claim(repo, "me", ["a.py", "c.py"]) == 0
        lst = A.list_files(repo)
        assert lst["me"] == ["a.py", "b.py", "c.py"], lst
        assert A.cmd_show(repo, "me") == 0


def test_check_red_on_outside_path():
    with tempfile.TemporaryDirectory() as tmp:
        repo = _repo(tmp, ("a.py", "theirs.py"))
        A.cmd_claim(repo, "me", ["a.py"])
        Path(repo, "a.py").write_text("x = 2\n", encoding="utf-8")
        Path(repo, "theirs.py").write_text("y = 2\n", encoding="utf-8")
        _git(repo, "add", "-A")                      # 整树暂存 = 事故形状
        assert A.cmd_check(repo, "me") == 1
        _git(repo, "restore", "--staged", "theirs.py")
        assert A.cmd_check(repo, "me") == 0


def test_check_flags_claim_taken_by_foreign_commit():
    with tempfile.TemporaryDirectory() as tmp:
        repo = _repo(tmp)
        A.cmd_claim(repo, "me", ["a.py"])
        Path(repo, "a.py").write_text("x = 3\n", encoding="utf-8")
        _git(repo, "commit", "-q", "-am", "别人的整树提交")
        # 我方还没提交，HEAD 已经把这处改动带走了 → 认领但对 HEAD 无差异
        assert A.cmd_check(repo, "me") == 0
        dirty = A._dirty(repo)
        assert "a.py" not in dirty
        assert "别人的整树提交" in A._last_commit_of(repo, "a.py")


def test_commit_only_listed_paths():
    with tempfile.TemporaryDirectory() as tmp:
        repo = _repo(tmp, ("a.py", "b.py"))
        A.cmd_claim(repo, "me", ["a.py"])
        Path(repo, "a.py").write_text("x = 9\n", encoding="utf-8")
        Path(repo, "b.py").write_text("y = 9\n", encoding="utf-8")   # 未认领、别动
        assert A.cmd_commit(repo, "me", "只有 a", ["a.py"]) == 0
        touched = _git(repo, "show", "--pretty=format:", "--name-only", "HEAD").split("\n")
        assert [t for t in touched if t.strip()] == ["a.py"], touched
        assert "b.py" in _git(repo, "status", "--short")


def test_commit_refuses_unclaimed_and_refuses_taken():
    with tempfile.TemporaryDirectory() as tmp:
        repo = _repo(tmp, ("a.py", "b.py"))
        A.cmd_claim(repo, "me", ["a.py"])
        Path(repo, "b.py").write_text("y = 5\n", encoding="utf-8")
        assert A.cmd_commit(repo, "me", "越界", ["b.py"]) == 1
        assert _git(repo, "log", "-1", "--format=%s").strip() == "base"      # HEAD 没动
        # 已被别人提交：我方再提交就会是空提交 → 拒
        Path(repo, "a.py").write_text("x = 6\n", encoding="utf-8")
        _git(repo, "commit", "-q", "-am", "foreign sweep")
        assert A.cmd_commit(repo, "me", "迟到", ["a.py"]) == 1


def test_drift_detects_sweep_and_respects_marker():
    with tempfile.TemporaryDirectory() as tmp:
        repo = _repo(tmp)
        A.cmd_claim(repo, "me", ["a.py"])
        Path(repo, "a.py").write_text("x = 7\n", encoding="utf-8")
        _git(repo, "commit", "-q", "-am", "别人：顺手收了一堆")
        assert A.cmd_drift(repo, "me", 10) == 1
        Path(repo, "a.py").write_text("x = 8\n", encoding="utf-8")
        _git(repo, "commit", "-q", "-am", "我的提交 [me]")
        assert A.cmd_drift(repo, "me", 1) == 0


def test_no_lists_says_not_enabled():
    with tempfile.TemporaryDirectory() as tmp:
        repo = _repo(tmp)
        assert A.cmd_check(repo, "me") == 0
        assert A.cmd_drift(repo, "me", 5) == 0


def test_prefix_and_glob_matching():
    assert A.covered(["docs/*"], "docs/x.md")
    assert not A.covered(["docs/*"], "src/x.md")
    assert A.covered(["*"], "anything")
    assert A.covered(["a.py"], "a.py") and not A.covered(["a.py"], "a.pyc")


def test_drift_default_scope_is_after_claim():
    """认领时刻是 drift 的基线：认领之前的历史里我自己的提交也没标记，算进来只会淹掉信号。"""
    with tempfile.TemporaryDirectory() as tmp:
        repo = _repo(tmp)
        Path(repo, "a.py").write_text("x = 111\n", encoding="utf-8")
        _git(repo, "commit", "-q", "-am", "旧账：认领之前就被收走")
        assert A.cmd_claim(repo, "me", ["a.py"]) == 0          # 认领发生在事故之后
        assert A.claimed_at(repo, "me"), "claim 必须落 claimed-at 头"
        assert A.cmd_drift(repo, "me", 10) == 0                # 默认只看认领之后
        assert A.cmd_drift(repo, "me", 10, history=True) == 1   # 复盘仍能看见


def test_new_untracked_file_is_not_treated_as_taken():
    """新文件还没历史，不该被判「已被别人的提交带走」，也不该被 check 报警。"""
    with tempfile.TemporaryDirectory() as tmp:
        repo = _repo(tmp)
        A.cmd_claim(repo, "me", ["new.py"])
        Path(repo, "new.py").write_text("z = 1\n", encoding="utf-8")
        assert A.cmd_check(repo, "me") == 0
        assert A.cmd_commit(repo, "me", "新增一件", ["new.py"]) == 0
        assert "new.py" in _git(repo, "show", "--pretty=format:", "--name-only", "HEAD")
