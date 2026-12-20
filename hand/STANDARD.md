# hand/ 手部与手指几何绑定族标准

## 1. 定位
`hand/` 处理手指骨与手部区域几何、手掌贴附/蹼部处理、手部姿态与近距离视图、手指计数与几何守卫。规则入口为 `hand_gate.py`、`hand_geo_guard.py`。

## 2. 边界
- 手指骨/手部几何判定集中在 `hand_finger_bones.py`、`hand_region.py`、`hand_geo_guard.py`；其他脚本调用这些共享实现。
- 手部族不接管整身骨架或绑定流程；需要骨架/权重能力时调用 `core/` 与 `bind/` 的公共接口。
- 手部新增检查必须接入 `hand_gate.py` 或对应 `tests/test_hand_*.py`。
- 共享实现单源：`hand_finger_count.py`、`hand_geo_guard.py`、`hand_views.py` 是 `core/hand_*.py` 的兼容转发壳，不在 `hand/` 内复制实现。

## 3. 架构测绘（当前快照）

口径：`hand/hand_*.py`，不含 `__init__.py`；由 `python3 infrastructure/lint/style_census.py --tree hand` 现算。

- 规模：**20 个模块 / 2,675 行**；其中 **17 个业务/公共模块 + 3 个 core 兼容壳**（`hand_chain_common.py`、`hand_web_common.py`、`hand_stub_common.py`）。
- 函数：**138 个**；`main > 80 行` **0/12**（`hand_dead_probe` 66、`hand_closeup` 49；`hand_gate` 已改造成 `main(argv=None)` + 阶段函数）。
- 最大文件：`hand_finger_bones.py`(281 行，仍在 300 行预算内)、`hand_gate.py`(245)、`hand_dead_probe.py`(224)、`hand_accept.py`(208)、`hand_closeup.py`(191)、`hand_follow.py`(188)。
- 导入形态：原 4 个阻塞模块 `hand_gate.py`、`hand_dead_probe.py`、`hand_fit.py`（`bpy`）与 `hand_region.py`（`mathutils`）已加导入守卫/延迟，可在无 bpy 的纯 Python 下 import 纯 helper；运行时向量/Blender 操作仍走真实 Blender。
- 重复扫描：`style_census` 近重复函数体 0 组 / 0 函数；`dupe_audit` 只命中 CLI 引导、`ensure_utf8_stdio` 等短样板，无算法重复。
- 特殊形态：`hand_gate.py` 已消除 import 期执行并改为 `main(argv=None)`；`hand_fit.py` 保留 `run()` 入口，内部拆为 `side_record`/`side_weights`；`hand_dead_probe.py` 环境变量改为运行时 `parse_env`，不再在 import 期读 `SIDE/DISP/PAD`。

## 4. 测试体检

基线验证：`testrun.py` hand 相关 22 文件 **18 PASS / 4 SKIP**（SKIP 为 `test_hand_views.py`、`test_hand_finger_bones_smoke.py`、`test_hand_web_smoke.py`、`test_hand_phase4_smoke.py`；真实 Blender 均已跑通）；`test_snapshot.py` 需要外置参照 blend，本工作区实际跳过，不算覆盖。

| 模块 | 现有测试 | 覆盖判断 | 拆分前还缺什么 |
|---|---|---|---|
| `hand_accept.py` | `test_hand_accept.py`（overall/min_cover/选项/行组装）、`test_hand_web_smoke.py`（真实 Blender） | 纯判据与主流程冒烟已覆盖 | 真实资产五条判据阈值仍需实测 |
| `hand_finger_bones.py` | `test_hand_finger_bones.py`（纯 helper 全覆盖）、`test_hand_finger_bones_smoke.py`（真实 Blender 合成夹具） | 纯函数与主流程冒烟均已覆盖 | 真实资产夹具的建骨自验阈值仍需实测 |
| `hand_pose.py` | `test_hand_pose.py`（`parse_curl`/`rest_co`）、`core.hand_curl` | 纯函数较完整 | `_smooth_weights` 与姿势/读数主流程无单测 |
| `hand_web_blend.py` | `test_hand_web_blend.py`（`classify_edge`/选项）、`test_hand_web_smoke.py`（真实 Blender） | 纯逻辑与主流程冒烟已覆盖 | 真实资产阈值仍需实测 |
| `hand_web_cut.py` | `test_hand_web_cut.py`（`is_web_face`/选项）、`test_hand_web_smoke.py`（真实 Blender） | 纯判定与主流程冒烟已覆盖 | `--fill` 复杂切口与真实资产仍需实测 |
| `hand_follow.py` | `test_hand_follow.py`（ratio/verdict/选项/分区/位移统计/指标汇总）、`test_hand_web_smoke.py`（真实 Blender 三路对照+抓握） | 纯函数与主流程冒烟已覆盖 | 真实资产跟随率阈值仍需实测 |
| `hand_joint_ring.py` | `test_hand_joint_ring.py`（chain_split/plane_select/选项/权重分区/关节平面）、`test_hand_web_smoke.py`（真实 Blender 细分 144→320、权重保留、curl 判据） | 纯几何与主流程冒烟已覆盖 | 真实资产关节窗口/阈值仍需实测 |
| `hand_closeup.py` | `test_hand_closeup.py`（world_verts/axes_of/hand_center/选项解析/左右符号）、`test_hand_phase4_smoke.py`（真实 Blender 6 视角出图 + JSON/清单）、`test_family_ownership.py` | 纯取景函数与真实渲染主流程已覆盖 | 真实资产画幅/构图阈值仍需实测 |
| `hand_stub_mound.py` | `test_hand_stub_mound.py`（`mound`）、`test_hand_stub_common.py`、`test_hand_web_smoke.py`（真实 Blender 选管/写回/重数/JSON） | 纯仿射、选管与主流程冒烟已覆盖 | 真实六指资产阈值仍需实测；径向行为见 §8 |
| `hand_stub_del.py` | `test_hand_stub_common.py`、`test_hand_web_smoke.py`（真实 Blender bmesh 删面 24/洞口环 8 点塌 1/重数） | 共享选管与主流程冒烟已覆盖 | 真实六指资产并指形态需实测 |
| `hand_gate.py` | `test_hand_gate.py`（选骨/权重/指标/门禁边界/归属审计）、`test_hand_phase4_smoke.py`（真实 Blender 正常放行、commit 不一致、mask skew、A0 判红 8/10、缺参） | 纯 helper 与主流程正常/异常分支已覆盖 | 真实资产异常 mask/骨架阈值仍需实测 |
| `hand_dead_probe.py` | `test_hand_dead_probe.py`（命名/环境/控骨/盒选点/位移分类/权重归因）、`test_hand_phase4_smoke.py`（真实 Blender 正常归因、约束静音、hand_fk 控制骨、EXCITATION_INERT） | 纯 helper 与主流程正常/控制骨/约束分支已覆盖 | 真实 rigify IK/约束驱动资产仍需实测 |
| `hand_fit.py` | `test_hand_fit.py`（手组选择/阈值/权重读取）、`test_hand_phase4_smoke.py`（真实 Blender 读数与 NO_ARMATURE） | 纯 helper 与主流程冒烟已覆盖 | 真实资产左右手缺组/多网格选择仍需实测 |
| `hand_region.py` | `test_hand_region.py`（常量/摘要/纯 import）、`test_hand_phase4_smoke.py`（真实 Blender palm_frame/mask_indices/v2/_jacobi + 合成 golden `64/da60b3dd0d3d2500`） | MASK-v1 核心已有纯测、合成 golden 与 Blender 夹具覆盖 | 真实资产 golden digest 回归仍需参照 blend（`test_snapshot.py` 缺参照时明确 SKIP） |
| `hand_finger_count`/`geo_guard`/`views` 转发壳 | `test_finger_count.py`、`test_mesh_guard.py`、`test_hand_views.py`、`test_core_shared_tools.py` | 核心实现有测试 | 转发壳只需单源别名断言，不需重复测逻辑 |

结论：**纯判据层已基本补齐，主流程层和 3 个 bpy 顶层脚本明显不完善；在补 Blender 夹具/冒烟前不能直接大拆主流程。**

## 5. 拆分规范

### R1 文件与函数预算
- 新增文件 ≤ 300 行；新增函数/方法 ≤ 80 行，硬上限 120 行；新增顶层 `main` 目标 ≤ 60 行、硬上限 80 行。
- 修改既有函数使其超过 120 行、或继续给 `main` 加职责时，必须在同次改动拆出阶段 helper；已有超限函数只允许减，不允许增长。
- 一个文件只承担一个主职责（纯几何/判据 / Blender 操作 / CLI 编排 / 报告输出四选一为主）。

### R2 参数与数据契约
- 新增/修改函数参数默认 ≤ 6 个；超过 6 个收成配置字典或小配置对象，并在入口归一化。
- 阶段 helper 用显式参数传数据（mesh/arm/verts/options），不依赖新全局变量；保留现有 `parse_kv_argv` 键名与默认值。
- 公共纯函数返回值契约写在 docstring（数组形状、单位、0/1-based、缺省哨兵）；不得悄悄改现有 JSON 字段名和 stdout 标记。

### R3 依赖方向与导入
- 允许 `hand -> core / proc_io / rigcheck_util`；禁止 `core -> hand`，禁止为了拆文件制造反向依赖或 import 环。
- 新 helper 模块不得新增 `sys.path.insert`，统一写 `from hand import ...` / `from hand.hand_xxx import ...`；既有入口脚本保留单一仓库根引导，不作为新模块模板。
- 新 helper 模块顶层不得 `import bpy` / `mathutils`；需要时在函数内延迟导入，或让纯函数只接收 numpy 数组；入口脚本保留 `try: import bpy except ModuleNotFoundError`。
- 新 helper 不得复制现有 `core.hand_curl`、`core.mesh_guard`、`core.hand_finger_count`、`core.hand_views` 的实现；先搜后写。

### R4 存放归属（留在原位 / 抽 helper / 下沉 core）
| 内容 | 放在哪 | 规则 |
|---|---|---|
| CLI 入口、参数解析、打印/写盘、`sys.exit` 语义 | **留在原 `hand/hand_*.py`** | 不移动入口文件名，避免 registry/文档/调用方断链 |
| 只被一个入口使用的阶段逻辑 | **同文件私有 `_helper`** | 不新建文件、不升级公共接口 |
| 被 ≥2 个 hand 脚本复用的纯逻辑 | **新建 `hand/hand_<topic>_common.py`** | 纯 numpy/标准库，可无 bpy 单测；旧位置需要时保留 alias |
| 被 ≥2 个非 hand 域使用且无 domain 判据的纯原语 | **下沉 `core/`** | 同步评估 `tests/test_dep_direction.py`；旧路径若外部引用则加薄 shim |
| 兼容转发壳 | **保留原 `hand/*.py` 路径** | 只转发到 `core`，不在壳里写实现；不为拆分新增壳 |
| 测试 | **`tests/test_hand_*.py`（或 core 测试）** | 随归属走，不把测试塞到源码目录 |
| 报告/基准/文档 | **留原位** | 不因拆函数移动既有 JSON/报告路径；标准只维护本文件 |

### R5 行为保持与测试门槛
- 拆分前先补 characterization 测试；纯函数直接单测，bpy 主流程至少要有真实 Blender 冒烟或明确登记为未覆盖风险。
- 拆分提交只做结构变化：不改数值口径、不改输出字段、不改退出码；同一输入旧/新输出逐字段一致。
- 新增/修改 helper 必须有直接测试；不得用“测试数量增加”代替覆盖判断。相关 `testrun.py` 测试、`toollint --tier fast`、`tests/test_dep_direction.py` 必须通过。
- Blender 相关验证优先用真实 Blender：`blender -b --factory-startup --python-exit-code 1 -P <test>`；缺夹具时记录 SKIP，不得算通过。

### R6 兼容、存放与清理
- 不删除旧文件、不重命名现有入口；函数搬走后旧模块保留 re-export alias 或 shim，并加“旧路径 is 新实现”断言。
- 不移动 `hand_region.py`、`hand_gate.py`、`hand_dead_probe.py`、`hand_fit.py` 等既有路径，直到它们有测试且满足 R4 的下沉条件。
- 不新增顶层 `hand/` 子包，不把临时产物放进 `hand/`；拆分中间产物放 `tempfile.gettempdir()` 或 `tests` 夹具。
- 每次改动必须留下：改动清单、测试证据、未解决风险；无测试收益的纯机械移动应停止。

### R7 停止条件
- 连续拆分若只降低行数但没有新增可测纯函数/可复用边界，停止继续拆。
- 发现行为漂移、输出字段变化或 Blender 回归失败，先回滚该小步并补测试，不带病继续。

## 6. 拆除准备顺序（小步可回滚）

1. **Phase 0（已完成）**：补齐纯函数安全网——`follow`、`joint_ring`、`stub_mound`、`closeup` 新测试，扩展 `accept`/`pose`/`finger_bones`；记录未覆盖主流程清单。结果：相关 testrun 18 PASS / 2 SKIP，真实 Blender `test_hand_views` 8/8 PASS。
2. **Phase 1（已完成，试点）**：`hand_finger_bones.py:main` 已拆为 `_parse_options` / `_build_tubes` / `tube_path` / `rank_tube_names` / `weights_for_f` / `bone_segments` / `_create_bones` / `_assign_weights` / `_verify_positions` / `_verify_pose_leak` / `_save_outputs`；顺带修复 `names` 与 `tubes` 下标错配（原按投影排序 append 后 zip 原 tubes）。`main` 48 行，纯 helper 已补单测，真实 Blender 合成夹具跑通建骨/权重/POS/POSE/JSON。
3. **Phase 2（已完成）**：新增 `hand_chain_common.py`（纯指链/边统计/权重平滑）与 `hand_web_common.py`（bpy 上下文加载），拆 `hand_web_cut` / `hand_web_blend` / `hand_accept` 主流程；`hand_accept` 修复整身件重复追加 cross/coverage SKIP 行；`test_hand_web_smoke.py` 真实 Blender 跑通三脚本。
4. **Phase 3（已完成）**：拆 `hand_follow.py`（`segment_regions`/`displacement_stats`/`apply_follow_metrics`/驱动 helper）、`hand_joint_ring.py`（`weighted_region`/`joint_planes`/细分/保存 helper）、`hand_closeup.py`（`_parse_options`/`side_signs`）、`hand_stub_mound.py`/`hand_stub_del.py`（共享 `hand_stub_common.py` 的选项与最瘦指管选择）；`hand_web_common.py` 增 `curl_fingers`/`evaluated_world` 并让 `hand_web_cut` 复用；`test_hand_web_smoke.py` 真实 Blender 覆盖扩展为 blend/cut/accept/joint_ring/follow/stub_mound/stub_del 七脚本；`hand_stub_mound` 文档与实现（基座环径向乘 `rad`）对齐。
5. **Phase 4（已完成）**：`hand_gate.py` 改为 `main(argv=None)` + 阶段函数（`precheck_a0`/`side_metrics`/`gate_checks`/`chain_mass`/`geometry_weight_audit` 等），消除 import 期执行；`hand_dead_probe.py` 加 bpy 守卫、环境变量改 `parse_env`、`main` 拆出命名/控制骨/盒/分类/权重 helper；`hand_fit.py` 加 bpy/mathutils 守卫并拆 `pick_hand_group`/`count_weight_thresholds`/`side_weights`/`side_record`；`hand_region.py` 加 mathutils 守卫并把两版 palm_frame 共用 `_region_points`/`_build_frame`；新增 4 个纯测文件与 `test_hand_phase4_smoke.py` 真实 Blender 冒烟。
6. **暂不动**：`hand_views.py` / `hand_finger_count.py` / `hand_geo_guard.py` 转发壳；`hand_region.py` 的 MASK-v1 口径；所有既有入口文件名与报告路径。

## 7. 验证
```bash
export PYTHONPATH=/home/user/dev/_tools/pylib:$PWD
python3 infrastructure/ci/testrun.py test_hand_accept test_hand_finger_bones test_hand_pose \
  test_hand_views test_hand_web_blend test_hand_web_cut test_hand_follow test_hand_joint_ring \
  test_hand_stub_mound test_hand_stub_common test_hand_closeup test_hand_chain_common \
  test_hand_web_smoke test_hand_finger_bones_smoke test_hand_gate test_hand_dead_probe \
  test_hand_fit test_hand_region test_hand_phase4_smoke test_finger_count test_run_hand test_mesh_guard
python3 infrastructure/lint/style_census.py --tree hand
python3 infrastructure/lint/dupe_audit.py --dir hand --min 6 --mode both
python3 tests/test_dep_direction.py
python3 infrastructure/inventory/architecture_census.py check
python3 toollint.py --tier fast
# bpy 测试（真实 Blender）
blender -b --factory-startup --python-exit-code 1 -P tests/test_hand_views.py
blender -b --factory-startup --python-exit-code 1 -P tests/test_hand_web_smoke.py
blender -b --factory-startup --python-exit-code 1 -P tests/test_hand_finger_bones_smoke.py
blender -b --factory-startup --python-exit-code 1 -P tests/test_hand_phase4_smoke.py
```

## 8. 已知风险（拆分前必须记住）
- `hand_gate.py` / `hand_dead_probe.py` / `hand_fit.py` 的 bpy 导入已守卫、可纯 import，但实际加载 blender 文件/姿态/网格仍需真实 Blender；`hand_region.py` 的 mathutils 已守卫，向量函数仍需 Blender mathutils。
- `hand_stub_mound.mound` 的基座环轴向坐标不变但径向会乘 `rad`（1.35×），现已在 docstring 明示并由 `test_hand_stub_mound.py` 锁定；若产品语义要求基座环完全不动，需要单独改实现并同步测试。
- `test_snapshot.py` 在本工作区没有参照 blend 时现改为打印 `TEST snapshot SKIP（缺：...，不计通过）`，并支持 `RIGCHECK_SNAPSHOT_BLEND` / `RIGCHECK_SNAPSHOT_JSON` 覆盖路径；不能把 SKIP 算作 `hand_region` 的真实资产覆盖（算法漂移已由合成 golden 回归守住）。
- 带 `main`/`run` 脚本中，`hand_finger_bones` / `hand_web_cut` / `hand_web_blend` / `hand_accept` / `hand_follow` / `hand_joint_ring` / `hand_stub_mound` / `hand_stub_del` / `hand_dead_probe` / `hand_fit` / `hand_gate` / `hand_region` / `hand_closeup` 均已有纯测 + 合成 Blender 夹具真实冒烟（`hand_pose` 被 accept 间接覆盖）；剩余差距主要是真实异常资产阈值与外部 golden 参照，而非缺少执行路径覆盖。