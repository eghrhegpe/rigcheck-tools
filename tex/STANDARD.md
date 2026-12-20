# tex/ 贴图来源、规范化与审计标准

## 定位
`tex/` 负责贴图来源清单/链接、规范化与打包、贴图重链/传递、结构探针、审计与渲染。规则入口为 `tex_audit.py`；核心模块为 `tex_sources.py`、`tex_link.py`、`tex_normalize.py`、`tex_pack_textures.py`、`tex_structure_probe.py`。

## 边界
- 贴图来源与路径解析由 `tex_sources.py` 单源维护；不得在脚本里写死贴图绝对路径或重复来源判定。
- 贴图族只处理图像/UV 贴图关系与打包，不承担绑定权重几何；网格 UV 原语调用 `core/` 与 `tools/uv/`。
- 贴图结构/裁剪/传递变更必须同步 `tests/test_tex_*.py` 与尺寸/来源门禁测试。

## 验证
```bash
python3 -m pytest -q tests/test_tex_audit.py tests/test_tex_normalize.py tests/test_tex_probe.py tests/test_texture_source_ledger.py
python3 infrastructure/inventory/architecture_census.py check
```
