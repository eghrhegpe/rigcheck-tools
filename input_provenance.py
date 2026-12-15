# -*- coding: utf-8 -*-
"""input_provenance.py — 「本机通过」必须有来源：读的是哪棵树、哪份字节。

背景（2026-12-15，两次假绿同一根因）：
  1. `toollint` 读工作区（含未提交件），CI 读干净检出，两边结论不可比；
  2. `dupfunc_scan --uf-ledger check --index` 读**共享 git index**，而 index 里躺着别人的旧暂存，
     于是源 JSON 已更新、文档块已过期，本机仍判绿。

本工具只做一件事：给一次判定的**输入**打指纹，并在复核时判「输入没变」还是 UNJUDGED。

三种读数（同一文件可能三种都不同）：
  worktree  —— 盘上字节（工具默认读的）
  index     —— `git show :<path>`（要提交的快照）
  committed —— `git show HEAD:<path>`

判定口径（三态，不许把「不知道」记成通过）：
  0  VERIFIED   —— HEAD 与每个输入的 sha256 都与指纹一致
  1  MISMATCH   —— 输入内容变了（真·复核失败）
  3  UNJUDGED   —— HEAD 变了 / 读模式不明 / 输入缺失；结论不可比，必须重跑

用法：
  python input_provenance.py stamp . a.json b.json > prov.json
  python input_provenance.py verify . prov.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

READ_MODES = ("worktree", "index", "committed")
OK, MISMATCH, UNJUDGED = 0, 1, 3


def _git(root: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), *args],
                           capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return r.stdout.decode("utf-8", "replace")


def repo_root(p: Path) -> Path | None:
    """文件所在的 git 仓根（账仓嵌在工具仓里时必须用它，不能用外层仓）。"""
    d = Path(p)
    d = d if d.is_dir() else d.parent
    out = _git(d, "rev-parse", "--show-toplevel")
    return Path(out.strip()) if out else None


def head(root: Path) -> str | None:
    out = _git(root, "rev-parse", "HEAD")
    return out.strip() if out else None


def file_sha256(path: Path) -> str | None:
    p = Path(path)
    if not p.is_file():
        return None
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rev_sha256(root: Path, rel: str, rev: str) -> str | None:
    """`rev` 可为 HEAD / `:path`（index 写法由调用方给 `--cached`）。"""
    if rev == ":index":
        b = subprocess.run(["git", "-C", str(root), "show", ":" + rel], capture_output=True)
    else:
        b = subprocess.run(["git", "-C", str(root), "show", "%s:%s" % (rev, rel)],
                           capture_output=True)
    if b.returncode != 0:
        return None
    return hashlib.sha256(b.stdout).hexdigest()


def state(root: Path, rel: str) -> dict:
    """同一路径三种读数 + 「谁跟谁不一样」。"""
    root = Path(root)
    wt = file_sha256(root / rel)
    ix = rev_sha256(root, rel, ":index")
    cm = rev_sha256(root, rel, "HEAD")
    return {"path": rel, "worktree": wt, "index": ix, "committed": cm,
            "diverged": sorted({k for k, v in
                                (("worktree", wt), ("index", ix), ("committed", cm))
                                if v and v != (wt or cm)})}


def stamp(root: Path, rels: list[str], mode: str = "worktree") -> dict:
    """给一次判定的输入打指纹。`mode` 是本次实际读的模式，不许猜。"""
    if mode not in READ_MODES:
        raise ValueError("读模式必须是 %s 之一，收到 %r" % ("/".join(READ_MODES), mode))
    root = Path(root)
    inputs = []
    for rel in rels:
        st = state(root, rel)
        read = st[mode]
        inputs.append({"path": rel, "read_mode": mode, "sha256": read,
                       "head_sha256": st["committed"],
                       "note": None if read else "该模式下读不到（文件缺失或未入库）"})
    return {"head": head(root), "mode": mode, "inputs": inputs,
            "tool": "input_provenance.py", "schema": "v1"}


def verify(root: Path, prov: dict) -> tuple[int, list[str]]:
    """复核指纹。HEAD 变了 → UNJUDGED（不是 FAIL，也不是 PASS）。"""
    root = Path(root)
    msgs: list[str] = []
    cur = head(root)
    rc = OK
    if not prov.get("head"):
        msgs.append("UNJUDGED 指纹里没有 HEAD（不是 git 仓或未入库）")
        rc = UNJUDGED
    elif cur != prov["head"]:
        msgs.append("UNJUDGED HEAD 已变：%s → %s（结论不可比，重跑判定）"
                    % (prov["head"][:8], (cur or "?")[:8]))
        rc = UNJUDGED
    for it in prov.get("inputs", []):
        st = state(root, it["path"])
        now = st.get(it.get("read_mode", "worktree"))
        if not it.get("sha256"):
            msgs.append("UNJUDGED 指纹里 %s 本身就不可读（%s）" % (it["path"], it.get("note")))
            rc = max(rc, UNJUDGED) if rc != MISMATCH else rc
            continue
        if now is None:
            msgs.append("UNJUDGED %s 在 %s 模式下已读不到" % (it["path"], it.get("read_mode")))
            rc = max(rc, UNJUDGED) if rc != MISMATCH else rc
        elif now != it["sha256"]:
            msgs.append("MISMATCH %s 内容变了（%s 模式）：%s → %s"
                        % (it["path"], it.get("read_mode"), it["sha256"][:12], now[:12]))
            rc = MISMATCH
    if prov.get("mode") == "index" and any(
            it.get("head_sha256") and it.get("sha256") != it.get("head_sha256")
            for it in prov.get("inputs", [])):
        msgs.append("注意：有输入是按 index 读的，与 HEAD 不一致——这类通过只在「索引即快照」时成立")
    return rc, msgs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s1 = sub.add_parser("stamp", help="给输入打指纹（stdout 出 JSON）")
    s1.add_argument("root")
    s1.add_argument("paths", nargs="+")
    s1.add_argument("--mode", default="worktree", choices=READ_MODES)
    s2 = sub.add_parser("verify", help="复核指纹；0 一致 / 1 变了 / 3 UNJUDGED")
    s2.add_argument("root")
    s2.add_argument("prov")
    a = ap.parse_args(argv)

    if a.cmd == "stamp":
        print(json.dumps(stamp(Path(a.root), a.paths, a.mode), ensure_ascii=False, indent=1))
        return OK
    prov = json.loads(Path(a.prov).read_text(encoding="utf-8"))
    rc, msgs = verify(Path(a.root), prov)
    for m in msgs:
        print(m)
    print("provenance：%s" % ("VERIFIED" if rc == OK else
                              "MISMATCH（输入已变）" if rc == MISMATCH else "UNJUDGED"))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())