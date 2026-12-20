# 路径架构修改标准（Path Architecture Standard）

> 可执行闸门：`python3 infrastructure/inventory/path_architecture.py check`
>
> 测绘：`python3 infrastructure/inventory/path_architecture.py map`
>
> 体检：`python3 infrastructure/inventory/path_architecture.py audit --md reports/architecture/path_audit.md`

## 目标

仓库的路径根解析统一由 `paths_hash.Roots` / `get_roots()` 负责；业务脚本消费路径 API，而不是重新猜目录布局、重新拼根路径或各自读根环境变量。违反项用可冻结、可减少的基线做增量治理。

## 必须遵守的规则

1. **根解析单源**
   - 物理根只允许在 `paths_hash.py` 内探测；根环境变量（`RIGCHECK_TOOL_ROOT`、`RIGCHECK_MAIN_ROOT`、`RIGCHECK_REPORTS_ROOT`、`RIGCHECK_DIST`、`RIGCHECK_BINDING`、`RIGCHECK_ASSETS`、历史别名 `RIGCHECK_ASSET_ROOT`）只允许解析层读取。
   - 主仓根用 `REPO_ROOT`（或 `get_roots().main_root` / `main_repo_root()`），工具仓根用 `TOOL_REPO_ROOT`（或 `get_roots().tool_root`）；业务模块不得再写 `ROOT = HERE.parent` 假定标准嵌套布局，否则在独立 worktree / 同级布局下会指错仓。
   - 业务代码需要根路径时，使用 `paths_hash.get_roots()` / `Roots` 字段，或 `reports_root()` / `dist_path()` / `asset_path()` / `ledger_path()` / `default_asset_root()` / `report_candidates()` 等兼容入口。
   - 禁止在 `paths_hash.py`、`paths.py` 之外新增读取上述根环境变量的代码。

2. **禁止新增原始根拼接**
   - 不允许在业务代码里用 `root / "_rigcheck" / "reports"`、`os.path.join(root, "rigcheck-assets")`、`f"_rigcheck/reports/{x}"`、`"_rigcheck/" + rel`、`Path(root, "rigcheck-dist")` 等方式重新表达仓库布局。
   - 需要逻辑路径到物理路径时走 `get_roots(...).resolve(logical_rel)`；需要报告路径时走 `reports_root()/report_candidates()`；需要资产/分发根时走 `Roots.assets_root` / `dist_root`（或兼容包装）。
   - 允许实现层（`paths_hash.py`、`paths.py`）保留布局实现；其余模块的存量原始拼接由基线冻结，只减不增。

3. **禁止新增重复布局字面量**
   - 同一布局路径字面量（如 `_rigcheck/reports/`、`rigcheck-assets/`、`reports/visual_proof/`）不得在多个业务模块里各自硬编码；应收敛到 `paths.py` / `paths_hash.py` 的常量或路径 API。
   - 规范常量单一来源在 `paths_hash.py`：`REPORTS_DIRNAME`、`ASSETS_DIRNAME` / `DIST_DIRNAME` / `BINDING_DIRNAME`、同值别名 `VOLUME_ASSETS` / `VOLUME_DIST` / `VOLUME_BINDING` / `VOLUME_OPEN`、`MAIN_REPO_NAME`、`LOGICAL_TOOL_PREFIX` / `LOGICAL_TOOL_PREFIX_SLASH`、`LOGICAL_REPORTS_PREFIX` / `LOGICAL_REPORTS_PREFIX_SLASH`、`LEGACY_VISUAL_PROOF_REL`、`REPORTS_SHOTS_REL`、`SHOTS_SPEC_REL`；`rigcheck_util` 同步 re-export，业务脚本一律 import 常量。
   - `audit` 会列出跨文件重复字面量与重复拼接签名；当前基线已清零，任何新增命中都会让 `check` 失败。

4. **修改流程（每次改路径代码都执行）**
   1. 先跑 `map` 更新依赖图，确认改动会影响的模块/路径 API/环境变量边；
   2. 跑 `audit` 看是否新增重复字面量、原始拼接或直读根环境变量；
   3. 改代码，优先复用现有 `Roots`/`paths_hash`/`paths` API；
   4. 跑 `check`，要求 rc=0；有新增违规先改代码，不要把新增项塞进基线；
   5. 跑相关测试（至少 `python3 tests/test_path_architecture.py` 与既有路径测试）。

5. **基线纪律**
   - 基线文件：`infrastructure/inventory/path_architecture_baseline.json`，键为 `文件::规则::签名` 的计数，不含行号，行漂移不会误报。
   - 基线只允许随债务清理变小；不允许用 `baseline --force` 吞掉新增违规。确需重新冻结（例如规则升级后的受控迁移），必须在提交说明里写明原因与审核结论。
   - 豁免文件仅限解析层 `paths_hash.py` 与路径门面 `paths.py`；测试/夹具由 `SKIP_DIRS` 排除。扫描范围是「`registry.script_paths` 已收编脚本 ∪ 其余非跳过目录的盘上 `.py`」，未收编脚本不构成盲区。

## 依赖方向基线冲突（不是路径扫描快照）

`dependency_direction_baseline.json` 是每个源文件获准的存量违规额度。遇到冲突，在独立工作树中先解决并暂存两侧源码与 `architecture.json` 的冲突，**不要先暂存基线**；扫描与写入期间不要并行改同一工作树：

```bash
python tests/test_dep_direction.py --resolve-baseline
python tests/test_dep_direction.py --resolve-baseline --write
git diff -- dependency_direction_baseline.json
git add dependency_direction_baseline.json
python tests/test_dep_direction.py
```

- 默认只预览；显式写入也不暂存。读取 Git 三份原始基线，对同路径采用最严额度，再扫合成源码；任一侧新增、上调、缺少快照或源码超限时停止。改名继承额度及规则放宽需单独评审，不猜测或全量重冻。
- 没有进行中的 Git 合并或变基、只想下调时用 `--prune-baseline`，审查后加 `--write`；工作树基线不得高于当前 HEAD。全量重冻 `--write-baseline` 只用于明确批准的治理变更，合并或变基未结束时拒绝全量重冻。
- 这里防止的是**每路径额度**上调，不是依赖边身份检查。不改变 CI 的依赖规则，也不自动审批准入。

## 阶段输出物

- 架构测绘：`reports/architecture/path_dependencies.json`（模块导入、路径 API、根环境变量、原始拼接、布局字面量、依赖边）
- 架构体检：`reports/architecture/path_audit.json` + `path_audit.md`（重复路径字面量、重复拼接签名、原始拼接站点优先级、绕过解析层的根环境变量）
- 架构治理：本文件 + `path_architecture_baseline.json` + `path_architecture.py check` + `tests/test_path_architecture.py`