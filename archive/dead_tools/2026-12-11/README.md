# 2026-12-11 归档（31 件 / 3 497 行）

判据（四条**同时**成立才动，缺一条留在根目录）：

1. `refgraph.py` 的 inbound == 0——仓内没有任何 `.py` import 它、也没有任何字面量
   （`"x.py"` / `_script("x")`）指到它；
2. 未登记 `rigcheck_tools.TOOLS`；
3. **手写文档**未提及（`docs/**/*.md` 排除生成块：`016-tool_index*`、`_archive/`、
   `README.md`、`INDEX.md`，以及含 `<!-- 生成` / `auto:tool-index` 的件；
   这层必须排除，否则生成索引让每一件都"被文档提及"，判据形同废纸——第一次跑就是这么得到 0 件的）；
4. 不接共享层（`core.*` / `riglib` / `rigcheck_util` / `hair_arc` / `shell_key` /
   `registry` / `slots` / `paths` / `assetrules`）——即 capability_scan 口径下的"裸脚本"，
   这一条是为"归档 = 先减量，接线是下一步"服务的，不是死代码判据。

另查过、未命中的两道闸：

- `configs/*.json`、`*.yaml/.toml/.sh/.md` 全文检索：31 个名字 0 命中；
- `name_lint_baseline.FROZEN`：0 命中。

## 刻意没动的（四条判据全过、但另有理由）

| 件 | 理由 |
|---|---|
| `fix_anim_modes.py`、`anim_prep.py` | 在 `scripts_root_baseline.FROZEN` 里，移走 `freeze_prune` 会报缺项 |
| `smoke_start.py` | 未跟踪件（别的会话刚新建），不属于本批处置范围 |
| `probe_verdict_batch3.py` | 批次证据件，被交付证据 txt 引用；证据件不归档（同 `probe_b15/b16/b17`） |

## 恢复方式

```
cd _rigcheck
git mv archive/dead_tools/2026-12-11/<file>.py .
```

若该件要重新进生产，还需：登记 `rigcheck_tools.TOOLS`、在 `docs/` 里给小账、
必要时接共享层（见 `docs/2026-12-10-脚本大统一方案.md` §31.5 的裸脚本清单）。

## 名单（按行数降序）

| 件 | 行 |
|---|---|
| `bone_segment_param_transfer.py` | 474 |
| `glb_lbs.py` | 317 |
| `skirt_group_audit.py` | 233 |
| `case_c_cyl.py` | 165 |
| `wseam_ring.py` | 148 |
| `parts_inherit.py` | 146 |
| `seg_blend.py` | 140 |
| `parts_probe.py` | 139 |
| `skirt_calib.py` | 136 |
| `hand_viz.py` | 136 |
| `zero_bind.py` | 109 |
| `skirt_rebind_island.py` | 94 |
| `skirt_gt_confuse.py` | 89 |
| `leg_strain.py` | 89 |
| `nested_dup_scan.py` | 88 |
| `disp_profile.py` | 88 |
| `xside_fix.py` | 82 |
| `v1_shots.py` | 79 |
| `skirt_gt_eval.py` | 79 |
| `wclean_cross.py` | 71 |
| `hip_shift.py` | 70 |
| `ref_pose.py` | 66 |
| `parts_handfix.py` | 60 |
| `wfold_helper.py` | 59 |
| `weight_profile.py` | 59 |
| `weight_bone_align.py` | 59 |
| `luhua_cut.py` | 58 |
| `leg_proportion.py` | 55 |
| `bone_span.py` | 45 |
| `mat_scan.py` | 39 |
| `export_glb_tmp.py` | 25 |
