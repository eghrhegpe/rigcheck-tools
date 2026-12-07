# -*- coding: utf-8 -*-
"""gate_cache.py — 闸门判词缓存：六仓工作树没动，同一套工具跑出的判词不会变。

体检是「同一棵树反复跑同一条命令」的典型（改一行脚本、再跑一次 doctor），而每次
都要把 2.4GB 资源仓走一遍、78MB 读数读一遍。这里只做一件事：把**判词文本**连同
产生它的**输入指纹**存起来，指纹一致就直接复用。

指纹 = 六仓 HEAD + 各自 `status --porcelain` 的摘要（未提交/未跟踪也算改动）。
任一仓脏了、HEAD 变了、工具仓自己改了 → 指纹变，缓存自然失效，不会拿旧判词冒充新结果。

不缓存「耗时」类输出：命中的时候就打一行 `cache hit`，耗时本来就没意义。

    from gate_cache import cached
    rc = cached("toollint", lambda: cmd_toollint(a))
"""
from __future__ import annotations

import hashlib
import io
import contextlib
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPOS = (".", "_rigcheck", "_rigcheck/reports", "rigcheck-assets", "rigcheck-dist", "rigcheck-binding")
CACHE_DIR = Path(os.environ.get("GATE_CACHE_DIR") or (HERE / ".gate_cache"))
REV = "1"                      # 缓存格式版本：改缓存键语义时抬这个数

# 每条闸门真正读的仓：范围越窄，缓存越容易命中，也不会被无关仓的改动误伤。
# `_rigcheck` 里新冒出的脚本会改 toollint 判词，所以它必须整仓算；assets/dist 只与
# status 相关，别让它们拖住别的闸门。
GATE_SCOPE = {
    # toollint 还会读主仓 docs/016（未挂清单）与 README 计数，主仓必须算进来
    "toollint": (".", "_rigcheck", "_rigcheck/reports"),
    "entrycheck": (".", "_rigcheck"),
    "docslint": (".",),
    "table": (".", "_rigcheck", "_rigcheck/reports"),
    # status 输出里带工具仓 HEAD（「守卫缓存对应 HEAD」那行），工具仓必须算进指纹
    "status": ("_rigcheck", "rigcheck-assets", "rigcheck-dist", "_rigcheck/reports"),
    "doctor": REPOS,
}


def _git(repo: Path, *args: str) -> str:
    try:
        cp = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                            text=True, timeout=25, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return ""
    return cp.stdout if cp.returncode == 0 else ""


def tree_key(scope=None) -> str | None:
    """六仓 (HEAD, status) 的摘要；任一仓读不到就返回 None（调用方按未命中处理）。

     六个 `git status` 里 assets 1.8s、dist 1.0s（2.4GB 仓要 stat 每个跟踪文件）。

    两个提速都保留语义：① `core.untrackedCache=true` 让 git 把「目录没变」的结论存进
    index，未跟踪扫描 2.0s→0.14s（变化由 git 按目录 mtime 自己判失效，不靠我们猜）；
    ② 六仓并发跑，墙钟取最慢那仓。
    """
    repos = tuple(scope or REPOS)

    def one(repo: str):
        p = ROOT / repo
        if not (p / ".git").exists():
            return None
        head = _git(p, "rev-parse", "HEAD").strip()
        if not head:
            return None
        dirt = _git(p, "-c", "core.untrackedCache=true", "status", "--porcelain")
        return f"{repo}|{head}|{hashlib.sha1(dirt.encode('utf-8')).hexdigest()}"

    try:
        with ThreadPoolExecutor(max_workers=len(repos)) as ex:
            parts = list(ex.map(one, repos))
    except OSError:
        return None
    if any(p is None for p in parts):
        return None
    return hashlib.sha1((REV + "\n" + "\n".join(parts)).encode("utf-8")).hexdigest()[:16]


def _path(name: str, key: str) -> Path:
    return CACHE_DIR / f"{name}-{key}.txt"


def load(name: str, key: str) -> tuple[int, str] | None:
    p = _path(name, key)
    if not p.is_file():
        return None
    try:
        first, body = p.read_text(encoding="utf-8").split("\n", 1)
        return int(first.removeprefix("rc=")), body
    except (OSError, ValueError):
        return None


def save(name: str, key: str, rc: int, text: str) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _path(name, key).write_text(f"rc={rc}\n{text}", encoding="utf-8")
    except OSError:
        pass


def cached(name: str, fn) -> int:
    """跑一条闸门：指纹命中就打旧判词，未命中就跑一遍并存下来。"""
    key = tree_key(GATE_SCOPE.get(name))
    if key:
        hit = load(name, key)
        if hit:
            rc, body = hit
            print(body, end="" if body.endswith("\n") else "\n")
            print(f"[cache] {name}: 工作树与上次一致，判词复用（rc={rc}）")
            return rc
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn()
    text = buf.getvalue()
    print(text, end="" if text.endswith("\n") else "\n")
    if key:
        save(name, key, rc, text)
    return rc
