# tools/part 组标准

`tools/part/` 是分件族的工具层子组，统一收口拆件分类、区域/角色/权限、清单与映射、Blender 分件检查及分件 CLI 命令适配；根级 `part/` 已整体并入本组，禁止再建同名顶层组。

## 边界与命名
- `part_commands.py` 只做 `run.py` 命名空间到各 `part_*` 脚本参数表的薄适配；判据落在具体 `part_*` 脚本。
- 脚本按 `tools/part` 深度做仓库根三层 `dirname` / `parents[3]` 引导；同组互引保持 `tools.part.*` 或同目录导入，外部调用统一走 `tools.part`。
- 新增脚本需同步 `rigcheck_tools.py` / `infrastructure/registry/ledger_appended.py` 台账与 `TOOL_CATALOG.txt`；配置真源为 `configs/part_ontology.json`。

## 入口与回归
- 常用入口：`python3 run.py partblender ...` 等 CLI 适配子命令，以及 `tools/part/part_*.py` 的 `--help` 入口。
- 必跑测试：`python3 -m unittest tests.test_part_map tests.test_part_split tests.test_part_merge tests.test_part_features_semantics tests.test_part_manifest tests.test_part_classify tests.test_part_roles`（`test_part_roles` 的文档同步闸需要主仓 references/part-roles.md）。
- 修改路径/导入后另跑 `python3 tests/test_family_ownership.py`、`python3 tests/test_path_portability.py` 与 `tests.test_architecture_census`。
