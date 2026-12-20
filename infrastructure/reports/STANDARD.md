# infrastructure/reports/ 报告、台账与证据汇总标准

## 定位
`infrastructure/reports/` 提供报告输出与记录工具：`reportlib.py`、`ledger.py`、`goal_ledger.py`、`brief.py`、`criteria_audit.py`、`critique_log.py`、`backup_manifest.py`、`dead_evidence_report.py`、`magnitude.py`。

## 边界
- 报告族只负责输出/汇总/台账持久化与判据展示，不承担几何计算；需要数据时调用领域模块。
- 所有产物路径必须通过 `paths_hash.reports_root()` 等统一根解析，不写死本机绝对路径；失败要显式 rc，不静默吞错。
- 修改报告协议（字段/排序/路径）必须同步测试与下游解析。

## 验证
```bash
python3 -m pytest -q tests/test_ledger.py tests/test_goal_ledger.py tests/test_criteria_audit.py tests/test_critique_path_fix.py
python3 infrastructure/inventory/architecture_census.py check
```
