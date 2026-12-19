# -*- coding: utf-8 -*-
"""test_family_ownership.py — 归属收敛守卫（2026-12-19 全仓归属盘点后落地）。

钉住本轮从根迁入族的 4 件与两处依赖收敛，防止回潮到根级/倒挂：
  1. split_dispatch / part_features_probe / hand_closeup / uv_fill_audit 只住在族目录；
     registry.find_script 能按裸名解析；TOOLS 登记的 file 路径真实存在（族已补齐 __init__.py）。
  2. weight_cross 不再为 dist_to_seg 反向依赖 bone.bone_views（直连 core.geom）。
  3. skirt 代理两件不再硬编码某台机器的绝对路径。
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import registry  # noqa: E402
from rigcheck_tools import TOOLS  # noqa: E402
from pathlib import Path  # noqa: E402

ROOT = Path(HERE)
MOVED = {
    "split_dispatch": "split/split_dispatch.py",
    "part_features_probe": "part/part_features_probe.py",
    "hand_closeup": "hand/hand_closeup.py",
    "uv_fill_audit": "uv/uv_fill_audit.py",
    "uv_sep": "uv/uv_sep.py",
    "weight_breadth_manifest": "weight/weight_breadth_manifest.py",
    "skirt_calib_metrics": "skirt/skirt_calib_metrics.py",
    "body_anthropometry": "body/body_anthropometry.py",
    "weight_misbind_audit": "weight/weight_misbind_audit.py",
    "mesh_nonmanifold_vertex": "mesh/mesh_nonmanifold_vertex.py",
    "shot_compare_sheet": "shot/shot_compare_sheet.py",
}


def t_moved_files_live_in_families():
    for stem, rel in MOVED.items():
        assert not (ROOT / f"{stem}.py").exists(), f"根级残留：{stem}.py"
        p = ROOT / rel
        assert p.exists(), f"缺文件：{rel}"
        got = registry.find_script(ROOT, f"{stem}.py")
        assert got.resolve() == p.resolve(), (stem, got)


def t_moved_ledger_entries_resolve():
    for stem in ("part_features_probe", "hand_closeup", "uv_fill_audit", "anthropometry",
                 "nonmanifold_vertex", "misbind_audit", "calib_metrics", "shots_compare_sheet"):
        ent = TOOLS.get(stem)
        assert ent, f"TOOLS 缺登记：{stem}"
        f = ent["file"]
        assert "/" in f, f"{stem} 的 file 仍在根：{f}"
        assert (ROOT / f).exists(), f"TOOLS {stem} 指向不存在的文件：{f}"


def t_families_are_packages():
    missing = [d.name for d in registry.family_dirs(ROOT, include_partial=True)
               if not (d / "__init__.py").exists()]
    assert not missing, missing


def t_weight_cross_uses_core_geom():
    src = (ROOT / "weight" / "weight_cross.py").read_text(encoding="utf-8")
    assert "bone_views" not in src, "weight_cross 又反向依赖 bone.bone_views"
    assert "core.geom import seg_dist" in src


def t_skirt_proxies_no_absolute_machine_path():
    for fn in ("skirt/skirt_proxy_radius_audit.py", "skirt/skirt_proxy_spec.py"):
        src = (ROOT / fn).read_text(encoding="utf-8")
        assert "/home/user/" not in src, f"{fn} 又硬编码了本机绝对路径"
        assert "core.geom import seg_dist" in src, f"{fn} 未复用 core.geom.seg_dist"


def t_no_machine_specific_sys_path():
    """sys.path 不得写死某台机器的 _rigcheck 绝对路径（应走 __file__ 相对引导）。"""
    bad = []
    for p in list(ROOT.glob("*.py")) + [q for d in ("agent", "anim", "ik", "mesh", "pose", "skirt", "tests") for q in (ROOT / d).glob("*.py")]:
        src = p.read_text(encoding="utf-8", errors="ignore")
        for i, line in enumerate(src.splitlines(), 1):
            needle = "/home/user/dev/" + "AI-3d-model-library/_rigcheck"
            if "sys.path.insert" in line and needle in line:
                bad.append(f"{p.relative_to(ROOT)}:{i}")
    assert not bad, bad


import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
