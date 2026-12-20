# papers/ 研究探针与证据目录标准

## 定位
`papers/` 存放研究性探针脚本、实验证据快照（JSON/MD）与参考论文 HTML。它是**辅助组**，用于回答“某个权重/绑定假设是否成立”，不属于产品工具链。

## 边界
- 每个 `*.py` 是一次性/可复现研究探针，独立运行，**禁止被产品代码 import**；生产化能力应提炼到 `core/`、`parts/` 或 `tools/` 并另配测试。
- 探针结论落盘到同目录的 JSON/MD 证据文件；引用外部论文 HTML 保持原样快照，不改写为依赖。
- 新增研究前先检索已有探针与证据，避免重复脚本；不再维护的探针在文件头注明结论/替代者。
- 本目录无统一 runner；按单个探针文件直接运行并核对输出。

## 验证
```bash
python3 -m py_compile papers/*.py
python3 infrastructure/inventory/architecture_census.py check
```
