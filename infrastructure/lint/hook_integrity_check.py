#!/usr/bin/env python3
"""hook_integrity_check：证明门禁**真的在 Git 的执行路径里**，而不是只声称装好了。

2026-12-13 事故：`core.hooksPath=.githooks`，而 install.sh 装到了 `.git/hooks`。
文件存在、权限 755、install 打印"已安装"——但 Git 从头到尾没读过它，push 一路畅通。
`安装成功 ≠ 执行成功 / 配置存在 ≠ 机制生效`。本模块就是给这句话做自动检查。

四级判据（证据等级，不可压缩成一个 installed=True）：
  1. resolved    问 git 要有效目录（不自己猜；实测相对值按**工作树顶层**解析）
  2. installed   文件在**那个**目录里
  3. executable  有 x 位 —— 没有时 Git 静默忽略、rc 仍 0（已实测），故必须单列
  4. invoked     真被 Git 调用：`git push --dry-run` **不推任何对象**，靠**本次 nonce**
                 探针判定，不是靠固定字符串（固定串会被别的脚本偶然打出 → 假阳性）

三态，且**不给自身豁免**：
  PASS       0  已验证满足
  POLICY     1  配置与预期不符（如 hooksPath 指向不存在的目录）
  INTEGRITY  2  已证实违反（缺文件 / 无 x 位 / 缺探针）
  UNPROVEN   3  当前条件不足以证明（远端不可达、超时）—— **不算通过**

已知边界：
  * `--no-verify`、`-c core.hooksPath=/dev/null`、`git commit-tree` 都能绕过。
    本地 hook 是工程保护，不是强制边界；远端强制要在 CI / 服务端做。
  * `invoked` 只证明「本机 / 本 worktree / 本 hooksPath / 本 remote / 本次」这一条链，
    不能推广到别的机器或 linked worktree。所以报告里把验证上下文一并记下来。
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.abspath(__file__)))  # noqa: E402
from proc_io import run_capture, git_text, git_argv  # noqa: E402


import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

# 探针：hook 里 echo 这一行。--prove 时通过环境变量注入 nonce，只认本次 nonce。
PROBE = "RIGCHECK_HOOK_PROBE"
NONCE_ENV = "RIGCHECK_HOOK_NONCE"
HOOKS = ("pre-commit", "pre-push")

PASS, POLICY, INTEGRITY, UNPROVEN = "PASS", "POLICY", "INTEGRITY", "UNPROVEN"
_RC = {PASS: 0, POLICY: 1, INTEGRITY: 2, UNPROVEN: 3}


def _git(root: Path, *args, timeout: int = 120) -> str | None:
    """本仓 git 读数：rc≠0 / 起不来 / 超时一律 None（调用方只关心「有没有答案」）。"""
    return git_text(root, *args, timeout=timeout)


def resolve_hooks_dir(root) -> tuple[Path, str]:
    """git 实际会去读的 hooks 目录。**全工程唯一解析实现**。

    实测（git 2.34.1）：相对值以**工作树顶层**为基准，从子目录 push 也一样；
    绝对值直接可用；未设置则 `$GIT_DIR/hooks`。
    兼容性口径只覆盖实测过的版本与组合；其它版本 / bare / linked worktree 需另测。
    """
    root = Path(root)
    raw = _git(root, "config", "--get", "core.hooksPath")
    if not raw:
        return (root / ".git" / "hooks").resolve(), "default"
    p = Path(raw)
    if p.is_absolute():
        return p.resolve(), "absolute"
    return (root / p).resolve(), "relative"


def static_check(root, names=HOOKS) -> dict:
    """1–3 级。返回 {dir, kind, status, findings, hooks:{...}}

    names 可收窄：临时仓只装 pre-push 时不该因缺 pre-commit 判红。
    """
    root = Path(root)
    d, kind = resolve_hooks_dir(root)
    findings, hooks = [], {}
    if not d.is_dir():
        findings.append(f"有效 hooks 目录不存在：{d}（core.hooksPath 与仓库不符）")
        return {"dir": str(d), "kind": kind, "status": POLICY,
                "hooks": hooks, "findings": findings}
    for name in names:
        f = d / name
        exists = f.is_file()
        executable = exists and os.access(f, os.X_OK)
        hooks[name] = {"exists": exists, "executable": bool(executable), "path": str(f)}
        if not exists:
            findings.append(f"{name}: 不存在于 {d}")
        elif not executable:
            findings.append(f"{name}: 无执行权限（Git 会**静默忽略**，rc 仍为 0）")
        elif name == "pre-push" and PROBE not in f.read_text(encoding="utf-8", errors="replace"):
            findings.append(f"{name}: 缺探针行 {PROBE}（无法证明被调用）")
    return {"dir": str(d), "kind": kind,
            "status": INTEGRITY if findings else PASS,
            "hooks": hooks, "findings": findings}


def _context(root: Path, remote: str, kind: str, dir_: str) -> dict:
    return {
        "git_version": _git(root, "version") or "?",
        "worktree": str(root),
        "hooks_path_kind": kind,
        "hooks_dir": dir_,
        "remote": remote,
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }


def prove_invocation(root, remote: str = "origin", timeout: int = 600,
                     names=HOOKS) -> dict:
    """第 4 级：让 Git 自己走一遍调用链（--dry-run，不推对象）。

    返回 {status, proven, reason, excerpt, nonce, context}。
    """
    root = Path(root)
    static = static_check(root, names)
    ctx = _context(root, remote, static["kind"], static["dir"])
    if static["findings"]:
        return {"status": static["status"], "proven": False,
                "reason": "前置判据未过，跳过调用证明：" + "；".join(static["findings"]),
                "excerpt": "", "nonce": "", "context": ctx}

    nonce = secrets.token_hex(6)
    marker = f"{PROBE}:{nonce}"
    env = {**os.environ, NONCE_ENV: nonce}
    try:
        r = run_capture(git_argv(str(root), "push", "--dry-run", remote, "HEAD"), timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"status": UNPROVEN, "proven": False,
                "reason": f"push --dry-run 超时（>{timeout}s）", "excerpt": "",
                "nonce": nonce, "context": ctx}
    except (OSError, subprocess.SubprocessError) as e:
        return {"status": UNPROVEN, "proven": False,
                "reason": f"无法执行 git push：{e}", "excerpt": "",
                "nonce": nonce, "context": ctx}
    text = (r.stdout or "") + (r.stderr or "")
    if marker in text:
        return {"status": PASS, "proven": True,
                "reason": "Git 在 push 流程里执行了 pre-push（本次 nonce 命中）",
                "excerpt": marker, "nonce": nonce, "context": ctx}
    fixed = next((ln for ln in text.splitlines() if PROBE in ln), "")
    return {"status": UNPROVEN, "proven": False,
            "reason": "未命中本次 nonce——要么没被调用，要么远端不可达"
                      + (f"（只见非本次探针：{fixed.strip()[:80]}，不计为证据）" if fixed else ""),
            "excerpt": (text.strip().splitlines() or [""])[-1][:200],
            "nonce": nonce, "context": ctx}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(".").resolve()
    for i, a in enumerate(argv):
        if a == "--root" and i + 1 < len(argv):
            root = Path(argv[i + 1]).resolve()
    if "--print-dir" in argv:
        # 落点解析只在本文件一处：sh 里再抄一遍就是「清单多处手抄」第 N 次复发
        print(resolve_hooks_dir(root)[0])
        return 0

    st = static_check(root)
    print(f"hooks 目录：{st['dir']}（来源={st['kind']}）")
    for name, info in st["hooks"].items():
        mark = "·" if info["exists"] and info["executable"] else "×"
        print(f"{mark} {name}：exists={info['exists']} executable={info['executable']}")

    status = st["status"]
    if "--prove" in argv:
        p = prove_invocation(root)
        print(f"{'·' if p['proven'] else '×'} invoked：{p['reason']}")
        c = p["context"]
        print(f"  上下文：{c['git_version']} / {c['hooks_path_kind']} / "
              f"remote={c['remote']} / {c['at']}")
        if p["status"] != PASS:
            status = p["status"]

    for f in st["findings"]:
        print(f"× {f}")
    print(f"hook_integrity：{status}")
    return _RC[status]


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    sys.exit(main())
