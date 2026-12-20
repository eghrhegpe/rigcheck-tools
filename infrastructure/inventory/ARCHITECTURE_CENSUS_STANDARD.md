# 仓库分组架构测绘、体检与治理标准

> 与 `PATH_ARCHITECTURE_STANDARD.md` 互补：路径标准管「根怎么解析」，依赖方向契约管「谁能 import 谁」；
> 本标准管「每个组的归属、规则层是否存在、规则是否真正接在运行入口上」。

## 三阶段命令

```bash
# 1. 架构测绘：生成各组文件清单、规则层、运行入口、接线定位
python3 infrastructure/inventory/architecture_census.py map \
  --out reports/architecture/group_architecture_map.json \
  --md reports/architecture/group_architecture_map.md

# 2. 架构体检：缺规则层、规则未接线、同名组分裂、非规范组、大组无标准
python3 infrastructure/inventory/architecture_census.py audit \
  --out reports/architecture/group_architecture_audit.json \
  --md reports/architecture/group_architecture_audit.md

# 3. 架构治理：增量检查（存量冻结，新债 rc=1）
python3 infrastructure/inventory/architecture_census.py check
python3 -m unittest tests.test_architecture_census
```

## 组口径

- **分层组**：`architecture.json` 的 `layers` 声明的顶层目录；其一级子目录为 `layer/subdir` 组。
- **共享库组**：`architecture.json` 的 `libraries` 显式声明的顶层包（`core`、`parts`、`b1probe`、`probe`）。它们是供规范脚本 import 的库，不进入 `TOOLS` 台账，也不按“非规范脚本组”计债；仍必须有规则层和标准文档。
- **辅助组**：`architecture.json` 的 `auxiliary` 显式声明的非产品主链目录（基准、研究、运维、钩子、playground 等）。只允许存量目录显式登记，仍必须有规则层；不得被产品层新的硬依赖绑定。
- **族组**：未进入 `layers`/`libraries`/`auxiliary` 的顶层包/目录。它们默认按“非规范脚本组”计债。
- **根级组**：`(root)`。根级组的标准文档只认仓根显式的 `ROOT_STANDARD.md`/`ROOT_ARCHITECTURE.md`，不用普通 README 充数。
- 测试、归档、报告、离线剪枝件不进入组文件集。
- 规范脚本以 `registry.script_paths()` 为准；同组中出现非规范脚本会在测绘中显形。

## 可执行修改标准

1. **新组先声明归属**：新增顶层包或分层子目录时，必须同步 `architecture.json` 的 `layers`/`subdirs`，
   且必须有规范脚本口径（不允许新增整组落在 `registry.script_paths()` 之外）。存量非规范组已入基线。
2. **新组必须有规则层**：每个有脚本的组至少具备以下之一：
   - `tests/test_*.py` 中能匹配组名或真实 import 到该组模块的测试；
   - 组内匹配 `gate/check/lint/audit/census/contract/policy/validate/verify/guard` 的规则脚本，且**有运行接线**（被 hooks、`toollint.py`、`run.py`、`testrun.py`、`smoke_start.py` 或测试引用）；
   - 该组专属 baseline；
   - `rule_contract.RULES` 中依赖该组的全局规则；
   - 或一个明确的组标准文档（同时仍需可执行规则）。
3. **规则脚本必须接线**：新增规则脚本必须被 hooks/toollint/run.py/CI 入口或测试引用，或被 `rigcheck_tools.TOOLS` 收编（`run.py raw` 可分发），或被其他规范脚本真实 `import`；仅注释/字符串提及不算接线。否则不要按规则脚本命名。
4. **大组必须有标准**：≥10 个文件的组必须有一份 `STANDARD/README/CONTRACT/ARCHITECTURE` 文档。
5. **禁止新增同名组分裂**：同一职能 token 不得同时出现在顶层族和 `tools/<name>`（如 `uv` 与 `tools/uv`）。
   存量分裂冻结，迁移时只允许减少。
6. **分层根目录只放包骨架**：不得在 `layer/` 根新增业务脚本，应放入声明过的子目录；存量已冻结。
7. **声明子目录不为空**：`architecture.json` 声明的 `subdirs` 必须有脚本；删除目录时同步删声明。
8. **库组/辅助组显式声明**：`libraries`、`auxiliary` 的每一项必须是带非空 `purpose` 的对象且目录存在；新增顶层目录不得直接挂入这两类来规避规范脚本口径，先证明其为共享库或非产品辅助组。

## 基线纪律

- 基线：`infrastructure/inventory/architecture_census_baseline.json`。
- `check` 只允许比基线**少**，任何新增缺失/未接线/分裂/非规范组/大组无标准/分层根脚本都会导致 rc=1。
- 确需刷新基线必须有明确理由并走 `--force`；常规改动只修代码，不放宽基线。
- `tests/test_architecture_census.py` 同时做临时仓单测与活仓基线回归，确保规则可执行而不是纸面约定。
