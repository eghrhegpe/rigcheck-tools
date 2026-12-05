"""toollint 规则 18–24 的存量冻结名单（R38 审计，`docs/739`；机制照 `reports_root_baseline`）。

**口径 = 按文件计数的「只减不增」**，不是逐行白名单：
  · 行号会随无关编辑漂移，逐行名单一漂就误报「新增」；计数口径容忍代码移动，
    只拦「同一文件里这类写法又变多了」；
  · 值 = 该文件**允许保留**的存量条数。实际 > 允许 ⇒ 红（新增）；实际 < 允许 ⇒
    打一行「可下调」提示，顺手改小，别让名单长期虚高。

**为什么 dead_fallback 的 26 处不直接改掉**：`.get(k, {}).get(x)` 链只有在
「键值确实可能是 None」时才崩，而 AST 里没有类型信息——已确认会崩的两处
（R38-F72：CDP 的 `ev()` 页面未就绪返回 None）已修（variant_redesign_check /
parts_tab_check 不在名单里）。其余按「潜伏」冻结：触碰对应文件时顺手改成
`.get(k) or {}`，然后从本表下调。

其余五条规则的存量已清零 ⇒ 不在本表出现 = 纯回归闸门。
"""
from __future__ import annotations

STOCK = {
    # 规则 19b：`.get(k, {}).get(x)`（值为 None 时 AttributeError）
    "dead-fallback": {
        "cdp_harness.py": 1,
        "flowcheck.py": 1,
        "home_shot.py": 1,
        "manifest.py": 1,
        "status_scan.py": 1,
        "test_deliver_rc.py": 5,
        "v3d_check.py": 4,
        "vmode_check.py": 12,
    },
    # 规则 24（R43-F5）：`except Exception/BaseException`（或裸 except）后仅 pass/continue 的
    # 静默吞未知异常。存量按文件计数冻结（2026-12-05 普查：32 文件 / 51 处）。
    # 只减不增：修好一处就从本表下调，同一文件变多即红。
    # 规则 25（P2，docs/773 轴 2 / `1014`）：代码字面量里写死资产名/服装名。
    # 存量 26 文件 / 77 处（2026-12-05 初测）。**不是「都该改掉」**：这张表本身就是待搬的
    # 「资产例外表」（某件的源 blend 名、Rig 前缀、旧件落点）——把它们搬进 asset.json 时
    # 逐件下调；新脚本一进来就写死人名，直接红。
    "hardcoded-asset-name": {
        "batch_shots_backfill.py": 16,
        "tripo_anim_apply.py": 11,
        "tripo_move_to_sym.py": 6,
        "joints_symcheck.py": 5,
        "vtabs_config_check.py": 5,
        "asset_facing_sheets.py": 4,
        "inspect_koharu.py": 3,
        "outfit_scope.py": 3,
        "dimension_check.py": 2,
        "graft_summary.py": 2,
        "hy31_bind_lab.py": 2,
        "run.py": 2,
        "toollint.py": 2,
        "uv_hot_check.py": 2,
        "fix_joints_sym.py": 1,
        "layout_scan.py": 1,
        "obj_facing.py": 1,
        "parts_tab_check.py": 1,
        "render_registry_check.py": 1,
        "tab_insights_check.py": 1,
        "v3d_check.py": 1,
        "variant_redesign_check.py": 1,
        "variant_selection_check.py": 1,
        "viewer_a11y_check.py": 1,
        "viewer_contract_check.py": 1,
        "vmode_check.py": 1,
    },
    "silent-broad-except": {
        "add_island_bones.py": 1,
        "bootstrap_assets.py": 1,
        "cdp_harness.py": 1,
        "docdup.py": 1,
        "docgen.py": 1,
        "file_dedup.py": 1,
        "flowcheck.py": 1,
        "gen_into_outfit.py": 1,
        "genintake.py": 1,
        "home_shot.py": 1,
        "hot_sidecar_backfill.py": 1,
        "intake_watch.py": 1,
        "layout_audit.py": 1,
        "long_shell_chain.py": 1,
        "normalize_views.py": 1,
        "ref_audit.py": 1,
        "ref_overlay.py": 1,
        "rename_ref_slots.py": 1,
        "repo_hygiene.py": 1,
        "rigcheck_util.py": 1,
        "run.py": 1,
        "smart_fingers.py": 1,
        "status_scan.py": 6,
        "test_archived_refs.py": 1,
        "test_binding_root.py": 1,
        "test_layout_audit.py": 1,
        "toollint.py": 1,
        "turntable_render.py": 1,
        "uv_conncomp_probe.py": 1,
        "uvmap_backfill.py": 1,
        "variant_select.py": 1,
        "viewer_serve.py": 15,
    },
}
