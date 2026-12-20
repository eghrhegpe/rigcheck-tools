#!/usr/bin/env python3
"""提交归属的作用域工具（GIT-ISOLATION-001，docs/decisions/ADR-015）。

背景：`precommit_paths.py`（ADR-012）能拦「你 staged 了别人的文件」，但拦不住**正在发生的
那一次**——两路会话同时开时，对方的整树提交会把我的暂存文件先一步带走（本仓已发生 4 次，
第四次 `tools/uv/uv_swap_core.py` 被 `676ce6a` 收走，内容没丢、归属丢了）。所以本工具补两件事：

1. **提交前**：只提交我认领的路径，且提交后立刻核验 HEAD 真的包含它们（`commit`）。
2. **提交后**：把「我方认领的文件出现在别人 message 的提交里」变成可查记录（`drift`）。

与 `precommit_paths.py` 的分工：它读 `.session_paths*` 做**拦截**（钩子里跑）；本工具做**归属记账**
（人手动跑），不装钩子、不改索引语义，清单格式与它完全一致（一行一个前缀，`*` 结尾为目录前缀）。

用法：
    python3 tools/uv/attrib_scope.py claim --line uf-gov tools/uv/uv_swap_core.py tests/test_uf_migrations.py
    python3 tools/uv/attrib_scope.py check --line uf-gov
    python3 tools/uv/attrib_scope.py commit --line uf-gov -m "uf(R4): ..." -- tools/uv/uv_swap_core.py
    python3 tools/uv/attrib_scope.py drift --line uf-gov --n 40
    python3 tools/uv/attrib_scope.py show  --line uf-gov

判据三档（rc）：
    0 = 干净或未启用（未启用会明说，不静默放行）
    1 = 归属越界 / 认领文件对 HEAD 已无差异（疑似被带走）/ 检出 drift
    2 = 工具没跑成（git 失败、清单读不出）——而不是「你违规」
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (layered migration)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.abspath(__file__)))  # noqa: E402
from proc_io import run_capture, git_run, git_argv  # noqa: E402


import argparse
import datetime
import os
import subprocess
import sys
import time

LIST_NAME = ".session_paths"
LIST_GLOB_PREFIX = ".session_paths."


# ---------------- git 调用（剥掉继承来的仓指针，防串仓；同 dupfunc_scan._git_env）
def _env(repo: str) -> dict:
    env = dict(os.environ)
    for k in ("GIT_DIR", "GIT_WORK_TREE"):
        env.pop(k, None)
    idx = env.get("GIT_INDEX_FILE")
    if idx and not os.path.abspath(idx).startswith(os.path.abspath(os.path.join(repo, ".git"))):
        env.pop("GIT_INDEX_FILE", None)
    return env


def _sh(repo: str, *args, check=True):
    return git_run(repo, *args, check=check, env=_env(repo))


def _out(repo: str, *args) -> str:
    return _sh(repo, *args).stdout


# ---------------- 清单
def list_files(repo: str) -> dict:
    """{line: [prefix, ...]}；`.session_paths`（共享）记作 `shared`。空/全注释不算一份。"""
    found = {}
    try:
        names = os.listdir(repo)
    except OSError:
        return found
    for fn in sorted(names):
        if fn != LIST_NAME and not fn.startswith(LIST_GLOB_PREFIX):
            continue
        path = os.path.join(repo, fn)
        if not os.path.isfile(path):
            continue
        line = "shared" if fn == LIST_NAME else fn[len(LIST_GLOB_PREFIX):]
        if not line:
            continue
        prefixes = []
        with open(path, encoding="utf-8-sig") as fh:
            for raw in fh:
                p = raw.strip()
                if not p or p.startswith("#"):
                    continue
                prefixes.append(p)
        if prefixes:
            found[line] = prefixes
    return found


def _now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def claimed_at(repo: str, line: str) -> str:
    f = os.path.join(repo, LIST_GLOB_PREFIX + line)
    if not os.path.isfile(f):
        return ""
    with open(f, encoding="utf-8-sig") as fh:
        for raw in fh:
            t = raw.strip()
            if t.startswith("# claimed-at"):
                return t.split("claimed-at", 1)[1].strip()
    return ""


def base_sha(repo: str, line: str) -> str:
    """认领时的 HEAD：drift 只看 `base..HEAD`，不靠时钟（同秒提交、时钟偏都不影响）。"""
    f = os.path.join(repo, LIST_GLOB_PREFIX + line)
    if not os.path.isfile(f):
        return ""
    with open(f, encoding="utf-8-sig") as fh:
        for raw in fh:
            t = raw.strip()
            if t.startswith("# base"):
                return t.split("base", 1)[1].strip()
    return ""


def _match(prefix: str, path: str) -> bool:
    if prefix == "*":
        return True
    if prefix.endswith("*"):
        return path.startswith(prefix[:-1])
    return path == prefix


def mine(repo: str, line: str) -> list:
    return list_files(repo).get(line, [])


def covered(prefixes: list, path: str) -> bool:
    return any(_match(p, path) for p in prefixes)


def _is_local_state(path: str) -> bool:
    """`.session_paths*` 是本机状态（不进库）：它自己不该参与归属判定，
    否则 `git add -A` 会把它也算成越界，把真正的越界项淹掉。"""
    base = os.path.basename(path)
    return path == LIST_NAME or base == LIST_NAME or base.startswith(LIST_GLOB_PREFIX)


# ---------------- 子命令
def cmd_claim(repo: str, line: str, paths: list) -> int:
    if not paths:
        print("claim：没有给路径", file=sys.stderr)
        return 2
    f = os.path.join(repo, LIST_GLOB_PREFIX + line)
    new_file = not os.path.isfile(f)
    have = []
    if os.path.isfile(f):
        with open(f, encoding="utf-8-sig") as fh:
            have = [x.strip() for x in fh if x.strip() and not x.strip().startswith("#")]
    add = [p for p in paths if p not in have]
    if new_file:
        base = _sh(repo, "rev-parse", "HEAD", check=False).stdout.strip()
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("# claimed-at %s\n" % _now())
            if base:
                fh.write("# base %s\n" % base)
    if add:
        with open(f, "a", encoding="utf-8") as fh:
            fh.write("\n".join(add) + "\n")
    print("claim %s：%d 条（新增 %d）→ %s" % (line, len(have) + len(add), len(add),
                                              os.path.basename(f)))
    return 0


def cmd_show(repo: str, line: str) -> int:
    lists = list_files(repo)
    if not lists:
        print("未启用：本仓没有任何 %s* 清单（闸会静默放行，见 ADR-012）" % LIST_NAME)
        return 0
    for k in sorted(lists):
        mark = " ←" if k == line else ""
        print("%s（%d）%s" % (k, len(lists[k]), mark))
        for p in lists[k]:
            print("    %s" % p)
    return 0


def _staged(repo: str) -> list:
    raw = _out(repo, "diff", "--cached", "--name-only", "-z")
    return [p for p in raw.split("\0") if p]


def _dirty(repo: str) -> list:
    """工作区对 HEAD 有差异（含未暂存与已暂存）的路径。"""
    raw = _out(repo, "diff", "HEAD", "--name-only", "-z")
    return [p for p in raw.split("\0") if p]


def _tracked(repo: str, path: str) -> bool:
    """HEAD 里有没有这个路径。新文件（未跟踪）不该被判「已被带走」——它本来就还没有历史。"""
    return _sh(repo, "cat-file", "-e", "HEAD:%s" % path, check=False).returncode == 0


def _last_commit_of(repo: str, path: str):
    r = _sh(repo, "log", "-1", "--format=%h%x09%s", "--", path, check=False)
    s = (r.stdout or "").strip()
    return s or "(无提交)"


def cmd_check(repo: str, line: str) -> int:
    lists = list_files(repo)
    if not lists:
        print("未启用：没有 %s* 清单，无法判定归属（先 claim --line %s <paths>）" % (LIST_NAME, line))
        return 0
    cover = lists.get(line, [])
    staged = [p for p in _staged(repo) if not _is_local_state(p)]
    if not cover:
        print("× 清单里没有 %s 这一份；staged=%d。先 claim --line %s <paths>" % (line, len(staged), line))
        return 1

    outside = [p for p in staged if not covered(cover, p)]
    print("staged %d 项；%s 认领 %d 条前缀" % (len(staged), line, len(cover)))
    if staged:
        num = _out(repo, "diff", "--cached", "--numstat", "-z").split("\0")
        stat = {}
        for rec in num:
            parts = rec.split("\t")
            if len(parts) >= 3:
                stat[parts[2]] = (parts[0], parts[1])
        for p in staged:
            a, d = stat.get(p, ("?", "?"))
            print("  %s%s  +%s/-%s" % ("  " if covered(cover, p) else "× ", p, a, d))
    if outside:
        print("× 越界 %d 项（不是 %s 认领的，别的会话被扫进来了？）：" % (len(outside), line))
        for p in outside:
            print("    %s" % p)
        print("  修：git restore --staged <路径>；确实要提交就 claim 后重跑")
        return 1

    # 认领了、但 HEAD 已经没有差异 → 要么没改，要么内容已经被别人的提交带走
    dirty = set(_dirty(repo))
    clean = [p for p in cover if not p.endswith("*")
             and os.path.exists(os.path.join(repo, p)) and _tracked(repo, p)]
    taken = [p for p in clean if p not in dirty]
    if taken:
        print("~ 认领但对 HEAD 无差异 %d 项（没改，或已被别人的提交带走）：" % len(taken))
        for p in taken:
            print("    %s ← %s" % (p, _last_commit_of(repo, p)))
        print("  修：确认内容还在 → git log -1 -- <路径>；内容已进别人的提交就记一条 drift")
    return 0


def _head_paths(repo: str) -> list:
    raw = _out(repo, "show", "--pretty=format:", "--name-only", "-z", "HEAD")
    return [p for p in raw.split("\0") if p]


def cmd_commit(repo: str, line: str, msg: str, paths: list) -> int:
    if not paths:
        print("commit：必须显式给 -- <路径…>（本工具不做整树提交）", file=sys.stderr)
        return 2
    lists = list_files(repo)
    cover = lists.get(line, [])
    if not cover:
        print("× 没有 %s 的清单；先 claim --line %s <paths>" % (line, line), file=sys.stderr)
        return 1
    bad = [p for p in paths if not covered(cover, p)]
    if bad:
        print("× 这些路径不在 %s 的清单里：%s" % (line, ", ".join(bad)), file=sys.stderr)
        return 1
    dirty = set(_dirty(repo))
    flat = [p for p in paths if not p.endswith("*")]
    if flat:
        missing = [p for p in flat if p not in dirty and os.path.exists(os.path.join(repo, p))
                   and _tracked(repo, p)]
        if missing:
            print("× 这些路径对 HEAD 已无差异，提交会是空的：", file=sys.stderr)
            for p in missing:
                print("    %s ← %s" % (p, _last_commit_of(repo, p)), file=sys.stderr)
            print("  大概率已被别的提交带走：先确认内容，再决定是否只提交剩下的。", file=sys.stderr)
            return 1
    if ("[%s]" % line) not in msg:
        msg = "%s [%s]" % (msg.rstrip(), line)
        print("（提交信息缺身份标记，已补 %s）" % ("[%s]" % line))
    _sh(repo, "add", "--", *paths)
    env = _env(repo)
    env["PRECOMMIT_SESSION"] = line
    r = run_capture(git_argv(repo, "commit", "-m", msg, "--", *paths), env=env)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    if r.returncode != 0:
        return r.returncode
    touched = set(_head_paths(repo))
    lost = [p for p in flat if p not in touched]
    if lost:
        print("× 提交成功但 HEAD 没含这些路径（并发提交抢先？）：%s" % ", ".join(lost), file=sys.stderr)
        return 1
    sha = _out(repo, "log", "-1", "--format=%h").strip()
    subj = _out(repo, "log", "-1", "--format=%s").strip()
    print("HEAD %s %s（%d 路径，身份 %s）" % (sha, subj, len(touched), line))
    return 0


def cmd_drift(repo: str, line: str, n: int, history: bool = False) -> int:
    """近 n 个提交里，我方认领的路径出现在**没有身份标记**的提交 = 归属漂移。

    默认只从认领时刻往后看（`# claimed-at`）：认领之前的历史里，我自己的提交也没有
    身份标记，一并算进来会把信号淹掉。要复盘旧账用 `--history`。
    """
    cover = mine(repo, line)
    if not cover:
        print("未启用：%s 没有清单，无从判定 drift" % line)
        return 0
    # 基线是认领时的 HEAD：判据 `base..HEAD`，不靠时钟（同秒提交、时钟偏都不影响）
    since = "" if history else claimed_at(repo, line)
    base = "" if history else base_sha(repo, line)
    args = ["log", "-n", str(n), "--format=%h\t%s", "--name-only"]
    if base:
        args.insert(1, "%s..HEAD" % base)
    raw = _out(repo, *args)
    hits, cur = [], None
    for ln in raw.splitlines():
        f = ln.split("\t")
        if len(f) >= 2 and not ln.startswith((" ", "/")):
            cur = [f[0].strip(), f[1].strip(), []]
            hits.append(cur)
        elif ln.strip() and cur is not None:
            if not _is_local_state(ln.strip()):
                cur[2].append(ln.strip())
    swept = [(s_, subj, [p for p in fs if covered(cover, p)]) for s_, subj, fs in hits]
    swept = [h for h in swept if h[2] and ("[%s]" % line) not in h[1]]
    hits = swept
    scope = "全部历史" if history else ("%s..HEAD（认领于 %s）" % (base[:7], since)
                                        if base else "近 %d 个提交（清单无 base 头）" % n)
    if not hits:
        print("drift 0 项（%s，%s 的 %d 条前缀）" % (scope, line, len(cover)))
        return 0
    print("drift %d 项：我方文件落在别人的提交里（内容在，归属丢）" % len(hits))
    for sha, subj, owned in hits:
        print("  %s  %s" % (sha, subj or "(无 subject)"))
        for p in owned:
            print("      %s" % p)
    print("  这不是失败，是记录：审计按这条回指；不要把内容挪回去改写历史。")
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="提交归属作用域（GIT-ISOLATION-001）")
    ap.add_argument("cmd", choices=["claim", "check", "commit", "drift", "show"])
    ap.add_argument("--line", required=True, help="会话身份（与 .session_paths.<line> 对应）")
    ap.add_argument("--repo", default=".")
    ap.add_argument("-m", "--message", default="")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--history", action="store_true", help="drift 复盘全部历史（忽略认领时刻）")
    ap.add_argument("paths", nargs="*")
    a = ap.parse_args(argv)
    repo = os.path.abspath(a.repo)
    if a.cmd == "claim":
        return cmd_claim(repo, a.line, a.paths)
    if a.cmd == "show":
        return cmd_show(repo, a.line)
    if a.cmd == "check":
        return cmd_check(repo, a.line)
    if a.cmd == "commit":
        if not a.message.strip():
            print("commit 需要 -m", file=sys.stderr)
            return 2
        return cmd_commit(repo, a.line, a.message, a.paths)
    return cmd_drift(repo, a.line, a.n, history=a.history)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    t0 = time.time()
    rc = main()
    if rc == 2:
        print("（rc=2：工具没跑成，不是「你违规」）", file=sys.stderr)
    sys.exit(rc)