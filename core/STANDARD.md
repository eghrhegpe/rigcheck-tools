# core/ 共享基础库标准

## 定位
`core/` 是跨层复用的基础能力库，供 `infrastructure`、`domain`、`tools`、`diagnostics`、`workflows` import。它**不是** `TOOLS` 脚本分发目录，不进入 `registry.script_paths()` / 工具台账。

## 边界
- 依赖方向：`core` 只允许依赖标准库（`architecture.json` 的 `imports.rules.core.allow=[]`），禁止 import 其他顶层包。
- 不新增 CLI/入口脚本：需要独立运行的能力放到 `tools/` 或 `diagnostics/`，`core/` 只保留可复用函数、数据结构与纯逻辑。
- 路径必须经 `paths_hash` 等唯一来源解析，不写死本机绝对路径。
- `core/` 的模块变更必须同步覆盖直接依赖它的测试；不通过 `TOOLS` 台账接线。
- 子领域共享口径：`core/arm/`（手臂纯规则/度量，拆分规范见 `core/arm/STANDARD.md`）；`core/parts/`（部位语义）。

## 验证
```bash
python3 -m unittest tests.test_core_shared_structure tests.test_core_shared_contract
python3 -m unittest discover -s tests -p 'test_core*.py'
python3 infrastructure/inventory/architecture_census.py check
```
