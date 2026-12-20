# head/ 头部锚点与头型处理族标准

## 定位
`head/` 处理头部锚点搜索/对齐/校正、头型比例与分片、头发贴合与头部回收/合成。共享核心为 `head_anchor_core.py`，辅助包括 `head_ratio.py`、`head_split.py`、`head_hair_fit.py`。

## 边界
- 头部锚点算法只在 `head_anchor_core.py` 维护，探针/应用脚本复用该实现，不各自复制锚点公式。
- 头部分片与头发几何的共享契约遵守 `parts/` 与 `hair/` 的边界；头部族只负责头部视角的对齐与分片。
- 新增头型/锚点规则需要对应 `tests/test_head_*.py` 回归，由测试接线。

## 验证
```bash
python3 -m pytest -q tests/test_head_anchor_core.py tests/test_head_anchor_hostile.py tests/test_head_ratio.py tests/test_head_hair_shape.py
python3 infrastructure/inventory/architecture_census.py check
```
