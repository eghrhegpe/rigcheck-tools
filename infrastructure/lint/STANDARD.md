# infrastructure/lint/ 代码与规则门禁底座标准

## 定位
`infrastructure/lint/` 是仓库级静态规则底座：`guard.py`、`rule_contract.py`、`ratchet.py`、`dup_gate.py`、`dupe_audit.py`、`dupfunc_scan.py`、`name_lint_baseline.py`、`comment_audit.py`、`style_census.py`、`term_lint.py`、`uv_arch_audit.py` 等。

## 边界
- 本目录只实现可复用的规则/扫描/棘轮机制，不 import 领域几何模块；规则结果须可定位到文件/符号。
- 所有 baseline 必须由唯一 `ratchet.py` 口径驱动；禁止在规则脚本内联硬编码白名单。
- 新增规则必须接入 `toollint.py` 规则表（`toollint_rules.py` / `rule_contract.py`）并有测试，不能只是命名像规则。

## 验证
```bash
python3 -m pytest -q tests/test_baseline_prune.py tests/test_check_thresholds.py tests/test_dep_direction.py
python3 toollint.py --tier fast
```
