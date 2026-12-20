# tools/weight 组标准

`tools/weight/` 是权重族的工具层子组，统一收口权重绑定/重绑、平滑/裁剪/修复、体检审计、跨件权重处理与权重导出报告脚本；根级 `weight/` 已整体并入本组，禁止再建同名顶层组。

## 边界与命名
- 纯判据下沉 `core/`（如 `core.weight`、`core.finger_weight_rules`、`core.mesh_scan`），工具层负责 bpy 采集、扫描与处置入口。
- 脚本按 `tools/weight` 深度做仓库根三层 `dirname` / `parents[3]` 引导；同组互引使用同目录或 `tools.weight.*`，跨域调用统一 `tools.weight.*`。
- 入口登记与 `rigcheck_tools.py`、`infrastructure/registry/ledger_appended.py`、`TOOL_CATALOG.txt` 同步；`weight/` 旧路径不再新增。

## 入口与回归
- 常用入口：`python3 run.py weight ...` / `tools/weight/weight_*.py --help`（rebind、smooth、audit、report、cross 等）。
- 必跑测试：`python3 -m unittest tests.test_weight_cross tests.test_weight_diff tests.test_weight_ops tests.test_weight_probe tests.test_weight_rebind tests.test_weight_report tests.test_weight_shell_envelope tests.test_weight_smooth tests.test_weight_util tests.test_blame_pick tests.test_dominant tests.test_joint_warp tests.test_repair_router tests.test_tear_pred tests.test_edge_weights_action`。
- 修改路径引导后另跑 `python3 tests/test_family_ownership.py`、`python3 tests/test_path_portability.py` 与 `tests.test_architecture_census`。
