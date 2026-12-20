# UV 增量缝合 · 本机固定参照物（非原始目标）

本目录是从本机真实裙身 UV 抽离的固定对照资产，用于在原始「392 岛基线 / 固定 3,020 面大岛」
不在机器上时继续跑 A0–C1 矩阵；它**不是**原目标资产，也不能替代原目标验收。

- 来源：原会话 `38461212209686018` 工作目录下的 `uv_tuning/v4_welded_legalized.obj`
  （未随仓，原路径不写进仓库；sha256 见 `manifest.json`；莲-休闲裙 v4 的合法化 UV 输出，50,269 面）
- 抽离子集：22 个 UV 岛，组成 11 对互不共享岛、互不串缝的跨岛切口：
  `(1043,34161) 215.795mm`、`(1524,1601) 76.564mm`、`(25936,26146) 39.869mm`、
  `(2905,34331) 28.892mm`、`(34249,49253) 26.864mm`、`(3739,3751) 24.974mm`、
  `(26229,44693) 23.863mm`、`(3855,4566) 22.625mm`、`(1501,1818) 20.286mm`、
  `(1743,5911) 17.208mm`、`(1106,12113) 6.713mm`
- 抽离结果：**2,233 面 / 1,493 顶点 / 1,543 vt / 22 UV 岛 / 22 vt 连通片**
- 切口：27 条跨岛共享边，3D 长度 **503.652 mm**；`cut.json` 按岛对缝长降序排列，
  191mm 短切口前缀为 12 条边 / 187.436mm，全部落在最长缝 `(1043,34161)` 内
- 校验：抽离后 `seam_edges` 得到的 27 条切口与 `cut.json` 完全一致（无抽离引入的未声明跨岛缝），
  A0 原始 UV 合法（0 翻转 / 0 重叠）
- 文件：`ref.obj`、`cut.json`、`manifest.json`（路径全部相对 manifest）
- 抽离工具：`python3 -m uv.uv_weld_reference --obj <source.obj> --islands 1043,1106,12113,1501,1524,1601,1743,1818,25936,26146,26229,2905,34161,34249,34331,3739,3751,3855,44693,4566,49253,5911 --out-dir fixtures/uv/weld_reference --name lian_casual_skirt_v4_local_ref`
- 入口解析：`paths.uv_weld_reference_manifest()`；外部挂载可用环境变量
  `RIGCHECK_UV_WELD_REFERENCE=<dir>` 覆盖，不在脚本里硬编码绝对路径。

## 抽离实现要点

- `canonicalize_uv_corners`：按 `(UV 岛标签, 3D 顶点, UV 坐标四位小数)` 归并同岛内重复 vt 索引，
  恢复「单 UV 岛单 vt 连通片」；否则真实资产导出里的重复 vt 会把一个 UV 岛拆成多片，
  误导逐岛刚体预对齐。
- `extract_patch`：按 UV 岛对缝长降序排序切口边（组内沿边界环连续），再规范化 vt，
  保证短切口前缀落在单条最长缝上。

## 运行矩阵

```bash
python3 -m uv.uv_weld_matrix --out /tmp/uv_weld_ref_matrix.json
# 或显式：
python3 -m uv.uv_weld_matrix --reference fixtures/uv/weld_reference/manifest.json --out /tmp/uv_weld_ref_matrix.json
```

本参照物上的当前实测（2026-12-20）：A0/A1/A2 `LEGAL_UNCHANGED`（基线合法、零切缝对照不动）；
B1 `WELDED`（187.4mm 前缀，p99/max = 1.007/1.153）；B2/B3/B4/B5/C1 均 `WELDED`
（503.7mm 全切口，p99/max = 1.015/1.497，合法无翻转无重叠）。

这里的 11 对切口在本机真实资产上都属于「刚体预对齐后只差边界离散误差」的可焊对，
求解器通过逐组 Procrustes + 备选落位分配（移 B 到 A / 移 A 到 B / 各让一半）+ 直接角点 snap
一次闭合，因此 B2–C1 走同一快路径，没有区分出局部 ARAP 环数差异；这组矩阵是真实局部
参照物上的正面可行性对照，不是原始 392 岛基线的验收结果。
