# 族目录包（2026-12-12 分层）：bind_* 移入，命名自证由 registry.family_dirs 校验。
"""bind/ — 绑定工具链职责地图（2026-12-19 作用域口径收敛）。

- bind_scope          兼容转发 → core.bind_scope（唯一实现；统一「骨架 × 网格 × 辅助件」作用域选择，纯逻辑，无 bpy）
- bind_lab            受控绑定实验共享层（导入/归一/heat/权重迁移/覆盖与 gate，bpy）
- bind_check          交付体检：mesh ↔ armature 真实绑定关系（JSON records）
- bind_prebind_check  绑前骨架闸门 CLI（只读骨架，OK/WARN/FAIL）
- bind_prebind_selftest 绑前闸门自测（合成骨架，CI bpy-bind 跑）
- bind_response_probe 绑定召回体检：ANCHOR / OWNER_OFF / RIGID / CLASS_HINT
- bind_src_vs_bind    未绑定源 vs 绑定件的外轮廓差异（形状统计）
- bind_cov            绑定覆盖风险闸：逐件未加权/瘦弱骨，PASS / BIND_RISK
- bind_audit          绑定体检判词：权重和、串扰、拉伸、头发、leak、未绑定件
- bind_gate           机器闸门 G1–G10（含 G6/G6t 形变探针与报告图）
- bind_contract       形变契约：权重预测 vs 实际形变 + 控制骨覆盖矩阵
- bind_flow           全链编排：拆件→契约→重建→audit/gate→自愈/回滚→views→manifest
- bind_flow_args      bind_flow 的纯参数拼装（默认带截图、views argv，无 bpy）
- bind_flow_support   编排阶段生命周期纯逻辑（报告、sha、自愈验收/版本化）
- bind_defrig_build   绑定链的 DEF-only 手臂骨架重建（--defrig 段）
- bind_clav_yoke      绑定链的肩轭修骨/分权重（--clav 段）
- bind_views          视觉联审：姿态矩阵、热力/xray、汇总表与 index
- bind_priority       对象优先级 S0/P0–P4 与件级违规判词
- bind_sweep          候选件批量过同一骨架/heat 的分布扫描
- bind_ctrl           受控绑定 CLI：同骨架同算法只换网格，输出 coverage/gate
- bind_pair_scan      多对候选件批量绑定 + 覆盖 + 形变读数
- bind_repose         Tripo 重摆姿态 → T 姿静态件 + 裸 DEF 骨架重绑链
"""
