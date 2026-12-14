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


def test_scan_shape():
    sites = D.uf_scan()
    assert len(sites) == 42, f"站点数变了：{len(sites)}（先确认是新增实现还是判据变了）"
    assert len({s["site"] for s in sites}) == 36
    for s in sites:
        assert set(s) == {"site", "func", "line"}
        assert s["site"].endswith(".py") and "/" not in s["func"]


def test_ledger_clean():
    sites, doc = D.uf_scan(), D.uf_load()
    err, info = D.uf_check(sites, doc)
    assert err == [], err
    if info:                          # 行号漂移不阻断（这正是把行号收进 JSON 的目的）
        print(f"行号漂移 {len(info)} 条：跑 --uf-ledger write 即可，不影响判词")


def test_doc_block_in_sync():
    sites, doc = D.uf_scan(), D.uf_load()
    src = DOC.read_text(encoding="utf-8")
    block = src.split(D.UF_BEGIN, 1)[1].split(D.UF_END, 1)[0].strip()
    assert block == D.uf_render(sites, doc).strip(), "文档块与现算不一致，跑 render --apply"


def test_unregistered_is_error():
    sites, doc = D.uf_scan(), {k: v for k, v in D.uf_load().items() if k == "notes"}
    fake = sites + [{"site": "made_up.py", "func": "x.find", "line": 9}]
    err, _ = D.uf_check(fake, doc)
    assert any("未登记" in e for e in err), err


def test_migrated_regression_is_error():
    sites, doc = D.uf_scan(), D.uf_load()
    k = D.uf_key(sites[0]["site"], sites[0]["func"])
    doc["notes"][k]["status"] = "migrated"
    err, _ = D.uf_check(sites, doc)
    assert any("已迁回潮" in e for e in err), err


def test_vanished_not_booked_is_error():
    sites, doc = D.uf_scan(), {k: v for k, v in D.uf_load().items() if k == "notes"}
    doc["notes"]["ghost.py::gone.find"] = {"status": "pending"}
    err, _ = D.uf_check(sites, doc)
    assert any("消失未记账" in e for e in err), err


def test_line_drift_is_info_only():
    sites, doc = D.uf_scan(), D.uf_load()
    doc["sites"] = [dict(s, line=s["line"] + 4) for s in doc["sites"]]
    err, info = D.uf_check(sites, doc)
    assert err == [] and info, (err, info)


def test_doc_stale_is_error():
    sites, doc = D.uf_scan(), D.uf_load()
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
    sites, doc = D.uf_scan(), D.uf_load()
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
