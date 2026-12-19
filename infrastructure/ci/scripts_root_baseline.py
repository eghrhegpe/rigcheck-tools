"""scripts_root_baseline.py — `_rigcheck/` 根级脚本冻结名单（规则 17，docs/738 方案 C）

为什么要有：工具仓根级 169 个 .py 里，**收编进 `run.py` / `TOOLS` 台账的只有 15 个**，
剩下的多是「一次性试验 / 独立 CLI 入口」——它们**有入口**（`run.py selftest` 跑 test_*、
其余带 `if __name__` 可直接 `python x.py`），但**没进统一索引**，于是人和 AI 查不到。
「未收编」这个数只会涨不会降，是因为 `toollint` 的 `tools-registry` **只报数不判红**。

本名单只解决**增量**问题，不解决存量：
- **基线外新增、且未收编的 .py ⇒ 硬红**（新写一个工具就得登记，或进 run.py 挂子命令）；
- **基线内、未收编的 .py ⇒ 黄**（存量 105 件不红、不强制搬）。
理由照抄 `reports_root_baseline.py`（docs/218 §二）的成熟机制：**只减不增、冻结即止损**——
`docs/216` 已实证「零引用 ≠ 可删」两轮；`docs/215` §四 还记着一次「路径判词照抄基线 → 误删活脚本」
的事故（`tripo_move_to_sym.py` 8 条前置件全在盘，却被判成「全死→退役」）。

**为什么不能直接把「未收编 > 0」改成硬红**：那会当场红 105 件 ⇒ `doctor` 立刻 ❌ ⇒
硬红变噪音（`docs/181` §四④ 的教训）。**只罚增量、不罚存量**，硬红才是可执行的。

名单变更规则：**删条目 = 该脚本确已归档/退役（提交时同步改 `docs/016` 的索引行）**；
**加条目 = 新工具已登记进 `TOOLS` 台账或已挂 `run.py` 子命令**——
本名单只冻结「根级脚本集合」这个**形状**，不豁免「是否已收编」那个**判据**。

**为什么名单存 stem（不带 .py）而不是文件名**：工具的「谁提到了谁」扫描认的是
`"x.py"` 字面量（import 与字符串引用）——若本名单写成文件名，**每个脚本都会被本文件
自己算成「有入口」**，孤儿候选会假性归零（实测踩过：写成文件名后「未收编」从 105 变 0）。
存 stem 就碰不到那条正则。
"""
from pathlib import Path

FROZEN = frozenset(
[
    "action_probe",
    "add_island_bones",
    "anim_defect_export",
    "anim_prep",
    "anim_limits",
    "anim_playback",
    "anim_fkwalk",
    "anim_walkgen",
    "anim_probe",
    "anim_render",
    "anim_rot_probe",
    "animlib_apply",
    "animlib_export",
    "animlib_extract",
    "arp_headless_patch",
    "arp_trial",
    "attach_mat",
    "backup_manifest",
    "bend_probe",
    "bl_bridge",
    "blender_path",
    "bone_extent",
    "cdp_harness",
    "component_audit",
    "critique_log",
    "crop_turnaround",
    "dead_evidence_report",
    "defect_export",
    "dimension_check",
    "docdup",
    "docgen",
    "docs_lint",
    "docs_meta",
    "e1_gate",
    "e1_synthetic_test",
    "face_crop",
    "facing",
    "fbx_to_obj",
    "file_dedup",
    "fix_anim_modes",
    "fix_joints_sym",
    "flowcheck",
    "gen3d_drive",
    "gen3d_fetch",
    "genintake",
    "glb_anim_peek",
    "glb_gate",
    "glb_probe",
    "glb_texture_peek",
    "glb_to_obj",
    "glb_uv_overlap_peek",
    "glb_uv_peek",
    "glbchunk",
    "graft_summary",
    "head_split_scan",
    "hilite_render",
    "home_shot",
    "head_follow",
    "hy31_bind_lab",
    "inspect_koharu",
    "intake_watch",
    "joint_loops",
    "joints_symcheck",
    "long_shell_chain",
    "manifest",
    "mesh_render",
    "response_core",        # 2026-12-07 本线新件：response_probe 的纯判据（无 bpy，单测钉住）
    "clip_util",            # 2026-12-07 本线新件：G8「动作存在性」判词（NO_MOTION/DEAD/SUSPECT）
    "new_asset",
    "nla_diag",
    "normalize_asset_paths",
    "obj_diff",
    "obj_facing",
    "obj_peek",
    "obj_three",
    "paint_by_bone",
    "part_color",
    "part_peek",
    "part_split",
    "pose_shot",
    "weight_rebind",
    "parts_tab_check",
    "pmx_peek",
    "pmx_roundtrip",
    "pmx_band_run",
    "pmx_band_summary",
    "pmx_joint_band_summary",
    "weight_hist_probe",
    "pose_check",
    "pose_edge_by_obj",
    "pose_render",
    "readout_fp_baseline",
    "redo_idlewalk",
    "redraw_candidates",
    "ref_overlay",
    "ref_overlay_render",
    "relocate_paths",
    "render_common",
    "render_registry_check",
    "reports_root_baseline",
    "rig_anatomy",
    "rig_families",
    "rig_fixup",
    "rigcheck_tools",
    "rigcheck_util",
    "rigfit",
    "riglib",
    "rtt_tripo",
    "run",
    "g1gate",
    "samecheck",
    "scripts_root_baseline",
    "seam_slip",
    "selfint_peek",
    "shot_turnaround",
    "show_island",
    "smart_fingers",
    "smart_joints",
    "smart_metarig",
    "smart_render",
    "split_head_body",
    "status_scan",
    "tab_insights_check",
    "toollint",
    "tripo_anim_apply",
    "tripo_finale",
    "tripo_move_to_sym",
    "tripo_stageb",
    "turntable_render",
    "unbound_scan",
    "uv_area_budget",
    "uv_conncomp_probe",
    "uv_hot_check",
    "uv_iris_px",
    "uv_island_stats",
    "uv_layout_png",
    "uv_peek",
    "uvmap_backfill",
    "v3d_check",
    "variant_redesign_check",
    "variant_scan",
    "variant_select",
    "variant_selection_check",
    "view_compare",
    "vmode_check",
    "vtabs_config_check",
    "weight_audit",
    "bone_measure_joints",
    "hand_finger_count",
    "ik_fk_wire",
    "rig_add_island_bones",
    "rig_align",
    "rig_ankle_endpoints",
    "rig_ankle_reclaim",
    "rig_arm_torso_probe",
    "rig_armpit_constraint_probe",
    "rig_clavicle_lab",
    "rig_fix_joints_sym",
    "rig_foot_dual_probe",
    "rig_geo",
    "rig_hip_anchor_probe",
    "rig_hip_flare",
    "rig_hip_pivot",
    "rig_joint_probe",
    "rig_joints_from_skeleton",
    "rig_leg_halo",
    "rig_leg_probe",
    "rig_limb_axis",
    "rig_neck_ramp",
    "rig_puff_lab",
    "rig_shoulder_probe",
    "rig_smart_fingers",
    "rig_smart_joints",
    "rig_smart_metarig",
    "rig_spine_split_probe",
    "rig_torso_axis",
    "rig_tree_join",
    "rig_xside_scan",
])

# ── 增量登记旁路（2026-12-09）────────────────────────────────────────────────
# `run.py tools --register <stem> --freeze --why "..."` 把「已确认无入口但确属一次性/直跑件」
# 的新脚本写进 `scripts_root_added.txt`（一行一个 stem），这里并进 FROZEN。
#
# 为什么用旁路文件而不是改上面那坨字面量：登记是**高频、单人单行**的动作，改 Python 字面量
# 每次都要动整个 `frozenset(...)` 块，冲突面大且 diff 吵。旁路文件只增不改，登记的审计行
# 另落 `reports/checks/tools_register_log.jsonl`。
# 手改字面量仍是主路径（存量 100+ 条就不适合挪到旁路了）。
def _extra_frozen() -> frozenset:
    p = Path(__file__).with_name("scripts_root_added.txt")
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return frozenset()
    return frozenset(ln.strip() for ln in lines
                     if ln.strip() and not ln.lstrip().startswith("#"))


# ── 2026-12-13 追加：兄弟会话写的件，承认存在但不冒充「已收编」──────────────
# Legacy inventory only.
# skirt_fix_smooth.py is intentionally NOT registered in TOOLS.
# Promotion requires separate ownership and review.
# 语义边界：FROZEN = 「允许存在、不代表正式收编」。它不是长期逃避审查的垃圾桶——
#   条目只减不增（新增件必须收编或挂子命令），且每季度由 doctor 报一次存量数。
FROZEN = FROZEN | {"skirt_fix_smooth"}
FROZEN = FROZEN | _extra_frozen()
