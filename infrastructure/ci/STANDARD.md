# infrastructure/ci/ 持续集成与运行脚手架标准

## 定位
`infrastructure/ci/` 提供 CI/本地共用的执行脚手架：`testrun.py`、`devcheck.py`、`import_smoke.py`、`smoke_start.py`、`gate_cache.py`、`rulebench.py`、`testkit.py`，以及目录/仓库卫生与各类 baseline 检查。

## 边界
- 本目录只做流程执行、缓存、冒烟与仓库卫生判定，不承载产品几何/绑定逻辑。
- CI 入口必须可独立运行且无网络/Blender 强依赖（除非显式标记 Blender 测试）；耗时规则走 `gate_cache.py`。
- 新增 CI 门禁必须接入 `testrun.py`/`devcheck.py` 或测试；baseline 类规则必须带唯一 baseline 文件。

## 验证
```bash
python3 -m pytest -q tests/test_ci_checkout_refs.py tests/test_ci_gate_chain.py tests/test_ci_regression.py
python3 run.py pkgcheck
```
