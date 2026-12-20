# seam/ 接缝索引、预算与权重锁定标准

## 定位
`seam/` 处理服装/网格接缝索引与审计、接缝带探针、接缝预算/松弛/滑移、接缝区权重锁定与真实探针。规则入口为 `seam_audit.py`、`seam_bone_audit.py`，核心数据在 `seam_index.py`、`seam_core.py`、`seam_zones.py`。

## 边界
- 接缝定义/索引由 `seam_index.py` 单源维护；预算与松弛参数由 `seam_budget.py`/`seam_relax.py` 管理，不散落到调用脚本。
- 接缝族不复制拓扑/权重算法；只针对接缝区域编排和判定，底层调用 `core/`、`mesh/`、`bind/` 的公共实现。
- 真实探针/指标脚本改动必须同步 `tests/test_seam_*.py` 的等价与规模门禁。

## 验证
```bash
python3 -m pytest -q tests/test_seam_index_equiv.py tests/test_seam_relax.py tests/test_seam_scale_budget.py tests/test_seam_sampling_stats.py
python3 infrastructure/inventory/architecture_census.py check
```
