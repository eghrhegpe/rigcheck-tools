# C 组 UV 工具能力审计表（2026-12-19）

审计范围：`round2/worktrees/C/uv/` 下与 UV 转移 / 重展 / 测量相关的全部实现。
审计目的：判定哪些既有能力可直接复用，哪些缺口必须新建；高模→低模 UV 迁移是本次重点核查对象。

## 1. 结论先行

- **既有实现里没有任何「BVH / 最近表面点」级别的高模→低模 UV 迁移**：
  - `uv_transfer.py` 要求目标面是源面的**精确子集**（按顶点坐标键匹配，min-hit 0.98），对 Decimate 后拓扑已变的低模不适用；
  - `uv_swap_core.py` 只做**同拓扑** UV 装回（面序一致）。
- 因此 R2（Decimate + 高模表面 UV 对应迁移）需要**新建 OBJ 级表面迁移函数**：
  用 trimesh `ProximityQuery.on_surface` 取最近表面点 + 所在三角 + 重心坐标，按重心插值高模角点 UV；
  跨 chart 面逐角点迁移并记录跨缝面比例；超出距离阈值的角点标记为未覆盖。
- R4（局部重展）可复用既有 `uv_island_retry.retry` 的「只挑非法 / 缺陷岛重展、健康岛保留原 UV」骨架，
  展开器用 xatlas（纯 Python、确定性）或 Blender Smart Project；展完只替换局部岛并重新打包。

## 2. 逐模块审计

| 模块 | 能做什么 | 输入 → 输出 | 关键口径 / 限制 | C 组决策 |
|---|---|---|---|---|
| `uv_transfer.py` | Blender 内按顶点世界坐标键把源 UV 搬到目标网格；面可为源子集 | `.blend`（源+目标）→ 迁移后 `.blend`；命中率 < min-hit(0.98) 判 FAIL 不写 | 精确坐标匹配；坐标取整 5 位小数；**不做最近点 / 重心插值**；Decimate 后顶点是新的，键匹配不上 | **不复用**于 R2；仅作为「精确子集迁移」口径参考 |
| `uv_swap_core.py` | OBJ 级纯函数：读 OBJ、面键、UV 棋盘、逐面重采样、跨缝羽化、跨缝跳变测量 | OBJ / numpy 数组 → numpy 图像、掩码、缝残差读数 | **同拓扑**前提；`bake_by_faces` 按面重采样要求两套 UV 面向应；重心插值 `_bary3` 可复用 | 复用其 OBJ 读写与重心工具；迁移主链路新建 |
| `uv_regen.py` | 一条命令重出 UV：tidy → 引擎(optcuts/xatlas/smart) → pack → measure | OBJ → 带 UV OBJ + 度量 JSON | xatlas 路径走 `uv_seam_metrics.xatlas_uv`；optcuts 需 UVgami 环境；smart 走 Blender；含 `read_obj/write_obj/tidy` | 复用 `read_obj/write_obj/tidy`；R4 局部展开可借 `run_xatlas` |
| `uv_seam_metrics.py` | 缝 / UV 质量读数：片数、面积畸变分位、缝长密度、缝压折边、可见缝、UV 跳变第二口径；可选 xatlas 对照 | OBJ 或 (P,F,UVp,UV) → 度量 dict；可出布局 PNG | `measure()` 内部先按位置焊接再算；畸变按片内中位数归一；`xatlas_uv` 丢退化面后 xatlas 参数化 | **直接复用**作为 R1–R5 的既有 UV 指标尺子 |
| `uv_peek.py` | 进门检查：vt 数 / 覆盖率 / 重叠 / 退化 vt / 岛数（焊接感知双口径）；岛标签唯一实现 `uv_island_labels` | OBJ → peek JSON | 岛连通 = 共享网格边 + 两端 UV 坐标连续；rev5 口径；`uv_island_labels` 被 `measure` 调用 | 复用岛标签与 peek 读数；R4 缺陷分岛可用 |
| `uv_semantic_check.py` | 语义档位 PASS/WARN/FAIL：硬非法 / 回读稳定 / 越界 / 休眠重叠 / 针状面；输出 flipped/bad_charts/cross_chart_pairs 等 | OBJ 或 (V,VT,F,FT) → 审计 dict | 复用 `uv_legalize` 精确审计 + `uv_injectivity` 分组；res 只影响 px 读数 | **直接复用**：R4 缺陷探针 + 既有 UV 指标来源 |
| `uv_raster_coverage.py` | 1024 栅格覆盖 / 重叠 / max_stack 读数（纯 numpy） | OBJ → coverage dict | 格心采样三角；covered/overlap/max_stack/mean_stack | 复用于 texel 级覆盖与重叠读数 |
| `uv_legalize.py` | UV 合法化原语：精确审计、镜像反转、分区合法化、针状面推动、非法 chart 修复、缝切分、whole-negative 规范化 | numpy 网格 → 修复后 UV / 统计 | 1496 行；`repair_illegal_charts` / `split_charts_to_seams` 供 `uv_island_retry` 调用 | R4 修复后合法化步骤复用；不重写 |
| `uv_strand_cut.py` | v14 方向场：长发长条切分、方向对齐、局部展开、打包、打分 | Y-up 米制 OBJ → 展开布局 / 评分 | 面向头发壳；`unfold/generate/pack` 经 Blender；方向场长条切在复杂区降畸变，但全局岛数成本高 | R4 局部展开可参考；不直接搬到服装区 |
| `uv_island_retry.py` | **只重试非法岛**：挑 bad chart → Blender 批量重展 → 健康岛保留 → 合法化 → 全局打包 | OBJ → 修复 OBJ + decisions 报告 | `retry(v,uv,f,ft,work,blender,preserve)`；bad 组判定走 `legal.exact_legal`；展完按面积比回比缩放 | **R4 骨架复用**：缺陷岛识别 + 局部重展 + 保留健康 UV 的流程与其一致 |
| `uv_island_coarsen.py` | 相邻岛合并重展（实验性） | OBJ + 岛对 → 合并后布局 | 实验件；邻岛 join 网格后重展 | 备用，R4 主链路不依赖 |
| `uv_island_size.py` | UV 岛尺寸分桶统计 + 双轴汇总图 | OBJ → 尺寸统计 + PNG | 面积 / 边长分桶；`compute(obj_path)` | 备用诊断 |
| `uv_global_pack.py` | 零缩放全局刚体重排（平移 + 90° 倍数旋转，FFT 掩膜无重叠排料）；密度标定 / 目标 UV 面积估计 | 网格 + 分组 → 打包布局 | `pack_charts_global(...)`；含密度权重 / 区域选择 | R4 局部岛回排图集时可复用打包 |
| `uv_diag_viz.py` | UV 诊断三联图：贴图+线框 / 密度热力 / 空置与重叠 | GLB/OBJ → PNG | Pillow 渲染；面向人工判读 | 出图备用 |
| `uv_shot.py` | 可复现出图：棋盘对照 / 面积畸变热图 / 贴材质渲染 / 多图拼接 | OBJ / blend → PNG | `render_checker` / `render_textured` / `draw_heat` / `stitch`；Blender 后端 | **复用**做对照渲染图与热图 |
| `uv_semantic_direction.py` | 方向场 + 方向约束 LSCM 求解器（生长场 / 投影方向场 / LSCM / 径向对齐） | 网格 + 面集 → 求解 UV / 方向场 | 纯 numpy/scipy 求解；供方向场展开链 | R4 备用求解器 |
| `uv_injectivity.py` | 整图集可注入性审计：分组、重叠对扫描、面角接触判定 | 网格 → 审计对 | 被 semantic_check / legalize 调用 | 间接复用 |
| `uv_swap.py / uv_swap_blend.py` | 同拓扑装回的 CLI 胶水 + Blender 侧改 UV 层 | OBJ/blend → 装回件 | 与 `uv_swap_core` 配套 | 备用 |

## 3. 缺口与新建项（C 组）

| 缺口 | 现状 | 新建方案 | 精度 / 边界处理 |
|---|---|---|---|
| 高模→低模表面 UV 迁移 | 无；只有精确子集键匹配与同拓扑装回 | `uv/uv_transfer_surface.py`：trimesh ProximityQuery.on_surface 取最近三角 + 重心，插值高模角点 UV；逐角点落地 | 边界：低模角点超出高模包围 / 距离 > 阈值 → 标记 uncovered，不臆造 UV；跨 chart 面逐角点取 UV，记录跨缝面比例；最近点落在退化三角时回退到最近顶点 UV |
| 缺陷区域探针（供修复算子消费） | 有 semantic 审计，但没有「面级缺陷掩码 + 可序列化产物」直接给局部重展 | `uv/uv_defect_probe.py`：复用 semantic_check / seam_metrics 产出逐面掩码（翻折 / 重叠 / 严重畸变 / 越界 / 针状），导出 face-id 清单 + JSON（区域、面积占比、缺陷类型） | 阈值显式入参；产物格式：CSV(face_id, defect_type) + JSON(regions, area_frac)，可被重展算子直接消费 |
| 局部重展编排 | `uv_island_retry` 偏 Blender 批量链；缺「子网格抽出 → 展开 → 局部岛回插 → 打包」的 OBJ 级纯编排 | `uv/uv_local_rewrap.py`：抽缺陷子网格 → xatlas 局部参数化 → 按面积比归一 → 回插健康 UV 之上 → 局部打包 | 健康面 UV 原样保留；只替换缺陷岛；回插后再过一次合法化审计 |
| 复用率 / 接缝破坏率 / 重烘成本读数 | 既有尺子没有这三类 C 组专用指标 | `uv/uv_reuse_metrics.py`：逐面 + 面积加权复用率、texel 级有效命中、源缝保留 / 破坏 / 新增比例、需重烘 texel 面积占比 | 容差 α texel 显式定义（默认 1 texel @512）；口径写入报告 |

## 4. 复用 / 新建决策登记

- 直接复用：`uv_seam_metrics.measure`、`uv_peek.uv_island_labels`、`uv_semantic_check.semantic_audit`、
  `uv_raster_coverage.raster_coverage`、`uv_regen.read_obj/write_obj/tidy`、`uv_shot` 出图链、`uv_island_retry` 流程骨架。
- 新建（先 TDD 红 → 绿，配 `tests/test_*.py`）：
  1. `uv/uv_transfer_surface.py` — 表面 UV 迁移；
  2. `uv/uv_defect_probe.py` — 面级缺陷掩码探针；
  3. `uv/uv_local_rewrap.py` — 局部重展编排；
  4. `uv/uv_reuse_metrics.py` — 复用率 / 接缝破坏 / 重烘成本读数。
- 不改动：`_rigcheck` 原工作树、`full/`、`scale/` 历史基线；既有判据不降低。
