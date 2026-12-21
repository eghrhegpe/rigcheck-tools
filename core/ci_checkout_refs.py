"""Resolve cross-repo CI inputs once and attest the revisions actually tested."""
from __future__ import annotations
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from proc_io import exit_cli, git_argv, read_json, run_capture, write_json  # noqa: E402
from paths_hash import (  # noqa: E402
    ASSETS_DIRNAME,
    DIST_DIRNAME,
    LOGICAL_REPORTS_PREFIX,
    LOGICAL_TOOL_PREFIX,
)

import argparse
import json
import os
from pathlib import Path
import re

OWNER = "eghrhegpe"
REPOSITORIES = {
    "docs": ("AI-3d-model-library", "main"),
    "tools": ("rigcheck-tools", f"main/{LOGICAL_TOOL_PREFIX}"),
    "reports": ("rigcheck-data", f"main/{LOGICAL_REPORTS_PREFIX}"),
    "dist": (DIST_DIRNAME, f"main/{DIST_DIRNAME}"),
    "assets": (ASSETS_DIRNAME, f"main/{ASSETS_DIRNAME}"),
}
EXTERNAL = tuple(role for role in REPOSITORIES if role != "tools")
SHA_RE = re.compile(r"[0-9a-fA-F]{40}")
LOCK_SCHEMA = "ci-inputs-lock/v1"
# 跨仓输入锁：日常 push / pull_request 只认这份快照，兄弟仓 HEAD 漂移只在
# schedule（或显式 replay）时才解析远端。没有锁时保留旧的浮动行为并告警，
# 避免老分支/独立 worktree 因为缺文件直接卡死。
LOCK_PATH = _RIGCHECK_ROOT / ".github" / "ci_inputs.lock"


def sha(value, role):
    if not isinstance(value, str) or not SHA_RE.fullmatch(value):
        raise ValueError(f"{role}: expected a full 40-digit Git SHA")
    return value.lower()


def git(*args):
    return run_capture(git_argv(None, *map(str, args)), timeout=45, check=True).stdout.strip()


def remote_head(role, attempts=3):
    """解析远端 HEAD；网络抖动/超时重试，三次都失败才报错（附最后一次原因）。"""
    import subprocess
    import time
    repository, _ = REPOSITORIES[role]
    url = f"https://github.com/{OWNER}/{repository}.git"
    last = None
    for i in range(max(int(attempts), 1)):
        try:
            fields = git("ls-remote", "--exit-code", url, "HEAD").split()
            if len(fields) != 2 or fields[1] != "HEAD":
                raise ValueError(f"{role}: exactly one remote HEAD is required")
            return sha(fields[0], role)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError) as exc:
            last = exc
            if i + 1 < attempts:
                time.sleep(2 * (i + 1))
    raise ValueError(f"{role}: 远端 HEAD 解析失败（已尝试 {attempts} 次）：{last}")


def load_lock(path=None):
    """读取跨仓输入锁；不存在返回 None，存在但格式不对直接报错（不静默降级）。"""
    p = Path(path) if path is not None else LOCK_PATH
    if not p.is_file():
        return None
    doc = read_json(p)
    if not isinstance(doc, dict):
        raise ValueError(f"{p}: 跨仓输入锁必须是 JSON 对象")
    schema = doc.get("schema")
    if schema is not None and schema != LOCK_SCHEMA:
        raise ValueError(f"{p}: 不支持的跨仓输入锁 schema {schema!r}（应为 {LOCK_SCHEMA!r}）")
    return {role: sha(doc.get(role), f"lock.{role}") for role in EXTERNAL}


def write_lock(refs: dict, path=None) -> Path:
    p = Path(path) if path is not None else LOCK_PATH
    doc = {"schema": LOCK_SCHEMA}
    doc.update({role: sha(refs[role], f"lock.{role}") for role in EXTERNAL})
    write_json(p, doc, indent=1, sort_keys=True, newline=True)
    return p


def lock_drift(lock: dict, remote: dict) -> list:
    """→ [{"role", "lock", "remote"}]：按 EXTERNAL 顺序列出锁与远端 HEAD 不一致的角色。"""
    return [{"role": role, "lock": lock[role], "remote": remote[role]}
            for role in EXTERNAL if lock.get(role) != remote.get(role)]


def drift_markdown(drift: list, lock_present: bool = True) -> str:
    """漂移结果 → GitHub Step Summary / issue 正文用的 Markdown。"""
    if not lock_present:
        return "## 跨仓输入锁\n\n未找到 `.github/ci_inputs.lock`，无法比对。\n"
    if not drift:
        return "## 跨仓输入锁\n\n与远端 HEAD 一致，无漂移。\n"
    lines = ["## 跨仓输入锁漂移", "",
             "| 角色 | 锁（.github/ci_inputs.lock） | 远端 HEAD |", "| --- | --- | --- |"]
    for d in drift:
        lines.append(f"| {d['role']} | `{d['lock'][:12]}` | `{d['remote'][:12]}` |")
    lines += ["", "刷新：`python3 core/ci_checkout_refs.py lock --write` 并提交 `.github/ci_inputs.lock`。"]
    return "\n".join(lines) + "\n"


def _append_step_summary(md: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as fp:
        fp.write(md)


def plan(manual, tools, *, event="push", lock_path=None):
    """Resolve the external inputs once.

    - 显式给全四个 replay SHA → 原样使用（重放历史运行）；
    - schedule → 解析远端 HEAD（漂移探测），并与锁对比打印漂移；
    - 其余事件 → 读 .github/ci_inputs.lock；锁缺失才回退远端 HEAD 并告警。
    """
    checked = {"tools": sha(tools, "tools")}
    supplied = {role: manual[role] for role in EXTERNAL if manual.get(role)}
    if supplied and supplied.keys() != set(EXTERNAL):
        raise ValueError("Provide all four external SHAs to replay a previous run")
    if supplied:
        checked.update({role: sha(supplied[role], role) for role in EXTERNAL})
        return checked
    if event == "schedule":
        remote = {role: remote_head(role) for role in EXTERNAL}
        try:
            lock = load_lock(lock_path)
        except (OSError, ValueError) as exc:
            lock = None
            print(f"::warning title=ci-inputs-lock::跨仓输入锁不可读：{exc}")
        if lock:
            drift = lock_drift(lock, remote)
            detail = "；".join(f"{d['role']} lock={d['lock'][:12]} remote={d['remote'][:12]}"
                              for d in drift)
            print("跨仓漂移：" + (detail or "无（远端 HEAD 与锁一致）"))
            if drift:
                print(f"::warning title=ci-inputs-drift::跨仓输入锁落后于远端 HEAD：{detail}")
            _append_step_summary(drift_markdown(drift))
        else:
            print("跨仓漂移：未找到跨仓输入锁，无法比较")
            _append_step_summary(drift_markdown([], lock_present=False))
        checked.update(remote)
        return checked
    try:
        lock = load_lock(lock_path)
    except (OSError, ValueError) as exc:
        print(f"::warning title=ci-inputs-lock::跨仓输入锁不可读，回退为远端 HEAD：{exc}")
        lock = None
    if lock is None:
        print("::warning title=ci-inputs-lock::缺少跨仓输入锁，回退为浮动远端 HEAD；"
              "请运行 python3 core/ci_checkout_refs.py lock --write 锁定")
        checked.update({role: remote_head(role) for role in EXTERNAL})
    else:
        checked.update(lock)
    return checked


def lint_base(event, expected_head, payload):
    """Choose the ancestor for the actual checkout, never a live remote branch."""
    head = sha(expected_head, "GITHUB_SHA")
    if git("rev-parse", "--verify", "HEAD") != head:
        raise ValueError("lint baseline: checkout does not match GITHUB_SHA")
    if event == "push":
        base = sha(payload.get("before", ""), "push.before")
        if base == "0" * 40:
            raise ValueError("lint baseline: branch creation has no push.before commit")
        if sha(payload.get("after", ""), "push.after") != head or base == head:
            raise ValueError("lint baseline: push does not describe a change to the checked-out commit")
        git("merge-base", "--is-ancestor", base, head)
        return base
    if event == "pull_request":
        base = sha(payload["pull_request"]["base"]["sha"], "pull_request.base.sha")
        git("rev-parse", "--verify", "HEAD^2")
        if git("rev-parse", "--verify", "HEAD^1") != base:
            raise ValueError("lint baseline: PR merge checkout does not start from the event base")
        return base
    if event in ("schedule", "workflow_dispatch"):
        # No push range on these events: replay the checkout's latest integration.
        return git("rev-parse", "--verify", "HEAD^1")
    raise ValueError(f"lint baseline: unsupported event {event!r}")


def _print_lint_base():
    event = os.environ["GITHUB_EVENT_NAME"]
    payload = read_json(os.environ["GITHUB_EVENT_PATH"]) if event in ("push", "pull_request") else {}
    print(lint_base(event, os.environ["GITHUB_SHA"], payload))


def attest(root, expected):
    """Nested paths cannot silently resolve to their enclosing Git checkout."""
    found = {}
    for role, expected_sha in expected.items():
        repo, rel = REPOSITORIES[role]
        path = (root / rel).resolve()
        actual_root = Path(git("-C", path, "rev-parse", "--show-toplevel")).resolve()
        if actual_root != path:
            raise ValueError(f"{role}: wrong Git repository at {rel}")
        actual = git("-C", path, "rev-parse", "--verify", "HEAD").lower()
        if actual != sha(expected_sha, role):
            raise ValueError(f"{role}: checkout mismatch; expected {expected_sha}, saw {actual}")
        found[role] = dict(repository=f"{OWNER}/{repo}", path=rel, sha=actual)
    return dict(schema_version=1, repositories=found)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("plan")
    sub.add_parser("lint-base")
    lock_cmd = sub.add_parser("lock")
    lock_cmd.add_argument("--write", action="store_true", help="解析四个远端 HEAD 并写入跨仓输入锁")
    lock_cmd.add_argument("--check", action="store_true",
                          help="比对远端 HEAD 与锁：一致退出 0，有漂移退出 1，锁缺失 2，远端解析失败 3")
    lock_cmd.add_argument("--json", action="store_true", help="配合 --check：输出机器可读 JSON")
    lock_cmd.add_argument("--markdown", action="store_true",
                          help="配合 --check：输出 Step Summary / issue 正文用 Markdown")
    lock_cmd.add_argument("--out", type=Path, default=None, help="锁文件路径（默认 .github/ci_inputs.lock）")
    record = sub.add_parser("record")
    record.add_argument("--scope", choices=["gate", "binding"], required=True)
    record.add_argument("--root", type=Path, default=Path.cwd())
    record.add_argument("--out", type=Path, required=True)
    a = parser.parse_args()
    if a.mode == "plan":
        refs = plan({r: os.environ.get(f"REPLAY_{r.upper()}", "") for r in EXTERNAL},
                    os.environ["GITHUB_SHA"],
                    event=os.environ.get("GITHUB_EVENT_NAME", "push"))
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fp:
            fp.writelines(f"{k}={v}\n" for k, v in refs.items())
    elif a.mode == "lint-base":
        return exit_cli(_print_lint_base)
    elif a.mode == "lock":
        if a.write and a.check:
            parser.error("--write 与 --check 不能同时使用")
        if a.check:
            lock = load_lock(a.out)
            if lock is None:
                print(f"未找到跨仓输入锁：{a.out or LOCK_PATH}")
                return 2
            try:
                remote = {role: remote_head(role) for role in EXTERNAL}
            except (OSError, ValueError) as exc:
                print(f"::error title=ci-lock-drift::无法解析远端 HEAD：{exc}")
                return 3
            drift = lock_drift(lock, remote)
            if a.json:
                print(json.dumps({
                    "lock_present": True, "drift": drift,
                    "roles": {r: {"lock": lock[r], "remote": remote[r]} for r in EXTERNAL},
                }, ensure_ascii=False, sort_keys=True))
            elif a.markdown:
                print(drift_markdown(drift), end="")
            elif drift:
                for d in drift:
                    print(f"drift {d['role']} lock={d['lock'][:12]} remote={d['remote'][:12]}")
            else:
                print("跨仓输入锁：与远端 HEAD 一致")
            return 1 if drift else 0
        if not a.write:
            lock = load_lock(a.out)
            if lock is None:
                print(f"未找到跨仓输入锁：{a.out or LOCK_PATH}")
                return 1
            for role in EXTERNAL:
                print(f"{role}={lock[role]}")
            return 0
        refs = {role: remote_head(role) for role in EXTERNAL}
        path = write_lock(refs, a.out)
        print(f"已写入跨仓输入锁 {path}：" + " ".join(f"{role}={refs[role][:12]}" for role in EXTERNAL))
    else:
        roles = REPOSITORIES if a.scope == "gate" else ("docs", "tools")
        payload = attest(a.root, {r: os.environ[f"PIN_{r.upper()}"] for r in roles})
        payload["scope"] = a.scope
        write_json(a.out, payload, indent=2, sort_keys=True, ensure_ascii=True, newline=True)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fp:
            fp.write(f"### Git inputs: {a.scope}\n\n")
            for role, info in payload["repositories"].items():
                fp.write(f"- {role}: `{info['sha']}`\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
