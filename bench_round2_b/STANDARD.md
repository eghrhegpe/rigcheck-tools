# bench_round2_b/ 基准实验目录标准

## 定位
`bench_round2_b/` 是 round2_b 梯度/配对基准的实验编排目录：构造配对表、梯度预处理/烘焙/抽稀/分析、Pareto 与表格输出。它是**辅助组**，不进入产品 `TOOLS` 台账。

## 边界
- 入口脚本：`run_pair_bake.py`、`run_supplement.py`；其余为共用实验步骤模块（`common.py` 等）。
- 不得被产品层或规范工具 import；只能被自有测试或实验命令调用。
- 新增实验步骤应放入本目录并保持 `common.py` 的输入输出约定；不要把临时结果写回源码目录。
- 本目录自带选择器单测：`bench_round2_b/tests/test_selectors.py`。

## 验证
```bash
python3 -m unittest discover -s bench_round2_b/tests -p 'test_*.py'
python3 infrastructure/inventory/architecture_census.py check
```
