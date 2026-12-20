# tools/gate/ 通用门禁与审计工具族标准

## 定位
`tools/gate/` 集中跨族通用门禁：交付/构建/路径/契约/导入/布局/证据/判定一致性检查，以及 gate 运行时辅助（`gate_rc.py`、`gate_snap.py`、`gate_snapshot.py`、`verdicts.py`、`verdict_map.py`、`verdict_audit.py`）。主要入口经 `run.py` / `TOOLS` 台账分发，规则脚本约 37 个。

## 边界
- 通用门禁不复制家族专属几何公式；家族特有判定留在对应族目录，本族只做调用、汇总和通用契约检查。
- 新门禁脚本必须登记 `TOOLS`/接入门禁链或被测试引用，并遵守 `gate_rc.py` 的统一返回码语义。
- 证据/判定类脚本统一使用 `verdicts.py`/`verdict_map.py` 的数据模型，不各自定义状态字符串。

## 验证
```bash
python3 -m pytest -q tests/test_deliver_rc.py tests/test_ci_gate_chain.py tests/test_actiongate.py
python3 toollint.py --tier fast
```
