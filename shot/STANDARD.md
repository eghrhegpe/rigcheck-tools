# shot/ 镜头清单、对比与回归报告族标准

## 定位
`shot/` 负责镜头 manifest 的构建/回填/迁移、镜头分类、SSIM/差异对比、对比图与取景/转身/阴影报告。规则入口为 `shot_audit.py`；数据模型在 `shot_manifest.py`、`shot_meta.py`，对比核心在 `shot_compare.py`、`shot_ssim.py`。

## 边界
- 镜头 manifest 的读写与字段契约只由 `shot_manifest.py`/`shot_meta.py` 维护；回填/迁移脚本不得另造字段。
- 镜头族只处理镜头数据与图像对比，不重新实现渲染引擎或动画生成；渲染调用统一入口。
- 新增镜头检查必须接入 `shot_audit.py` 或 `tests/test_shot_audit.py` 等既有测试。

## 验证
```bash
python3 -m pytest -q tests/test_shot_audit.py tests/test_classify_shots.py tests/test_backfill_shot_manifest.py tests/test_migrate_shots_layout.py
python3 infrastructure/inventory/architecture_census.py check
```
