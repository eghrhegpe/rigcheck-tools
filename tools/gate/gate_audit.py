#!/usr/bin/env python
"""gate_audit.py — 主分支执行权核验（P1，只读，不写任何设置）

为什么要它：本地留痕（P0）与 CI 扫描（已验）都只到"能发现"。真正决定
"违规进不进得了 master"的是平台规则，而平台规则最容易停在"以为配了"。
本工具把那份期望固化成可执行判据，一条命令给出 9 行结论，缺一项就非零退出。

判据（任一不满足 = 未达标）：
  master 受保护 / 禁止直推 / 要求 PR / 必需检查含 gate / 要求分支最新
  禁 force push / 禁删除 / 管理员不豁免 / 无绕过名单

用法：
  cd _rigcheck && python3 tools/gate/gate_audit.py            # 默认 origin 的当前分支
  python3 tools/gate/gate_audit.py --branch master --json     # 机器可读
退出码：0 全部达标 / 1 有缺口 / 2 无法核验（未授权、无 gh、无远端）

依赖 `gh`（已授权）。不自己读 token、不直连 HTTP：授权与凭据都归 gh 管。
传统 branch protection 与 Rulesets **都要查**：只查前者不能证明没有别的规则。
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)  # noqa: E402
from proc_io import run_capture  # noqa: E402


import argparse
import json
import re
import subprocess
import sys


def _sh(*args):
    r = run_capture(args)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def _gh_api(path):
    rc, out, err = _sh("gh", "api", "-H", "Accept: application/vnd.github+json", path)
    if rc != 0:
        return None, err or out
    try:
        return json.loads(out), ""
    except ValueError as e:
        return None, f"非 JSON 响应：{e}"


def _repo_slug():
    rc, url, _ = _sh("git", "remote", "get-url", "origin")
    if rc != 0 or not url:
        return None, "没有 origin 远端"
    m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?$", url)
    if not m:
        return None, f"解析不了远端 URL：{url}"
    return f"{m.group(1)}/{m.group(2)}", ""


def audit(slug, branch):
    """返回 [(判据, 状态, 证据)]，状态 ∈ {PASS, FAIL, UNVERIFIED}。"""
    rows = []

    def add(name, ok, ev):
        rows.append((name, "PASS" if ok else "FAIL", ev))

    prot, err = _gh_api(f"repos/{slug}/branches/{branch}/protection")
    if prot is None:
        # 404 = 没开保护；其余（未授权/无权限）不能当 FAIL，要当"没核验"
        if "404" in (err or ""):
            for name in ("master 受保护", "要求 PR", "必需检查含 gate",
                         "要求分支最新", "禁 force push", "禁删除", "管理员不豁免", "无绕过名单"):
                add(name, False, "branch protection 不存在（404）")
            return rows, "传统 branch protection 未开启"
        return [("branch protection", "UNVERIFIED", err[:200])], "无法核验"

    add("master 受保护", True, f"{slug}@{branch}")

    pr = prot.get("required_pull_request_reviews") or {}
    add("要求 PR", bool(pr) and int(pr.get("required_approving_review_count") or 0) >= 0
        and prot.get("required_pull_request_reviews") is not None,
        f"required_approving_review_count={pr.get('required_approving_review_count')}")

    rsc = prot.get("required_status_checks") or {}
    ctxs = list(rsc.get("contexts") or []) + [c.get("context") for c in (rsc.get("checks") or [])]
    ctxs = [c for c in ctxs if c]
    add("必需检查含 gate", "gate" in ctxs, f"contexts={ctxs or '（空）'}")
    add("要求分支最新", bool(rsc.get("strict")), f"strict={rsc.get('strict')}")

    add("禁 force push", not (prot.get("allow_force_pushes") or {}).get("enabled", False),
        f"allow_force_pushes={prot.get('allow_force_pushes')}")
    add("禁删除", not (prot.get("allow_deletions") or {}).get("enabled", False),
        f"allow_deletions={prot.get('allow_deletions')}")
    add("管理员不豁免", bool((prot.get("enforce_admins") or {}).get("enabled")),
        f"enforce_admins={prot.get('enforce_admins')}")

    restr = prot.get("restrictions")
    users = (restr or {}).get("users") or []
    teams = (restr or {}).get("teams") or []
    apps = (restr or {}).get("apps") or []
    add("无绕过名单", not (users or teams or apps),
        f"users={len(users)} teams={len(teams)} apps={len(apps)}")

    return rows, ""


def rulesets(slug, branch):
    """Rulesets 单独列：它可能在 protection 之外再加/改规则，只看 protection 会误判。"""
    data, err = _gh_api(f"repos/{slug}/rulesets")
    if data is None:
        return [("Rulesets", "UNVERIFIED", err[:160])]
    out = []
    for rs in data if isinstance(data, list) else []:
        if rs.get("target") not in ("branch", "~DEFAULT_BRANCH", None):
            continue
        det, e2 = _gh_api(f"repos/{slug}/rulesets/{rs.get('id')}")
        if det is None:
            out.append((f"ruleset {rs.get('name')}", "UNVERIFIED", e2[:160]))
            continue
        conds = (det.get("conditions") or {}).get("ref_name") or {}
        inc = conds.get("include") or []
        if inc and not any(p in ("~ALL", "~DEFAULT_BRANCH", f"refs/heads/{branch}")
                           or p.endswith(f"/{branch}") for p in inc):
            continue
        types = sorted({r.get("type") for r in det.get("rules") or []})
        enf = det.get("enforcement")
        out.append((f"ruleset {det.get('name')}", "PASS" if enf == "active" else "FAIL",
                    f"enforcement={enf} rules={types}"))
    return out or [("Rulesets", "PASS", "无适用于该分支的 ruleset（不构成额外规则）")]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--branch", default=None)
    ap.add_argument("--repo", default=None, help="owner/name，默认读 origin")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    rc, _, _ = _sh("gh", "auth", "status")
    if rc != 0:
        msg = "gh 未授权（gh auth login）—— 平台侧无法核验，P1 未完成"
        print(json.dumps({"verdict": "UNVERIFIED", "reason": msg}, ensure_ascii=False)
              if a.json else msg)
        return 2

    slug = a.repo
    if not slug:
        slug, err = _repo_slug()
        if not slug:
            print(f"UNVERIFIED：{err}")
            return 2

    branch = a.branch
    if not branch:
        _, branch, _ = _sh("git", "rev-parse", "--abbrev-ref", "HEAD")
        branch = branch or "master"

    rows, note = audit(slug, branch)
    rows += rulesets(slug, branch)
    gap = [r for r in rows if r[1] != "PASS"]
    verdict = "PASS" if not gap else ("UNVERIFIED" if any(r[1] == "UNVERIFIED" for r in gap) else "FAIL")

    if a.json:
        print(json.dumps({"repo": slug, "branch": branch, "verdict": verdict,
                          "rows": [{"check": r[0], "status": r[1], "evidence": r[2]} for r in rows]},
                         ensure_ascii=False, indent=1))
    else:
        print(f"仓 {slug} 分支 {branch}" + (f"（{note}）" if note else ""))
        for name, status, ev in rows:
            mark = {"PASS": "✓", "FAIL": "×", "UNVERIFIED": "?"}[status]
            print(f"  {mark} {name:<14} {ev}")
        print(f"结论：{verdict}")
        if gap:
            print("P1 未完成：上面带 × / ? 的项，就是「违规还能进 master」的具体缺口。")
    return 0 if verdict == "PASS" else (2 if verdict == "UNVERIFIED" else 1)


if __name__ == "__main__":
    sys.exit(main())