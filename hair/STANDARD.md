# hair/ 头发几何与物理权重族标准

## 定位
`hair/` 负责头发几何切分/焊接、属性与权重场、绑定/跟随、弹簧与风场测试、交叉/穿透检查及镜头验证。核心辅助包括 `hair_arc.py`、`hair_attr.py`、`hair_weight_field.py`、`hair_spring.py`、`hair_weld.py`。

## 边界
- 头发族拥有头发专属几何与物理参数；通用网格/权重算法放 `core/`，部位语义放 `parts/`。
- 新增测试或验证步必须复用 `hair_*` 共享辅助，不在单脚本里复制头发采样/求解逻辑。
- 头发实验与最终验证分离：实验脚本不进入工具台账，生产验证须有测试覆盖。

## 验证
```bash
python3 -m pytest -q tests/test_hair_cut.py tests/test_head_hair_shape.py tests/test_uv_semantic_hair.py
python3 infrastructure/inventory/architecture_census.py check
```
