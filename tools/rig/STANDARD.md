# tools/rig 组标准

`tools/rig/` 是骨架族的工具层子组，统一收口骨架构建/修复、关节与肢体定位、绑定语义、骨架检查与导出前审计脚本；根级 `rig/` 已整体并入本组，禁止再建同名顶层组。

## 边界与命名
- 通用纯数学与家族判定下沉 `core/`（如 `core.rig_families`）；`tools/rig/rig_families.py` 仅保留旧路径兼容转发。
- 脚本按 `tools/rig` 深度做仓库根三层 `dirname` / `parents[3]` 引导；同组互引使用同目录或 `tools.rig.*`，外部调用统一 `tools.rig.*`。
- 入口登记保持与 `rigcheck_tools.py`、`infrastructure/registry/ledger_appended.py`、`TOOL_CATALOG.txt` 同步；`rig/` 旧路径不再新增。

## 入口与回归
- 常用入口：`python3 run.py rig ...` / `tools/rig/rig_*.py --help`（骨架构建、健康检查、腿部台账、自动修复等）。
- 必跑测试：`python3 -m unittest tests.test_rig_families tests.test_rig_task tests.test_rig_health tests.test_rig_auto_repair tests.test_rig_leg_repair tests.test_leg_ledger tests.test_geo_rig tests.test_foot_rigid tests.test_bind_gate tests.test_bind_weight_layers`。
- 修改路径引导后另跑 `python3 tests/test_family_ownership.py`、`python3 tests/test_path_portability.py` 与 `tests.test_architecture_census`。
