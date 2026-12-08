# S3 分层基线（受控快照）

- 文件：`strata.json`，按 `lineages[lineage]` 存 `files/parts` 计数与两组分布：
  - 文件级速率：`shells_per_1k` / `bnd_per_1k` / `nm_per_1k` 的 P50/P95/P99；
  - 件级分位结点：`nm_ratio_knots` / `hole_ratio_knots`（7 个分位，供 s3gate 插值排序）。
- 生成：`scratch/s3stats/build_s3_strata.py`（只读 `_rigcheck/reports/part/*/*_parts.json`，不重算几何）。
  规模：132 份文件 / 8,328 个件（2026-12-08 快照）。
- 用途：s3gate `rev=2` 起输出 `readouts.strata` 与 `topk`。**只读，不改判定、不进硬闸。**
- 口径：lineage 由读数派生（`shells<=1 且 faces>=45000 且 boundary_edges==0` → `hunyuan_direct`；
  `shells>=20` → `tripo_split`；其余 `unknown`），不读路径——路径里的「混元/tripo」是历史命名，会漂。
- 注意：`hunyuan_direct` 只有 8 个样本（闭合体），分位值只能当量级参照，不能当精度承诺。
- 更新：重跑 builder 覆盖本文件，并在提交信息里写清「新增样本/口径变化」；`version` 随之 +1。
