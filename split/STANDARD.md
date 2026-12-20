# split/ 分片、图集与分派门禁族标准

## 定位
`split/` 处理网格/绑定的分片契约、分片门禁、分派、图集与分片风险、头身分离及镜头树。规则入口为 `split_contract.py`、`split_audit.py`、`split_gate.py`；辅助包括 `split_dispatch.py`、`split_piece_split.py`、`split_atlas.py`。

## 边界
- 分片契约与零件切分语义集中在 `split_contract.py` / `split_piece_split.py`；不同流水线复用同一契约，不在调用方内联分片规则。
- 分派只根据契约选择实现，不隐式改变产物结构；分片风险判断必须可复现。
- 新增分片规则必须接入 `split_gate.py` 或 `tests/test_*split*.py`，并保持与 `split_dispatch.py` 的调用约定。

## 验证
```bash
python3 -m pytest -q tests/test_deliver_split_gate.py tests/test_part_split.py tests/test_split_dispatch.py
python3 infrastructure/inventory/architecture_census.py check
```
