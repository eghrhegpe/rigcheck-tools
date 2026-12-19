"""reports_root_baseline.py — `reports/` 根级散件冻结名单（规则 14，docs/218）

2026-12-02 生成，原 328 个根级文件：历史一次性 survey/trial 读数（11-27~12-01 堆出来的）。
2026-12-02 收尾：根级冻结整改的删除动作补交进账仓（账仓 commit 47408c8，326 件），
名单同步划掉已归档条目。**现 76 个**（同日晚 +31 = 107，见下）：
- 72 个 = 盘上仍在的历史散件
- 4 个 = 锐评台账 evidence 引用的证据件（ch_fangnai_seam / lian_seam_slip /
  lian_tri_anim_probe_v2 / mirror_chirality_koharu）——台账是账仓自己的消费者，
  路径不能动（改 evidence 要改台账原文，风险大于收益），故留在根级并入名单。
  账仓 commit c3a0ba8 还原了这 4 件（上一提交误删）。
2026-12-02 晚 +31：根级 *_deform.json 31 份还原。docs/219 §二声明料「git rm --cached 本地保留」，
但 02:47 盘上 18 份 defect + 31 份 deform 无记录消失（219 §六重写窗口）；唯一副本在重写前
bundle（e546b6e^ 树）里，已逐份还原。docs/100 §十 / 181 的数字按文件名指向这批根级件，
且 194 的冻结指纹判据以「盘上读数」为复核基——故按「名单加条目需写明理由」留在根级并入名单，
不迁 legacy（改 docs 引用路径的风险大于收益，同 4 件活账先例）。
2026-12-03 +4（R38-F2）：`uv_hot_check` / `variant_redesign_check` / `variant_selection_check` /
`vtabs_config_check` 的**必落产物**有 4 件从没进名单——脚本一跑就让本规则转红（退出码 1），
而它们不是新散件，是长期脚本的固定文件名（`uv_hot.png`、`variant_redesign_quad.png` 在账仓
`.gitignore` 里还被 `!` 点名放行，docs/165、192、155 也按根级路径引用）。
按「加条目=需写明理由」并入名单，不改脚本落点（改落点要同步 docs 路径 + viewer 引用，
风险大于收益）。防复发靠回归 `test_reports_root_baseline_covers_cdp_outputs`：
扫描根级脚本里 `reports/` 的写死文件名，名单外即红。
口径不变：
新读数一律进 `reports/defect/<资产>/ · reports/part/<资产>/ · reports/<资产>_parts/`
（S1 分色渲染件，status_scan 严格认这个名字），跨资产一次性件进 `legacy/`；
**根级只减不增**。名单变更必须随迁移提交（删条目=归档散件，加条目=需写明理由）。
"""
FROZEN = frozenset(
[
    # 2026-12-11：逐页/逐视角检查脚本（v3d_check / vmode_check / vtabs_config_check /
    # parts_tab_* / variant_selection_*）默认 --out 就在根级，12-05 起就有，此前名单漏登。
    # 这批是「检查截图」不是读数：后续若迁进 reports/legacy/，这里随之删。
    "variant_redesign_matrix.png",
    "variant_redesign_quad.png",
    "variant_redesign_single_panel.png",
    "parts_tab_legacy.png",
    "parts_tab_parts.png",
    "tab_insights.png",
    "uv_hot.png",
    "v3d_check.png",
    "variant_selection_check.png",
    "variant_selection_fail.png",
    "vmode_flags.png",
    "vmode_link.png",
    "vtabs_config_check.json",
    "backup_manifest.sha256",
    "ch_fangnai_seam.json",
    "dimension_multi_gen.png",
    "dimension_outfit_switch.png",
    "dimension_refimg_clean.png",
    "dimension_variant_filtered.png",
    "intake_state.json",
    "lian_seam_slip.json",
    "lian_tri_anim_probe_v2.json",
    "mirror_chirality_koharu.json",
    "probe_frame_congyu_sym.json",
    "probe_frame_luhua_sym.json",
    "render_registry_hero.png",
    "render_registry_ledger.png",
    "serve.log",
    "status.json",
    # 2026-12-12 分诊入名单（19 件代码契约 + 6 件文档证据）：挪走会让工具/引用失效，保留根级并写明是谁在引用。
    #   anim_check.json  ← _rigcheck/anim_check.py, _rigcheck/readout_abs_baseline.py, _rigcheck/rigcheck_tools.py
    #   autorig_graft_summary.json  ← _rigcheck/workflows/binding/graft_summary.py
    #   baseline_edges.json  ← _rigcheck/baseline_store.py, _rigcheck/paths.py, _rigcheck/rewrite_stored_paths.py
    #   bone_ledger.json  ← _rigcheck/bone_ledger.py, _rigcheck/tools/rig/p1_report.py, _rigcheck/rigcheck_tools.py
    #   capability.json  ← _rigcheck/diagnostics/probes/capability_scan.py, _rigcheck/ledger_appended.py, _rigcheck/rig_health.py
    #   hand_snapshot_baseline_2026-12-10.json  ← _rigcheck/tests/test_snapshot.py
    #   lian_arm.json  ← _rigcheck/rig_build_lian.py
    #   loc_budget.json  ← _rigcheck/ledger_appended.py, _rigcheck/tools/viewer/loc_budget.py
    #   pose_ledger.json  ← _rigcheck/pose_scan.py
    #   pose_shape.json  ← _rigcheck/scripts/pose_shape.py, _rigcheck/scripts/studio_ledger.py
    #   refgraph.json  ← _rigcheck/refgraph.py
    #   script_snapshot.json  ← _rigcheck/_b4old_script_snapshot.py, _rigcheck/ledger_appended.py, _rigcheck/probe_verdict_batch2.py
    #   script_unify.json  ← _rigcheck/dupfunc_scan.py, _rigcheck/ledger_appended.py, _rigcheck/script_audit.py
    #   shadow.json  ← _rigcheck/shot_shadow.py
    #   shot_spec_hits.jsonl  ← _rigcheck/tools/gate/hits_audit.py, _rigcheck/shot.py
    #   testrun_baseline.json  ← _rigcheck/testrun.py
    #   unify_audit.json  ← _rigcheck/_b4old_script_snapshot.py, _rigcheck/script_snapshot.py, _rigcheck/tools/rig/unify.py
    #   verdict_apply.json  ← _rigcheck/tools/rig/verdict_plan.py
    #   verdict_plan.json  ← _rigcheck/probe_verdict_batch3.py, _rigcheck/rigcheck_tools.py, _rigcheck/tools/rig/verdict_plan.py
    #   bone_side_2026-12-11.json  ← docs/2026-12-10-脚本大统一方案.md
    #   cel_preview_timing_2026-12-08.md  ← INDEX.md, docs/1108-cxp_gap_task_plan_2026-12-07.md
    #   g6_arm_L_upper_arm.L_-60.png  ← docs/decisions/ADR-009-无骨架优先与权重降级.md
    #   seam_band_k030.json  ← docs/2026-12-10-脚本大统一方案.md
    #   shell_side_2026-12-11.json  ← docs/2026-12-10-脚本大统一方案.md
    #   xside_sweep_2026-12-11.json  ← docs/2026-12-10-脚本大统一方案.md
    "anim_check.json",
    "autorig_graft_summary.json",
    "baseline_edges.json",
    "bone_ledger.json",
    "capability.json",
    "hand_snapshot_baseline_2026-12-10.json",
    "lian_arm.json",
    "loc_budget.json",
    "pose_ledger.json",
    "pose_shape.json",
    "refgraph.json",
    "script_snapshot.json",
    "script_unify.json",
    "shadow.json",
    "shot_spec_hits.jsonl",
    "testrun_baseline.json",
    "unify_audit.json",
    "verdict_apply.json",
    "verdict_plan.json",
    "bone_side_2026-12-11.json",
    "cel_preview_timing_2026-12-08.md",
    "g6_arm_L_upper_arm.L_-60.png",
    "seam_band_k030.json",
    "shell_side_2026-12-11.json",
    "xside_sweep_2026-12-11.json",
])

# 运行时产物（缺席正常）：只在对应检查脚本跑过之后才落盘，跑完也常被下一次覆盖或清掉。
# 它们照旧「冻结」（出现即允许），但不参与「名单缺项」——否则名单随上次跑没跑抖动，
# 下次一跑就红。2026-12-12 实测 8 条全属此类（toollint 唯一红项的尾巴）。
RUNTIME_OUT = frozenset({
    "parts_tab_legacy.png",       # parts_tab.py --out
    "parts_tab_parts.png",        # parts_tab.py --out
    "uv_hot.png",                 # uv_hot_check.py（R38-F2 已记）
    "v3d_check.png",              # tools/gate/v3d_check.py --out
    "variant_selection_fail.png", # variant_selection_check.py
    "vmode_flags.png",            # tools/gate/vmode_check.py
    "vmode_link.png",             # tools/gate/vmode_check.py
    "vtabs_config_check.json",    # vtabs_config_check.py（R38-F2 已记）
})
