# shell/ 外壳几何与切片/列表审计标准

## 定位
`shell/` 负责壳层分组/键、包围盒匹配、壳层映射/扫描/切片/焊接探针与长链检查。规则入口为 `shell_list_audit.py`；共享辅助包括 `shell_groups.py`、`shell_key.py`、`shell_bbox_match.py`、`shell_slice.py`。

## 边界
- 壳层分组与键语义集中在 `shell_groups.py`/`shell_key.py`；其他脚本复用，不重复定义壳层 ID。
- 壳层族只处理壳层几何与列表校验，不承担绑定/动画；长链判断复用本族共享链实现。
- 新增壳层规则必须接入 `shell_list_audit.py` 或 `tests/test_shell_*.py`。

## 验证
```bash
python3 -m pytest -q tests/test_shell_bbox_match.py tests/test_shell_key.py tests/test_shell_slice.py tests/test_long_shell_chain.py
python3 infrastructure/inventory/architecture_census.py check
```
