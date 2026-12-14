# -*- coding: utf-8 -*-
"""并查集站点台账的契约测试（dupfunc_scan.py --uf-ledger）。

守的四件事：
1. 判据不漂：现算 = 42 站点 / 36 文件（数一变就是要人看一眼，而不是自动通过）。
2. 台账不缺账：盘上每处都有 notes 归属；migrated 的不许回潮；pending 的不许悄悄消失。
3. 文档不漂：文档块 == `uf_render()` 现算，手改文档即红。
4. 行号不阻断：挪行只产生「漂移」提醒，不产生错误。
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import dupfunc_scan as D

DOC = HERE.parent / "docs" / "1204-重复收敛台账_2026-12-11.md"


_CACHE = {}


def _sites():
    """整份测试共用一次扫描：每次 5s 的 AST 会让 16 例撞 90s 超时。"""
    if "w" not in _CACHE:
        _CACHE["w"] = D.uf_scan()
    return _CACHE["w"]


def test_scan_shape():
    sites, failed = _sites()
    assert failed == [], failed
    assert len(sites) == 42, f"站点数变了：{len(sites)}（先确认是新增实现还是判据变了）"
    assert len({s["site"] for s in sites}) == 36
    for s in sites:
        assert set(s) == {"site", "func", "line"}
        assert s["site"].endswith(".py") and "/" not in s["func"]


def test_ledger_clean():
    sites, _ = _sites()
    doc = D.uf_load()
    err, info = D.uf_check(sites, doc)
    assert err == [], err
    if info:                          # 行号漂移不阻断（这正是把行号收进 JSON 的目的）
        print(f"行号漂移 {len(info)} 条：跑 --uf-ledger write 即可，不影响判词")


def test_doc_block_in_sync():
    sites, _ = _sites()
    doc = D.uf_load()
    src = DOC.read_text(encoding="utf-8")
    block = src.split(D.UF_BEGIN, 1)[1].split(D.UF_END, 1)[0].strip()
    assert block == D.uf_render(sites, doc).strip(), "文档块与现算不一致，跑 render --apply"


def test_unregistered_is_error():
    sites, _ = _sites()
    doc = {k: v for k, v in D.uf_load().items() if k == "notes"}
    fake = sites + [{"site": "made_up.py", "func": "x.find", "line": 9}]
    err, _ = D.uf_check(fake, doc)
    assert any("未登记" in e for e in err), err


def test_migrated_regression_is_error():
    sites, _ = _sites()
    doc = D.uf_load()
    k = D.uf_key(sites[0]["site"], sites[0]["func"])
    doc["notes"][k]["status"] = "migrated"
    err, _ = D.uf_check(sites, doc)
    assert any("已迁回潮" in e for e in err), err


def test_vanished_not_booked_is_error():
    sites, _ = _sites()
    doc = {k: v for k, v in D.uf_load().items() if k == "notes"}
    doc["notes"]["ghost.py::gone.find"] = {"status": "pending"}
    err, _ = D.uf_check(sites, doc)
    assert any("消失未记账" in e for e in err), err


def test_line_drift_is_info_only():
    sites, _ = _sites()
    doc = D.uf_load()
    doc["sites"] = [dict(s, line=s["line"] + 4) for s in doc["sites"]]
    err, info = D.uf_check(sites, doc)
    assert err == [] and info, (err, info)


def test_doc_stale_is_error():
    sites, _ = _sites()
    doc = D.uf_load()
    text = D.uf_render(sites, doc)
    tmp = Path(tempfile.mkdtemp()) / "d.md"
    tmp.write_text(f"x\n{D.UF_BEGIN}\n手改过的块\n{D.UF_END}\n", encoding="utf-8")
    assert "过期" in D.uf_doc_problem(tmp, text)
    tmp.write_text(f"x\n{D.UF_BEGIN}\n{text}\n{D.UF_END}\n", encoding="utf-8")
    assert D.uf_doc_problem(tmp, text) == ""


def test_doc_problem_no_marker():
    tmp = Path(tempfile.mkdtemp()) / "d.md"
    tmp.write_text("没有标记\n", encoding="utf-8")
    assert D.uf_doc_problem(tmp, "任意") == ""


def test_cli_check_rc():
    r = subprocess.run([sys.executable, "dupfunc_scan.py", "--uf-ledger", "check"],
                       cwd=HERE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "错误 0" in r.stdout


def test_carrier_roundtrip():
    """write 只动 sites，notes 与手写字段一字不动。"""
    sites, _ = _sites()
    doc = D.uf_load()
    before = json.dumps(doc["notes"], ensure_ascii=False, sort_keys=True)
    tmp = Path(tempfile.mkdtemp()) / "sites.json"
    old_path = D.UF_LEDGER
    try:
        D.UF_LEDGER = tmp
        D.uf_write(sites, doc)
        after = json.dumps(json.loads(tmp.read_text(encoding="utf-8"))["notes"],
                           ensure_ascii=False, sort_keys=True)
        assert before == after
        assert len(json.loads(tmp.read_text(encoding="utf-8"))["sites"]) == len(sites)
    finally:
        D.UF_LEDGER = old_path


def test_parse_failure_is_error():
    """扫描失败不能伪装成 0 站点。"""
    sites, _ = _sites()
    err, _ = D.uf_check(sites, D.uf_load(), ["bad_syntax.py"])
    assert any("解析失败" in e for e in err), err


def test_index_mode_ignores_untracked():
    """P0：工作区里没暂存的新实现不该让提交判红；暂存了才红。"""
    probe = HERE / "_uf_probe_tmp.py"
    probe.write_text("def find(p, x):\n    while p[x] != x:\n        p[x] = p[p[x]]\n"
                     "        x = p[x]\n    return x\n", encoding="utf-8")
    try:
        work, wfail = D.uf_scan()
        idx, ifail = D.uf_scan(index=True)
        assert len(work) == len(idx) + 1, (len(work), len(idx))
        assert "_uf_probe_tmp.py" in {s["site"] for s in work}
        assert "_uf_probe_tmp.py" not in {s["site"] for s in idx}
        assert idx and {D.uf_key(s["site"], s["func"]) for s in idx} \
            == {D.uf_key(s["site"], s["func"]) for s in D.uf_scan()[0]
               if s["site"] != "_uf_probe_tmp.py"}
        err, _ = D.uf_check(idx, D.uf_load(index=True), ifail)
        assert err == [], err
    finally:
        probe.unlink(missing_ok=True)


def test_stats_splits_pending_and_unregistered():
    text = D.uf_stats(*[x for x in (_sites()[0], D.uf_load())])
    assert "unregistered" in text and "pending" in text
    assert "| unregistered（未授权） | 0 |" in text


def test_duplicate_sites_is_error():
    sites, _ = _sites()
    doc = {k: v for k, v in D.uf_load().items() if k == "notes"}
    doc["sites"] = list(D.uf_load()["sites"]) + [dict(D.uf_load()["sites"][0])]
    err, _ = D.uf_check(sites, doc)
    assert any("重复登记" in e for e in err), err


def test_rename_hint():
    """同文件旧键消失 + 新键未登记 → 提示改 notes 键，而不是新开一条。"""
    sites, _ = _sites()
    doc = D.uf_load()
    victim = sites[0]
    doc["notes"][D.uf_key(victim["site"], victim["func"])]["status"] = "pending"
    doc = {"notes": dict(doc["notes"])}
    moved = {"site": victim["site"], "func": victim["func"] + "_renamed", "line": victim["line"]}
    rest = [s for s in sites if not (s["site"] == victim["site"] and s["func"] == victim["func"])]
    err, info = D.uf_check(rest + [moved], doc)
    assert any("疑似改名" in i for i in info), (err, info)


def test_git_env_pollution_does_not_break_index_scan():
    """钩子会导出 GIT_DIR/GIT_WORK_TREE 指向**调用方仓库**；工具不能跟着跑偏。

    2026-12-14 主仓提交实测：带着主仓 GIT_DIR 去 `git -C 工具仓`，读到主仓索引，
    42 站点直接变 0，满屏「消失未记账」，主仓文档提交被自己误拦。
    """
    import os
    keys = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
    old = {k: os.environ.get(k) for k in keys}
    try:
        os.environ["GIT_DIR"] = str(HERE / ".." / ".git")
        os.environ["GIT_WORK_TREE"] = str(HERE / "..")
        sites, failed = D.uf_scan(index=True)
        assert len(sites) == 42 and not failed, (len(sites), failed)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
