# UV 模块架构与修改标准

本文件是 `uv/` 的架构测绘、体检结论与**可执行的修改标准**。任何对 `uv/*.py` 的改动在提交前都应满足这里的规则，并跑通文末的检查命令。

## 1. 架构测绘（当前快照）

统计口径：`uv/*.py`（不含 `__init__.py`），由 `python3 infrastructure/lint/uv_arch_audit.py --json <out>` 现算；快照基线存于 `uv/architecture_baseline.json`。

- 规模：**67 个模块，26,007 物理行**；中位文件 282 行，>600 行文件 8 个（最大 `uv_island_coarsen.py` 2,461 行）。
- 入口：**45/67 带 CLI `main`**；其中 10 个 `main` 超过 80 行。
- 函数：**772 个函数/方法**（含嵌套与类方法）；参数 ≥6 的 171 个（≥10 的 49 个），>120 行的 27 个（>150 行的 15 个）。
- 依赖：uv 内部 import 边 **54** 条，涉及 21 个模块；核心汇点 `uv_semantic_core`（14 个调用方）、`uv_injectivity`（12）、`uv_legalize`（9）；存在 1 个 import 环 `uv_legalize ↔ uv_merge_engine`。
- 调用形态：58/67 在模块内做 `sys.path.insert`；24 个文件使用裸 `import uv_*`，另有 56 处 `from uv import ...`，两套导入风格并存；38 个文件用 argparse，另有 17 个手写 argv 解析候选。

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
   uv_semantic_core, uv_injectivity, uv_chart_merge, uv_winding, uv_defect_probe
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

允许的例外只有 `uv/architecture_baseline.json` 中 `allowed_cycles` 明确登记的环；当前只有 `uv_legalize ↔ uv_merge_engine` 一处债务，触碰任一侧时应改为单向依赖或都改为函数内延迟 import，并更新基线。

## 2. 架构体检结论（为什么需要这些规则）

### 2.1 重复实现（必须停止增长，触碰时归并）

现有扫描交叉验证（`dupfunc_scan.py --nested`、`dupe_audit.py --dir uv`、`samename_scan.py` 与 AST 归一化）：

- **精确/改名克隆**：
  - `_weld`（15 行）：`uv/uv_reuse_metrics.py:71` 与 `uv/uv_transfer_surface.py:138` 完全相同；`corner_uv` 内嵌 5 行同样重复。
  - `read_obj`（10 行）：`uv/uv_regen.py:49` 与 `uv/uv_swap_core.py:14` 完全相同（都应只保留 core adapter）。
  - `_signed_area`（3 行）：`uv/uv_local_rewrap.py:27` 与 `uv/uv_transfer_surface.py:462`。
  - 并查集 `find`（5 行）至少 3 处：`uv/uv_incremental_weld.py:81`、`uv/uv_island_coarsen.py:75`、`uv/uv_transfer_surface.py:495`（台账已登记为例外，但新代码不得再抄第四份）。
  - 手写 argv 解析窗口：`uv/uv_pack_groups.py:29-...` 与 `uv/uv_weld_pack.py:37-...` 多处逐行相同。
- **语义重复（不同名/不同输入形状）**：
  - 三角面积公式至少 7 种写法：`uv_injectivity._tri_area2`、`uv_overlap.tri_area2`、`uv_legalize._signed_uv_area_pts`、`uv_local_rewrap._signed_area`、`uv_minimal_repair._polygon_signed_area`、`uv_incremental_weld._tri_signed_area2`、`uv_transfer_surface._signed_area`，另有 3D 版 `uv_seam_metrics.face_areas3`、`uv_reuse_metrics._face_areas3`、`uv_minimal_repair._face_area3`、`uv_defect_probe._face_areas`。其中 2D signed 与 3D 面积是不同契约，但同一坐标系内应只有一个规范实现。
  - OBJ 读取有 **8 个入口、4 套返回契约**：`uv_chart_shape.load_obj`、`uv_from_2kpbr.load_obj`、`uv_seam_metrics.load_obj`、`uv_semantic_core.load_obj` 返回形状各不相同；`uv_regen.read_obj`、`uv_swap_core.read_obj` 返回 1-based；`uv_transfer_surface.read_obj_uv` 是唯一仍手写逐行解析的 OBJ reader（缺 vt 记 NaN）；`uv_atlas_match.read_obj_uv` 也独立解析。这是“调用难度”的头号来源。
- 重复扫描基线：跨文件归一化克隆 **4 组 / 5 份冗余**（`dup_groups=4`, `dup_excess=5`）；新增必须为 0，触碰重复对时优先抽到 L0/`core.mesh_io`，不能复制到第三处。

### 2.2 单函数多功能 / 参数爆炸

高风险函数（`style_census.py --tree uv` + AST 复核）：

| 函数 | 行数 | 参数 | 问题 |
|---|---:|---:|---|
| `uv_incremental_weld._incremental_seam_weld_impl` | 352 | 15 | 同时做拓扑模拟、配对、拟合、对齐、合法性搜索、回退；嵌套 depth 5 / 79 分支 |
| `uv_island_coarsen.merge` | 292 | 31 | 31 个参数把策略/几何/优化开关全暴露；depth 6 / 92 分支 |
| `uv_minimal_repair.relax_self_overlaps` | 258 | 11 | 局部修复 + 冲突检测 + 迭代控制 + 回退混在一起；depth 8 / 62 分支 |
| `uv_injectivity.find_overlaps` | 243 | 7 | 候选生成、宽相/窄相、精确重叠判定、结果聚合同函数 |
| `uv_island_coarsen.multi_arap` | 227 | 15 | 优化器循环与约束装配耦合；depth 9 / 74 分支 |
| `uv_global_pack.search_pack_target_uvarea` | 188 | 17 | 搜索策略、目标估计、打包校验混排 |
| `uv_legalize.legalize_atlas_pipeline` | 100 | 24 | 端到端编排 7 个阶段，用 24 个参数透传，编排阅读成本高 |
| `uv_area_budget.main` / `uv_peek.main` / `uv_island_coarsen.main` | 189 / 170 / 162 | 0 | CLI 编排与业务逻辑/IO 混合 |

全模块：参数 ≥6 共 171 个函数、≥10 共 49 个；>150 行函数 15 个；10 个 `main` >80 行。新代码放任这些形状会继续放大理解成本。

### 2.3 调用难度 / 编排理解难度

- 58/67 模块执行 `sys.path.insert`；`from uv import`（56 处）与裸 `import uv_*`（63 处 / 24 文件）并存，导致同一模块不同调用方式、import 顺序敏感、测试需要手工补 `sys.path`。
- OBJ 读取 8 个入口、4 套契约（见 2.1），调用方必须先读实现才能知道返回 tuple 顺序与缺 vt 哨兵值（`-1` / `0` / `NaN`）。
- 45 个可执行入口中 38 个用 argparse、其余手写 argv 循环或 `opt()`，退出码/输出格式不统一。例如 `uv_pack_groups` 与 `uv_weld_pack` 复制同一段手写解析。
- 编排文件体量大：`uv_island_coarsen.py`（2,461 行 / 65 函数）、`uv_legalize.py`（1,721 行 / 49 函数）、`uv_incremental_weld.py`（1,529 行 / 29 函数）单文件同时含常量/原语/求解器/CLI，阅读一个功能需要在 2,000+ 行里跳转。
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
- `uv/` 内新增引用统一用 `from uv import ...` 或 `from uv.xxx import ...`；**禁止新增裸 `import uv_*` / `from uv_* import`**（现有 24 个文件记入基线，只能减少）。
- **禁止新增 `sys.path.insert`** 到 `uv/*.py`（现有 58 个文件记入基线，只能减少）；新入口通过包调用 `python3 -m uv.<module>` 或复用已有启动器。
- 只能向下依赖：L0 不得 import L1/L2/L3；L1 不得 import L2/L3；L2 不得 import L3 的 CLI；禁止新增 import 环。唯一允许环为 `uv_legalize ↔ uv_merge_engine`（基线登记）；新环直接失败。
- L2 编排函数只做“参数归一化 → 调 L1/L0 → 结果摘要”，不得内嵌几何/优化算法（需要时抽成 L1 函数）。

### R4 去重与单一真源
- 写新函数前先搜索既有实现：`core/mesh_io.py`、`core/si_geom.py`、`uv/uv_semantic_core.py`、`uv/uv_injectivity.py`、`uv/uv_legalize.py`，并在 PR 说明“复用了谁/为何不能复用”。
- 每个数学公式（2D signed area、2D abs area、3D tri area、polygon fan area、union-find）只允许一个规范实现；不同输入形状用薄 adapter，不得复制公式。新并查集优先 `core.topo`；确需局部实现必须登记 `topo_uf_sites.json` 且不得成为第四份拷贝。
- OBJ 解析只允许 `core.mesh_io.load_obj_uv_tri` / `load_obj_vt`（或 `core.objfile`）；`uv/` 内禁止新增手写 `v/vt/f` 行解析器；本地 `load_obj`/`read_obj` 只能是显式契约 adapter 且不得增加入口数量（当前 8 个为上限）。
- `dup_groups`/`dup_excess` 不得高于基线；触碰任一重复对时优先归并到共享模块，而不是复制到第三处。

### R5 CLI 与入口
- 新 CLI 必须：`argparse` 定义参数；`def main(argv=None) -> int`；退出码 `0` 成功 / `1` 判定不通过或业务拒绝 / `2` 用法或输入缺失；业务逻辑委托给可单测函数。
- 禁止手写 `while i < len(argv)` 解析循环；禁止在 `main` 内新增超过 80 行的流程（拆 `run_*` 函数）。
- 参数默认值来自 `criteria/*.json` 的，必须走统一参数归一化函数并校验范围/有限数；不允许散落 `int(p["..."])`。

### R6 测试与度量
- 任何行为改动必须新增/更新对应测试并跑通相关 pytest/脚本测试；纯重构必须在同一缓存/夹具上给出“旧版 vs 新版逐位或逐字段一致”的证据。
- 改动涉及迁移/门禁默认参数、阈值或算法时，必须同时更新 `criteria/` 与 `uv/` 相关报告中的口径；不得只改代码不改标准。
- 提交前必须通过：`python3 infrastructure/lint/uv_arch_audit.py --check`、`python3 toollint.py`、相关测试。

### R7 基线、豁免与评审
- 基线唯一载体：`uv/architecture_baseline.json`。**只有在完成结构治理（删重复/拆函数/去环）后**才允许运行 `--write-baseline` 刷新；禁止为通过 CI 调高基线。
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
| 模块 / 行数 | 67 / 26,007 | 新模块不计入坏味道，但受 R1 ≤600 行约束 |
| >600 行文件 | 8 | 优先拆 `uv_island_coarsen`、`uv_incremental_weld`、`uv_legalize` |
| 参数 ≥6 / ≥10 函数 | 171 / 49 | 新函数 >6 参数必须用配置对象；先从 31 参 `merge`、24 参 `legalize_atlas_pipeline` 收口 |
| >120 />150 行函数 | 27 / 15 | 优先拆 `_incremental_seam_weld_impl`(352)、`merge`(292)、`relax_self_overlaps`(258) |
| main >80 行 | 10 | 首拆 `uv_area_budget`(189)、`uv_peek`(170)、`uv_island_coarsen`(162) |
| `sys.path.insert` 文件 | 58 | 新模块禁止；存量按目录逐步改包导入 |
| 裸 `uv_*` import 文件 | 24 | 新代码禁止；触碰旧文件顺手迁 `from uv import` |
| OBJ reader 函数 | 8 | 新代码只用 `core.mesh_io`；手写解析器仅 `uv_transfer_surface.read_obj_uv` 一处存量 |
| 归一化重复组 / 冗余份 | 4 / 5 | `_weld`、`read_obj`、`corner_uv`、并查集 `find`；下一轮优先归并 `_weld`/`read_obj`/`_signed_area` |
| import 环 | 1 | `uv_legalize ↔ uv_merge_engine`；触碰时拆除并删除 `allowed_cycles` 条目 |

**下一轮治理顺序建议**：① 把 `_weld`/`corner_uv`/`_signed_area` 与 OBJ 读取 adapter 收到单一真源（减少 5 份重复 + 降低调用难度）；② 拆 `uv_island_coarsen.merge` 与 `uv_incremental_weld._incremental_seam_weld_impl` 的参数对象/阶段函数；③ 拆 `uv_legalize ↔ uv_merge_engine` 环；每完成一步用 `--write-baseline` 收紧基线并保留旧/新回归证据。
