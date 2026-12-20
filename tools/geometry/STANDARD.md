# tools/geometry/ 几何测量、朝向与自交工具族标准

## 定位
`tools/geometry/` 提供跨资产几何工具：朝向/法线审计、自交与多部件审计、岛选择/显示、网格差异、显著性与拓扑流程、长链/肢体几何。规则入口为 `multipart_audit.py`、`normals_audit.py`、`orient_audit.py`。

## 边界
- 几何算法原语优先复用 `core/`（如 `geom.py`、`mesh_topology.py`）；本族只做工具封装、比较与审计，不复制核心几何公式。
- 新增几何门禁必须进入 `TOOLS` 台账/测试；工具输出保持可比较（obj_diff / verdict 字段稳定）。
- 不在本族放入绑定/动画/裙装专项逻辑；跨族只通过共享接口调用。

## 验证
```bash
python3 -m pytest -q tests/test_family_ownership.py tests/test_core_shared_primitives.py tests/test_diff_metric_rev.py
python3 infrastructure/inventory/architecture_census.py check
```
