# S3 分层基线（受控快照）

- 文件：`strata.json`（`version: 2`），按 `lineages[lineage]` 存 `files/parts/small_n` 计数与两组分布：
  - 文件级速率：`shells_per_1k` / `bnd_per_1k` / `nm_per_1k` 的 P50/P95/P99/**max**；
  - 件级分位结点：`nm_ratio_knots` / `hole_ratio_knots`（7 个分位，供 s3gate 插值排序）。
- 生成：本目录 `build_strata.py`（仅读 `_rigcheck/reports/part/*/*_parts.json`，不重算几何）。
  规模：132 份文件 / 8,328 个件（2026-12-08 快照）。
  旧路径 `scratch/s3stats/build_s3_strata.py` 已并入本目录（脚本入库，避免「基线怎么来的」只剩口头）。
- 用途：s3gate `rev=2` 起输出 `readouts.strata` 与 `topk`。**只读，不改判定、不进硬闸。**

## 三条口径（改任一条都要 +1 version 并在提交信息里写明）

1. **归组是文件级**：一份 `*_parts.json` 折成一条，lineage 由该文件合计读数（shells/faces/bnd 求和）派生。
   件级数字只进 `nm_ratio`/`hole_ratio` 结点，不单独分线。为什么：lineage 是**资产级**属性，
   若按件判，一个 tripo 资产里混进的 1 壳 60k 配饰件会被误归混元层，而混元层只有 8 份——
   一件就能把它的分位挪走。
2. **n<30 不外推分位**：`hunyuan_direct` 8 份、`unknown` 9 份，P95/P99 与 max 同义。
   字段照给（下游可读），但标 `small_n=true`，s3gate 判词只报 P50/max，并在行尾点名降级。
   混元层的 top-k 排序因此天然弱（8 份里挑 3），语义是「层内相对异常」，不是「全库绝对异常」。
3. **lineage 由读数派生，不读路径**：`shells<=1 且 faces>=45000 且 boundary_edges==0` → `hunyuan_direct`；
   `shells>=20` → `tripo_split`；其余 `unknown`。路径里的「混元/tripo」是历史命名，会改名。

## 扩表可行性（2026-12-08 dry-run）

把 132 份 `parts.json` 的 `file` 字段往 `rigcheck-assets/` 里 join：

| 情形 | 份数 | 占比 |
|---|---|---|
| 直连命中（记录路径 = 现路径） | 16 | 12.1% |
| basename 唯一命中（目录改过名） | 98 | 74.3% |
| 同名多候选（需人工指定） | 9 | 6.8% |
| 彻底缺失（源件已删/搬出仓） | 9 | 6.8% |

即 **86.4% 可自动 join**，但要按「basename + 目录解析」而不是直连路径——107 份记录的
`和服/` 目录早已改名 `私服/`，直连只有 12.1%。扩表前必须先修这两个 6.8%（多候选给白名单、
缺失件标 `gone`），否则 join 出来的分布混着错件。

## 更新

重跑 `python3 _rigcheck/baselines/s3/build_strata.py` 覆盖本文件，提交信息写清「新增样本/口径变化」；
`version` 随之 +1。
