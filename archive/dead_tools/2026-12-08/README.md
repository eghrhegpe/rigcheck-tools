# asset_facing_sheets.py（归档 2026-12-08）

归档理由：
- `reports/frame_check` 当前无产物；
- 唯一硬编码 4 件旧资产，未接入 `reports/shots` 12 件生产集；
- refgraph 判为无生产引用，仅 `scripts_root_baseline` / `name_lint_baseline` 名单保留；
- 四联图与 `shot_turnaround + contact_sheet` 的朝向证据链重复，不属于唯一证据源。

恢复方式：移回 `_rigcheck/` 根目录，并恢复两个 baseline 名单条目。
