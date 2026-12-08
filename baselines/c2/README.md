# C2 基线库（受控快照）

- 文件：`baseline_edges.json`，按 `assets[asset][view][env_hash]` 存左右边缘、band_fg、pose_hash、审批人/说明。
- 记录：`python3 baseline_store.py record ... --note "变更说明/参考原画"`；`--note` 必填。
- 覆盖：同一 `asset/view/env` 默认拒绝；必须 `--force` 且写清变更原因。
- 审批快照：git tag `baseline-approved-c2-2026-12-08` 指向本目录首次入库提交。
- 迁移说明：旧 `.work/c2_baseline/baseline_edges.json` 仍保留为工作副本；以本目录版本为可追溯基线。
- 注意：本库不存渲染图，只存边缘/band 指纹；`shots_dir` 是绝对路径，换机需重渲或同步图。
