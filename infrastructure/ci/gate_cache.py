# -*- coding: utf-8 -*-
"""infrastructure/ci/gate_cache.py — 闸门判词缓存：六仓工作树没动，同一套工具跑出的判词不会变。

体检是「同一棵树反复跑同一条命令」的典型（改一行脚本、再跑一次 doctor），而每次
都要把 2.4GB 资源仓走一遍、78MB 读数读一遍。这里只做一件事：把**判词文本**连同
产生它的**输入指纹**存起来，指纹一致就直接复用。

指纹 = 六仓 HEAD + 各自 `status --porcelain` 的摘要（未提交/未跟踪也算改动）。
任一仓脏了、HEAD 变了、工具仓自己改了 → 指纹变，缓存自然失效，不会拿旧判词冒充新结果。

不缓存「耗时」类输出：命中的时候就打一行 `cache hit`，耗时本来就没意义。

    from infrastructure.ci.gate_cache import cached
    rc = cached("toollint", lambda: cmd_toollint(a))
"""
from __future__ import annotations
import os as _os, sys as _sys  # layout bootstrap
_rc_ROOT = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
if _rc_ROOT not in _sys.path:
    _sys.path.insert(0, _rc_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, write_json  # noqa: E402

from proc_io import git_text_raw as _git
from paths_hash import LOGICAL_REPORTS_PREFIX, LOGICAL_TOOL_PREFIX, get_roots, text_digest, REPO_ROOT  # noqa: E402  摘要唯一实现
from rigcheck_util import ALL_VOLUMES, ASSET_VOLUMES  # 卷名单唯一来源（rigcheck_util 注释）

import io
import json
import contextlib
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = TOOL_REPO_ROOT
ROOT = REPO_ROOT
REPOS = (".", LOGICAL_TOOL_PREFIX, LOGICAL_REPORTS_PREFIX) + ALL_VOLUMES
CACHE_DIR = Path(os.environ.get("GATE_CACHE_DIR") or (HERE / ".gate_cache"))
REV = "5"                      # 缓存格式版本：改缓存键语义时抬这个数
                               # 3 (2026-12-09)：脏文件补 (size, mtime_ns)，同一批脏文件的再次改动不再复用旧判词
                               # 4 (2026-12-15)：table 闸只对 docs/ 与 _rigcheck/ 取指纹（见 GATE_PATHS），键语义变了

# 每条闸门真正读的仓：范围越窄，缓存越容易命中，也不会被无关仓的改动误伤。
# `_rigcheck` 里新冒出的脚本会改 toollint 判词，所以它必须整仓算。
GATE_SCOPE = {
    # toollint 还会读主仓 docs/016（未挂清单）与 README 计数，主仓必须算进来
    "toollint": (".", LOGICAL_TOOL_PREFIX, LOGICAL_REPORTS_PREFIX),
    "entrycheck": (".", LOGICAL_TOOL_PREFIX),
    # docslint 的判据代码住在 run.py（_docslint_body），改它必须让判词失效
    "docslint": (".", LOGICAL_TOOL_PREFIX),
    "table": (".", LOGICAL_TOOL_PREFIX, LOGICAL_REPORTS_PREFIX),
    # doctor 整体缓存包含各卷；内部 status 必须生成 schema 检查要消费的当前文档。
    "doctor": REPOS,
}

# 每条闸门真正会**读盘**的路径（相对各仓根）。给了就不再整仓 `git status`：
# 2026-12-15 实测并行会话一直往 `baselines/`、`rigcheck-assets/` 里写，整树指纹每跑一次都变，
# 于是缓存等于白建（每次提交都重算 96s 的 table）。table 闸只读 docs/ 与工具仓脚本，
# 别让无关仓的改动把它打穿。
# 约束：**列进来的路径必须覆盖这条闸门所有读盘入口**，漏一个就是拿旧判词冒充新结果。
# 漏了的表现是「改了但没红」，所以加路径时配一条负控（tests/test_gate_cache_scope.py）。
GATE_PATHS = {
    # table 渲染/校验：docs/ 下全部生成块 + 根 README 的行内计数 + 工具仓 HEAD/脚本（仓 HEAD 已在键里）
    # 工具仓只读「根级 *.py 的盘上计数」（wip 提示）与 HEAD blob；子目录脚本由 HEAD 覆盖，
    # 盘上改动影响不到 table 的判词。给 "." 等于没窄化——并行会话一改 bind/*.py 就全 miss。
    # `:(top,glob)*.py`：只认工具仓**根级**脚本。裸 `*.py` 会递归匹配 bind/、core/ 下的件，
    # 并行会话改一个子目录脚本就把 table 判词打穿（2026-12-15 实测）。
    # 账仓只列 table 真正读的三个真源：`status.json`、`critique/ledger.json`、`uv/`。
    # 其余（gate/ si/ topo/ 等读数）不是生成块的真源，却由各工具持续写入——
    # 2026-12-15 实测：不窄化时账仓 status 68KB、几秒一变，table 判词永远命中不了。
    "table": {".": ("docs", "README.md"),
              LOGICAL_TOOL_PREFIX: (":(top,glob)*.py",),
              LOGICAL_REPORTS_PREFIX: ("status.json", "critique", "uv")},
}


# 这些仓的 .gitignore 藏了闸门会读的盘面文件（reports/legacy/*.json 被 rule 13 扫），
# 所以要连 `--ignored=matching` 一起摘；其余仓开这个开关是整树重扫（assets 0.14s→1.9s），不开。
IGNORED_REPOS = (LOGICAL_REPORTS_PREFIX,)


def repo_path(repo: str) -> Path:
    """逻辑仓键 → 物理仓根；工具仓/账仓走 paths_hash 根解析，卷仓按嵌套/平级布局。"""
    if repo == LOGICAL_TOOL_PREFIX:
        return get_roots(root=ROOT).tool_root
    if repo == LOGICAL_REPORTS_PREFIX:
        return get_roots(root=ROOT).reports_root
    nested = ROOT / repo
    if repo in ALL_VOLUMES and not nested.exists():
        sibling = ROOT.parent / repo
        if sibling.exists():
            return sibling
    return nested


def _dirsig(p: Path, only=None) -> str:
    """顶层子目录名 + mtime 的摘要。

    git 不记空目录：新建一个还没放文件的资产目录，`status --porcelain` 一声不吭，
    但 status 闸门会多一行「这个资产在」。这里补一层目录签名，成本只有几次 stat。
    """
    items = []
    try:
        with os.scandir(p) as it:
            for e in it:
                if e.name in (".git", ".gate_cache", "__pycache__"):
                    continue
                # 窄化口径（GATE_PATHS）下只认列出来的顶层项：否则无关目录一建文件，
                # 它的 mtime 就把整条闸门的判词打穿——缓存等于白建。
                if only and "." not in only and e.name not in only:
                    continue
                try:
                    if not e.is_dir(follow_symlinks=False):
                        continue
                    items.append(f"{e.name}:{e.stat(follow_symlinks=False).st_mtime_ns}")
                except OSError:
                    continue
    except OSError:
        return ""
    return text_digest("|".join(sorted(items)), "sha1", short=12)


def _dirty_sig(base: Path, raw: str) -> str:
    """脏文件的 (路径, 大小, mtime_ns) 摘要。

    只看 status 文本不够：同一批脏文件再改一次内容，porcelain 一个字都不变，
    于是「工作树一致」的旧判词会被复用。2026-12-09 预检前实测到两例：
    `table --check` 在 `--write` 之后仍报 5 块过期（缓存 rc=1）、precommit 用旧判词拦提交。
    补每个脏文件一次 stat（脏文件通常个位数，成本可忽略），内容改动改 mtime_ns 即失效。
    """
    parts = [x for x in raw.split("\0") if x]
    items = []
    i = 0
    while i < len(parts):
        ent = parts[i]
        st, pth = ent[:2], ent[3:]
        if st and st[0] in ("R", "C"):
            i += 1                      # -z 下重命名/复制条目后面紧跟原路径，跳过
        i += 1
        if not pth:
            continue
        try:
            s = (base / pth).stat()
            items.append(f"{pth}:{s.st_size}:{s.st_mtime_ns}")
        except OSError:
            items.append(f"{pth}:-")
    return text_digest("|".join(sorted(items)), "sha1")


def tree_key(scope=None, paths=None) -> str | None:
    """六仓 (HEAD, status) 的摘要；任一仓读不到就返回 None（调用方按未命中处理）。

     六个 `git status` 里 assets 1.8s、dist 1.0s（2.4GB 仓要 stat 每个跟踪文件）。

    两个提速都保留语义：① `core.untrackedCache=true` 让 git 把「目录没变」的结论存进
    index，未跟踪扫描 2.0s→0.14s（变化由 git 按目录 mtime 自己判失效，不靠我们猜）；
    ② 六仓并发跑，墙钟取最慢那仓。
    """
    repos = tuple(scope or REPOS)

    def one(repo: str):
        p = repo_path(repo)
        if not (p / ".git").exists():
            return None
        head = _git(p, "rev-parse", "HEAD").strip()
        if not head:
            return None
        extra = ["--ignored=matching"] if repo in IGNORED_REPOS else []
        lim = (paths or {}).get(repo)
        tail = ["--", *lim] if lim else []
        dirt = _git(p, "-c", "core.untrackedCache=true", "status", "--porcelain", "-z", *extra, *tail)
        # -z 输出不带引号转义，路径能直接 stat；文本摘要与脏文件 sig 都用这一份输出
        return (f"{repo}|{p}|{head}|{text_digest(dirt, 'sha1')}"
                f"|{_dirty_sig(p, dirt)}|{_dirsig(p, lim)}")

    try:
        with ThreadPoolExecutor(max_workers=len(repos)) as ex:
            parts = list(ex.map(one, repos))
    except OSError:
        return None
    if any(p is None for p in parts):
        return None
    return text_digest(REV + "\n" + "\n".join(parts), "sha1", short=16)


def audit() -> list[str]:
    """缓存键的自查：每种闸门的指纹都必须覆盖「判据代码自己」。返回问题清单。

    两种「没有 .git」要分开（12-12 CI 实测）：
      · 目录根本不在 —— 这台机器没 clone 那个仓（CI 只 clone 三仓）。不该红：
        同时 cache_key() 对缺件直接返回 None ⇒ 不复用旧判词，失效方向是保守的。
      · 目录在、却不是 git 仓 —— 真配错了（拷来的树、.git 被清），照红。
    """
    errs = []
    for name, scope in GATE_SCOPE.items():
        if LOGICAL_TOOL_PREFIX not in scope:
            errs.append(f"{name}: 指纹不含 _rigcheck —— 改判据代码后仍会复用旧判词")
        for repo in scope:
            p = repo_path(repo)
            if not p.exists():
                continue                    # 没 clone：见 docstring，不算缺陷
            if not (p / ".git").exists():
                errs.append(f"{name}: scope 里的 {repo} 存在但不是 git 仓")
    return errs


def audit_missing() -> list[str]:
    """scope 里本机没有 clone 的仓（只用于打提示，不判红）。"""
    out = []
    for _, scope in GATE_SCOPE.items():
        for repo in scope:
            if not repo_path(repo).exists() and repo not in out:
                out.append(repo)
    return out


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
    """写判词缓存。**原子落盘**（tmp + os.replace）：

    提交期多条闸并行跑（2026-12-15 hook 并行化），两个进程同时写同一目录时，
    直接 `write_text` 会让另一个进程读到半截文件——`load` 会当未命中（不误判），
    但缓存从此长期失效，等于白建。rename 在同一文件系统上是原子的。
    """
    from proc_io import atomic_write_text
    try:
        atomic_write_text(_path(name, key), f"rc={rc}\n{text}")
    except OSError:
        pass


def cached(name: str, fn) -> int:
    """跑一条闸门：指纹命中就打旧判词，未命中就跑一遍并存下来。"""
    key = tree_key(GATE_SCOPE.get(name), GATE_PATHS.get(name))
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
        # 闸门自己会写账（doctor 里的 status 就改写 reports/status.json）：按**跑完**的
        # 指纹落盘，否则每次冷跑都把「下一次的键」写坏 → 永远只能命中一次
        # 落盘键必须与查表键同口径（带 paths）——2026-12-15 修：这里漏传 paths，
        # 窄化后存的是「整仓指纹」，查的是「窄化指纹」，两者永不相等 → 命中率 0%。
        save(name, tree_key(GATE_SCOPE.get(name), GATE_PATHS.get(name)) or key, rc, text)
    return rc

# ── 按文件事实的通用小缓存（2026-12-15）──
# 背景：`toollint --fast` 的 `_script_refs`（读 1070 个 .py 找 import/字面量引用，5s）与
# `infrastructure/lint/check_thresholds.scan_all`（逐行套 3 条正则，5s）**各自把整棵工具仓读了一遍**，
# 而这两份事实只跟单个文件的内容有关。这里按 (相对路径, mtime_ns, size) 记下来：
# 只重算改过的文件，命中率在提交期接近 100%（一个提交动不了几个 .py）。
#
# 为什么用 mtime+size 而不是内容 sha：算 sha 要先读文件，省下的正是那次读。
# 代价是「同 size 同 mtime 的内容替换」认不出来——那是 cp -p / 时间戳手术才会出现的形状，
# 本仓没有这种写法；真要防，删掉 `.gate_cache/facts_*.json` 即可让缓存从零建。
_FACTS: dict[str, dict] = {}
_FACTS_DIRTY: set[str] = set()
# 每个 tag 里**本进程真正改过**的键。落盘时只把这些键合并进磁盘当前内容，
# 不能整表覆盖：两个进程各自读到旧表，只改了自己的键，整表写会丢掉对方刚写的项。
_FACTS_DIRTY_KEYS: dict[str, set[str]] = {}


def _facts_path(tag: str):
    return CACHE_DIR / f"facts_{tag}.json"


def _flock(fh, unlock: bool = False) -> bool:
    """尽量取文件锁；没有 fcntl 或加锁失败返回 False（调用方退化处理）。"""
    try:
        import fcntl
    except ImportError:
        return False
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN if unlock else fcntl.LOCK_EX)
        return True
    except OSError:
        return False


@contextlib.contextmanager
def _facts_lock(dst: Path):
    """跨进程互斥（fcntl.flock）；没有 fcntl 的平台退化为仅原子替换。"""
    lock = dst.with_name(dst.name + ".lock")
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        fh = lock.open("a+", encoding="utf-8")
    except OSError:
        yield
        return
    locked = _flock(fh)
    try:
        yield
    finally:
        if locked:
            _flock(fh, unlock=True)
        fh.close()


def facts_load(tag: str) -> dict:
    if tag not in _FACTS:
        try:
            _FACTS[tag] = read_json(_facts_path(tag))
        except (OSError, ValueError):
            _FACTS[tag] = {}
    return _FACTS[tag]


def facts_get(tag: str, rel: str, sig: tuple):
    """命中的缓存值；未命中返回 None（调用方自己算，再 `facts_put`）。"""
    hit = facts_load(tag).get(rel)
    if not hit:
        return None
    if tuple(hit.get("sig") or ()) != tuple(sig):
        return None
    return hit.get("v")


def facts_put(tag: str, rel: str, sig: tuple, value) -> None:
    facts_load(tag)[rel] = {"sig": list(sig), "v": value}
    _FACTS_DIRTY.add(tag)
    _FACTS_DIRTY_KEYS.setdefault(tag, set()).add(rel)


def facts_flush() -> None:
    """落盘。锁内读盘 + 按脏键合并 + 原子替换。

    原子替换只防半文件，防不了丢更新：提交期多条闸/多进程同时改同一 tag，
    各自持有启动时读到的旧表，整表覆盖会把对方刚写入的键抹掉。这里只合并
    本进程 facts_put 过的键，读-合并-写全程在同一把文件锁里。
    """
    for tag in list(_FACTS_DIRTY):
        try:
            dst = _facts_path(tag)
            local = _FACTS.get(tag, {})
            keys = _FACTS_DIRTY_KEYS.get(tag)
            if keys is None:
                keys = set(local)
            with _facts_lock(dst):
                try:
                    disk = read_json(dst)
                    if not isinstance(disk, dict):
                        disk = {}
                except (OSError, ValueError):
                    disk = {}
                for k in keys:
                    if k in local:
                        disk[k] = local[k]
                write_json(dst, disk)
            _FACTS[tag] = disk
            _FACTS_DIRTY.discard(tag)
            _FACTS_DIRTY_KEYS.pop(tag, None)
        except OSError as e:
            # 写不进去只是「下次重算」，但要说出来——静默失败会让缓存永远建不起来还没人知道
            print(f"gate_cache/facts_{tag}：缓存写不进去（{e}），本轮结果照用", file=sys.stderr)
