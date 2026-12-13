#!/usr/bin/env python3
"""hook_integrity_check：证明门禁**真的在 Git 的执行路径里**，而不是只声称装好了。

2026-12-13 事故：`core.hooksPath=.githooks`，而 install.sh 装到了 `.git/hooks`。
文件存在、权限 755、install 打印"已安装"——但 Git 从头到尾没读过它，push 一路畅通。
`安装成功 ≠ 执行成功 / 配置存在 ≠ 机制生效`。本模块就是给这句话做自动检查。

判据分四级（越靠后越强，也越贵）：
  1. resolved    有效 hooks 目录解析出来了（问 git，不自己猜）
  2. installed   文件在**那个**目录里
  3. executable  有 x 位 —— 没有时 Git 静默忽略，rc 还是 0（已实测），因此这条必须单列
  4. invoked     真被 Git 调用。用 `git push --dry-run` 观测 hook 打出的探针，
                 **不推任何对象**，但 Git 自己走了一遍调用链。

已知边界（别当安全边界用）：
  * `--no-verify`、`-c core.hooksPath=/dev/null`、直接 `git commit-tree` 都能绕过。
    本地 hook 是工程保护，不是强制边界；远端强制要在 CI / 服务端做。
  * `invoked` 依赖远端可达（`--dry-run` 仍要解析 remote）。远端不可达时它证明不了
    任何事——此时必须报 `unproven`，不许当通过。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

# 探针标记：hook 里 echo 这一行，本模块在 push 输出里找它。
# 用常量而不是"输出里有 toollint 字样"——后者会被警告文本偶然命中。
PROBE = "RIGCHECK_HOOK_PROBE"
HOOKS = ("pre-commit", "pre-push")


def _git(root: Path, *args, timeout=120) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), *args],
                           capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def resolve_hooks_dir(root) -> tuple[Path, str]:
    """git 实际会去读的 hooks 目录。**全工程唯一解析实现**。

    实测（git 2.34.1）：相对值以**工作树顶层**为基准，从子目录 push 也一样；
    绝对值直接可用；未设置则 `$GIT_DIR/hooks`。

    返回 (dir, kind)，kind ∈ {default, relative, absolute}。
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
    """1–3 级判据。返回 {dir, kind, findings:[], hooks:{name:{exists,executable}}}

    names 可收窄：临时仓里只装 pre-push 时，不该因为缺 pre-commit 就判红。
    真实仓默认两条都要。
    """
    root = Path(root)
    d, kind = resolve_hooks_dir(root)
    findings, hooks = [], {}
    for name in names:
        f = d / name
        exists = f.is_file()
        executable = exists and os.access(f, os.X_OK)
        hooks[name] = {"exists": exists, "executable": bool(executable),
                       "path": str(f)}
        if not exists:
            findings.append(f"{name}: 不存在于 {d}")
        elif not executable:
            findings.append(f"{name}: 无执行权限（Git 会**静默忽略**，rc 仍为 0）")
        elif name == "pre-push" and PROBE not in f.read_text(encoding="utf-8", errors="replace"):
            findings.append(f"{name}: 缺探针行 {PROBE}（无法证明被调用）")
    return {"dir": str(d), "kind": kind, "hooks": hooks, "findings": findings}


def prove_invocation(root, remote: str = "origin", timeout: int = 600,
                     names=HOOKS) -> dict:
    """第 4 级：让 Git 自己走一遍调用链（--dry-run，不推对象）。

    返回 {proven: bool, reason: str, excerpt: str}。远端不可达 ⇒ proven=False 且
    reason 明说「证明不了」，绝不降级成通过。
    """
    root = Path(root)
    static = static_check(root, names)
    if static["findings"]:
        return {"proven": False, "reason": "静态判据未过，跳过调用证明: "
                + "；".join(static["findings"]), "excerpt": ""}
    try:
        r = subprocess.run(
            ["git", "-C", str(root), "push", "--dry-run", remote, "HEAD"],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"proven": False, "reason": f"push --dry-run 超时（>{timeout}s）",
                "excerpt": ""}
    except (OSError, subprocess.SubprocessError) as e:
        return {"proven": False, "reason": f"无法执行 git push: {e}", "excerpt": ""}
    text = (r.stdout or "") + (r.stderr or "")
    line = next((ln for ln in text.splitlines() if PROBE in ln), "")
    if line:
        return {"proven": True, "reason": "Git 在 push 流程里执行了 pre-push（探针命中）",
                "excerpt": line.strip()[:200]}
    return {"proven": False,
            "reason": "push --dry-run 没有出现探针——要么没被调用，要么远端不可达",
            "excerpt": text.strip().splitlines()[-1][:200] if text.strip() else ""}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(".").resolve()
    for i, a in enumerate(argv):
        if a == "--root" and i + 1 < len(argv):
            root = Path(argv[i + 1]).resolve()
    if "--print-dir" in argv:
        # install.sh 用这个拿落点：解析逻辑只在本文件一处，sh 不再复刻
        print(resolve_hooks_dir(root)[0])
        return 0
    st = static_check(root)
    print(f"hooks 目录：{st['dir']}（来源={st['kind']}）")
    for name, info in st["hooks"].items():
        mark = "·" if info["exists"] and info["executable"] else "×"
        print(f"{mark} {name}：exists={info['exists']} executable={info['executable']}")
    prove = "--prove" in argv
    if prove:
        p = prove_invocation(root)
        print(f"{'·' if p['proven'] else '×'} invoked：{p['reason']}"
              + (f"（{p['excerpt']}）" if p["excerpt"] else ""))
        if not p["proven"] and not st["findings"]:
            st["findings"].append("invoked: " + p["reason"])
    for f in st["findings"]:
        print(f"× {f}")
    print("hook_integrity：" + ("OK" if not st["findings"] else "FAIL"))
    return 0 if not st["findings"] else 2


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    sys.exit(main())
