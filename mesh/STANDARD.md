# mesh/ 网格拓扑与几何守卫族标准

## 定位
`mesh/` 集中网格拓扑/结构/健康度、法线与朝向、自相交/穿透、四边面/孤立岛/焊接重映射与网格守卫。规则入口为 `mesh_guard.py`、`mesh_shape_gate.py`、`mesh_topo_gate.py`、`mesh_verify_weld_mapping.py`。

## 边界
- 网格拓扑判定集中在本族共享模块（`mesh_topology.py`、`mesh_topo.py`、`mesh_struct.py`、`mesh_health.py`）；其他脚本复用，不复制拓扑算法。
- 网格族不拥有绑定/动画；跨族调用通过 `core/` 提供的网格 IO/度量原语。
- 任何网格修复/重映射必须可验证：结果需有对应 gate 或 `tests/test_mesh_*.py` 覆盖。

## 验证
```bash
python3 -m pytest -q tests/test_mesh_guard.py tests/test_mesh_scope.py tests/test_mesh_figure.py tests/test_core_shared_ops.py
python3 infrastructure/inventory/architecture_census.py check
```
