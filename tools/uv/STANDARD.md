# UV 模块架构与修改标准

本文件是 `tools/uv/` 的架构测绘、体检结论与**可执行的修改标准**。任何对 `tools/uv/uv_*.py` 的改动在提交前都应满足这里的规则，并跑通文末的检查命令。根级 `uv/` 已整体并入本组，禁止再建同名顶层组。

## 1. 架构测绘（当前快照）

统计口径：`tools/uv/uv_*.py` 与 `core/uv_*.py`（均不含 `__init__.py`），由 `python3 infrastructure/lint/uv_arch_audit.py --json <out>` 现算；快照基线存于 `tools/uv/architecture_baseline.json`。tools 指标沿用原名，core 指标统一使用 `core_` 前缀（core 起始快照冻结当前债务，后续只允许收紧）。

- 规模：**88 个模块，20,808 物理行**（L0 `uv_params.py` 统一参数归一化，配置只走 `params` 映射或关键字覆盖，旧位置兼容层已清零；`relax_self_overlaps`/`search_pack_target_uvarea`/`estimate_pack_target_range`/`calibrate_chart_density`/`pack_charts_global`/`semantic_audit`/`repair_illegal_charts`/`nudge_degenerate_faces`/`whole_atlas_audit`/`roundtrip_audit`/`body_exchange`/`find_overlaps`/`multi_arap`/`merge`/`local_weld`/`progressive_weld`/`solve_dir_lscm`/`texel_metrics`/`micro_absorb`/`island_size`/`semantic_policy`/`_cross_overlap_pairs`/`evaluate_pair`/`_merge_loop`/`merge_atlas_charts`/`transfer_surface`/`weld_corner_uvs`/`_l1_checks`/`gate_tier`/`solve_local_uv` 已拆阶段 helper）；>600 行文件 0 个（全部模块 ≤600 行；新增 `uv_area_budget_render.py` 177 行）。
- 入口：**37 个模块带 CLI `main`**；其中 0 个 `main` 超过 80 行。
- 函数：**811 个函数/方法**（含嵌套与类方法）；参数 ≥6 的 44 个（≥10 的 0 个），>120 行的 0 个（>150 行的 0 个）。
- 依赖：uv 内部 import 边 **91** 条（Round3n 把旧裸 `import uv_*` 改为显式 `from tools.uv import ...` 后计入）；核心汇点 `uv_semantic_core`、`uv_injectivity`、`uv_legalize`，以及新 L0 `uv_geom` / `uv_obj_io` 的高扇入；**import 环 0 个**（`uv_merge_engine` 已改为直接复用 L0 `uv_injectivity.exact_legal`）。
- 调用形态：63/88 在模块内做 `sys.path.insert`；24 个文件仍含裸 `import uv_*`；38 个文件用 argparse，另有 17 个手写 argv 解析候选。

### 1.0 core UV 同步口径（2026-12-21 纳入）

- 规模：**33 个模块，9,932 行**；>600 行 0 个。`core/uv_legalize.py` 已拆为 48 行门面 + 6 个职责子模块（最大 488 行）与 1 个运行时门面属性兼容辅助；`core/uv_minimal_repair.py` 已拆出 `core/uv_relax_local.py`（354 行）；`core/uv_terms.py` 数据拆至 `core/uv_terms_catalog.py`（565 行）并重导出全部符号。
- 函数：366 个；参数 ≥6 的 55 个、≥10 的 0 个；>120 行 0 个、>150 行 0 个；`main` >80 行 0 个。
- 依赖：core UV 内部 import 边 71 条，import 环 0 个，重复组 0 组。

### 1.1 功能分区

| 分区 | 文件数 | 行数 | 占比 | 代表模块 |
|---|---:|---:|---:|---|
| 合法性/修复/求解 | 19 | 11,038 | 42.4% | `uv_island_coarsen`, `uv_legalize`, `uv_incremental_weld`, `uv_injectivity`, `uv_minimal_repair`, `uv_merge_engine`, `uv_weld_*`, `uv_global_pack` 的求解侧 |
| 测量/审计/术语 | 21 | 5,983 | 23.0% | `uv_gate_tier`, `uv_policy`, `uv_verdict`, `uv_terms`, `uv_seam_metrics`, `uv_overlap`, `uv_texel_metrics` |
| 语义质量/方向 | 7 | 2,439 | 9.4% | `uv_semantic_core/check/direction/policy/seam/...` |
| 迁移/投影/装回 | 7 | 2,197 | 8.4% | `uv_migration_pipeline`, `uv_transfer_surface`, `uv_swap*`, `uv_from_2kpbr` |
| 编排/门禁/规划 | 5 | 2,210 | 8.5% | `uv_gate_tier`, `uv_policy`, `uv_verdict`, `uv_regen`, `uv_auto_plan` |
| 打包/布局 | 3 | 1,104 | 4.2% | `uv_global_pack`, `uv_pack_groups`, `uv_weld_pack` |
| 可视化/诊断出图 | 5 | 1,036 | 4.0% | `uv_diag_viz`, `uv_layout_png`, `uv_seam_atlas`, `uv_shot`, `uv_hot_check` |

> 注：`uv_gate_tier`/`uv_policy`/`uv_verdict` 同时出现在测量与编排视角，上表按主职责归入「测量/审计」，编排视角列出的是入口职责；分区用于阅读，不作为 import 边界。

### 1.2 目标依赖方向

```
L0 原语（纯 numpy/无 CLI/无 bpy，不 import L2/L3）
   uv_geom, uv_obj_io, uv_semantic_core, uv_injectivity, uv_chart_merge,
   uv_winding, uv_defect_probe
        ↓
L1 引擎（审计/求解/修复/布局，可 import L0）
   uv_legalize, uv_merge_engine, uv_incremental_weld, uv_global_pack,
   uv_semantic_direction/seam, uv_weld_view, uv_transfer_surface ...
        ↓
L2 编排/门禁/管线（只负责阶段接线与参数归一化，不写几何算法）
   uv_migration_pipeline, uv_gate_tier, uv_policy, uv_verdict, uv_regen, uv_auto_plan
        ↓
L3 CLI/可视化/一次性入口（薄壳，delegate 到 L1/L2）
   uv_shot, uv_diag_viz, uv_layout_png, uv_seam_atlas, 各脚本 main
```

DAG 不允许出现 import 环；`tools/uv/architecture_baseline.json` 的 `allowed_cycles` 当前为空，原 `uv_legalize ↔ uv_merge_engine` 债务已拆除（严格合法谓词下沉到 L0 `uv_injectivity.exact_legal`）。

## 2. 架构体检结论（为什么需要这些规则）

### 2.1 重复实现（必须停止增长，触碰时归并）

现有扫描交叉验证（`dupfunc_scan.py --nested`、`dupe_audit.py --dir uv`、`samename_scan.py` 与 AST 归一化）：

- **精确/改名克隆（Round3n 已清零：`dup_groups=0`，`dup_excess=0`）**：原 `_weld`、`corner_uv`/`_chart_root`、`_signed_area`、`_face_areas3` 已收口到 L0 `tools/uv/uv_geom.py`（调用方保留 alias）；原 `read_obj` 双份、`_union_find.find` 与 `_cluster_edge_connected.find` 已迁 `uv_obj_io` / `core.topo`；仅剩 `uv_island_coarsen.recuts.root` 作为 `topo_uf_sites.json` 登记的 recut 例外。
- **语义重复（不同名/不同输入形状）**：
  - 2D 面积公式已收口到 `uv_geom.tri_area2` / `signed_area2` / `abs_area2` / `polygon_signed_area`：`uv_injectivity._tri_area2`、`uv_overlap.tri_area2`、`uv_legalize._signed_uv_area_pts`、`uv_local_rewrap._signed_area`、`uv_minimal_repair._polygon_signed_area`、`uv_incremental_weld._tri_signed_area2`、`uv_transfer_surface._signed_area` 均委托单源；3D 三角面积 `uv_seam_metrics.face_areas3` / `uv_reuse_metrics._face_areas3` 亦委托 `uv_geom.face_areas3`。`uv_minimal_repair._face_area3`（多边形扇区面积）与 `uv_defect_probe._face_areas`（含 UV 面积混合）仍是各自单一实现但命名相近，触碰时按 R4 统一。
  - OBJ 读取：8 个模块入口现均为 `tools/uv/uv_obj_io.py` 的 alias（7 个契约函数集中定义、统一委托 `core.mesh_io`），`manual_obj_parsers=0`、`obj_reader_funcs=0`（不再有模块自建 `load_obj/read_obj/read_obj_uv` 定义）。四套返回契约见 `uv_obj_io.py` 模块 docstring。
- 重复扫描基线：跨文件归一化克隆 **0 组 / 0 份冗余**（`dup_groups=0`, `dup_excess=0`）；新增必须为 0，触碰同类实现优先复用 `uv_geom` / `uv_obj_io` / `core.mesh_io` / `core.topo`，不能复制到第二处。

### 2.2 单函数多功能 / 参数爆炸

高风险函数（`style_census.py --tree uv` + AST 复核）：

| 函数 | 行数 | 参数 | 问题 |
|---|---:|---:|---|
| `uv_incremental_weld._incremental_seam_weld_impl` | 118 | 6 | 已收口为 `_WeldOptions` 配置对象 + 阶段 helper（初始守卫、零切缝对照、预对齐闭合、线搜索、无接受/最终拒绝回退、最终闭合选择） |
| `uv_island_coarsen.merge` | 23 | 9 | 33 参已收口为 params 映射 + 关键字覆盖；298 行拆为状态/范围重展开/轮次选对/候选批/试解/接受/收尾/后处理/打包 9 个 helper（最大 helper 72 行 / 4 参） |
| `uv_island_coarsen.body_exchange` | 9 | 15 | 165 行已拆为 `_init_body_exchange_state` / `_queue_body_exchange_options` / `_run_body_exchange_trials` 三个 helper；参数签名保持兼容 |
| `uv_minimal_repair.relax_self_overlaps` | 37 | 5 | 258 行/11 参已收口为 `params` 映射 + 状态装配/单节点最优位移/sweep/收尾 4 个 helper（最大 helper 92 行 / 3 参） |
| `uv_injectivity.find_overlaps` | 28 | 7 | 243 行已拆为 `_prefetch_overlap_data` / `_build_overlap_grid` / `_scan_overlap_rows` + 网格候选/插入 helper；内层热循环保持内联 |
| `uv_island_coarsen.multi_arap` | 79 | 9 | 227 行已拆为状态初始化/chart 准备/移动与候选/seed/safe 重试/cap 方向/cone/接受 8 个 helper（最大 helper 47 行 / 5 参）；15 参收口为 8 核心 + params 映射，旧位置兼容（后已移除） |
| `uv_island_coarsen.local_weld` | 31 | 3 | 166 行/15 参已收口为 2 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），拆 `_LocalWeldState`（域/三角形/惩罚/能量/硬锥 seed 阶段 helper，最大 62 行 / 3 参）；25 组多分支快照逐值一致 |
| `uv_island_coarsen.progressive_weld` | 21 | 5 | 158 行/10 参已收口为 5 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），拆 `_ProgressiveWeldState`（几何/patch 约束/迭代求解阶段 helper，最大 110 行 / 1 参）；14 组分支快照与日志逐字段一致 |
| `uv_semantic_direction.solve_dir_lscm` | 33 | 5 | 180 行/12 参已收口为 5 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），拆 `_DirLscmState`（拓扑/三角标架/行装配/root-tip/岛锚点/稀疏求解阶段 helper，最大 32 行 / 1 参）；19 组旧版场景快照逐值一致，`params` 与关键/旧位置调用一致 |
| `uv_global_pack.pack_charts_global` | 27 | 3 | 151 行/14 参已收口为 3 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），拆 `_GlobalPackState`（准备/单 chart 放置/全 chart 排料/重建输出阶段 helper，最大 66 行）；31 组旧版场景逐值及错误类型一致 |
| `uv_global_pack.calibrate_chart_density` | 31 | 3 | 145 行/12 参已收口为 3 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），拆 `_DensityCalibrationState`（请求校验/逐 chart 度量/缩放与重建阶段 helper，最大 66 行）；31 组旧版场景逐值及错误类型一致 |
| `uv_strand_cut.longitudinal` | 107 | 4 | 8 参已收口为 4 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字）；16 组旧版场景含错误路径逐值一致 |
| `uv_semantic_seam.cylinder_strip_uv` / `run_blender_lscm_unwrap` | 26 / 26 | 3 / 4 | 原 9/10 参收口为 3/4 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字）；14 组旧版场景含半径模式/子网格/Blender mock/缺 Blender/空输出逐值一致 |
| `uv_regen.regen` / `uv_swap.run_swap` | 50 / 33 | 2 / 4 | 原 12/12 参收口为 2/4 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字）；18 组旧版场景含引擎分支/打包/错误输出/统计解析逐值一致 |
| `uv_incremental_weld._search_legal_alpha` / `_fit_component_pair` / `_align_component_group` / `rigid_prealign_uv` | 44 / 82 / 85 / 107 | 5 / 5 / 3 / 5 | 原 8/9/11/8 参收口为 5/5/3/5 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），`_align_component_group` 以 `_ComponentMeshContext` 聚合静态网格/分量上下文；19 组旧版场景含旋转/剪切/三岛/多组/缺参逐值一致 |
| `uv_incremental_weld.solve_local_uv` | 16 | 5 | 128 行/11 参已收口为 5 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），拆 `_LocalUvState`（准备/局部旋转/装配系统/迭代阶段 helper，最大 77 行）；23 组旧版场景含 m==0/冻结节点/接缝目标/错误路径逐值一致 |
| `uv_reuse_metrics.face_reuse` / `seam_breakage` | 33 / 49 | 6 | 两者 10 参各收口为 6 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），`params` 与关键字调用共用统一参数归一化；13 组旧版场景含 transfer 注入、atlas_new、空网格与错误路径逐值一致 |
| `uv_strand_cut.generate` | 53 | 5 | 12 参已收口为 5 核心 + params 映射/关键字覆盖，`strength`/`directory` 仍在缺参时抛 TypeError；16 组旧版场景含 refine/root/错误路径逐值一致 |
| `uv_gate_tier._l1_checks` | 4 | 7 | 140 行长函数拆 `_L1ChecksState`（翻折/镜像汇总 75 行 + 重叠/复用扫描 58 行两个阶段 helper），入口仅装配与 `run()`；37 组旧版场景含 L0/L1/L2/覆盖诊断/预算截断/错误路径逐值一致 |
| `uv_gate_tier.gate_tier` | 79 | 4 | 8 参已收口为 4 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），保留 `whitelist_reuse` 兼容接收；37 组旧版场景含覆盖诊断与错误路径逐值一致 |
| `uv_transfer_surface.transfer_surface` | 53 | 5 | 13 参已收口为 5 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），状态类 `_SurfaceTransfer.__init__` 改为 `(mesh, cfg)`（12→3 参）；24 组旧/新场景含跨岛/错误/NaN 输出逐值一致 |
| `uv_transfer_surface.weld_corner_uvs` | 64 | 4 | 10 参已收口为 4 核心 + params 映射/关键字覆盖；共享角点咬合 24 组场景含 uncovered/edge/preserve 分支逐值一致 |
| `uv_merge_engine._cross_overlap_pairs` | 62 | 5 | 48 行/10 参已收口为 5 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字）；bbox 粗筛与精确重叠 34 组场景逐值一致 |
| `uv_merge_engine.evaluate_pair` | 17 | 6 | 99 行/13 参已收口为 6 核心 + params 映射/关键字覆盖，拆 `_EvaluatePairState`（候选生成/门控/失败归因阶段 helper，最大 58 行）；34 组旧版场景含错误与缓存路径逐值一致 |
| `uv_merge_engine._merge_loop` | 17 | 5 | 70 行/11 参已收口为 5 核心 + params 映射/关键字覆盖，拆 `_MergeLoopState`（评估/应用/循环阶段 helper，最大 30 行）；34 组旧版场景逐值一致 |
| `uv_merge_engine.merge_atlas_charts` | 27 | 4 | 81 行/10 参已收口为 4 核心 + params 映射/关键字覆盖，拆 `_MergeAtlasState`（全局/按 parent 分桶/重建阶段 helper，最大 44 行）；34 组旧版场景含 grouped/global 分支逐值一致 |
| `uv_legalize.whole_atlas_audit` | 11 | 4 | 77 行/12 参已收口为 4 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），拆 `_WholeAtlasState`（扫描解析/聚合/结果装配阶段 helper，最大 36 行）；21 组旧版场景含 scan/截断/错误路径逐值一致 |
| `uv_legalize.roundtrip_audit` | 19 | 4 | 69 行/13 参已收口为 4 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），拆 `_RoundtripAuditState`（内存审计/落盘回读/面积统计阶段 helper，最大 26 行）；21 组旧版场景含多边形/空网格/错误路径逐值一致 |
| `uv_semantic_policy.schedule_chart_strategy` | 17 | 6 | 71 行/15 参已收口为 6 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），拆 `_ScheduleState`（径向/旋转/LSCM/剪裁/回退阶段 helper，最大 18 行）；15 组旧版场景含错误路径逐值一致 |
| `uv_semantic_policy.evaluate_solution` | 27 | 7 | 10 参已收口为 7 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字）；corner_nodes/径向三种评估快照逐值一致 |
| `uv_legalize.repair_illegal_charts` | 24 | 4 | 131 行/10 参已收口为 4 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），拆 `_RepairIllegalState`（输入展开/坏 chart 切分/子片登记/重建审计阶段 helper，最大 45 行）；20 组旧版场景含错误与 verbose 路径逐值一致 |
| `uv_legalize.nudge_degenerate_faces` | 28 | 5 | 116 行/12 参已收口为 5 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），拆 `_NudgeState`（阈值判定/单顶点外推与方向搜索/轮次推进阶段 helper，最大 45 行）；20 组旧版场景含错误路径逐值一致 |
| `uv_semantic_check.semantic_audit` | 24 | 4 | 131 行/14 参已收口为 4 核心 + params 映射/关键字覆盖（旧位置参数兼容已移除，配置只接受 params 映射/关键字），拆 `_SemanticAuditState`（共享扫描/风险 chart/原因/结果装配阶段 helper，最大 36 行）；12 组旧版场景含错误路径逐值一致 |
| `uv_global_pack.search_pack_target_uvarea` | 43 | 5 | 188 行/17 参已收口为 `params` 映射 + 目标校验/尝试/候选/自动区间/二分 helper（最大 helper 49 行 / 5 参） |
| `uv_global_pack.estimate_pack_target_range` | 43 | 5 | 96 行/13 参已收口为 `params` 映射 + 参数校验/掩膜统计/占用率求解 helper（最大 helper 22 行 / 5 参） |
| `uv_legalize.legalize_atlas_pipeline` | 101 | 5 | 端到端编排 7 个阶段；24 参已收口为 `params` 映射 + 关键字覆盖，由共享 `uv_params` 工厂校验 |
| `uv_minimal_repair.minimal_repair_uv` | 81 | 5 | 17 参/149 行已收口为 `params` 映射 + `_repair_local_bad_faces` / `_repair_unknown_cross_overlaps` 两阶段 helper |
| `uv_area_budget.main` / `uv_peek.main` / `uv_island_coarsen.main` | 189 / 170 / 162 | 0 | CLI 编排与业务逻辑/IO 混合 |

全模块：参数 ≥6 共 44 个函数、≥10 共 0 个；>120 行函数 0 个、>150 行函数 0 个；0 个 `main` >80 行。

### 2.3 调用难度 / 编排理解难度

- 58/67 模块执行 `sys.path.insert`；`from tools.uv import`（56 处）与裸 `import uv_*`（63 处 / 24 文件）并存，导致同一模块不同调用方式、import 顺序敏感、测试需要手工补 `sys.path`。
- OBJ 读取 8 个入口、4 套契约（见 2.1），调用方必须先读实现才能知道返回 tuple 顺序与缺 vt 哨兵值（`-1` / `0` / `NaN`）。
- 45 个可执行入口中 38 个用 argparse、其余手写 argv 循环或 `opt()`，退出码/输出格式不统一。例如 `uv_pack_groups` 与 `uv_weld_pack` 复制同一段手写解析。
- 编排文件体量大：~~`uv_island_coarsen.py`~~、~~`uv_incremental_weld.py`~~、~~`core/uv_legalize.py`~~ 已按阶段拆分为 ≤600 行子模块并保留门面导出；core 已无 >600 行文件（`uv_minimal_repair.py`、`uv_terms.py` 已拆分）。
- 静态 import 环 `uv_legalize ↔ uv_merge_engine` 让“谁负责合并/合法化”边界模糊；`uv_legalize` 在函数内延迟 import `uv_merge_engine`，测试 mock 与 import 顺序更隐蔽。

## 3. 可执行的修改标准

以下规则对 `uv/*.py` 的所有新增/修改生效；`python3 infrastructure/lint/uv_arch_audit.py --check` 会强制其中可计数项，其余由代码评审清单检查。

### R1 文件与函数预算（默认拒绝，超限需拆或登记）
- 新增模块 ≤ **600 行**；新增函数/方法 ≤ **120 行**；新增顶层 `main` ≤ **80 行**。
- 修改既有函数使其越过 150 行、或给既有函数继续加职责，必须在同一 PR 拆出阶段函数/类方法；不允许“只加一个 if”把大函数继续养大。
- 一个文件只承担一个主职责（求解 / 审计 / CLI 编排 / 可视化四选一为主）；同一文件出现两个主职责时拆文件。

### R2 接口与参数
- 新增/修改函数参数（位置 + 关键字）默认 ≤ **6 个**；超过 6 个必须收成配置对象/字典并用 `normalize_*_params` 做默认合并与范围校验（参考 `uv_migration_pipeline.normalize_migration_params`）。
- 禁止新增参数 ≥10 的函数；`uv_arch_audit --check` 对 `func_args_ge_6`/`func_args_ge_10` 做棘轮。
- 公共函数返回值契约必须写在 docstring（tuple 顺序、0/1-based、缺省哨兵值）；已有 4 套 OBJ 契约不得再增加第 5 套。

### R3 依赖方向与导入
- `uv/` 内新增引用统一用 `from tools.uv import ...` 或 `from uv.xxx import ...`；**禁止新增裸 `import uv_*` / `from uv_* import`**（现有 23 个文件记入基线，只能减少）。
- **禁止新增 `sys.path.insert`** 到 `uv/*.py`（现有 58 个文件记入基线，只能减少）；新入口通过包调用 `python3 -m uv.<module>` 或复用已有启动器。
- 只能向下依赖：L0 不得 import L1/L2/L3；L1 不得 import L2/L3；L2 不得 import L3 的 CLI；禁止新增 import 环。唯一允许环为 `uv_legalize ↔ uv_merge_engine`（基线登记）；新环直接失败。
- L2 编排函数只做“参数归一化 → 调 L1/L0 → 结果摘要”，不得内嵌几何/优化算法（需要时抽成 L1 函数）。

### R4 去重与单一真源
- 写新函数前先搜索既有实现：`core/mesh_io.py`、`core/si_geom.py`、`tools/uv/uv_semantic_core.py`、`tools/uv/uv_injectivity.py`、`tools/uv/uv_legalize.py`，并在 PR 说明“复用了谁/为何不能复用”。
- 每个数学公式（2D signed area、2D abs area、3D tri area、polygon fan area、union-find）只允许一个规范实现；不同输入形状用薄 adapter，不得复制公式。新并查集优先 `core.topo`；确需局部实现必须登记 `topo_uf_sites.json` 且不得成为第四份拷贝。
- OBJ 解析只允许 `core.mesh_io.load_obj_uv_tri` / `load_obj_vt`（或 `core.objfile`）；`uv/` 内禁止新增手写 `v/vt/f` 行解析器；本地 `load_obj`/`read_obj` 只能是显式契约 adapter 且不得增加入口数量（当前 8 个为上限）。
- `dup_groups`/`dup_excess` 不得高于基线；触碰任一重复对时优先归并到共享模块，而不是复制到第三处。

部件识别统一复用 `uv_part_regions`：只读三维面和邻接，不碰 UV 索引，不装载求解器。基础面板、头发、未归类配件按顺序覆盖；部件标签不等于 UV 岛，也不授权自动切开已有图表。

换缝摘要区分「输入无效」「不在当前策略的部件范围」「入队但预算没轮到」。按范围跳过不是资产缺陷，不计求解失败或预算不足。

### R5 CLI 与入口
- 新 CLI 必须：`argparse` 定义参数；`def main(argv=None) -> int`；退出码 `0` 成功 / `1` 判定不通过或业务拒绝 / `2` 用法或输入缺失；业务逻辑委托给可单测函数。
- 禁止手写 `while i < len(argv)` 解析循环；禁止在 `main` 内新增超过 80 行的流程（拆 `run_*` 函数）。
- 参数默认值来自 `criteria/*.json` 的，必须走统一参数归一化函数并校验范围/有限数；不允许散落 `int(p["..."])`。

### R6 测试与度量
- 任何行为改动必须新增/更新对应测试并跑通相关 pytest/脚本测试；纯重构必须在同一缓存/夹具上给出“旧版 vs 新版逐位或逐字段一致”的证据。
- 改动涉及迁移/门禁默认参数、阈值或算法时，必须同时更新 `criteria/` 与 `uv/` 相关报告中的口径；不得只改代码不改标准。
- 提交前必须通过：`python3 infrastructure/lint/uv_arch_audit.py --check`、`python3 toollint.py`、相关测试。
- tier A 纯函数下沉可用 `infrastructure/refactor/extract_core.py`（默认 dry-run，`--write` 原子落盘）；旧/新对照统一用 `infrastructure/refactor/snapshot_compare.py`，用法见 `infrastructure/refactor/README.md`。

### R7 基线、豁免与评审
- 基线唯一载体：`tools/uv/architecture_baseline.json`。**只有在完成结构治理（删重复/拆函数/去环）后**才允许运行 `--write-baseline` 刷新；禁止为通过 CI 调高基线。
- 新例外只允许两类登记：import 环写入 `allowed_cycles`（需写明拆除计划与 owner），并查集局部实现写入 `topo_uf_sites.json` 的 `notes`（按现有台账格式）。其他规则不接受口头豁免。
- 每次改动 PR/交付说明必须回答：改了什么职责、是否新增重复、函数/文件预算、依赖方向、测试与度量证据、未解决风险。

## 4. 改前/改后工作流（Checklist）

1. **先搜后写**：用 `rg`/AST 在 `core/` 与 `uv/` 找已有实现与相似契约（OBJ IO、面积公式、并查集、参数归一化）。
2. **先定职责**：写下本次改动属于 L0/L1/L2/L3 哪层、放在哪个文件、预计函数数与行数；超过 R1/R2 预算先设计拆分。
3. **先测后改**：为要修的行为写最小失败测试（纯 numpy fixture 或现有脚本断言）；重构类改动先记录同缓存旧/新对照口径。
4. **小步改**：一次只搬一个职责；先加 adapter 再迁移调用方，最后删旧实现；保持公开签名兼容，除非同步改调用方与测试。
5. **跑检查**：
   ```bash
   python3 infrastructure/lint/uv_arch_audit.py --check
   python3 infrastructure/lint/style_census.py --tree uv
   python3 infrastructure/lint/dupe_audit.py --dir uv --min 6 --mode both
   python3 infrastructure/lint/dupfunc_scan.py --nested
   python3 infrastructure/lint/samename_scan.py --only-split
   python3 toollint.py
   # 与改动相关的测试；至少含
   python3 tests/test_uv_transfer_surface.py
   python3 tests/test_uv_migration_pipeline.py
   python3 -m pytest -q tests/test_uv_arch_audit.py
   ```
6. **记录**：交付说明写改动清单 + 测试结果 + 风险/豁免；只增代码不加报告不算完成。

## 5. 当前基线与已知债务清单

| 指标 | 基线 | 说明/下一治目标 |
|---|---:|---|
| 模块 / 行数 | 88 / 20,808 | L0 `uv_params.py`；`uv_terms.py` 已下沉 core；>600 行文件 0 |
| >600 行文件 | 0 | `uv_island_coarsen` 3,213→169、`uv_incremental_weld` 1,963→104，已按阶段拆分 |
| 参数 ≥6 / ≥10 函数 | 44 / 0 | 新函数 >6 参数必须用配置对象；`merge` 33 参、`multi_arap` 15 参与 `local_weld` 15 参已收口为 ≤9 参（params 映射），`progressive_weld` 10 参与 `solve_dir_lscm` 12 参已收口为 5 参，`pack_charts_global` 14 参与 `calibrate_chart_density` 12 参已收口为 3 核心 + params，`semantic_audit` 14 参已收口为 4 核心 + params，`schedule_chart_strategy` 15 参已收口为 6 核心 + params，`evaluate_solution` 10 参已收口为 7 核心 + params，`repair_illegal_charts` 10 参与 `nudge_degenerate_faces` 12 参已收口为 4/5 核心 + params，`whole_atlas_audit` 12 参与 `roundtrip_audit` 13 参已收口为 4 核心 + params，`_cross_overlap_pairs` 10 参、`evaluate_pair` 13 参、`_merge_loop` 11 参、`merge_atlas_charts` 10 参已收口为 5/6/5/4 核心 + params，`transfer_surface` 13 参、`weld_corner_uvs` 10 参与 `_SurfaceTransfer.__init__` 12 参已收口为 5/4/3 核心 + 配置对象，`gate_tier` 8 参已收口为 4 核心 + params，`longitudinal` 8 参、`generate` 12 参已收口为 4/5 核心 + params，`solve_local_uv` 11 参已收口为 5 核心 + params，`face_reuse` / `seam_breakage` 10 参各收口为 6 核心 + params，`_search_legal_alpha`/`_fit_component_pair`/`_align_component_group`/`rigid_prealign_uv` 8/9/11/8 参已收口为 5/5/3/5 核心 + params，`regen`/`run_swap` 12/12 参已收口为 2/4 核心 + params，`cylinder_strip_uv`/`run_blender_lscm_unwrap` 9/10 参已收口为 3/4 核心 + params，`build_growth_field` 7 参已收口为 3 核心 + params，`merge_round` 8 参已收口为 4 核心 + params，`needle_stats` 6 参已收口为 3 核心 + params，`match` 6 参已收口为 2 核心 + params，`source_gate_for_uvc` 6 参已收口为 4 核心 + params，`orient` 6 参已收口为 5 核心 + params，`align` 6 参已收口为 5 核心 + params，`cluster` 7 参已收口为 5 核心 + params，`extract_patch` 6 参已收口为 5 核心 + params，`write_patch_obj` 6 参已收口为 5 核心 + params，`render_checker` 7 参已收口为 2 核心 + params，`render_textured` 8 参已收口为 4 核心 + params，`draw_heat` 7 参已收口为 2 核心 + params，`_l1_checks` 140 行已拆为 4 行入口 + 状态类两阶段 helper（保留 7 参兼容），`legalize_atlas_pipeline` / `minimal_repair_uv` / `relax_self_overlaps` / `search_pack_target_uvarea` / `estimate_pack_target_range` / `incremental_seam_weld` / `slim_optimize` / `repair_to_uv` / 纹素四入口已收口为 ≤5 参 |
| >120 />150 行函数 | 0 / 0 | `merge` 已拆至 23 行，`multi_arap` 已拆至 79 行，`local_weld` 已拆至 31 行（最大 helper 62 行），`progressive_weld` 已拆至 21 行（最大 helper 110 行），`solve_dir_lscm` 已拆至 33 行（最大 helper 32 行），`pack_charts_global` / `calibrate_chart_density` 已拆至 27 / 31 行（最大 helper 66 行），`semantic_audit` 已拆至 24 行（最大 helper 36 行），`schedule_chart_strategy` 已拆至 17 行（最大 helper 18 行），`evaluate_solution` 已拆至 27 行，`repair_illegal_charts` / `nudge_degenerate_faces` 已拆至 24 / 28 行（最大 helper 45 行），`whole_atlas_audit` / `roundtrip_audit` 已拆至 11 / 19 行（最大 helper 36 行），`evaluate_pair` / `_merge_loop` / `merge_atlas_charts` 已拆至 17 / 17 / 27 行（最大 helper 58 行），`_l1_checks` 已拆至 4 行入口（最大 helper 75 行），`solve_local_uv` 已拆至 16 行入口（`_LocalUvState` 最大 helper 77 行）；`_incremental_seam_weld_impl` 118 行 / 6 参，`minimal_repair_uv` 81 行 / 5 参，`relax_self_overlaps` 37 行 / 5 参，`search_pack_target_uvarea` 43 行 / 5 参，`estimate_pack_target_range` 43 行 / 5 参，`body_exchange` 已拆至 9 行，`find_overlaps` 已拆至 28 行，`multi_arap` 已拆至 69 行，`merge` 已拆至 23 行；`uv_diag_viz.render` 已拆 `_GeomBundle` + 栏绘制 helper（191 行 → 编排 45 行）；`uv_micro_absorb.absorb_micro_charts` 172 行/9 参 → `_AbsorbState` 状态类 + 漏斗/候选/拒因/接受 helper（入口 5 参）；`uv_semantic_policy.schedule_chart_strategy` 115 行 → 71 行编排 + LSCM/剪裁/回退 helper，`_default_solve` 11 参 → 4 参；`uv_island_coarsen.main` 191 行 → 18 行编排 + `_build_parser`/`_validate_args`/`_load_mesh`/`_run_merge`/`_no_candidate`/`_summarize_output` 6 个 helper（最大 72 行），`uv_swap_blend.main` 148 行 → 28 行编排 + UV 写入/棋盘图/烘焙面配对/真实贴图/棋盘烘焙 5 个 helper（最大 43 行），`uv_shot.main` 86 行 → 37 行编排 + checker/tex/heat 3 个执行 helper（最大 23 行） |
| main >80 行 | 2 | 首拆 `uv_area_budget`(189)、`uv_peek`(170) |
| `sys.path.insert` 文件 | 63 | 新模块禁止；存量按目录逐步改包导入 |
| 裸 `uv_*` import 文件 | 22 | 新代码禁止；触碰旧文件顺手迁 `from tools.uv import` |
| OBJ reader 自建定义 / 手写解析器 | 0 / 0 | 新代码只用 `uv_obj_io` 契约 adapter 或 `core.mesh_io` |
| 归一化重复组 / 冗余份 | 0 / 0 | 已清零；新重复直接失败 |
| import 环 | 0 | 原 `uv_legalize ↔ uv_merge_engine` 已拆除，`allowed_cycles` 为空 |

**下一轮治理顺序建议**：① ~~归并 `_weld`/`corner_uv`/`_signed_area` 与 OBJ 读取 adapter~~（Round3n 已完成，重复组 4→0、手写 parser 1→0）；② ~~统一闭缝候选搜索为 `_try_exact_closure_modes` + `_ClosureContext`，并共享 `_audit_closure_candidate`~~（已完成）；③ ~~拆 `uv_legalize ↔ uv_merge_engine` 环~~（已完成，`exact_legal` 下沉 L0，`allowed_cycles` 清零）；④ ~~拆 `_incremental_seam_weld_impl` 的参数对象/阶段函数~~（已完成，315 行/15 参 → 118 行/6 参，>120 行计数 27→26）；⑤ ~~收口 `legalize_atlas_pipeline` 的 24 参透传~~（已完成，24 参 → `params` 映射 + 关键字覆盖，5 参）；⑥ ~~收口 `minimal_repair_uv` 参数与两阶段 helper~~（已完成，17 参/149 行 → 5 参/81 行，抽取共享 `uv_params.merge_pipeline_params` 参数归一化）；⑦ ~~拆 `uv_minimal_repair.relax_self_overlaps` 参数与阶段 helper~~（已完成，258 行/11 参 → 37 行/5 参，拆出状态装配/单节点最优位移/sweep/收尾 helper，最大 92 行/3 参）；⑧ ~~拆 `uv_global_pack.search_pack_target_uvarea` 参数与搜索策略 helper~~（已完成，188 行/17 参 → 43 行/5 参，拆出目标校验、单次尝试、候选搜索、自动区间下探/精修、二分搜索 helper）；⑨ ~~拆 `uv_island_coarsen.body_exchange` 阶段 helper~~（已完成，165 行/15 参 → 9 行入口 + 32/66/91 行三个 helper，保持原参数签名兼容）；⑩ ~~拆 `uv_injectivity.find_overlaps` 热循环外层与宽相 helper~~（已完成，243 行 → 28 行入口 + 预取/网格/扫描 helper，最大 helper 114 行，热循环保持内联）；⑪ ~~收口 `uv_global_pack.estimate_pack_target_range` 参数与估计 helper~~（已完成，96 行/13 参 → 43 行/5 参，拆出配置校验、掩膜统计与占用率求解 helper）；⑫ ~~拆冷门 `uv_disk_param` 的建盘与 SLIM 阶段 helper，收口 `slim_optimize`/`repair_to_uv` 选项~~（已完成，89+102 行入口拆为建盘/标架/打包/目标/优化 9 个 helper，参数 ≥6 再降 2）；⑬ ~~拆 `uv_island_coarsen.multi_arap` 阶段 helper~~（已完成，227 行 → 69 行入口 + 8 个 helper，最大 helper 47 行 / 5 参，216 组多分支快照无差异）；⑭ ~~治冷门 `uv_texel_metrics`：合并重复采样循环，四个入口选项收口~~（已完成，参数 ≥6 再降 4，全量输出逐值一致）；⑮ ~~收口 `uv_island_coarsen.merge` 33 参并拆阶段 helper~~（已完成，298 行/33 参 → 23 行/9 参 + 9 个 helper，8 组 mock 场景快照无差异）；⑯ ~~收口 `multi_arap` 15 参为 8 核心 + params 映射（旧位置参数兼容已移除，配置只接受 params 映射/关键字）~~（已完成，216 组多分支快照与位置/params/关键字调用逐值一致，参数 ≥10 再降 1）；⑰ ~~清理 core 转发 wrapper 的 `sys.path` 引导，使 `sys.path` 文件数回落至基线 58~~（已完成）；⑱ ~~收口 `local_weld` / `progressive_weld` 参数并拆状态类阶段 helper~~（已完成，15 参/166 行 → 3 参/31 行，10 参/158 行 → 5 参/21 行；25 + 14 组旧/新快照逐值或逐字段一致，参数 ≥6 降 2、≥10 降 2、>120/>150 各降 2）；⑲ ~~收口 `solve_dir_lscm` 12 参并拆 `_DirLscmState` 阶段 helper~~（已完成，180 行/12 参 → 33 行/5 参；19 组旧版场景逐值一致，参数 ≥6/≥10 各降 1，>120/>150 各降 1）；⑳ ~~收口 `pack_charts_global` / `calibrate_chart_density` 参数并拆状态类阶段 helper~~（已完成，151 行/14 参 → 27 行/3 参，145 行/12 参 → 31 行/3 参；31 组旧版场景含错误路径逐值一致，参数 ≥6 降 2、≥10 降 2，>120 降 2、>150 降 1）；㉑ ~~收口 `semantic_audit` 14 参并拆 `_SemanticAuditState` 阶段 helper~~（已完成，131 行/14 参 → 24 行/4 参；12 组旧版场景含错误路径逐值一致，参数 ≥6/≥10 各降 1，>120 降 1）；㉒ ~~收口 `repair_illegal_charts` / `nudge_degenerate_faces` 参数并拆状态类阶段 helper~~（已完成，131 行/10 参 → 24 行/4 参，116 行/12 参 → 28 行/5 参；20 组旧版场景含错误/verbose 路径逐值一致，参数 ≥6 降 2、≥10 降 2，>120 降 1）；㉓ ~~收口 `schedule_chart_strategy` / `evaluate_solution` 参数并拆 `_ScheduleState` 阶段 helper~~（已完成，71 行/15 参 → 17 行/6 参，15 参/10 参均收口为 params 映射 + 关键字覆盖；15 组旧版场景逐值一致，参数 ≥10 降 2）；㉔ ~~收口 `whole_atlas_audit` / `roundtrip_audit` 参数并拆状态类阶段 helper~~（已完成，77 行/12 参 → 11 行/4 参，69 行/13 参 → 19 行/4 参；21 组旧版场景含 scan/多边形/空网格/错误路径逐值一致，参数 ≥6/≥10 各降 2）；㉕ ~~收口 merge_engine 四个高参数入口并拆状态类阶段 helper~~（已完成，`_cross_overlap_pairs`/`evaluate_pair`/`_merge_loop`/`merge_atlas_charts` 参数 10/13/11/10 → 5/6/5/4；34 组旧版场景含 grouped/global/错误路径逐值一致，参数 ≥6 降 3、≥10 降 4；`uv_merge_engine.py` 595 行仍 ≤600）；㉖ ~~收口 `uv_transfer_surface` 两个公共入口与状态类构造，并抽取共享旧位置兼容封装（条目 55 已移除）~~（已完成，`transfer_surface`/`weld_corner_uvs`/`_SurfaceTransfer.__init__` 参数 13/10/12 → 5/4/3；24 组旧版场景含跨岛/NaN/角点咬合分支逐值一致，参数 ≥6/≥10 各降 3；`uv_params` 升为 20 个模块依赖的 L0）；㉗ ~~拆 `uv_gate_tier._l1_checks` 状态类阶段 helper 并收口 `gate_tier` 参数~~（已完成，`_l1_checks` 140 行 → 4 行入口 + `_L1ChecksState` 两阶段 helper，`gate_tier` 8 参 → 4 核心 + params；37 组旧版场景含覆盖诊断/预算截断/错误路径逐值一致，参数 ≥6 降 1、>120 降 1；`dup_groups=0`）；㉘ ~~收口 `uv_strand_cut` 的 `longitudinal` / `generate` 参数~~（已完成，8/12 参 → 4/5 核心 + params，16 组旧版场景含 mock 依赖/错误路径逐值一致，参数 ≥6 降 2、≥10 降 1）；㉙ ~~收口 `uv_incremental_weld.solve_local_uv` 参数并拆 `_LocalUvState` 阶段 helper~~（已完成，128 行/11 参 → 16 行/5 参，拆准备/局部旋转/装配系统/迭代 4 个 helper，最大 77 行；23 组旧版场景含 `m==0`/冻结节点/接缝目标/错误路径逐值一致，参数 ≥6 降 1、≥10 降 1、>120 降 1）；㉚ ~~收口 `uv_reuse_metrics.face_reuse` / `seam_breakage` 参数~~（已完成，两者 10 参 → 6 核心 + params 映射/关键字/旧位置兼容；13 组旧版场景含 transfer 注入/`atlas_new`/空网格/错误路径逐值一致，参数 ≥10 降 2）；㉛ ~~收口 `uv_incremental_weld` 刚体预对齐链 `_search_legal_alpha` / `_fit_component_pair` / `_align_component_group` / `rigid_prealign_uv` 参数~~（已完成，8/9/11/8 参 → 5/5/3/5 核心 + params 映射/关键字覆盖；`_align_component_group` 以 `_ComponentMeshContext` 聚合上下文；19 组旧版场景含旋转/剪切/三岛/多组/缺参逐值一致，参数 ≥6 降 4、≥10 降 1）；㉜ ~~收口 `uv_regen.regen` / `uv_swap.run_swap` 入口参数~~（已完成，两者 12 参 → 2/4 核心 + params 映射/关键字覆盖；18 组旧版场景含引擎分支/打包/错误输出/统计解析逐值一致，参数 ≥6 降 2、≥10 降 2；同时并入远端并行 `uv_auto_plan` 收口后的现场指标，参数 ≥6 再降 2）；㉝ ~~收口 `uv_semantic_seam.cylinder_strip_uv` / `run_blender_lscm_unwrap` 参数~~（已完成，9/10 参 → 3/4 核心 + params 映射/关键字覆盖；14 组旧版场景含半径模式/子网格/Blender mock/缺 Blender/空输出逐值一致，参数 ≥6 降 2、≥10 降 1）；㉞ ~~收口 `uv_semantic_direction.build_growth_field` 参数~~（已完成，7 参 → 3 核心 + params 映射/关键字覆盖；11 组旧版场景含默认根种子/显式根/空根/域外根/fallback/子网格逐字段一致，过度位置参数错误均保持 TypeError，参数 ≥6 降 1）；㉟ ~~拆 `uv_island_coarsen.main` 的 CLI 解析/校验/加载/求解/报告阶段 helper~~（已完成，191 行 → 18 行编排 + 6 个 helper，最大 72 行；39 组 CLI 旧/新快照含 35 组参数校验/错误路径与 4 组成功 OBJ/报告/输出逐字段一致，`>120`/`>150`/`main>80` 各降 1）；㊱ ~~拆 `uv_swap_blend.main` 的 UV 写回/棋盘图/烘焙配对与贴图输出 helper~~（已完成，148 行 → 28 行编排 + 5 个 helper，最大 43 行；11 组伪 `bpy` 旧/新快照含无 UV 层/已有层/棋盘/单贴图/多 PBR/自定义贴图/fallback 匹面/异常路径的输出、统计 JSON、UV 数据与保存图像逐字段一致，`>120`/`main>80` 各降 1）；㊲ ~~拆 `uv_shot.main` 的 checker/tex/heat 命令执行 helper~~（已完成，86 行 → 37 行编排 + 3 个执行 helper，最大 23 行；9 组旧/新快照含单/多图 checker、keep、单/多贴图、heat/json、参数错误逐字段一致，`main>80` 降 1）；㊳ ~~收口 `uv_semantic_hair.merge_round` 参数~~（已完成，8 参 → 4 核心 + params 映射/关键字覆盖；11 组旧版场景含成功合并/拒绝翻转/单岛/旋转输入/缺参/重复赋值/未知关键字逐字段一致，参数 ≥6 降 1）；㊴ ~~收口 `uv_semantic_check.needle_stats` 参数~~（已完成，6 参 → 3 核心 + params 映射/关键字覆盖；10 组旧版场景含默认/自定义分辨率与阈值/退化面/外部数组/空网格/缺参/重复赋值/未知关键字逐字段一致，参数 ≥6 降 1）；㊵ ~~收口 `uv_atlas_match.match` 参数~~（已完成，6 参 → 2 核心 + params 映射/关键字覆盖，保留旧版未知关键字/过多个数错误文案；15 组旧版场景含默认/自定义/失配/纯黑/无 UV/缺文件/重复赋值逐字段且可视化哈希一致，参数 ≥6 降 1）；㊶ ~~收口 `uv_migration_pipeline.source_gate_for_uvc` 参数~~（已完成，6 参 → 4 核心 + params 映射/关键字覆盖，保留旧版未知关键字/过多个数错误文案；13 组旧版场景含默认/自定义分辨率/映射证据/位置参数/重复赋值/缺参逐字段一致，参数 ≥6 降 1）；㊷ ~~收口 `uv_semantic_hair.orient` 参数~~（已完成，6 参 → 5 核心 + params 映射/关键字覆盖，保留旧版未知关键字/过多个数错误文案；12 组旧版场景含默认/旋转开关/位置参数/重复赋值/缺参逐字段一致，参数 ≥6 降 1）；㊸ ~~收口 `uv_strand_cut.align` 参数~~（已完成，6 参 → 5 核心 + params 映射/关键字覆盖，保留旧版未知关键字/过多个数错误文案；14 组旧版场景含默认/前向数组/无共同朝向/位置参数/重复赋值/缺参逐字段一致，参数 ≥6 降 1）；㊹ ~~收口 `uv_strand_cut.cluster` 参数~~（已完成，7 参 → 5 核心 + params 映射/关键字覆盖，保留旧版未知关键字/过多个数错误文案；15 组旧版场景含默认/翻转方向/span/forward/位置参数/重复赋值/缺参逐字段一致，参数 ≥6 降 1）；㊺ ~~收口 `uv_weld_reference.extract_patch` 参数~~（已完成，6 参 → 5 核心 + params 映射/关键字覆盖，保留旧版未知关键字/过多个数错误文案；12 组旧版场景含默认/切口目标长度/位置参数/重复赋值/缺岛错误逐字段一致，参数 ≥6 降 1）；㊻ ~~收口 `uv_weld_reference.write_patch_obj` 参数~~（已完成，6 参 → 5 核心 + params 映射/关键字覆盖，保留旧版未知关键字/过多个数错误文案；12 组旧版场景含默认/自定义名称/位置参数/重复赋值/缺参逐字段一致，参数 ≥6 降 1）；㊼ ~~收口 `uv_shot.render_checker` 参数~~（已完成，7 参 → 2 核心 + params 映射/关键字覆盖，保留旧版未知关键字/过多个数错误文案；18 组旧版场景含默认/全参数/裁剪/Blender缺失/渲染失败/重复赋值/缺参逐字段且命令参数一致，参数 ≥6 降 1）；㊽ ~~收口 `uv_shot.render_textured` 参数~~（已完成，8 参 → 4 核心 + params 映射/关键字覆盖，保留旧版未知关键字/过多个数错误文案；18 组旧版场景含默认/全参数/位置参数/Blender缺失/渲染失败/重复赋值/缺参逐字段且命令参数一致，参数 ≥6 降 1）；㊾ ~~收口 `uv_shot.draw_heat` 参数~~（已完成，7 参 → 2 核心 + params 映射/关键字覆盖，保留旧版未知关键字/过多个数错误文案；15 组旧版场景含默认/标签/裁剪/全参数/位置参数/重复赋值/缺参逐字段且输出图像像素一致，参数 ≥6 降 1）；㊿ ~~拆分 `uv_transfer_surface` 几何/IO 基元到 `core/uv_transfer_geom`~~（已完成，648 行 → 565 行（并入远端并发聚类拆分后 572 行），7 个纯函数下沉 core 并由原模块重导出；14 组旧/新快照含 OBJ 输出、NaN 错误、重心/最近点/共面/岛/法线/策略、迁移与咬合分支逐值一致；`files_gt_600` 5→4、`func_args_ge_6` 51→50）；51. ~~拆分 `uv_gate_tier` L0/L1 检查到 `core/uv_gate_checks`~~（已完成，906 行 → 542 行，16 个纯检查/证据函数下沉 core 并由原模块重导出；保留 `_face_3d_area` 可注入钩子以兼容既有 patch 语义；17 组旧/新快照含 L0/L1/L2、覆盖诊断、源闸门与错误路径逐字段一致；`files_gt_600` 4→3、`func_args_ge_6` 50→49）；52. ~~拆分 `uv_global_pack` 密度标定与掩膜原语到 `core/uv_density_layout`~~（已完成，990 行 → 587 行，16 个函数/状态类下沉 core 并由原模块重导出；17 组旧/新快照含掩膜、密度标定、区域权重、排料、搜索与错误路径逐值一致，耗时字段除外；`files_gt_600` 3→2、`func_args_ge_6` 49→48）；53. ~~拆分 `uv_island_coarsen` 与 `uv_incremental_weld` 为阶段子模块~~（已完成：`uv_island_coarsen.py` 3,213→169 行，拆到 `uv_island_{base,body,local,prog,arap,slitcap,unwrap,merge,cli}.py`；`uv_incremental_weld.py` 1,963→104 行，拆到 `uv_weld_{topology,metrics,rigid,local,closure,orch,cli}.py`；公共/私有符号全部门面重导出，测试 patch 兼容通过 `uv_facade_attr` 动态回查；双模块原有 59+26 项测试全部通过，`files_gt_600` 2→0、`dup_groups=0`）；54. ~~收口 5 个 ≥10 参数函数的上下文对象~~（已完成：`crease_paths`/`joint_release` 使用 `CutPathContext`，`body_exchange`/`trim_slits`/`elastic_cap_fit` 使用 `BodyExchangeContext`/`TrimSlitsContext`/`ElasticCapContext`，门面同步导出；调用方与测试更新，现有 59+13+59+26 项脚本回归通过，`func_args_ge_10` 5→0、`func_args_ge_6` 48→44）；55. ~~清理旧位置参数兼容层~~（已完成：`tools/uv` 41 个公共入口与 `core` 9 个公共入口及 2 个 `from_call` 内部入口移除旧位置可变参数、兼容键表与共享兼容绑定函数；配置统一为 `params=` 映射（从 `**options` 提取）与关键字覆盖，旧位置参数自然触发 `TypeError`；同步迁移仓库内生产调用、CLI/selftest 和测试断言，恢复 `tools/uv/uv_semantic_core` 对 `load_obj_vt/vn/vtn` 的门面导出；`func_args_ge_6` 保持 44、`func_args_ge_10` 保持 0，全量 pytest 441 passed + 23 subtests 及全部脚本测试通过）；56. ~~把 `core/uv_*.py` 纳入 UV 架构审计~~（已完成：`uv_arch_audit` 以 `core_*` 前缀扫描 core UV 文件并支持 `allowed_core_cycles` 检查；起始快照为 24 文件 / 9,676 行 / >600 行 3 个 / ≥6 参 57 个 / ≥10 参 3 个 / >120 行 2 个 / >150 行 1 个 / main>80 行 1 个，后续只允许收紧）；57. ~~拆 `core/uv_legalize.py`（1,893 行）为职责子模块~~（已完成：门面 48 行 + `uv_chart_partition` 251 / `uv_chart_repair` 382 / `uv_overlap_audit` 488 / `uv_overlap_relocate` 380 / `uv_atlas_io` 286 / `uv_atlas_pipeline` 159；新增 `uv_legalize_compat` 仅 19 行用于调用时解析门面属性，保持 `_raster_occupancy`、`_find_free_shifts`、`_REPAIR_CROSS_PAIR_LIMIT`、`write_uv_obj`、`_same_geometry`、`whole_atlas_audit`、`_whole_chart_aggregate` 的旧 patch 路径生效且无静态 import 环；`core_files_gt_600` 3→2、core import 环 0、重复组 0；与 `test_uv_legalize` / `test_uv_arch_refactor` / `test_uv_local_rewrap_atlas` / `test_texgen` 91 passed + 6 subtests 及全量 UV pytest 439 passed + 23 subtests 通过）；每完成一步用 `--write-baseline` 收紧基线并保留旧/新回归证据；58. ~~拆 `core/uv_minimal_repair.py` 的局部自交松弛子模块~~（已完成：`uv_minimal_repair.py` 737→400 行，抽出 `core/uv_relax_local.py` 354 行承载 `relax_self_overlaps` 及局部松弛参数/状态/sweep/回滚验证；原模块保留并重导出全部符号，入口与调用方兼容；`core_files_gt_600` 2→1，core import 环 0、重复组 0；`test_uv_minimal_repair.py` / `test_uv_metric_terms.py` / `test_core_shared_uvpolicy.py` / `test_uv_obj_attrs.py` 36 passed）。 59. ~~收口 core 长函数与高参数入口~~（已完成：`uv_seam_metrics.measure` 144 行/8 参 → `params` 配置 + 5 个职责 helper（拓扑字段/可见性字段/汇总/焊接输入/岛根与畸变）；`uv_peek.main` 170 行 → 约 10 行编排 + 数据构建/打印/判词/纹理扫描/重叠扫描 helper；`uv_injectivity.audit_faces` 11→6 参、`uv_overlap_relocate._verified_chart_translation` 11→8 参、`uv_policy.evaluate_uv` 10→5 参，均以 `params=` 映射 + 关键字覆盖保持既有调用兼容；`core_funcs_gt_120` 2→0、`core_funcs_gt_150` 1→0、`core_main_gt_80` 1→0、`core_func_args_ge_10` 3→0、`core_func_args_ge_6` 57→55，`core_files_gt_600` 保持 1（`uv_injectivity` 600 行边界）；相关脚本/回归 11/11、16/16、68 passed 等通过）。 60. ~~拆 `core/uv_terms.py` 注册表数据到 `core/uv_terms_catalog.py`~~（已完成：674→122 行，数据 565 行由 catalog 承载；`uv_terms` 保留查询/校验/markdown 渲染并重导出 `METRICS`/`ALIASES`/`API_KEYS`/`DIAGNOSTIC_KEYS`/`STRUCTURAL_KEYS`/`KEY_PREFIX`，保留 `python core/uv_terms.py` 直跑；`test_uv_metric_terms.py` 18 passed；`core_files_gt_600` 1→0、core import 环 0、重复组 0）。 61. ~~拆 `tools/uv/uv_area_budget.py` 渲染逻辑到 `tools/uv/uv_area_budget_render.py`~~（已完成：600→435 行，渲染模块 177 行承载 `_views`/`_AREA_RAMP`/`_area_color`/`_load_render_fonts`/`_ViewRenderer`/`_draw_shell_labels`/`_draw_area_legend`/`render_png`；CLI/JSON/PNG 语义不变；相关测试 26 passed，直跑 CLI 生成 PNG/JSON 通过；`files_gt_600` 保持 0、`bare_uv_import_files` 保持 24）。
