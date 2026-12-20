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
- 禁止在运行时用 `os.path.dirname(...__file__...)` / `Path(__file__).parents[N]` / `.parent.parent` 现场推工具仓根或主仓根（包括配置默认值、参数默认值、临时文件路径）。只允许在模块顶部为 `sys.path` 插入做 bootstrap-only 推导；推导出的变量一旦被业务语句读取，`audit` 会报 `manual-root-derivation`。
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
   2. 跑 `audit` 看是否新增重复字面量、原始拼接、直读根环境变量或 `manual-root-derivation`（手工从 `__file__`/脚本目录向上推根）；
   3. 改代码，优先复用现有 `Roots`/`paths_hash`/`paths` API；
   4. 跑 `check`，要求 rc=0；有新增违规先改代码，不要把新增项塞进基线；
   5. 跑相关测试（快测 `python3 tests/test_path_architecture.py`，真仓验收 `python3 tests/test_path_architecture_live.py`）。

5. **基线纪律**
   - 基线文件：`infrastructure/inventory/path_architecture_baseline.json`，键为 `文件::规则::签名` 的计数，不含行号，行漂移不会误报。
   - 基线只允许随债务清理变小；不允许用 `baseline --force` 吞掉新增违规。确需重新冻结（例如规则升级后的受控迁移），必须在提交说明里写明原因与审核结论。
   - 豁免文件仅限解析层 `paths_hash.py` 与路径门面 `paths.py`；测试/夹具由 `SKIP_DIRS` 排除。扫描范围是「`registry.script_paths` 已收编脚本 ∪ 其余非跳过目录的盘上 `.py`」，未收编脚本不构成盲区。

## 合并冲突：按文件职责处理，不按扩展名处理

先用 `git diff --name-only --diff-filter=U` 查看冲突，确认两侧移动、修改和删除的意图。源码、规则和配置先解决并暂存；在独立工作树操作，同一工作树不要并行重生成。Git 没有冲突标记不等于语义安全，例如双方分别收紧不同阈值，合完仍可能出现 WARN 高于 FAIL。

| 文件职责 | 合并与验收 |
|---|---|
| 纯派生目录或索引（如 `TOOL_CATALOG.txt`） | 不逐行手拼。按已解决的源文件和分层配置从同一 Git 快照生成；生成后审阅、暂存，再跑对应检查。 |
| 半自动文档（如 `<!-- auto:... -->` 内的表格） | 手写规则、链接和结论人工合并。只重建有完整数据的自动块；不要在缺证据的运行环境里自动缩减。 |
| 结构化策略、阈值和豁免（`criteria/`、`*_baseline.json`） | 按规则键合并，检查单位、边界和默认值。已授予的额度只能收紧；新豁免、迁移、放宽必须单独审查，不能以全量重冻代替合并。 |
| 依赖声明、工具锁、跨仓版本 | 区分声明与锁。版本和摘要成对核验；同一轮复跑固定完整仓库版本组合，不把两次构建的回执拼在一起。 |
| 固定测试夹具、验收证据、二进制及 sidecar | 按资产、清单、摘要、预期成组处理；验对应编号和来源。两边证据都需要就各自保留，不拼接字节、不重造基准冒充原件。 |
| 可重算读数、日志、临时缓存 | 留在 CI artifact、报告仓或忽略目录。保留版本和复现命令，不把缓存当门禁输入或权威依据。 |

仅剩工具目录冲突（或只剩无关的文档冲突）时，在工具仓根执行：

```bash
python infrastructure/inventory/script_inventory.py --write-catalog
git diff -- TOOL_CATALOG.txt
git add TOOL_CATALOG.txt
python infrastructure/inventory/script_inventory.py --check-staged-catalog
```

目录命令不自动暂存。遇到未合并的源码路径或分层配置，它应拒绝写入；暂存检查以暂存区为准，提交检查以 HEAD 为准。不要用全局 Git 合并驱动覆盖规则、基线和证据。

半自动文档先合并正文和自动块标记，清除冲突标记，并暂存已解决的源文档。文档仓的归档索引可按需单独重建：

```bash
python _rigcheck/run.py table . --write --staged --only docs-index
git diff -- docs/_archive/INDEX.md
git add docs/_archive/INDEX.md
python _rigcheck/run.py table . --check --staged --only docs-index
```

`--only` 不顺带重写散文指针、资产事实值或其他自动块。暂存检查不用工作树判词缓存；全量门禁照常运行。不同块的数据源不一定都有暂存视图，不要把 `--staged` 当成已核验所有外仓证据。

UV 架构基线合并后用 `python infrastructure/lint/uv_arch_audit.py --check` 验证；缺失、重复或不合法的额度属于拒判（退出 2），合法基线上的超标仍是退出 1。Blender Linux 锁只保留一条经核验的版本与摘要记录，不用 `union` 保留两行，也不要拆开两侧的版本和摘要重配。

## 阶段输出物

- 架构测绘：`reports/architecture/path_dependencies.json`（模块导入、路径 API、根环境变量、原始拼接、布局字面量、手工根推导、依赖边）
- 架构体检：`reports/architecture/path_audit.json` + `path_audit.md`（重复路径字面量、重复拼接签名、原始拼接站点优先级、绕过解析层的根环境变量、手工根推导）
- 架构治理：本文件 + `path_architecture_baseline.json` + `path_architecture.py check` + 快测 `tests/test_path_architecture.py` + 真仓验收 `tests/test_path_architecture_live.py`（默认回归与 CI 执行）