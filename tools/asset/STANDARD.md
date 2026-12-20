# tools/asset 组标准

`tools/asset/` 是资产族的工具层子组，统一收口资产包入口、校验、索引与台账描述脚本。

## 边界与命名
- 业务规则与跨模型契约放在 `asset_contract.py`；调用方从 `tools.asset` 导入，不再引用根级 `asset.*`。
- 所有新增脚本须在 `TOOL_CATALOG.txt` 与 `architecture.json` 声明范围内，不得回落到仓库根或新建同名 `asset/` 顶层包。
- 单体资源写入必须经由 `manifest`/`ledger_paths` 的路径口径，不在脚本里硬编码机器绝对路径。

## 入口与回归
- 资产入口、清单、索引与性能脚本由 `rigcheck_tools.py` / `infrastructure/registry/ledger_appended.py` 登记，运行前先 `python3 infrastructure/inventory/architecture_census.py check`。
- 必跑测试：`python3 -m unittest tests.test_asset_perf tests.test_family_ownership tests.test_architecture_census tests.test_dep_direction`。
- 修改 `asset_contract.py` 导入面后，另跑引用方 `tests/test_split_contract.py`（如仓中存在）及 `tests/test_cli_fuzz.py` 中的入口清单检查。
