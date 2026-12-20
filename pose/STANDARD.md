# pose/ 姿态指标与形变验证族标准

## 定位
`pose/` 负责姿态/极端动作采样、形变应变与边级取证、关节/脚滚/手臂姿态扫描、姿态哈希与报告渲染。规则入口为 `pose_audit.py`、`pose_check.py`；共享原语在 `pose_prims.py`、`pose_util.py`、`pose_metrics.py`。

## 边界
- 姿态族只定义姿态采样与形变度量，不实现网格拓扑或权重求解；通用数学原语归 `core/`。
- 应变量化/边取证统一走 `pose_metrics.py` 与 `pose_strain_scan.py` 口径，避免多个脚本各算一套指标。
- 新增姿态检查必须接入 `pose_audit.py`/`pose_check.py` 或 `tests/test_pose_*.py`。

## 验证
```bash
python3 -m pytest -q tests/test_pose_audit.py tests/test_core_pose_prims.py tests/test_core_pose_primitives.py tests/test_deform_forensics.py
python3 infrastructure/inventory/architecture_census.py check
```
