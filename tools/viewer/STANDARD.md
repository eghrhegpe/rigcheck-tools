# tools/viewer 组标准

`tools/viewer/` 是查看器族的工具层子组，收口本地预览服务、自动化契约检查、无障碍检查、顶点对应与前端资产；根级 `viewer/` 已并入本组，禁止再建同名顶层组。

## 边界与命名
- `viewer_serve.py` 是 HTTP 预览入口，`viewer_contract_check.py` / `viewer_a11y_check.py` 是独立 CLI 校验入口，公共 CDP / 浏览器夹具走 `cdp_harness.py`。
- 姿态证据的网格级定位契约见 [`pose_localization_contract.md`](pose_localization_contract.md)（`target` 可选字段与 Viewer 使用规则）。
- 所有脚本保持仓库根 + 族内互引引导（以 `tools/viewer` 深度为基准），新增模块从 `tools.viewer` 导入。
- 入口登记保持与 `rigcheck_tools.py`、`infrastructure/registry/ledger_appended.py`、`TOOL_CATALOG.txt` 同步。

## 入口与回归
- 预览：`python3 tools/viewer/viewer_serve.py`（或 `TOOL` 登记入口）；契约与无障碍检查按各自 `--help` 运行。
- 必跑测试：`python3 tests/test_vertex_correspondence.py && python3 -m unittest tests.test_reports_root tests.test_viewer_get_routes tests.test_tools_api tests.test_architecture_census`。
- 修改 `viewer_serve.py` 路由或静态资源解析后，另跑 `tests/test_viewer_thumb.py`、`tests/test_viewer_g1_evidence.py`、`tests/test_ledger_metrics.py` 中相关 viewer 用例。
