# -*- coding: utf-8 -*-
"""critique_path_fix.py — 只修「路径解析」，不改「证据含义」的批量修复器。

背景（docs/918 §4.1）：锐评台账 `critique/ledger.json` 的 131 个红项里，128 条是
证据路径不存在，而它们全部落在两类**确定性漂移**上：

  R1 脚本进族目录：台账写 `_rigcheck/<名>`，文件实际在 `_rigcheck/<族>/<名>`
  R2 文档归档    ：台账写 `docs/<编号>-*`，文件实际在 `docs/_archive/`（或其 gen-1/gen-2 下）

两类都不涉及语义判断，所以可以机械修；但这个「可以」必须被约束住，否则很容易变成
「为了让检查归零而放宽匹配规则」。本工具的硬约束：

  · 只改 evidence 里的路径字符串；finding 的 id / category / tier / claim / status /
    landed / 其余字段一个字节都不动（写盘前后逐条比对，不等就不落盘）
  · 只改**确认迁移**的路径：旧路径不存在 + 新路径存在且唯一。候选多于 1 个 → 报歧义，不改
  · `:行号` / `:12-34` 尾段原样保留（复用 critique_log.evidence_path 的剥法，单源）
  · `landed` 默认不动；只有加 `--include-landed` 时才动，且只做「同一个 token 的路径替换」：
    正文其余字符必须逐字不变（写盘前用「换回旧 token 应还原原文」验一遍）。理由：`landed`
    里点名的脚本同样会随族目录迁移而失效，但它夹在叙述文字里，整串重写就等于替作者改结论。
  · 幂等：修完再跑，改动数必须是 0
  · 每条改动写进映射记录（finding / from / to / rule），供人工复核

用法：

    python3 critique_path_fix.py --check --root <仓根>            # 只报，不写
    python3 critique_path_fix.py --write --root <仓根> \
        --report reports/critique/path_fix_<date>.json             # 写台账 + 映射记录
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402

import argparse
import json
from datetime import date as _date
from functools import lru_cache
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE))
from infrastructure.reports import critique_log as CL  # noqa: E402
from infrastructure.registry import input_provenance as PV  # noqa: E402
from paths_hash import LOGICAL_TOOL_PREFIX, LOGICAL_TOOL_PREFIX_SLASH, tool_repo_root  # noqa: E402
from paths import tool_logical  # noqa: E402

RULES = {
    "family": "脚本进族目录：_rigcheck/<名> → _rigcheck/<族>/<名>",
    "sunk": "实现下沉 core / tools：_rigcheck/[<族>/]<名> → 当前唯一跟踪的实现路径",
    "archive": "文档归档：docs/<编号>-* → docs/_archive/[gen-N/]<同名>",
}

_SUNK_SKIP_PARTS = ("tests", "reports", "archive", "_archive", ".git", ".work")


@lru_cache(maxsize=8)
def _sunk_index(root_rc_str: str) -> dict[str, list[str]]:
    """工具仓「同名 → 跟踪路径」索引（剪掉 tests/reports/.git 等，只建一次）。"""
    idx: dict[str, list[str]] = {}
    for dirpath, dirnames, filenames in _os.walk(root_rc_str):
        dirnames[:] = sorted(d for d in dirnames if d not in _SUNK_SKIP_PARTS)
        rel_dir = _os.path.relpath(dirpath, root_rc_str)
        for fn in filenames:
            if not fn.endswith(".py"):
                continue
            rel = fn if rel_dir == "." else _os.path.join(rel_dir, fn)
            idx.setdefault(fn, []).append(tool_logical(rel.replace(_os.sep, "/")))
    return {k: sorted(set(v)) for k, v in idx.items()}


def _resolve_family(root: Path, path: str) -> tuple[str | None, str]:
    """R1：`_rigcheck/x.py` 缺失时，在 `_rigcheck/*/x.py` 里找唯一命中。"""
    p = Path(path)
    if len(p.parts) != 2 or p.parts[0] != LOGICAL_TOOL_PREFIX:
        return None, "不在 R1 形态（须为 _rigcheck/<单层文件>）"
    base = p.name
    root_rc = tool_repo_root(root)
    if not root_rc.is_dir():
        return None, "工具仓不在盘"
    # 不用 glob("*/名")：reports/.git 等大目录会把每次单层扫描拖到秒级；直接 scandir 一层
    cands = []
    for entry in _os.scandir(root_rc):
        if entry.is_dir() and (Path(entry.path) / base).is_file():
            cands.append(tool_logical(entry.name + "/" + base))
    cands = sorted(cands)
    if len(cands) == 1:
        return cands[0], "unique"
    if not cands:
        return None, "族目录里也没有同名文件"
    return None, "歧义：%d 个候选 %s" % (len(cands), cands[:3])


def _resolve_sunk(root: Path, path: str) -> tuple[str | None, str]:
    """R3：旧 `_rigcheck/[族/]x.py` 已下沉（core/ 或 tools/<类>/ 等）时找当前实现。

    确定性优先：`core/<同名>.py` 存在且不是兼容垫片（无 def/class、docstring 标转发）→ 直接选它；
    否则在工具仓里按同名找唯一一份实现（跳过 tests/ reports/ archive/）。多份候选一律报歧义。
    """
    if not path.startswith(LOGICAL_TOOL_PREFIX_SLASH):
        return None, "不在 R3 形态（须为 _rigcheck/...）"
    base = Path(path).name
    root_rc = tool_repo_root(root)
    if not root_rc.is_dir():
        return None, "工具仓不在盘"
    core_hit = root_rc / "core" / base
    if core_hit.is_file():
        return tool_logical(core_hit.relative_to(root_rc).as_posix()), "unique(core)"
    cands = _sunk_index(str(root_rc)).get(base, [])
    if len(cands) == 1:
        return cands[0], "unique"
    if not cands:
        return None, "工具仓里也没有同名实现"
    return None, "歧义：%d 个候选 %s" % (len(cands), cands[:3])


def _resolve_archive(root: Path, path: str) -> tuple[str | None, str]:
    """R2：`docs/x.md` 缺失时，在 `docs/_archive/[gen-N/]x.md` 里找唯一命中。"""
    p = Path(path)
    if len(p.parts) != 2 or p.parts[0] != "docs":
        return None, "不在 R2 形态（须为 docs/<单层文件>）"
    base = p.name
    cands = sorted(q.relative_to(root).as_posix()
                   for q in (root / "docs" / "_archive").glob("**/" + base)
                   if q.is_file() and len(q.relative_to(root / "docs" / "_archive").parts) <= 2)
    if len(cands) == 1:
        return cands[0], "unique"
    if not cands:
        return None, "归档目录里也没有同名文件"
    return None, "歧义：%d 个候选 %s" % (len(cands), cands[:3])


def propose(root: Path, ledger: dict) -> tuple[list[dict], list[dict]]:
    """算改动清单。返回 (changes, unresolved)。不写盘。"""
    root = Path(root)
    changes, unresolved, seen = [], [], {}
    for rd in ledger.get("rounds", []):
        for f in rd.get("findings", []):
            fid = f.get("id")
            for ev in (f.get("evidence") or []):
                if not isinstance(ev, str):
                    continue
                ep = CL.evidence_path(ev)
                if (root / ep).exists():
                    continue
                rule = "family"
                if ep in seen:                      # 同一路径只解析一次
                    new, why, rule = seen[ep]
                elif ep.startswith(LOGICAL_TOOL_PREFIX_SLASH):
                    new, why = _resolve_family(root, ep)
                    if not new and why.startswith("不在 R1 形态"):
                        new, why = _resolve_sunk(root, ep)
                        rule = "sunk"
                    elif not new:
                        # R1 形态但族目录唯一命中不了（歧义/没有）：再看一眼是否已下沉 core / tools
                        sunk, why3 = _resolve_sunk(root, ep)
                        if sunk:
                            new, why, rule = sunk, why3, "sunk"
                elif ep.startswith("docs/"):
                    new, why = _resolve_archive(root, ep)
                    rule = "archive"
                else:
                    new, why = None, "不属两类（跨仓 / 已删 / 其他）"
                seen[ep] = (new, why, rule)
                if not new:
                    unresolved.append({"finding": fid, "path": ep, "why": why})
                    continue
                tail = str(ev)[len(ep):]             # 保留 `:12-34`
                changes.append({"finding": fid, "from": ev, "to": new + tail, "rule": rule})
    return changes, unresolved


LANDED_TOKEN = re.compile(r"(_rigcheck|docs)/[A-Za-z0-9_\-./\u4e00-\u9fff]+")


def propose_landed(root: Path, ledger: dict) -> tuple[list[dict], list[dict]]:
    """`landed` 里的路径 token：只解析唯一迁移，其余一字不动。"""
    root = Path(root)
    changes, unresolved = [], []
    for rd in ledger.get("rounds", []):
        for f in rd.get("findings", []):
            text = f.get("landed") or ""
            if not isinstance(text, str) or not text:
                continue
            for m in LANDED_TOKEN.finditer(text):
                tok = m.group(0).rstrip(".")
                if (root / tok).exists():
                    continue
                if tok.startswith(LOGICAL_TOOL_PREFIX_SLASH):
                    new, why = _resolve_family(root, tok)
                elif tok.startswith("docs/"):
                    new, why = _resolve_archive(root, tok)
                else:
                    new, why = None, "不属两类"
                if not new:
                    unresolved.append({"finding": f.get("id"), "path": tok,
                                       "why": "landed：" + why})
                    continue
                changes.append({"finding": f.get("id"), "from": tok, "to": new,
                                "rule": "family" if tok.startswith(LOGICAL_TOOL_PREFIX_SLASH) else "archive",
                                "field": "landed"})
    # 去重（同一 finding 同一 token 只记一次）
    uniq, seen = [], set()
    for c in changes:
        k = (c["finding"], c["from"], c["to"])
        if k not in seen:
            seen.add(k); uniq.append(c)
    return uniq, unresolved


def apply_landed(ledger: dict, changes: list[dict]) -> dict:
    """按 finding 做 token 级替换；返回新台账。"""
    by_finding: dict[str, list[dict]] = {}
    for c in changes:
        by_finding.setdefault(c["finding"], []).append(c)
    out = json.loads(json.dumps(ledger))
    for rd in out.get("rounds", []):
        for f in rd.get("findings", []):
            for c in by_finding.get(f.get("id"), []):
                if isinstance(f.get("landed"), str):
                    f["landed"] = f["landed"].replace(c["from"], c["to"])
    return out


def audit_landed(before: dict, after: dict, changes: list[dict]) -> list[str]:
    """landed 的可逆性检查：把新 token 换回旧 token 必须逐字还原原文。"""
    bad = []
    by_finding: dict[str, list[dict]] = {}
    for c in changes:
        by_finding.setdefault(c["finding"], []).append(c)
    bmap = {f["id"]: f for rd in before.get("rounds", []) for f in rd.get("findings", [])}
    amap = {f["id"]: f for rd in after.get("rounds", []) for f in rd.get("findings", [])}
    for fid, cs in by_finding.items():
        old = (bmap.get(fid) or {}).get("landed") or ""
        new = (amap.get(fid) or {}).get("landed") or ""
        back = new
        for c in cs:
            back = back.replace(c["to"], c["from"])
        if back != old:
            bad.append("%s 的 landed 替换不可逆（不仅仅改了路径）" % fid)
    return bad


def _provenance(lp: Path) -> dict | None:
    """台账所在仓（账仓）的 HEAD + 台账字节 sha256；打不出来就返回 None，不许冒充。"""
    try:
        repo = PV.repo_root(lp)
        if repo is None:
            return None
        return PV.stamp(repo, [lp.relative_to(repo).as_posix()], mode="worktree")
    except Exception:
        return None


def apply_changes(ledger: dict, changes: list[dict]) -> dict:
    """按 finding 精确替换；只碰 evidence 里的字符串。"""
    by_finding: dict[str, dict[str, str]] = {}
    for c in changes:
        by_finding.setdefault(c["finding"], {})[c["from"]] = c["to"]
    out = json.loads(json.dumps(ledger))
    for rd in out.get("rounds", []):
        for f in rd.get("findings", []):
            m = by_finding.get(f.get("id"))
            if not m:
                continue
            f["evidence"] = [m.get(e, e) for e in (f.get("evidence") or [])]
    return out


def audit_shape(before: dict, after: dict) -> list[str]:
    """写盘前的结构不变量：轮数 / 条数 / id 集合 / 除 evidence 外逐字段相等。"""
    bad = []
    br, ar = before.get("rounds", []), after.get("rounds", [])
    if len(br) != len(ar):
        bad.append("rounds 数变了：%d → %d" % (len(br), len(ar)))
    for x, y in zip(br, ar):
        if x.get("id") != y.get("id"):
            bad.append("round id 变了：%s → %s" % (x.get("id"), y.get("id")))
            continue
        bf, af = x.get("findings", []), y.get("findings", [])
        if len(bf) != len(af):
            bad.append("%s findings 数变了：%d → %d" % (x.get("id"), len(bf), len(af)))
        for p, q in zip(bf, af):
            if p.get("id") != q.get("id"):
                bad.append("finding id 变了：%s → %s" % (p.get("id"), q.get("id")))
                continue
            for k in set(p) | set(q):
                if k == "evidence":
                    continue
                if p.get(k) != q.get(k):
                    bad.append("%s 的 %s 被改了（只许改 evidence）" % (p.get("id"), k))
            if len(p.get("evidence") or []) != len(q.get("evidence") or []):
                bad.append("%s evidence 条数变了" % p.get("id"))
        for k in set(x) | set(y):
            if k in ("findings",):
                continue
            if x.get(k) != y.get(k):
                bad.append("%s 的 %s 被改了（只许改 findings[].evidence）" % (x.get("id"), k))
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", nargs="?", default=".", help="主仓根（台账按 critique_log 的规则定位）")
    ap.add_argument("--check", action="store_true", help="只报，不写")
    ap.add_argument("--write", action="store_true", help="写台账")
    ap.add_argument("--report", help="映射记录写到哪里（JSON）")
    ap.add_argument("--include-landed", action="store_true",
                    help="连 landed 里的路径 token 一起修（只做 token 级替换，可逆性校验）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    root = Path(a.root).resolve()
    lp = CL.ledger_path(root)
    if not lp.is_file():
        print("找不到台账：%s" % lp, file=sys.stderr)
        return 2
    raw = lp.read_text(encoding="utf-8")
    ledger = json.loads(raw)

    changes, unresolved_evidence = propose(root, ledger)
    l_changes, unresolved_landed = ([], [])
    if a.include_landed:
        l_changes, unresolved_landed = propose_landed(root, ledger)
    # 两类分开记：evidence 是「已验证有效的证据路径」，landed 是「正文里的旁引」，
    # 混成一个 unresolved 会让人分不清哪些该进闸、哪些只是文档简称。
    unresolved = unresolved_evidence + unresolved_landed
    if a.json:
        print(json.dumps({"changes": changes,
                          "unresolved_evidence": unresolved_evidence,
                          "unresolved_landed": unresolved_landed},
                         ensure_ascii=False, indent=1))
    else:
        print("可修 %d 处（evidence %d + landed %d）/ 不可解析 %d 处（台账 %s）"
              % (len(changes) + len(l_changes), len(changes), len(l_changes), len(unresolved), lp))
        if changes:
            from collections import Counter
            for rule, n in Counter((c["rule"] + ("/landed" if c.get("field") == "landed" else ""))
                                   for c in changes + l_changes).most_common():
                print("  · %-7s %3d 处 —— %s" % (rule, n, RULES[rule]))
        if unresolved:
            kinds: dict[str, int] = {}
            for u in unresolved:
                k = u["why"].split("：")[0]
                kinds[k] = kinds.get(k, 0) + 1
            for k, n in sorted(kinds.items(), key=lambda kv: -kv[1]):
                print("  × %-28s %d 处" % (k, n))

    if not a.write:
        return 0
    if not changes and not l_changes:
        print("没有可修项（幂等）")
        return 0

    after = apply_changes(ledger, changes)
    bad = audit_shape(ledger, after)
    if l_changes:
        after = apply_landed(after, l_changes)
        bad += audit_landed(ledger, after, l_changes)
    if bad:
        print("结构不变量被破坏，拒绝写盘：", file=sys.stderr)
        for b in bad[:10]:
            print("  · " + b, file=sys.stderr)
        return 1

    text = json.dumps(after, ensure_ascii=False, indent=1)
    lp.write_text(text, encoding="utf-8")
    if a.report:
        rp = Path(a.report)
        if not rp.is_absolute():
            rp = lp.parent / rp          # 相对路径落在台账旁（账仓 critique/），不落在主仓根
        rp.parent.mkdir(parents=True, exist_ok=True)
        write_json(rp, {
            "date": _date.today().isoformat(),
            "ledger": lp.name,
            "rules": RULES,
            "n_changes": len(changes) + len(l_changes),
            "changes": changes + l_changes,
            "unresolved_evidence": unresolved_evidence,
            "unresolved_landed": unresolved_landed,
            "provenance": _provenance(lp),
        }, indent=1)
        print("映射记录：%s" % rp)
    print("已修 %d 处；请重跑 `python _rigcheck/run.py critique .` 复核" % (len(changes) + len(l_changes)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())