# UV 增量缝合 · 本机固定参照物（非原始目标）

本目录是从本机真实裙身 UV 抽离的固定对照资产，用于在原始「392 岛基线 / 固定 3,020 面大岛」
不在机器上时继续跑 A0–C1 矩阵；它**不是**原目标资产，也不能替代原目标验收。

- 来源：`/home/user/Doubao/chats/38461212209686018/uv_tuning/v4_welded_legalized.obj`
  （莲-休闲裙 v4 的合法化 UV 输出，50,269 面 / 焊接后 1,699 UV 岛 / 0 翻转 / 0 重叠）
- 抽离子集：UV 岛 `227,1089,3152,3494,4519,29375`，焊接后 2,364 面 / 1,210 顶点 / 1,365 vt / 6 岛
- 切口：跨岛共享边沿边界环连续取前缀，40 条边，3D 长度 **501.244 mm**
- 文件：`ref.obj`、`cut.json`、`manifest.json`（路径全部相对 manifest）
- 抽离工具：`python3 -m uv.uv_weld_reference --obj <source.obj> --islands 227,1089,3152,3494,4519,29375 --target-cut-mm 500 --out-dir fixtures/uv/weld_reference --name lian_casual_skirt_v4_local_ref`
- 入口解析：`paths.uv_weld_reference_manifest()`；外部挂载可用环境变量
  `RIGCHECK_UV_WELD_REFERENCE=<dir>` 覆盖，不在脚本里硬编码绝对路径。

## 运行矩阵

```bash
python3 -m uv.uv_weld_matrix --out /tmp/uv_weld_ref_matrix.json
# 或显式：
python3 -m uv.uv_weld_matrix --reference fixtures/uv/weld_reference/manifest.json --out /tmp/uv_weld_ref_matrix.json
```

本参照物上的当前实测（2026-12-20）：A0/A1/A2 `LEGAL_UNCHANGED`（基线合法、零切缝对照不动）；
B1 `REJECT_DISTORTION`（预对齐 α=0.5，2-ring）；B2 `REJECT_OVERLAP`（预对齐 α=0.015625，2-ring）；
B3/B4/C1 `REJECT_DISTORTION`；B5 自适应扩到 9 环后仍 `REJECT_DISTORTION`。
这不是求解成功结果，而是真实局部多岛布局下刚体预对齐/局部 ARAP 仍失败的记录。
