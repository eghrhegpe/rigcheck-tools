# diagnostics/experiment 组标准

## 定位
`diagnostics/experiment/` 是诊断层的离线实验与标定子组：承载埋入复采、候选下沿标定、参数扫描、选择图等实验脚本与读数采集入口。它是实验组，不进入产品运行链路。

## 边界与命名
- 纯几何/判据策略留在 `core/`，本组只做实验编排、样本对照与读数输出。
- 脚本按仓库根三层 `dirname` 引导，包内互引用 `diagnostics.experiment` 或同目录导入；新增脚本需同步 `TOOL_CATALOG.txt` 与 registry 台账。
- 实验输入输出遵循仓库相对口径，不写死机器绝对路径；大体积读数写入报告目录或临时目录，不提交到源码树。

## 入口与回归
- 常用入口：`python3 diagnostics/experiment/buried_band_calib.py`、`python3 diagnostics/experiment/buried_recheck_coverage.py`，其余按 `--help` 运行。
- 必跑测试：`python3 tests/test_architecture_census.py`、`python3 tests/test_dep_direction.py`、`python3 tests/test_path_portability.py` 以及对应实验脚本的专项测试。