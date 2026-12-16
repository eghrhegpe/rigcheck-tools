#!/usr/bin/env python3
"""扫描期工作区稳定性检查：给门禁的「输入」发收据。

为什么需要它 —— 门禁扫的是工作区快照，但快照不是原子的：
  扫描开始时 A.py 是 modified，扫到一半又被改，结束时**仍然**是 modified。
  只比 `git status --porcelain` 的前后哈希 ⇒ 两次完全一样 ⇒ 误判「没变」。
所以本模块分两级取证据：

  一级（git 视图，便宜）：HEAD + status -z + `diff --cached` + `diff` + 未跟踪清单 的摘要
  二级（内容视图，更可靠）：对**本门禁实际读到的文件**逐个 sha256

注意边界（不要过度承诺）：
  * 前后摘要相同 ≠ 扫描期间没发生过「改了又改回」。真正的原子保证只能对固定
    git tree / 独立 worktree 跑门禁。
  * 因此本模块的名字是 workspace_stability_check —— 它降低误判概率、把
    「结果不可信」显式化，**不宣称**提供了原子快照。

返回码语义（由调用方映射）：
  0 稳定   1 发现变化   2 无法取证（git 不可用等）
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path


def _git(root: Path, *args: str) -> bytes | None:
    try:
        r = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True, timeout=120,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()[:16]


def git_view(root: Path) -> dict:
    """一级证据：git 状态视图。任一子命令失败都返回 {}，调用方须当作不可信。"""
    head = _git(root, "rev-parse", "HEAD")
    status = _git(root, "status", "--porcelain", "-z")
    # --raw 而不是 --binary：raw 给的是**新旧 blob id**，本身就是内容指纹，
    # 且走 git 的增量索引；--binary 会把二进制内容整个展开再算，白付 IO。
    # 取证强度不降：判断「变没变」靠 id 足够，不需要内容本身。
    cached = _git(root, "diff", "--cached", "--raw")
    work = _git(root, "diff", "--raw")
    if head is None or status is None or cached is None or work is None:
        return {}
    # -z 下每条以 \0 结尾、形如 `?? path`（不是 key/value 两段）
    untracked = sorted(
        seg[3:].decode("utf-8", "replace")
        for seg in status.split(b"\0")
        if len(seg) > 3 and seg[:2] == b"??"
    )
    return {
        "head": head.decode().strip(),
        "status": _digest(status),
        "cached": _digest(cached),
        "worktree": _digest(work),
        "untracked": _digest("\n".join(untracked).encode()),
    }


def content_view(root: Path, rels) -> dict:
    """二级证据：门禁实际读到的文件身份。

    实现要点（2026-12-13 实测：逐文件 sha256 冷读 1526 件要 29.6s，占掉 fast 层六成）：
      * **clean 文件**直接用 git 的 blob id 作指纹 —— 那是 git 对内容算的摘要，
        clean 状态下与工作区字节一一对应，判断「变没变」等价，且不用读盘。
      * **dirty / untracked 文件**照旧真读 sha256（它们的字节可能不在任何 blob 里）。
    强度不降：clean 由 `status --porcelain` 证明，指纹由 git 给出，不是猜的。
    """
    root = Path(root)
    out = {}
    status = _git(root, "status", "--porcelain", "-z", "--untracked-files=all")
    dirty, untracked = set(), set()
    for seg in (status or b"").split(b"\0"):
        if len(seg) < 4:
            continue
        flag, path = seg[:2], seg[3:].decode("utf-8", "replace")
        if flag == b"??":
            untracked.add(path)
        else:
            dirty.add(path)
    ls = {}
    raw = _git(root, "ls-files", "-s", "-z")
    for seg in (raw or b"").split(b"\0"):
        if not seg:
            continue
        try:
            meta, path = seg.split(b"\t", 1)
            blobs = meta.split(b" ")[1].decode()
        except (ValueError, IndexError):
            continue
        ls[path.decode("utf-8", "replace")] = blobs

    for rel in rels:
        rel = str(rel)
        if rel not in dirty and rel not in untracked and rel in ls:
            out[rel] = "git:" + ls[rel][:16]     # clean：git 算过的内容摘要
            continue
        try:
            out[rel] = hashlib.sha256((root / rel).read_bytes()).hexdigest()[:16]
        except OSError:
            out[rel] = "missing"
    return out


def snapshot(root: Path, rels) -> dict:
    return {"git": git_view(Path(root)), "files": content_view(Path(root), rels)}


def diff_snapshots(before: dict, after: dict) -> list[str]:
    """返回人类可读的差异条目；空列表 = 稳定。"""
    why = []
    bg, ag = before.get("git") or {}, after.get("git") or {}
    if not bg or not ag:
        return ["git 视图不可用，无法取证"]
    for k in ("head", "status", "cached", "worktree", "untracked"):
        if bg.get(k) != ag.get(k):
            why.append(f"git/{k} 变了")
    for label in ("files", "docs"):
        bf, af = before.get(label) or {}, after.get(label) or {}
        changed = [p for p in bf if bf[p] != af.get(p)]
        if changed:
            shown = ", ".join(changed[:5]) + (" …" if len(changed) > 5 else "")
            why.append(f"{len(changed)} 个被扫文件内容变了[{label}]：{shown}")
    return why

def snapshot_with_rels(root: Path, docs_root: Path | None = None, docs=()):
    """run_tier 专用：一次取齐 等价 snapshot(root, rels) 的证据 + rels（受影响 .py 清单）。

    之前每个快照要跑 8 个 git 子进程：git_view 4 个 + content_view(files) 2 个
    + content_view(docs) 2 个；run_tier 前后各一次 = 16 个（实测 ~4.8s）。
    这里共用同一次 `git status --untracked-files=all`，只跑 5 个 git 子进程：
      rev-parse HEAD / status / diff --cached --raw / diff --raw / ls-files -s
    rels 也从 status+ls-files 直接导出，省掉 _tier_scan_paths 的 2 次 ls-files。
    docs 用普通 sha256（它们可能不在工具仓的 git 索引里，不能套 blob 快路径）。
    取证强度不低于旧实现：dirty/untracked 真读 sha256，clean 用 git blob id。
    """
    root = Path(root)
    rels_arg = None
    head = _git(root, "rev-parse", "HEAD")
    status = _git(root, "status", "--porcelain", "-z", "--untracked-files=all")
    cached = _git(root, "diff", "--cached", "--raw")
    work = _git(root, "diff", "--raw")
    raw = _git(root, "ls-files", "-s", "-z")
    dirty, untracked = set(), set()
    untracked_all = []
    for seg in (status or b"").split(b"\0"):
        if len(seg) < 4:
            continue
        flag, path = seg[:2], seg[3:].decode("utf-8", "replace")
        if flag == b"??":
            untracked.add(path)
            untracked_all.append(path)
        else:
            dirty.add(path)
    ls = {}
    for seg in (raw or b"").split(b"\0"):
        if not seg:
            continue
        try:
            meta, path = seg.split(b"\t", 1)
            blob = meta.split(b" ")[1].decode()
        except (ValueError, IndexError):
            continue
        ls[path.decode("utf-8", "replace")] = blob
    rels = sorted({p for p in ls if p.endswith(".py")}
                  | {p for p in untracked if p.endswith(".py")})
    if head is None or status is None or cached is None or work is None:
        git = {}
    else:
        git = {
            "head": head.decode().strip(),
            "status": _digest(status),
            "cached": _digest(cached),
            "worktree": _digest(work),
            "untracked": _digest("\n".join(sorted(untracked_all)).encode()),
        }
    files = {}
    for rel in rels:
        if rel not in dirty and rel not in untracked and rel in ls:
            files[rel] = "git:" + ls[rel][:16]
            continue
        try:
            files[rel] = hashlib.sha256((root / rel).read_bytes()).hexdigest()[:16]
        except OSError:
            files[rel] = "missing"
    docs_map = {}
    if docs_root is not None:
        for d in docs:
            p = Path(docs_root) / d
            try:
                docs_map[d] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            except OSError:
                docs_map[d] = "missing"
    meta = {
        "tracked": sum(1 for p in ls if p.endswith(".py")),
        "untracked": sum(1 for p in untracked if p.endswith(".py")),
        "dirty": sum(1 for p in dirty if p.endswith(".py")),
        "root": sum(1 for p in rels if "/" not in p),
    }
    return {"git": git, "files": files, "docs": docs_map}, rels, meta

