# workflows/binding/ 绑定工作流编排标准

## 定位
`workflows/binding/` 是绑定工作流的编排与试验入口：`bindchain.py`、`attach_mat.py`、`arp_headless_patch.py`、`arp_trial.py`、`bbone_strip_test.py`、`boundary_step.py`、`graft_summary.py`、`heat_dump.py`、`heat_figs.py`、`heat_legend.py`。

## 边界
- 工作流层只负责串联步骤、准备输入与导出结果，不实现核心绑定/权重算法；判定与求解调用 `bind/`、`tools/`、`core/`。
- 外部管线兼容补丁（如 ARP）必须隔离在本目录，不得向核心库扩散环境假设。
- 工作流新增步骤需可重复运行且带测试或现有绑定工作流测试覆盖；不改变 `bind_gate` 的判定口径。

## 验证
```bash
python3 -m pytest -q tests/test_binding_root.py tests/test_cross_family_import.py tests/test_part_binding.py
python3 infrastructure/inventory/architecture_census.py check
```
