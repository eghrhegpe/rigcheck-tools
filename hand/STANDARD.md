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

- 规模：**19 个模块 / 2,391 行**；其中 **16 个业务/公共模块 + 3 个 core 兼容壳**（新增 `hand_chain_common.py`、`hand_web_common.py`）。
- 函数：**83 个**；`main > 80 行` 3/11（`hand_follow` 108、`hand_joint_ring` 97、`hand_dead_probe` 97）；`hand_finger_bones`、`hand_web_cut`、`hand_web_blend`、`hand_accept` 的 `main` 均已拆到 80 行以下。
- 最大文件：`hand_finger_bones.py`(281 行，拆分后仍在 300 行预算内)、`hand_accept.py`(208)、`hand_gate.py`(171)、`hand_pose.py`(169)、`hand_web_cut.py`(165)、`hand_closeup.py`(162)。
- 导入形态：10/14 业务模块可在无 bpy 的纯 Python 下 import；`hand_gate.py`、`hand_dead_probe.py`、`hand_fit.py` 在模块顶层直接 `import bpy`，`hand_region.py` 在顶层依赖 `mathutils`；这 4 个模块拆分前不能直接做纯 Python 单测。
- 重复扫描：`style_census` 近重复函数体 0 组 / 0 函数；`dupe_audit` 只命中 CLI 引导、`ensure_utf8_stdio` 等短样板，无算法重复。
- 特殊形态：`hand_gate.py` 没有 `main()`，在模块顶层读 `sys.argv` 并执行门禁；`hand_fit.py` 只有 `run()`；这两个文件拆分时必须先把“参数/加载/判据/输出”与顶层副作用分离。

## 4. 测试体检

基线验证：`testrun.py` 该目录相关测试 **18 PASS / 3 SKIP**；三个 SKIP 是 `test_hand_views.py`（纯 Python 缺 bpy，真实 Blender 下 8/8 PASS）、`test_snapshot.py`（需要外置参照 blend，本工作区实际跳过，不算覆盖）和 `test_hand_finger_bones_smoke.py`（真实 Blender 下跑通 12 骨/4 管/JSON/POS/POSE）。

| 模块 | 现有测试 | 覆盖判断 | 拆分前还缺什么 |
|---|---|---|---|
| `hand_accept.py` | `test_hand_accept.py`（overall/min_cover/选项/行组装）、`test_hand_web_smoke.py`（真实 Blender） | 纯判据与主流程冒烟已覆盖 | 真实资产五条判据阈值仍需实测 |
| `hand_finger_bones.py` | `test_hand_finger_bones.py`（纯 helper 全覆盖）、`test_hand_finger_bones_smoke.py`（真实 Blender 合成夹具） | 纯函数与主流程冒烟均已覆盖 | 真实资产夹具的建骨自验阈值仍需实测 |
| `hand_pose.py` | `test_hand_pose.py`（`parse_curl`/`rest_co`）、`core.hand_curl` | 纯函数较完整 | `_smooth_weights` 与姿势/读数主流程无单测 |
| `hand_web_blend.py` | `test_hand_web_blend.py`（`classify_edge`/选项）、`test_hand_web_smoke.py`（真实 Blender） | 纯逻辑与主流程冒烟已覆盖 | 真实资产阈值仍需实测 |
| `hand_web_cut.py` | `test_hand_web_cut.py`（`is_web_face`/选项）、`test_hand_web_smoke.py`（真实 Blender） | 纯判定与主流程冒烟已覆盖 | `--fill` 复杂切口与真实资产仍需实测 |
| `hand_follow.py` | `test_hand_follow.py`（ratio/verdict） | 纯判据已补 | bpy 驱动三路对照与抓握读数无集成测试 |
| `hand_joint_ring.py` | `test_hand_joint_ring.py`（chain_split/plane_select） | 纯几何选择已补 | edit-mode 细分与权重保持无集成测试 |
| `hand_closeup.py` | `test_hand_closeup.py`（world_verts/axes_of/hand_center）、`test_family_ownership.py` | 纯取景函数已补 | 相机/出图/JSON 主流程无集成测试 |
| `hand_stub_mound.py` | `test_hand_stub_mound.py`（`mound`） | 纯仿射已补 | 指管选择/写回/重数/JSON 主流程无集成测试；见 §8 文档与实现差异 |
| `hand_stub_del.py` | 无 | `main` 单函数 71 行 | bmesh 删管/塌环/重数无任何测试 |
| `hand_gate.py` | 无 | 顶层脚本、无 `main` | 五条门禁与 mask skew 判定无测试，且模块不可纯 import |
| `hand_dead_probe.py` | 无 | 顶层 `import bpy` | `base()` 纯函数与归因主流程无测试 |
| `hand_fit.py` | 无 | 顶层 `import bpy` | 错配读数主流程无测试 |
| `hand_region.py` | 仅 `test_snapshot.py`（本工作区跳过） | MASK-v1 核心无纯单测 | `palm_frame`/`mask_indices`/`digest`/`palm_frame_v2` 需 Blender/mathutils 夹具 |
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
4. **Phase 3**：拆 `hand_follow.py`、`hand_joint_ring.py`、`hand_closeup.py`、`hand_stub_mound.py`、`hand_stub_del.py`；同步给 bmesh/权重写回补真实 Blender 冒烟。
5. **Phase 4（高风险，后置）**：`hand_gate.py` 先改造成 `main(argv=None)` + 阶段函数并消除 import 期执行；`hand_dead_probe.py`、`hand_fit.py` 把 bpy import 延迟/加 guard；`hand_region.py` 待有 mathutils/bpy 夹具后再决定是否把纯 PCA 抽为可单测 helper（优先留原位）。
6. **暂不动**：`hand_views.py` / `hand_finger_count.py` / `hand_geo_guard.py` 转发壳；`hand_region.py` 的 MASK-v1 口径；所有既有入口文件名与报告路径。

## 7. 验证
```bash
export PYTHONPATH=/home/user/dev/_tools/pylib:$PWD
python3 infrastructure/ci/testrun.py test_hand_accept test_hand_finger_bones test_hand_pose \
  test_hand_views test_hand_web_blend test_hand_web_cut test_hand_follow test_hand_joint_ring \
  test_hand_stub_mound test_hand_closeup test_finger_count test_run_hand test_mesh_guard
python3 infrastructure/lint/style_census.py --tree hand
python3 infrastructure/lint/dupe_audit.py --dir hand --min 6 --mode both
python3 tests/test_dep_direction.py
python3 infrastructure/inventory/architecture_census.py check
python3 toollint.py --tier fast
# bpy 测试（真实 Blender）
blender -b --factory-startup --python-exit-code 1 -P tests/test_hand_views.py
```

## 8. 已知风险（拆分前必须记住）
- `hand_gate.py` / `hand_dead_probe.py` / `hand_fit.py` 顶层直接依赖 bpy，导入即失败；测试和拆分前先分离副作用。
- `hand_stub_mound.mound` 的 docstring 说“基座环不动”，但实现 `V2[S] = base + along*axis + radial*rad` 会把基座环的径向也乘 `rad`；拆分前不要把它当既有契约锁死，需要单独确认这是否是预期行为并补测试。
- `test_snapshot.py` 在本工作区没有参照 blend，打印 PASS 但实际跳过；不能把它算作 `hand_region` 覆盖。
- 11 个带 `main` 的脚本中，`hand_finger_bones` / `hand_web_cut` / `hand_web_blend` / `hand_accept` 已有合成 Blender 夹具冒烟（`hand_pose` 被 accept 间接覆盖），其余 7 个（follow/joint_ring/closeup/stub_mound/stub_del/gate/dead_probe）仍无真实 Blender 集成测试。