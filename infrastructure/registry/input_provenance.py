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
import json
import sys
from functools import lru_cache
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from infrastructure.registry import provenance as PR   # 六态分类（commit-backed / worktree-differs / …）与 CI strict_rc（2026-12-20 上移到 infrastructure）

READ_MODES = ("worktree", "index", "committed")

# git 命令行一次最多塞多少个路径。
# 分层布局后脚本进族目录，收进来的输入从 11 个顶层件变成 2000+ 个；一次全塞进
# 命令行会撞上限——Windows 是 32K 字符（WinError 206），Linux ARG_MAX 2MB 但也不该
# 把整仓路径堆进一条命令。分批后每条命令只带一批路径，git 调用次数仍远少于逐件问。
_GIT_ARG_BATCH = 200


def _chunks(seq, n):
    """按 n 个一批切 seq（不引 itertools：这里只需要这个）。"""
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]
OK, MISMATCH, UNJUDGED = 0, 1, 3


def repo_root(p: Path) -> Path | None:
    """文件所在的 git 仓根（账仓嵌在工具仓里时必须用它，不能用外层仓）。

    仓根判定沿用 provenance.probe 的同一口径（`rev-parse --show-toplevel`）。
    """
    r = PR.probe(p if p.is_file() else p / "x")
    return Path(r["top"]) if r.get("top") else None


def head(root: Path) -> str | None:
    return PR._git(Path(root), "rev-parse", "HEAD")     # 同一 git 调用口径，不另写一份


from proc_io import read_json, run_capture, git_argv  # noqa: E402
from paths_hash import sha256_of, bytes_digest, text_digest  # noqa: E402


def rev_sha256(root: Path, rel: str, rev: str) -> str | None:
    """`rev` 可为 HEAD / `:path`（index 写法由调用方给 `--cached`）。"""
    if rev == ":index":
        b = run_capture(git_argv(str(root), "show", ":" + rel), text=False)
    else:
        b = run_capture(git_argv(str(root), "show", "%s:%s" % (rev, rel)), text=False)
    if b.returncode != 0:
        return None
    return bytes_digest(b.stdout)


def state(root: Path, rel: str) -> dict:
    """同一路径三种读数 + 「谁跟谁不一样」。

    `worktree` / `committed` 的**归哪一态**交给 `provenance.probe`（六态口径已冻结），
    本函数只补两件它没有的：`index` 读数（共享 index 事故的取证口）与 sha256（可跨机比对）。
    """
    root = Path(root)
    pr = PR.probe(root / rel, root=root)
    wt = sha256_of(root / rel)
    ix = rev_sha256(root, rel, ":index")
    cm = rev_sha256(root, rel, "HEAD")
    return {"path": rel, "worktree": wt, "index": ix, "committed": cm,
            "prov_state": pr["state"],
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


def corpus(root: Path, patterns: list[str]) -> list[str]:
    """按 glob 收集相对路径（排序、去重）。供批量清单用。"""
    root = Path(root)
    out: list[str] = []
    for pat in patterns:
        for p in sorted(root.glob(pat)):
            if p.is_file():
                rel = p.relative_to(root).as_posix()
                if rel not in out:
                    out.append(rel)
    return out


@lru_cache(maxsize=8192)
def _repo_of_dir(d: str) -> str | None:
    """按**目录**缓存仓根：`provenance.probe` 一次要跑三条 git，566 个文件逐个问会拖到分钟级。"""
    b = run_capture(git_argv(d, "rev-parse", "--show-toplevel"), text=False)
    if b.returncode != 0:
        return None
    return b.stdout.decode("utf-8", "replace").strip() or None


def _repo_of(p: Path) -> str | None:
    return _repo_of_dir(str(Path(p).resolve().parent))


def _group_by_repo(root: Path, rels: list[str]) -> dict:
    """按「输入所在仓」分组：账仓嵌在工具仓里时，用外层仓问 `_rigcheck/x.py` 会一条都问不到。

    这正是本工具当初要治的两个假绿之一（2026-12-15），所以分组必须在这里做，
    不能指望调用方把仓拼对。
    """
    groups: dict = {}
    base = Path(root)
    for rel in rels:
        rr = _repo_of(base / rel)
        groups.setdefault(rr, []).append(rel)
    return groups


def _oids_git(root: Path, rels: list[str], mode: str) -> dict:
    """一次 git 调用取一批 blob oid（index / committed）。"""
    out: dict = {}
    for repo, group in _group_by_repo(Path(root), rels).items():
        if not repo:                        # 不在任何仓里：该模式下无身份
            continue
        repo = Path(repo)
        # 子路径按「相对该仓根」算，不能靠前缀猜：账仓、嵌套工具仓、主仓三种情形前缀都不同
        sub = []
        for rel in group:
            try:
                sub.append((Path(root) / rel).resolve().relative_to(repo).as_posix())
            except ValueError:
                sub.append(rel)
        got = {}
        for batch in _chunks(sub, _GIT_ARG_BATCH):
            if mode == "index":
                b = run_capture(git_argv(str(repo), "ls-files", "-s", "--", *batch), text=False)
                for line in b.stdout.decode("utf-8", "replace").splitlines():
                    parts = line.split("\t")
                    if len(parts) == 2:
                        got[parts[1]] = parts[0].split()[1]
            else:
                b = run_capture(git_argv(str(repo), "ls-tree", "-r", "HEAD", "--", *batch), text=False)
                for line in b.stdout.decode("utf-8", "replace").splitlines():
                    meta, _, path = line.partition("\t")
                    bits = meta.split()
                    if len(bits) >= 3 and bits[1] == "blob":
                        got[path] = bits[2]
        for rel, subrel in zip(group, sub):
            if subrel in got:
                out[rel] = got[subrel]
    return out


def _oids_worktree(root: Path, rels: list[str]) -> dict:
    """工作树字节 → blob oid（与 index/HEAD 同一坐标，才可比）。`git hash-object` 一次问完。"""
    out: dict = {}
    for repo, group in _group_by_repo(Path(root), rels).items():
        if not repo:
            continue
        repo = Path(repo)
        paths = [str(Path(root) / rel) for rel in group]
        for batch in _chunks(paths, _GIT_ARG_BATCH):
            b = run_capture(git_argv(str(repo), "hash-object", "--", *batch), text=False)
            for rel, oid in zip(batch, b.stdout.decode("utf-8", "replace").split()):
                out[Path(rel).relative_to(Path(root)).as_posix()] = oid
    return out


def oids(root: Path, rels: list[str], mode: str) -> dict:
    if mode not in READ_MODES:
        raise ValueError("读模式必须是 %s 之一，收到 %r" % ("/".join(READ_MODES), mode))
    root = Path(root)
    if mode == "worktree":
        return _oids_worktree(root, rels)
    return _oids_git(root, rels, mode)


def manifest(root: Path, rels: list[str], mode: str = "worktree") -> dict:
    """一批输入的整体身份：`{模式, 条数, digest}`。

    为什么用 blob oid 而不是各自 sha256：worktree 用 `git hash-object`、index 用
    `git ls-files -s`、HEAD 用 `git ls-tree` 都产出同一种 oid，三种读数才**能互相比较**；
    各算一份 sha256 的话，「工作树 vs 索引」这种差异永远说不清。
    """
    o = oids(root, rels, mode)
    payload = "\n".join("%s\t%s" % (k, o[k]) for k in sorted(o))
    return {"mode": mode, "count": len(o),
            "missing": sorted(set(rels) - set(o)),
            "digest": text_digest(payload, short=16)}


def diff_modes(root: Path, rels: list[str], modes=READ_MODES) -> dict:
    """同一批输入在三种读数下的差异（这就是「本机绿 vs CI 绿」能不能互认的判据）。"""
    got = {m: oids(root, rels, m) for m in modes}
    pairs = {}
    for i, a in enumerate(modes):
        for b in modes[i + 1:]:
            only_a = sorted(set(got[a]) - set(got[b]))
            only_b = sorted(set(got[b]) - set(got[a]))
            diff = sorted(k for k in set(got[a]) & set(got[b]) if got[a][k] != got[b][k])
            pairs["%s_vs_%s" % (a, b)] = {"only_%s" % a: only_a, "only_%s" % b: only_b,
                                          "different": diff,
                                          "count": len(only_a) + len(only_b) + len(diff)}
    return {"counts": {m: len(v) for m, v in got.items()}, "pairs": pairs,
            "comparable": sum(p["count"] for p in pairs.values()) == 0}


def bulk_stamp(root: Path, rels: list[str], mode: str = "worktree") -> dict:
    """一批输入的整份指纹（700+ 脚本不能逐个 `state()`：那是 1400 次 git 调用）。"""
    m = manifest(root, rels, mode)
    return {"head": head(Path(root)), "mode": m["mode"], "count": m["count"],
            "digest": m["digest"], "missing": m["missing"][:20],
            "inputs_sample": sorted(rels)[:5], "schema": "v1-bulk",
            "tool": "input_provenance.py"}


def verify_bulk_with(root: Path, prov: dict, rels: list[str]) -> tuple[int, list[str]]:
    if not prov or prov.get("schema") != "v1-bulk":
        return UNJUDGED, ["UNJUDGED 不是 v1-bulk 指纹"]
    root = Path(root)
    cur = head(root)
    if not prov.get("head") or cur != prov["head"]:
        return UNJUDGED, ["UNJUDGED HEAD 已变：%s → %s" % (str(prov.get("head"))[:8], str(cur)[:8])]
    m = manifest(root, rels, prov.get("mode", "worktree"))
    if m["digest"] != prov.get("digest") or m["count"] != prov.get("count"):
        return MISMATCH, ["MISMATCH 输入集合/内容变了（%s）：%s/%s → %s/%s"
                          % (prov.get("mode"), prov.get("count"), prov.get("digest"),
                             m["count"], m["digest"])]
    return OK, []


def accept_baseline(root: Path, prov: dict, require_mode: str | None = None,
                    rels: list[str] | None = None) -> tuple[bool, list[str]]:
    """棘轮能不能采纳这份结论当基线：**没有来源或来源不可比 → 不许采纳**。

    判据只有两条，都来自已冻结的口径：
      1. `verify()` 必须 VERIFIED（HEAD 没变、输入没变）；
      2. 声明读模式若与要求不符（例如拿 worktree 的通过去当 CI 基线）→ 拒绝。
    """
    why: list[str] = []
    if not prov or ("inputs" not in prov and prov.get("schema") != "v1-bulk"):
        return False, ["拒绝：结论没有来源指纹（provenance 缺失），不得作为棘轮基线"]
    if prov.get("schema") == "v1-bulk":
        if rels is None:
            rc, msgs = UNJUDGED, ["UNJUDGED 整份指纹未给同批 rels，无法复核内容"]
        else:
            rc, msgs = verify_bulk_with(root, prov, rels)
    else:
        rc, msgs = verify(root, prov)
    why.extend(msgs)
    ok = rc == OK
    if not ok:
        why.insert(0, "拒绝：来源指纹未通过（%s）" % ("MISMATCH" if rc == MISMATCH else "UNJUDGED"))
    if require_mode and prov.get("mode") != require_mode:
        ok = False
        why.insert(0, "拒绝：读模式是 %s，基线要求 %s（结论不可比）"
                   % (prov.get("mode"), require_mode))
    return ok, why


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
    prov = read_json(Path(a.prov))
    rc, msgs = verify(Path(a.root), prov)
    for m in msgs:
        print(m)
    print("provenance：%s" % ("VERIFIED" if rc == OK else
                              "MISMATCH（输入已变）" if rc == MISMATCH else "UNJUDGED"))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
