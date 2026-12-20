# bind/ 绑定流程与门禁族标准

## 定位
`bind/` 是绑定链路的编排与审核层：`bind_flow.py` 串联预绑定/绑定步骤，`bind_check.py`、`bind_gate.py`、`bind_audit.py`、`bind_contract.py`、`bind_prebind_check.py` 构成规则入口；`bind_weight_candidate.py` / `bind_weight_select.py` / `bind_weight_repair.py` 负责权重候选选择修复。函数级拆分计划与停止条件见同目录 `REFACTOR_PLAN.md`。

## 边界
- 绑定流只编排与判定，不复制骨骼/网格底层算法；几何、权重、网格检测调用 `core/` 与 `tools/` 共享实现。
- 新增绑定门禁必须接入 `bind_gate.py` 链路或测试，不能作为孤立规则脚本；流参数集中在 `bind_flow_args.py`。
- 绑定输出必须可回溯到候选/修复记录，禁止静默兜底。

## 验证
```bash
python3 -m pytest -q tests/test_bind_flow.py tests/test_bind_gate.py tests/test_bind_contract.py tests/test_bind_audit.py
python3 infrastructure/inventory/architecture_census.py check
```
