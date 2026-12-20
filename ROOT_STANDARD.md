# 根级入口与装配脚本标准（(root)）

## 定位
根级 10 个 `.py` 是仓库的唯一装配/引导面：`paths.py`、`paths_hash.py`、`proc_io.py`、`rigcheck_util.py`（路径与 IO 基础设施），`registry.py`、`rigcheck_tools.py`、`riglib.py`（脚本台账与共享装配），`run.py`、`toollint.py`、`measure_metrics.py`（总入口/度量）。

## 边界
- 根级只放被全仓引用的装配代码与总入口；具体领域逻辑必须下沉到 `core/`、`tools/`、`diagnostics/`、`workflows/` 或分层目录。
- 路径解析必须经 `paths.py` / `paths_hash.py`；子进程 IO 必须经 `proc_io.py`；不要在其他脚本里复制根引导逻辑。
- 修改根级模块视为全仓 API 变更，必须同步跑依赖方向、路径可移植与入口相关测试。

## 验证
```bash
python3 -m pytest -q tests/test_path_portability.py tests/test_dep_direction.py tests/test_tool_registry.py
python3 toollint.py --tier fast
python3 run.py pkgcheck
```
