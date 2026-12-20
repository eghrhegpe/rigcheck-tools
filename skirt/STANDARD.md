# skirt/ 裙装专项流水线与门禁族标准

## 定位
`skirt/` 是最大专项族（154 文件）：裙装网格/权重/代理体/骨骼、碰撞穿透与固定、步态/物理跟随、真值标签与指标校准、绑定门禁和回归渲染。主要规则入口：`skirt_guard.py`、`skirt_binding_gate.py`、`skirt_audit_chain.py`、`skirt_audit_normals.py`、`skirt_audit_props.py`、`skirt_hit_audit.py`、`skirt_calib_audit.py`、`skirt_proxy_audit.py`、`skirt_reachability_audit.py`、`skirt_residual_audit.py`、`skirt_truth_semantics_audit.py` 等。

## 边界
- 专项共享逻辑集中在 `skirt_pen_core.py`、`skirt_action_util.py`、`skirt_metrics.py`、`skirt_truth_protocol.py` 等少数核心模块；新脚本优先复用，禁止复制穿透/权重/指标公式。
- 任何规则入口必须接线：接入 `TOOLS` 台账、门禁链、测试或规范脚本真实 import；实验/标定脚本不得冒充生产 gate。
- 真值标签/阈值只能由 `skirt_thresholds.py` / 真值协议单源维护，并附带 `tests/test_skirt_*.py` 等价与指标校准回归。
- 绑定/权重/网格底层能力归属 `core/`、`parts/`、`tools/`，裙装族负责专项编排和专项判定，不反向篡改公共模块语义。

## 验证
```bash
python3 -m pytest -q tests/test_skirt_binding_gate.py tests/test_skirt_action_util.py tests/test_metrics_calibration.py tests/test_skirt_calib_matrix.py
python3 infrastructure/inventory/architecture_census.py check
```
