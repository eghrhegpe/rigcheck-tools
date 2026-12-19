# -*- coding: utf-8 -*-
"""gate_audit 的判据测试：不联网，用假 API 响应钉住"什么算达标"。

为什么值得测：这是唯一一条会给出"P1 已完成"结论的代码路径。
判据写松了（比如 contexts 空也算通过、管理员豁免不检查），它会替平台说谎。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tools.gate import gate_audit as G


def _prot(**over):
    """一份"完全达标"的 protection 响应，用例按需覆盖单项。"""
    p = {
        "required_pull_request_reviews": {"required_approving_review_count": 0},
        "required_status_checks": {"contexts": ["gate"], "strict": True},
        "allow_force_pushes": {"enabled": False},
        "allow_deletions": {"enabled": False},
        "enforce_admins": {"enabled": True},
        "restrictions": None,
    }
    p.update(over)
    return p


def _fake(monkey="", prot=None):
    def api(path):
        if "rulesets" in path and path.endswith("/rulesets"):
            return [], ""
        if prot is None:
            return None, monkey or "gh: Not Found (HTTP 404)"
        return prot, ""
    return api


def test_all_green():
    G._gh_api = _fake(prot=_prot())
    rows, _ = G.audit("o/r", "master")
    assert [r[1] for r in rows] == ["PASS"] * 8, rows


def test_missing_gate_context_fails():
    G._gh_api = _fake(prot=_prot(required_status_checks={"contexts": ["lint"], "strict": True}))
    rows, _ = G.audit("o/r", "master")
    st = {r[0]: r[1] for r in rows}
    assert st["必需检查含 gate"] == "FAIL", st


def test_empty_contexts_fails():
    G._gh_api = _fake(prot=_prot(required_status_checks={"contexts": [], "strict": True}))
    rows, _ = G.audit("o/r", "master")
    assert {r[0]: r[1] for r in rows}["必需检查含 gate"] == "FAIL"


def test_admin_exemption_fails():
    G._gh_api = _fake(prot=_prot(enforce_admins={"enabled": False}))
    rows, _ = G.audit("o/r", "master")
    assert {r[0]: r[1] for r in rows}["管理员不豁免"] == "FAIL"


def test_force_push_and_deletions_fail():
    G._gh_api = _fake(prot=_prot(allow_force_pushes={"enabled": True},
                                 allow_deletions={"enabled": True}))
    rows, _ = G.audit("o/r", "master")
    st = {r[0]: r[1] for r in rows}
    assert st["禁 force push"] == "FAIL" and st["禁删除"] == "FAIL"


def test_bypass_list_fails():
    G._gh_api = _fake(prot=_prot(restrictions={"users": [{"login": "x"}], "teams": [], "apps": []}))
    rows, _ = G.audit("o/r", "master")
    assert {r[0]: r[1] for r in rows}["无绕过名单"] == "FAIL"


def test_404_means_no_protection_not_verified():
    """没开保护 → 8 项全 FAIL（不是 UNVERIFIED）：缺规则是确定的缺口。"""
    G._gh_api = _fake(prot=None)
    rows, note = G.audit("o/r", "master")
    assert rows and all(r[1] == "FAIL" for r in rows), rows
    assert "404" in note or "未开启" in note, note


def test_permission_error_is_unverified():
    """401/403 不能当 FAIL，也不能当 PASS：那是"没核验"。"""
    G._gh_api = _fake(monkey="gh: Must have admin rights (HTTP 403)", prot=None)
    rows, _ = G.audit("o/r", "master")
    assert rows[0][1] == "UNVERIFIED", rows


def test_unauthorized_exits_2():
    """未授权必须非零且是 2（未核验），不能被当成 0（达标）。"""
    G._sh = lambda *a, **k: (1, "", "not logged in")
    assert G.main(["--repo", "o/r"]) == 2


def test_verdict_fail_exits_1():
    G._sh = lambda *a, **k: (0, "ok", "")
    G._gh_api = _fake(prot=_prot(required_status_checks={"contexts": [], "strict": False}))
    assert G.main(["--repo", "o/r", "--branch", "master"]) == 1


def test_verdict_pass_exits_0():
    G._sh = lambda *a, **k: (0, "ok", "")
    G._gh_api = _fake(prot=_prot())
    assert G.main(["--repo", "o/r", "--branch", "master"]) == 0