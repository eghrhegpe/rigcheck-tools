"""reports_root_baseline.py — `reports/` 根级散件冻结名单（规则 14，docs/218）

2026-12-02 生成，原 328 个根级文件：历史一次性 survey/trial 读数（11-27~12-01 堆出来的）。
2026-12-02 收尾：根级冻结整改的删除动作补交进账仓（账仓 commit 47408c8，326 件），
名单同步划掉已归档条目。**现 76 个**：
- 72 个 = 盘上仍在的历史散件
- 4 个 = 锐评台账 evidence 引用的证据件（ch_fangnai_seam / lian_seam_slip /
  lian_tri_anim_probe_v2 / mirror_chirality_koharu）——台账是账仓自己的消费者，
  路径不能动（改 evidence 要改台账原文，风险大于收益），故留在根级并入名单。
  账仓 commit c3a0ba8 还原了这 4 件（上一提交误删）。
口径不变：
新读数一律进 `reports/defect/<资产>/ · reports/part/<资产>/ · reports/<资产>_parts/`
（S1 分色渲染件，status_scan 严格认这个名字），跨资产一次性件进 `legacy/`；
**根级只减不增**。名单变更必须随迁移提交（删条目=归档散件，加条目=需写明理由）。
"""
FROZEN = frozenset(
[
    "_collar_glb.png",
    "_collar_ref.png",
    "a11y_defect_154.png",
    "backup_manifest.sha256",
    "baihua_glb_3d_v1.png",
    "baihua_glb_quad_fixed.png",
    "baihua_glb_variant_cards.png",
    "baihua_refimg_views.png",
    "ch_fangnai_seam.json",
    "congyu_depth.png",
    "congyu_mask.png",
    "congyu_proj_bake.png",
    "congyu_views_uvisland.png",
    "critique_queue_2026-12-01.png",
    "dimension_multi_gen.png",
    "dimension_outfit_switch.png",
    "dimension_refimg_clean.png",
    "dimension_variant_filtered.png",
    "home_shot_congyu_defect.png",
    "home_shot_dedup_refimg.png",
    "home_shot_千恋万花-丛雨.png",
    "intake_state.json",
    "lian_seam_slip.json",
    "lian_tri_anim_probe_v2.json",
    "mirror_chirality_koharu.json",
    "parts_tab_legacy.png",
    "parts_tab_parts.png",
    "probe_frame_congyu_sym.json",
    "probe_frame_luhua_sym.json",
    "ref_overlay_congyu_sym_animated.png",
    "ref_overlay_fangnai_sym_animated.png",
    "ref_overlay_koharu_sym_animated.png",
    "ref_overlay_lian_tri_animated.png",
    "ref_overlay_luhua_sym_animated.png",
    "ref_overlay_matsuri_tripo_animated.png",
    "ref_overlay_unicorn_tripo_animated.png",
    "render_registry_hero.png",
    "render_registry_ledger.png",
    "repro_temp_serve.png",
    "serve.log",
    "status.json",
    "tab_insights.png",
    "v3d_check.png",
    "v3d_check_161.png",
    "v3d_check_161_variant.png",
    "v3d_check_162.png",
    "v3d_check_162_variant.png",
    "v3d_check_164.png",
    "v3d_check_164_variant.png",
    "v3dpick_3d_tab.png",
    "variant_4tab_3d.png",
    "variant_4tab_data.png",
    "variant_4tab_overview.png",
    "variant_4tab_quad.png",
    "variant_advice_cards.png",
    "variant_advice_panel.png",
    "variant_crossview_fix_check.png",
    "variant_data_compact_check.png",
    "variant_quad_wide.png",
    "variant_redesign_matrix.png",
    "variant_redesign_single_panel.png",
    "variant_selection_check.png",
    "variant_tab_read_wide.png",
    "variant_tab_visual.png",
    "variant_tab_visual_wide.png",
    "variant_three_3d.png",
    "verify_no_inspector_drawer.png",
    "verify_no_inspector_overview.png",
    "verify_topbar_199.png",
    "verify_topbar_199_r2.png",
    "verify_topbar_199_r3.png",
    "vmode_flags.png",
    "vmode_link.png",
    "vtabs_config_full.png",
    "vtabs_config_narrow.png",
    "vtabs_gate_one.png",
])
