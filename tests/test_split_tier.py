# -*- coding: utf-8 -*-
"""test_split_tier.py — 拆件闸按用途分档（负控先行，2026-12-17 用户拍板）

档位口径：
  full_swap（默认）= 可换装/生产档：拆件形态是硬条件，与 rev3 判据一字不变（负控）；
  fixed_outfit（固定服装档）：G1–G4/G6 拆件形态**只记录不拦**（判词 SPLIT_NA_TIER），
       G5 逐件带绑定、G9–G11 拓扑缺陷仍然硬拦 —— 档位放宽的是交付形态，不是几何质量。
未知档位必须报错：不许静默退回默认档，更不许静默放行。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from split import split_gate as g    # noqa: E402
from tools.asset import manifest as mf                # noqa: E402
from infrastructure.registry import status_scan as ss             # noqa: E402

PY = sys.executable


def mk(name, verts=100, tris=50, bound=True, mats=("m",), uv=True):
    return {"name": name, "verts": verts, "tris": tris, "bound": bound,
            "materials": list(mats), "has_uv": uv}


def split_parts():
    out = [mk(f"part_{i}", mats=(f"m{i % 3}",)) for i in range(10)]
    out += [mk("iris_L", 20, 10, mats=("eye",)), mk("iris_R", 20, 10, mats=("eye",))]
    return out


def _lv(r):
    return {c["code"]: c["level"] for c in r["codes"]}


# ── 1. 负控：默认档 / full_swap 一字不变 ─────────────────────────────────────
def test_default_tier_still_blocks_monolith():
    r = g.judge([mk("Body", 5000, 9000, mats=("m",))], 1)
    assert r["verdict"] == "SPLIT_FAIL_REGEN", r
    assert not r["ok"]
    assert r["stats"]["use_tier"] == "full_swap", r["stats"]
    assert _lv(r)["G1"] == "ERROR", r["codes"]


def test_explicit_full_swap_same_as_default():
    one = [mk("Body", 5000, 9000, mats=("m",))]
    a = g.judge(one, 1)
    b = g.judge(one, 1, use_tier="full_swap")
    assert (a["ok"], a["verdict"], _lv(a)) == (b["ok"], b["verdict"], _lv(b)), (a, b)


def test_unknown_tier_raises_instead_of_silently_allowing():
    for bad in ("", "raw", "fullswap", "FIXED_OUTFIT", None):
        try:
            g.judge([mk("Body", 5000, 9000, mats=("m",))], 1, use_tier=bad)
        except ValueError:
            continue
        raise AssertionError(f"未知档位 {bad!r} 被静默接受")


# ── 2. fixed_outfit：拆件形态只记录不拦 ─────────────────────────────────────
def test_fixed_outfit_monolith_recorded_not_blocked():
    r = g.judge([mk("Body", 5000, 9000, mats=("m",))], 1, use_tier="fixed_outfit")
    assert r["ok"], r["codes"]
    assert r["verdict"] == "SPLIT_NA_TIER", r
    assert [c for c in r["codes"] if c["level"] == "ERROR"] == [], r["codes"]
    lv = _lv(r)
    for code in ("G1", "G2", "G6"):
        assert lv.get(code) == "INFO", (code, r["codes"])
    waived = {c["code"] for c in r["codes"] if c.get("tier_waived")}
    assert {"G1", "G2", "G6"} <= waived, r["codes"]
    assert all("fixed_outfit" in c["msg"] for c in r["codes"] if c.get("tier_waived")), r["codes"]
    assert r["stats"]["use_tier"] == "fixed_outfit" and r["stats"]["tier_waived"] >= 3, r["stats"]
    assert "拆不开" not in (r.get("regen") or []), r.get("regen")


def test_fixed_outfit_keeps_g5_hard():
    """档位放宽的是交付形态；单件掉绑定仍必须拦。"""
    r = g.judge([mk("Body", 5000, 9000, bound=False, mats=("m",))], 1, use_tier="fixed_outfit")
    assert not r["ok"], r
    assert r["verdict"] == "SPLIT_FAIL", r
    assert _lv(r)["G5"] == "ERROR", r["codes"]


def test_fixed_outfit_keeps_topology_hard():
    """拓扑缺陷（成规模破洞）不是拆件形态问题，档位不放宽。"""
    topo = {"holes": 100, "edges": 100, "faces": 1000, "nonmanifold": 0,
            "degenerate": 0, "watertight": True}
    r = g.judge([mk("Body", 5000, 9000, mats=("m",))], 1, topo=topo, use_tier="fixed_outfit")
    assert not r["ok"], r
    assert r["verdict"] == "SPLIT_FAIL_REGEN", r
    assert _lv(r)["G9"] == "ERROR", r["codes"]


def test_fixed_outfit_uv_overlap_recorded():
    uv = {"cells": 100, "overlap_cells": 7, "parts_with_uv": 12,
          "pairs": [(7, "a", "b")], "pairs_total": 1}
    r = g.judge(split_parts(), 1, uv=uv, use_tier="fixed_outfit")
    assert r["ok"], r["codes"]
    assert _lv(r)["G3"] == "INFO", r["codes"]
    assert any(c["code"] == "G3" and c.get("tier_waived") for c in r["codes"]), r["codes"]


def test_fixed_outfit_eye_errors_recorded():
    ps = [mk("Body", 5000, 9000, mats=("m",)), mk("iris_L", 20, 10, mats=("eye",))]
    r = g.judge(ps, 1, use_tier="fixed_outfit")
    assert r["ok"], r["codes"]
    assert _lv(r)["G4"] == "INFO", r["codes"]
    assert r["stats"]["eye_mode"] == "one_side", r["stats"]


def test_fixed_outfit_real_split_still_passes_as_pass():
    """真拆好了就是 SPLIT_PASS——不能因为档位写成 N/A 就把真拆件读丢。"""
    r = g.judge(split_parts(), 3, use_tier="fixed_outfit")
    assert r["ok"] and r["verdict"] == "SPLIT_PASS", r
    assert not any(c.get("tier_waived") for c in r["codes"]), r["codes"]


# ── 3. 首屏判定：SPLIT_NA_TIER 不再当 SPLIT_BLOCKED ─────────────────────────
def _data(poses=100, failed=0):
    return {"checks": {"deform_probe": {"poses_run": poses, "failed_poses": failed, "gate_mm": 9.0}}}


def _rec(split, ptr=4):
    return {"status": "PASS_WITH_LIMITS", "pointer": ptr, "split": split}


def test_status_tier_na_is_not_blocked():
    assert ss._verdict(_rec({"verdict": "SPLIT_NA_TIER"}), _data()) == "PASS_TIER_NA"
    assert ss._verdict(_rec({"verdict": "SPLIT_FAIL"}), _data()) == "SPLIT_BLOCKED"
    assert ss._verdict(_rec({"verdict": "SPLIT_NA_TIER"}), _data(failed=61)) == "DEFORM_FAIL_KNOWN"
    assert ss._verdict(_rec({"verdict": "SPLIT_NA_TIER"}), _data(poses=0)) != "PASS_TIER_NA"


# ── 4. 台账契约与单键写 ─────────────────────────────────────────────────────
def _base_doc(**files_extra):
    return {
        "asset": "ch_x", "kind": "character", "source": "", "generated": "2026-12-17T00:00:00+08:00",
        "files": {"blend": None, "glb": None, **files_extra},
        "bind": "ok", "known_limits": [], "geometry": {}, "rig": {},
        "checks": {}, "status": "PASS_WITH_LIMITS", "refs": {},
    }


def test_ledger_contract_accepts_use_tier():
    errs, warns = mf.validate_ledger(_base_doc(use_tier="fixed_outfit"))
    assert not errs, errs
    assert not [w for w in warns if "use_tier" in w], warns
    errs, _ = mf.validate_ledger(_base_doc(use_tier=1))
    assert any("use_tier" in e for e in errs), errs


def test_manifest_use_tier_single_key_write():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "asset.json"
        doc = _base_doc(stage="S4")
        doc["known_limits"] = ["keep-me"]
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        r = subprocess.run([PY, str(HERE / "tools/asset/manifest.py"), "--asset", "ch_x",
                            "--out", str(p), "--use-tier", "fixed_outfit"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert r.returncode == 0, (r.stdout, r.stderr)
        after = json.loads(p.read_text(encoding="utf-8"))
        assert after["files"]["use_tier"] == "fixed_outfit", after["files"]
        assert after["files"].get("stage") == "S4" and after["known_limits"] == ["keep-me"], after
        # 非法档位：rc 2 且不落盘
        bad = subprocess.run([PY, str(HERE / "tools/asset/manifest.py"), "--asset", "ch_x",
                              "--out", str(p), "--use-tier", "raw"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert bad.returncode == 2, (bad.stdout, bad.stderr)
        assert json.loads(p.read_text(encoding="utf-8"))["files"]["use_tier"] == "fixed_outfit"


def test_rebuild_keeps_use_tier():
    from rigcheck_util import follow_compat_alias
    src = follow_compat_alias(HERE / "tools/asset/manifest.py").read_text(encoding="utf-8")
    assert '"use_tier"' in src, "manifest 重建保全键集里没有 use_tier——重跑 deliver 会把档位洗掉"
    fsrc = (HERE / "core" / "split_gate.py").read_text(encoding="utf-8")
    assert '"--use-tier"' in fsrc and "USE_TIERS" in fsrc, "split_gate 缺 --use-tier 入口"
    # CLI 声明已迁到 infrastructure/registry/cli_parser.py（单源），所以这里验**真解析器**
    # 而不是 grep run.py 源码——grep 源文件会随声明搬家而假红。
    import run
    a = run.build_parser().parse_args(["splitgate", "x.blend", "--use-tier", "fixed_outfit"])
    assert a.use_tier == "fixed_outfit", a
