# parts/ 部位语义共享库标准

## 定位
`parts/` 提供人体/服装部位语义的统一表示与规则（`arm`、`base`、`contract`、`core`、`hair`、`headneck`、`leg`、`reframe`、`skirt`、`torso`）。它被 `skirt/`、`tools/rig/`、`tools/weight/` 等领域代码复用，**不是**独立 CLI 或 `TOOLS` 分发目录。

## 边界
- 归入 `domain` 依赖组：只允许依赖 `core`（及包内模块），禁止反向 import `tools`/`infrastructure`。
- 部位名、部位集合与语义契约集中在 `contract.py`/`core.py`；新增部位先改契约再让调用方接入。
- 不把一次性探针、资产特例或 CLI 参数解析放进本包；探针放 `diagnostics/probes/` 或 `papers/`。
- 变更必须通过部位相关测试（`tests/test_part_*.py` 中导入 `parts` 或用例覆盖该语义者）。

## 验证
```bash
python3 -m unittest discover -s tests -p 'test_part_*.py'
python3 infrastructure/inventory/architecture_census.py check
```
