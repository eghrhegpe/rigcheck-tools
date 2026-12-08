#!/usr/bin/env python3
"""提交期旁路提醒：staged 路径是否都在本会话登记清单里（docs/1126 §十一）。

用法（放进 .git/hooks/pre-commit）：
    python3 _rigcheck/precommit_paths.py || exit 1

清单：仓库根 `.session_paths`，一行一个路径前缀（`*` 结尾表示目录前缀）。
越界时打印具体路径；确认无误用 `SKIP_PRECOMMIT=1 git commit ...` 放行。
没有清单时不拦，但会打一行「未启用」——否则「闸没装」「闸没触发」「闸被跳过」
在终端上是同一个结局，事后读不出来（2026-12-08 两个仓都没有清单，闸整天形同虚设）。
不做运行期 git 锁，也不改索引——只提示，决定权在人。
"""
import datetime
import os
import subprocess
import sys

LIST_NAME = ".session_paths"


def staged_paths(repo: str) -> list:
    out = subprocess.run(["git", "-C", repo, "diff", "--cached", "--name-only", "-z"],
                         capture_output=True, text=True, check=True).stdout
    return [p for p in out.split("\0") if p]


def allowed_prefixes(path: str) -> list:
    try:
        with open(path, encoding="utf-8") as f:
            return [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")]
    except FileNotFoundError:
        return []


def violations(cached: list, allow: list) -> list:
    """不在清单内的 staged 路径。清单里 `*` 结尾按目录前缀比。"""
    out = []
    for p in cached:
        hit = False
        for a in allow:
            if a.endswith("*"):
                hit = p.startswith(a[:-1])
            else:
                hit = p == a
            if hit:
                break
        if not hit:
            out.append(p)
    return out


def _log_skip(repo: str, reason: str, paths: list) -> None:
    """把 SKIP_PRECOMMIT=1 放行的事件写进 .git/precommit_skips.log（本地审计用）。

    为什么：闸被跳过时，提交树里看不到痕迹，事后无法区分「闸没触发」和「闸被跳过」。
    日志不进库、不带路径以外信息；测试用 `PRECOMMIT_SKIP_LOG=/tmp/x.log` 重定向，避免污染真账。
    """
    try:
        gd = subprocess.run(["git", "-C", repo, "rev-parse", "--git-dir"],
                            capture_output=True, text=True).stdout.strip()
        if not gd:
            return
        log = os.environ.get("PRECOMMIT_SKIP_LOG") or os.path.join(repo, gd, "precommit_skips.log")
        with open(log, "a", encoding="utf-8") as f:
            f.write("%s | %s | %s\n" % (datetime.datetime.now().isoformat(timespec="seconds"),
                                        reason, ",".join(paths[:12])))
    except OSError:
        pass


def docs_block_stale(repo: str, cached: list) -> tuple[bool, str]:
    """生成块（016 工具索引 / INDEX 全量表）提交前是否过期。

    只在 staged 触及工具脚本或索引路径时跑（`table --check` 约 15s，不拖每次提交）。
    2026-12-08 加：并行会话新增脚本不刷 016，红项会一直挂着（docs/016 就这样过期）。
    """
    if not os.path.exists(os.path.join(repo, "docs", "_archive", "INDEX.md")):
        return False, ""
    touch = any((p.startswith("_rigcheck/") and p.endswith(".py"))
                or p.startswith("docs/016-") or p in ("docs/_archive/INDEX.md", "docs/README.md")
                for p in cached)
    if not touch:
        return False, ""
    r = subprocess.run([sys.executable, os.path.join(repo, "_rigcheck", "run.py"), "table"],
                       cwd=repo, capture_output=True, text=True)
    if r.returncode == 0:
        return False, ""
    return True, (r.stdout or "") + (r.stderr or "")


def _note_once(repo: str, text: str) -> None:
    """同一条提示：该仓库首次出现时打印，之后只落日志（把「安静」与「失明」分开）。"""
    import hashlib
    import time
    base = os.path.join(repo, "_rigcheck", ".gate_cache")
    os.makedirs(base, exist_ok=True)
    key = hashlib.sha256(os.path.abspath(repo).encode()).hexdigest()[:10]
    seen = os.path.join(base, f"path_gate_notice_{key}.seen")
    try:
        with open(os.path.join(base, "precommit_path_gate.log"), "a", encoding="utf-8") as f:
            f.write("%s repo=%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), os.path.abspath(repo), text))
    except OSError:
        pass
    if os.path.exists(seen):
        return
    print(f"[precommit] {text}（此提示每个仓库只打印一次，后续只记 .gate_cache/precommit_path_gate.log）")
    try:
        open(seen, "w", encoding="utf-8").close()
    except OSError:
        pass


def main(repo: str = ".") -> int:
    stale, msg = docs_block_stale(repo, staged_paths(repo))
    if stale:
        print("[precommit] 生成块过期（工具/索引变了但没刷表）：")
        print(msg.strip()[-600:])
        print("修：python _rigcheck/run.py table --write 后重新 git add；急用 SKIP_PRECOMMIT=1。")
        if os.environ.get("SKIP_PRECOMMIT") != "1":
            return 1
        _log_skip(repo, "stale_blocks", staged_paths(repo))
    allow = allowed_prefixes(os.path.join(repo, LIST_NAME))
    if not allow:
        # 没登记清单 = 路径范围闸不启用（避免空仓库/新克隆被拦）。
        # 但**不能静默**：2026-12-08 实测主仓与工具仓都没有 .session_paths，
        # 于是这道闸整天一次也没触发，而提交里不断扫进并行会话的文件——
        # 「闸没触发」「闸被跳过」「闸根本没装」是三种状态，事后要能分开读。
        # 「闸没触发 / 被跳过 / 根本没装」要能分开读，但**不许刷屏**（2026-12-08 用户反馈：
        # 每次提交都提示一遍等于噪音，人会开始无视它）。改为：控制台只提示一次，
        # 之后每次照旧落一行到 precommit_path_gate.log——状态仍可审计，只是不吵。
        _note_once(repo, f"未启用路径范围闸：仓库根没有 {LIST_NAME}"
                         f"（本次只查生成块新鲜度；要启用就写一行一路径前缀）")
        return 0
    bad = violations(staged_paths(repo), allow)
    if not bad:
        return 0
    if os.environ.get("SKIP_PRECOMMIT") == "1":
        print(f"[precommit] 已按 SKIP_PRECOMMIT=1 放行，越界 {len(bad)} 条：")
        for p in bad:
            print(f"  - {p}")
        _log_skip(repo, "path_scope", bad)
        return 0
    print(f"[precommit] staged 里有 {len(bad)} 条不在 {LIST_NAME} 内（可能是并行会话的改动）：")
    for p in bad:
        print(f"  - {p}")
    print("确认要一起提交：SKIP_PRECOMMIT=1 git commit ...；否则 git restore --staged <路径>。")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
