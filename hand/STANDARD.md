# hand/ 手部与手指几何绑定族标准

## 定位
`hand/` 处理手指骨与手部区域几何、手掌贴附/蹼部处理、手部姿态与近距离视图、手指计数与几何守卫。规则入口为 `hand_gate.py`、`hand_geo_guard.py`。

## 边界
- 手指骨/手部几何判定集中在 `hand_finger_bones.py`、`hand_region.py`、`hand_geo_guard.py`；其他脚本调用这些共享实现。
- 手部族不接管整身骨架或绑定流程；需要骨架/权重能力时调用 `core/` 与 `bind/` 的公共接口。
- 手部新增检查必须接入 `hand_gate.py` 或对应 `tests/test_hand_*.py`。

## 验证
```bash
python3 -m pytest -q tests/test_hand_accept.py tests/test_hand_finger_bones.py tests/test_hand_web_cut.py tests/test_finger_count.py
python3 infrastructure/inventory/architecture_census.py check
```
