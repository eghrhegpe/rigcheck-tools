# -*- coding: utf-8 -*-
"""prebind_guard / view_selfcheck / manifest / bind_contract 下沉 core 后的单源约束。"""
import sys
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import bind_contract, manifest, prebind, view_baseline_store, view_selfcheck  # noqa: E402
from bind import bind_contract as legacy_bc  # noqa: E402
from tools.asset import manifest as legacy_mf  # noqa: E402
from view import view_baseline_store as legacy_vbs  # noqa: E402
from view import view_selfcheck as legacy_vs  # noqa: E402


def test_prebind_guard_lives_in_core_and_works_without_bpy():
    V = namedtuple("V", "x y z")
    rig = SimpleNamespace(data=SimpleNamespace(bones=[
        SimpleNamespace(name="DEF-upper_arm.L", head_local=V(0, 0, 0), tail_local=V(1, 0, 0)),
    ]))
    rec = prebind.prebind_guard(rig)
    assert rec["scope"] == "arms"
    assert rec["droop_deg"] == 0.0
    assert rec["verdict"] == "OK"
    src = (HERE / "tools" / "rig" / "rig_build_tpose.py").read_text(encoding="utf-8")
    assert "def prebind_guard(" not in src
    assert "from core.prebind import DROOP_OK, droop_deg, seg_point_dist, prebind_guard" in src
    sel = (HERE / "bind" / "bind_prebind_selftest.py").read_text(encoding="utf-8")
    assert "from core.prebind import prebind_guard" in sel


def test_view_selfcheck_and_baseline_store_single_source():
    assert Path(view_selfcheck.__file__).resolve() == (HERE / "core" / "view_selfcheck.py").resolve()
    assert Path(view_baseline_store.__file__).resolve() == (HERE / "core" / "view_baseline_store.py").resolve()
    assert legacy_vs is view_selfcheck
    assert legacy_vbs is view_baseline_store
    for name in ("view_selfcheck", "view_baseline_store"):
        src = (HERE / "core" / f"{name}.py").read_text(encoding="utf-8")
        assert "from view." not in src
        assert "from view import" not in src
    shot_base = (HERE / "shot" / "shot_base.py").read_text(encoding="utf-8")
    assert "from core import view_selfcheck as V" in shot_base


def test_manifest_single_source_and_core_dependencies():
    assert Path(manifest.__file__).resolve() == (HERE / "core" / "manifest.py").resolve()
    assert legacy_mf is manifest
    assert legacy_mf.main is manifest.main
    src = (HERE / "core" / "manifest.py").read_text(encoding="utf-8")
    assert "from tools." not in src
    assert "from split." not in src
    assert "from core.split_gate import USE_TIERS" in src
    ledger = (HERE / "pose" / "pose_deform_ledger.py").read_text(encoding="utf-8")
    assert "from core import manifest" in ledger
    assert "from tools.asset import manifest" not in ledger


def test_bind_contract_single_source_and_legacy_forwarder():
    assert Path(bind_contract.__file__).resolve() == (HERE / "core" / "bind_contract.py").resolve()
    assert legacy_bc is bind_contract
    assert legacy_bc.main is bind_contract.main
    src = (HERE / "core" / "bind_contract.py").read_text(encoding="utf-8")
    assert "from bind" not in src
    tripo = (HERE / "tripo" / "tripo_stageb.py").read_text(encoding="utf-8")
    assert "from core import bind_contract as bc" in tripo
