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
    # 规则 18：`raise SystemExit("msg")` / `sys.exit("msg")` ⇒ 退出码 1，而 run.py 只拦 rc≥2
    # ⇒ 校验失败被当成正常（deliver 假绿）。
    # 2026-12-19：分层后脚本都搬进了族目录，而规则 18 当时只扫根级 → 规则恒真空转，
    # 下面这 12 处存量一直没人看见。规则按台账清单修好后，现状按「文件计数」冻结（只减不增）：
    # 谁改到这些文件，顺手把 raise SystemExit("msg") 改成 rc=2（消息仍走 stderr），
    # 然后把本表对应数字下调。
    "exit-code": {
        "anim/anim_clip_suite.py": 2,
        "anim/anim_matrix.py": 2,
        "chain/chain_bones.py": 2,
        "skirt/skirt_blend_actions.py": 1,
        "skirt/skirt_bridge_edges.py": 1,
        "skirt/skirt_leg_timing.py": 1,
        "skirt/skirt_merge_best.py": 1,
        "skirt/skirt_reachability.py": 1,
        "skirt/skirt_reachability_audit.py": 1,
    },
    # 规则 19b：`.get(k, {}).get(x)`（值为 None 时 AttributeError）
    "dead-fallback": {
        'anim/anim_clip_suite.py': 2,
        'anim/anim_ik_gait.py': 1,
        'hair/hair_pen_shot.py': 1,
        'part/part_binding.py': 1,
        'part/part_classify.py': 1,
        'part/part_region.py': 2,
        'part/part_review.py': 2,
        'skirt/skirt_abduction_diag.py': 1,
        'skirt/skirt_anatomical_side.py': 2,
        'skirt/skirt_calib_audit.py': 5,
        'skirt/skirt_calib_matrix.py': 8,
        'skirt/skirt_mesh_proxy_eval.py': 1,
        'skirt/skirt_proxy_remeasure.py': 1,
        'skirt/skirt_side_fix.py': 2,
        'weight/weight_rebind.py': 1,
    },
    # 规则 24（R43-F5）：`except Exception/BaseException`（或裸 except）后仅 pass/continue 的
    # 静默吞未知异常。存量按文件计数冻结（2026-12-05 普查：32 文件 / 51 处）。
    # 只减不增：修好一处就从本表下调，同一文件变多即红。
    "silent-broad-except": {
        'anim/anim_action_eval.py': 6,
        'anim/anim_playback_fixture.py': 1,
        'bind/bind_priority.py': 1,
        'chain/chain_prune.py': 1,
        'infrastructure/docs/docgen.py': 1,
        'infrastructure/registry/status_scan.py': 3,
        'ref/ref_overlay.py': 1,
        'rig/rig_add_island_bones.py': 1,
        'rig/rig_smart_fingers.py': 1,
        'run.py': 1,
        'shot/shot_hot_sidecar_backfill.py': 1,
        'skirt/skirt_fix_fold.py': 1,
        'skirt/skirt_pen_fix.py': 1,
        'skirt/skirt_pen_fix2.py': 1,
        'skirt/skirt_texshot.py': 1,
        'tools/asset/genintake.py': 1,
        'tools/asset/intake_watch.py': 1,
        'tools/gate/anim_defect_sweep.py': 1,
        'tools/gate/anim_regression.py': 1,
        'tools/gate/layout_audit.py': 1,
        'tools/geometry/long_shell_chain.py': 1,
        'tools/uv/uvmap_backfill.py': 1,
        'tools/viewer/cdp_harness.py': 1,
        'tools/viewer/home_shot.py': 1,
        'tools/viewer/turntable_render.py': 1,
        'uv/uv_conncomp_probe.py': 1,
        'uv/uv_legalize.py': 1,
        'uv/uv_semantic_direction.py': 1,
        'variant/variant_select.py': 1,
        'viewer/viewer_serve.py': 10,
        'weight/weight_shell_envelope.py': 1,
    },
    # 规则 25（2026-12-09，R44）：判词横幅首字面量不在台账 digest 里 —— `run.py` 的 keep
    # 摘要只放行 DIGEST 关键词，这些行打出来也看不到（实测 `AUTOSEC` 白查半小时）。
    # 存量按文件计数冻结，只减不增：改文件时顺手把可见行统一成 `GATE ` 前缀并下调。
    "banner-visible": {
        # 2026-12-11：51 条全部登记进 rigcheck_tools.TOOLS[*].digest（横幅重新可见），
        # 冻结名单清零。以后新增横幅前缀必须先进 digest，否则本条会以「新增」报红。
    },
}
