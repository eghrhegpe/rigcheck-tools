# diagnostics/probes 组标准

`diagnostics/probes/` 是诊断层的探针子组，统一收口 GLB/OBJ/渲染/等价性/策略类探针与离线诊断脚本；原根级 `probes/` 已整体并入本组，禁止再建同名顶层包。

## 边界与命名
- 纯判据与策略放 `core/`（如 `core/probe_policy.py` 已从探针组上移），探针脚本只负责采集与格式化读数，不反向承载业务策略。
- 所有脚本按仓库根三层 `dirname` 做引导；包内互引使用 `diagnostics.probes` 或同目录导入，新增脚本需同步 `TOOL_CATALOG.txt` 与 registry 台账。
- 报告路径遵循仓库相对口径；探针运行不得在根目录写死机器绝对路径（`tests/test_path_portability.py` 守护）。

## 入口与回归
- 常用入口：`python3 diagnostics/probes/probe_syntax.py <file>`、`python3 diagnostics/probes/probe_catalog.py`、`python3 diagnostics/probes/probe_verdict_equiv.py`，其余按 `--help` 或 `TOOLS` 台账运行。
- 必跑测试：`python3 -m unittest tests.test_probe_catalog tests.test_probe_policy tests.test_reports_root tests.test_gate_regression tests.test_unbound_hotspots tests.test_pure_script_entrypoints tests.test_architecture_census tests.test_dep_direction`。
- 修改统一引导或路径后另跑 `python3 tests/test_path_portability.py` 与 `python3 tests/test_family_ownership.py`。
