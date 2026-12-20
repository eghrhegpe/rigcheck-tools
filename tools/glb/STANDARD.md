# tools/glb 组标准

`tools/glb/` 是 GLB 族的工具层子组，统一收口 GLB 容器读写、结构闸门、导出/拆包、纹理与 UV 读数、蒙皮重映射脚本；根级 `glb/` 已并入本组，禁止再建同名顶层组。

## 边界与命名
- `glbchunk.py` 是容器与 accessor 唯一实现；`glb_gate.py` 只消费它提供结构判据，其他 `glb_*` 工具不得复制二进制解析逻辑。
- 所有脚本按 `tools/glb` 深度做仓库根引导（三次 `dirname` / `parents[3]`），导入统一走 `tools.glb.*`。
- 入口登记保持与 `rigcheck_tools.py`、`infrastructure/registry/ledger_appended.py`、`TOOL_CATALOG.txt` 同步。

## 入口与回归
- 结构闸门：`python3 tools/glb/glb_gate.py <model.glb>`；其他脚本按 `--help` 或 `rigcheck_tools.TOOLS` 登记入口运行。
- 必跑测试：`python3 -m unittest tests.test_glb_export tests.test_glb_gate_split_gap tests.test_glb_gate_where tests.test_glb_morph tests.test_glb_probe_targets tests.test_glb_skin_remap_guard tests.test_geo_readout tests.test_uv_parity tests.test_uv_verdict tests.test_quickcheck`。
- 修改容器解析或 `glbchunk.py` 后，另跑 `tests.test_glb_export` 与 `tests.test_face_pressure`；修改路径引导后跑 `tests.test_family_ownership` 与 `tests.test_architecture_census`。
