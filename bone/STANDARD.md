# bone/ 骨骼几何与骨架检查族标准

## 定位
`bone/` 处理骨骼长度/覆盖/对齐/包围/内部判定、骨架链与骨名映射、骨点缀合与裁剪。规则入口包括 `bone_align_audit.py`、`bone_census.py`、`bone_geom_audit.py`、`bone_map_check.py`、`bone_skeleton_chain_check.py`。

## 边界
- 骨骼族只读/改骨骼与骨架几何，不承担绑定权重求解或动画片段编排。
- 骨骼数据的读取/写入统一使用 `bone_geom.py`、`bone_extent.py` 等共享辅助，不在审核脚本重复解析。
- 骨名与映射契约变更必须同步 `bone_tags.py` 与映射检查测试；新增规则入口必须接线。

## 验证
```bash
python3 -m pytest -q tests/test_bone_census.py tests/test_bone_geom.py tests/test_bone_inside.py tests/test_bone_p0_blender.py
python3 infrastructure/inventory/architecture_census.py check
```
