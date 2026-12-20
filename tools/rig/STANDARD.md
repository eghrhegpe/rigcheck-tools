# tools/rig 组标准

`tools/rig/` 是骨架族的工具层子组，统一收口骨架构建/修复、关节与肢体定位、绑定语义、骨架检查与导出前审计脚本；根级 `rig/` 已整体并入本组，禁止再建同名顶层组。

## 边界与命名
- 通用纯数学与家族判定下沉 `core/`（如 `core.rig_families`）；`tools/rig/rig_families.py` 仅保留旧路径兼容转发。
- 脚本按 `tools/rig` 深度做仓库根三层 `dirname` / `parents[3]` 引导；同组互引使用同目录或 `tools.rig.*`，外部调用统一 `tools.rig.*`。
- 入口登记保持与 `rigcheck_tools.py`、`infrastructure/registry/ledger_appended.py`、`TOOL_CATALOG.txt` 同步；`rig/` 旧路径不再新增。

## 骨架生成入口分层（2026-12-21 收敛）
- **唯一公共建骨入口**：`python3 run.py skelbuild --in <网格> --out <blend> --builder rig_stub|rig_from_obj`；`cli_parser.py` 的 choices 是硬边界，只收这两枚。
  - `rig_stub`：无真值时的整副测量基线（biped 19 骨 / chain n；可 `--joints` 吃 `pmx_fit --emit-joints` 表，可自动权重，但仍是 stub、不宣称 humanoid 合规）。
  - `rig_from_obj`：无真值时的单件手臂链兜底（剖面定肩/腕，肘按比例注入）。
- **专用链（不塞进 `skelbuild`，保持各自输入契约）**：
  - 外部真值：`rig_joints_from_skeleton` → `rig_smart_joints` → `rig_smart_metarig`（ARP/Rigify 流程，`rig_smart_fingers` 可选）；`pmx_fit --emit-joints` → `rig_stub --joints`；`rig_from_joints`（通用 `bones` 表落 `DEF-*`）。
  - 比例冷启动：`rig_geo`（27 根 `DEF-*` 比例骨，供 `weight_rebind` 白名单；不写权重）。
  - 部位绑骨：`rig_parts2` + `core/parts`（旧 `rig_parts` 已废弃）。
  - 已有骨架上的补骨：`hand/hand_finger_bones`、`rig_add_toe_bones`、`rig_add_island_bones`、`rig_torso_axis`、`skirt/skirt_rig*`。
- **实验 / 历史留存（只看审计记录，不得作为入口推荐）**：
  - `rig_from_component` / `rig_from_shell` / `rig_from_uvisland`：手臂分件实验路线（`arm_lab.py` 专用）。
  - `rig_min_full`：v8 T 姿 13 组骨演示；`rig_build_tpose`：prebind 流程内部阶段。
  - `rig_build_lian`（DEPRECATED）、`rig_arm_build`（已停用）。
- **新增约束**：新增骨架生成器前先证明现有 builder / 专用链覆盖不了；通用建骨需求只能扩 `skelbuild` 的 builder 枚举并同步本节，禁止再起第三个平行入口名。合同测试：`tests/test_skeleton_builder_surface.py`。

## 入口与回归
- 常用入口：`python3 run.py rig ...` / `python3 run.py skelbuild ...` / `tools/rig/rig_*.py --help`（骨架构建、健康检查、腿部台账、自动修复等）。
- 必跑测试：`python3 -m unittest tests.test_rig_families tests.test_rig_task tests.test_rig_health tests.test_rig_auto_repair tests.test_rig_leg_repair tests.test_leg_ledger tests.test_geo_rig tests.test_foot_rigid tests.test_bind_gate tests.test_bind_weight_layers tests.test_skeleton_builder_surface`。
- 修改路径引导后另跑 `python3 tests/test_family_ownership.py`、`python3 tests/test_path_portability.py` 与 `tests.test_architecture_census`。
