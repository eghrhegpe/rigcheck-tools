# tools/body 组标准

`tools/body/` 是身体族的工具层子组，承载体量测量（meter）、比例/围度（proportion）、人体测量与肤色分类等脚本；根级 `body/` 已并入本组，禁止再建同名顶层组。

## 边界与命名
- `body_metrics.py` 是几何度量核心，`body_meter_core.py` 保持纯 NumPy 可桩测，仅 `body_meter.py` 等 Blender 入口允许依赖 `bpy`。
- 新增脚本须保持 `tools/body` 包内互引（`from tools.body import ...` 或脚本目录引导），不得新增对已删除 `body.*` 的导入。
- 体量/比例脚本的目录引导以仓库根为基准（`dirname` 两层/三层与 `tools/body` 深度一致），由 `tests/test_path_portability.py` 与 `test_family_ownership.py` 固化。

## 入口与回归
- 运行入口登记在 `rigcheck_tools.py` 与 `infrastructure/registry/ledger_appended.py`；新增脚本需同步 `TOOL_CATALOG.txt`。
- 必跑测试：`python3 tests/test_body_meter.py && python3 tests/test_skin_classify.py && python3 -m unittest tests.test_family_ownership tests.test_path_portability tests.test_architecture_census`。
- 修改测量口径后，另跑 `tests/test_cel_shader.py` 与涉及 `body_metrics` 的绑定/骨架测试（`tests/test_bind_src_vs_bind.py` 等）。
