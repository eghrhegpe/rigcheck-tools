# -*- coding: utf-8 -*-
"""test_shared_check.py — shared_check 的 CORE 表必须经 registry.find_script 解析到现役文件。

2026-12-19 归属盘点：分层搬迁后 shared_check 仍按根路径拼 `HERE / fname`，11/22 项报
「文件不存在」（rig_stub / bind_gate / bone_tags / chain_* / pose_* / weight_* / glb_export），
导致这份共享体检自己烂掉。这里钉住两条：全表可解析；体检主流程不再有"文件不存在"。
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from tools.gate import shared_check as SC


def t_all_core_paths_resolve():
    missing = []
    for name, fname, runner, purpose in SC.CORE:
        p = SC._resolve(fname)
        if not p.exists():
            missing.append((name, fname))
        else:
            assert SC._rel(p).endswith(fname), (name, SC._rel(p), fname)
    assert not missing, missing


def t_core_entries_live_in_families():
    fam = {}
    for name, fname, runner, purpose in SC.CORE:
        rel = SC._rel(SC._resolve(fname))
        if "/" in rel:
            fam[name] = rel
    for name in ("rig_stub", "bind_gate", "bone_tags", "chain_bones", "pose_pair_delta",
                 "weight_prune4", "rig_snapshot", "glb_export"):
        assert name in fam, (name, fam.get(name))


def t_main_has_no_missing_file():
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "shared.json")
        rc = SC.main(["--json", out])
        rows = json.load(open(out, encoding="utf-8"))
    missing = [r["name"] for r in rows if r.get("why") == "文件不存在"]
    assert not missing, missing
    assert rc == 0, (rc, [r for r in rows if r["verdict"] == "FAIL"])


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
