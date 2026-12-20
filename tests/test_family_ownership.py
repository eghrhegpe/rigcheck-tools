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
    "part_features_probe": "tools/part/part_features_probe.py",
    "hand_closeup": "hand/hand_closeup.py",
    "uv_fill_audit": "tools/uv/uv_fill_audit.py",
    "uv_sep": "tools/uv/uv_sep.py",
    "weight_breadth_manifest": "tools/weight/weight_breadth_manifest.py",
    "skirt_calib_metrics": "skirt/skirt_calib_metrics.py",
    "body_anthropometry": "tools/body/body_anthropometry.py",
    "weight_misbind_audit": "tools/weight/weight_misbind_audit.py",
    "mesh_nonmanifold_vertex": "mesh/mesh_nonmanifold_vertex.py",
    "shot_compare_sheet": "shot/shot_compare_sheet.py",
    "pen_exact": "pen/pen_exact.py",
    "pen_over_anim": "pen/pen_over_anim.py",
    "pen_preflight": "pen/pen_preflight.py",
    "pen_ruler": "pen/pen_ruler.py",
    "pen_calib": "pen/pen_calib.py",
    "section_compare": "section/section_compare.py",
    "section_matrix": "section/section_matrix.py",
    "section_snapshot": "section/section_snapshot.py",
    "section_grid": "section/section_grid.py",
    "tex_audit": "tex/tex_audit.py",
    "tex_link": "tex/tex_link.py",
    "tex_normalize": "tex/tex_normalize.py",
    "tex_probe": "tex/tex_probe.py",
    "tex_relink": "tex/tex_relink.py",
    "tex_render_blender": "tex/tex_render_blender.py",
    "vrm_inject": "vrm/vrm_inject.py",
    "vrm_node_audit": "vrm/vrm_node_audit.py",
    "vrm_patch": "vrm/vrm_patch.py",
    "asset_contract": "tools/asset/asset_contract.py",
    "asset_index": "tools/asset/asset_index.py",
    "asset_perf": "tools/asset/asset_perf.py",
    "asset_precheck": "tools/asset/asset_precheck.py",
    "asset_profile": "tools/asset/asset_profile.py",
    "asset_rig_frame": "tools/asset/asset_rig_frame.py",
    "deliver_fuse": "deliver/deliver_fuse.py",
    "deliver_layout": "deliver/deliver_layout.py",
    "deliver_shots_audit": "deliver/deliver_shots_audit.py",
    "deliver_shots": "deliver/deliver_shots.py",
    "deliver_snapshot": "deliver/deliver_snapshot.py",
    "deliver_whitelist": "deliver/deliver_whitelist.py",
    "viewer_serve": "tools/viewer/viewer_serve.py",
    "viewer_a11y_check": "tools/viewer/viewer_a11y_check.py",
    "viewer_contract_check": "tools/viewer/viewer_contract_check.py",
    "cloth_bake": "cloth/cloth_bake.py",
    "cloth_bake_cluster": "cloth/cloth_bake_cluster.py",
    "cloth_bake_layers": "cloth/cloth_bake_layers.py",
    "cloth_bake_ssd": "cloth/cloth_bake_ssd.py",
    "cloth_sim": "cloth/cloth_sim.py",
    "tripo_anim_apply": "tripo/tripo_anim_apply.py",
    "tripo_finale": "tripo/tripo_finale.py",
    "tripo_move_to_sym": "tripo/tripo_move_to_sym.py",
    "tripo_pipeline": "tripo/tripo_pipeline.py",
    "tripo_stageb": "tripo/tripo_stageb.py",
    "eye_diag": "eye/eye_diag.py",
    "eye_diag_core": "eye/eye_diag_core.py",
    "eye_diag_cover": "eye/eye_diag_cover.py",
    "eye_diag_draw": "eye/eye_diag_draw.py",
    "eye_island_probe": "eye/eye_island_probe.py",
    "eye_ruler": "eye/eye_ruler.py",
    "readout_abs_baseline": "readout/readout_abs_baseline.py",
    "readout_audit": "readout/readout_audit.py",
    "readout_fp_baseline": "readout/readout_fp_baseline.py",
    "variant_redesign_check": "variant/variant_redesign_check.py",
    "variant_scan": "variant/variant_scan.py",
    "variant_selection_check": "variant/variant_selection_check.py",
    "variant_select": "variant/variant_select.py",
    "spring_inject": "spring/spring_inject.py",
    "spring_probe": "spring/spring_probe.py",
    "defect_export": "defect/defect_export.py",
    "defect_inv": "defect/defect_inv.py",
    "view_compare": "view/view_compare.py",
    "view_contract": "view/view_contract.py",
    "view_io": "view/view_io.py",
    "view_selfcheck": "view/view_selfcheck.py",
    "ref_audit": "tools/asset/ref_audit.py",
    "ref_overlay": "ref/ref_overlay.py",
    "ref_overlay_render": "ref/ref_overlay_render.py",
    "ref_static_check": "ref/ref_static_check.py",
    "normalize_asset_paths": "normalize/normalize_asset_paths.py",
    "normalize_views": "normalize/normalize_views.py",
    "preview_geom": "preview/preview_geom.py",
    "preview_parts": "preview/preview_parts.py",
    "rewrite_manifest_paths": "rewrite/rewrite_manifest_paths.py",
    "rewrite_stored_paths": "rewrite/rewrite_stored_paths.py",
    "si_cluster": "si/si_cluster.py",
    "si_split": "si/si_split.py",
    "joint_loops": "joint/joint_loops.py",
    "joint_prior": "joint/joint_prior.py",
    "joints_from_skeleton_core": "joints/joints_from_skeleton_core.py",
    "joints_symcheck": "joints/joints_symcheck.py",
    "facing": "tools/geometry/facing.py",
    "obj_facing": "tools/geometry/obj_facing.py",
    "shotlib": "tools/viewer/shotlib.py",
    "render_common": "tools/viewer/render_common.py",
    "archive": "infrastructure/registry/archive.py",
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
                 "nonmanifold_vertex", "misbind_audit", "calib_metrics", "shots_compare_sheet",
                 "pen_exact", "pen_over_anim", "pen_preflight", "pen_ruler", "calib_pen",
                 "section_compare", "section_matrix", "section_snapshot",
                 "tex_probe", "tex_link", "tex_audit", "tex_normalize", "tex_render_blender",
                 "vrm_patch", "asset_contract", "asset_index", "asset_profile",
                 "deliver_snapshot", "deliver_shots_audit", "deliver_whitelist", "viewer_serve",
                 "cloth_bake", "cloth_bake_cluster", "cloth_bake_layers", "cloth_bake_ssd", "cloth_sim",
                 "tripo_finale",
                 "eye_island_probe", "eyediag", "eyediag_cover", "eyediag_draw", "eye_ruler",
                 "variant_redesign_check", "variant_selection_check",
                 "spring_probe", "view_compare", "view_io",
                 "ref_overlay", "ref_static_check", "preview_parts",
                 "si_cluster", "si_split", "joint_prior"):
        ent = TOOLS.get(stem)
        assert ent, f"TOOLS 缺登记：{stem}"
        f = ent["file"]
        assert "/" in f, f"{stem} 的 file 仍在根：{f}"
        assert (ROOT / f).exists(), f"TOOLS {stem} 指向不存在的文件：{f}"
        parts = f.split("/")
        owned = parts[1] if parts[0] == "tools" else parts[0]
        assert (ROOT / f).parent.name == owned, f"{stem} 的 file 不在自有族：{f}"


def t_renamed_family_files_have_no_root_leftovers():
    """改名迁入族目录的旧根级名不得再在根复活：calib_pen→pen/pen_calib、sect_grid→section/section_grid。"""
    for old in ("calib_pen.py", "sect_grid.py", "eyediag.py", "eyediag_core.py", "eyediag_cover.py", "eyediag_draw.py"):
        assert not (ROOT / old).exists(), f"根级旧名残留：{old}"
    assert registry.find_script(ROOT, "pen_calib.py").resolve() == (ROOT / "pen/pen_calib.py").resolve()
    assert registry.find_script(ROOT, "section_grid.py").resolve() == (ROOT / "section/section_grid.py").resolve()


def t_families_are_packages():
    missing = [d.name for d in registry.family_dirs(ROOT, include_partial=True)
               if not (d / "__init__.py").exists()]
    assert not missing, missing


def t_weight_cross_uses_core_geom():
    src = (ROOT / "tools" / "weight" / "weight_cross.py").read_text(encoding="utf-8")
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


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
