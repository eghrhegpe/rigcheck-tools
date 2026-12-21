# bind/ 函数拆分计划

## 原则
- 不为行数而拆：每一阶段至少要产出一个**可独立测试的边界**，或一条可被测试钉住的行为契约。
- 纯搬移与语义修复分开提交；搬移不得顺手改阈值、默认值、打印文本和 JSON 字段。
- 每阶段收口都跑定向测试 + `tests/test_dep_direction.py` + `architecture_census.py check` + `toollint.py --tier fast`，并直接推送 `origin/master`。
- 若某段同时依赖 Blender 状态、控制流出口（return/break/continue）和大量局部变量，先保留在主函数，只抽可测试的纯子步骤，不硬拆。

## 通用拆分脚本
- 跨文件下沉顶层纯函数（tier A）用 `infrastructure/refactor/extract_core.py`。
- 同文件长函数拆阶段（tier B）用 `infrastructure/inventory/split_plan.py`（只读，不自动改源码）：

```bash
# 1. 扫候选：行数 / 分支 / 嵌套 / return 数 / 风险形态
python3 infrastructure/inventory/split_plan.py scan bind/bind_gate.py --min-lines 80

# 2. 给指定顶层语句区间生成抽函数草案（参数、返回、call、风险）
python3 infrastructure/inventory/split_plan.py extract bind/bind_gate.py main 720 779

# 3. 也可以输出 JSON 给后续脚本/汇总
python3 infrastructure/inventory/split_plan.py scan bind --min-lines 80 --json /tmp/bind_plan.json
```

口径说明：`params` 采用保守口径（块内读到的外层局部名都列入参）；`returns` 为块内绑定且块后被读取的名字；含 `return/break/continue/yield/await/global/nonlocal` 会在 `blocking_risks` 标出，需人工决定是否改用返值/提前退出。

## 基线（2026-12-21）
- `bind/bind_gate.py`：1607 行，`main` 900 行（703–1602），分支 239，嵌套 6；已有 `tests/test_bind_gate.py` 主要覆盖纯判据和源码字符串断言。
- `bind/bind_flow.py`：732 行，`main` 492 行（236–727），分支 101；已有 `tests/test_bind_flow.py` 覆盖阶段决策与 helper。
- `bind/bind_views.py`：896 行，`main` 370 行（522–891），分支 110；已有 `tests/test_bind_views.py`、`tests/test_bind_views_iso.py`。
- `bind/bind_probe_deform.py`：697 行，`main` 287 行（407–693），分支 55；缺少专门单测/真实 Blender 冒烟。

## 进度（2026-12-21）
- **B1.1 已完成**：抽 `parse_gate_options`、`run_finger_gate`、`weight_coverage`、`deform_owner_totals`、`rigid_part_rows`、`run_bone_live_gate`、`auto_section`；`main` 900 → 718 行；修复 `auto_section` 无热边时返回字符串导致解包崩溃的问题；`tests/test_bind_gate.py` 增至 144 项。
- **B1.2 已完成**：抽 `skeleton_chain_gate`（G9 权重骨/断链统计 + tags 链内豁免）与 `build_gate_report`（G1–G10 JSON 文档组装，保持字段顺序和取整口径）；`main` 718 → 588 行；`tests/test_bind_gate.py` 增至 148 项，新增 G9 断链/豁免与报告组装行为测试。
- **B1.3 已完成**：新增显式阶段结果 `RigidGateResult`/`ClipGateResult`/`VerdictSummary` 与 `run_rigid_gate`、`run_clip_gate`、`summarize_gate_verdict`；G6r 保留严格读数、策略判词、tags/head/accessory/distal 豁免记录；`GateReportState` 替代 `build_gate_report(locals())` 隐式状态依赖；`main` 588 → 475 行（含显式状态构造，不以行数为验收）。新增真实 Blender 夹具 `fixtures/make_bind_gate_fixture.py` 与 `tests/test_bind_gate_blender.py`：6 件/156 顶点/10 带权重骨/`walk_fixture` Action，覆盖 G6r raw FAIL→策略 WARN、G8 OK、G6/G6t 形变读数与 JSON 契约；`tests/test_bind_gate.py` 151 项。
- **B1.4 已完成（G6/G7 阶段抽取）**：新增 `DeformGateResult`/`run_deform_gate`（G6 合成姿态抽检 + abs_floor 降级 + closeup，显式返回判词、原始判词、最坏形变、行与限值）与 `PenetrationGateResult`/`run_penetration_gate`（G7 穿透判定）；`main` 475 → 401 行，G6/G7 由 `main` 内联块改为显式阶段调用；G6t 仍内联并复用 `deform.limits["cloth"]`。真实夹具 `tests/test_bind_gate_blender.py` 通过，同一夹具 GATE JSON 与拆分前 `EQUAL`，`tests/test_bind_gate.py` 151 项通过。
- **B1.5 已完成（G6t 阶段抽取）**：新增 `TorsoGateResult`/`run_torso_gate`，显式输入探针规格、类别、union 口径、限值、尖刺阈值、`abs_floor`、skin 模式及切面选项；显式返回判词、最坏读数（`worst`/`wt`/`wpart`/`wbone`）、扫描行、探针/覆盖状态、件→骨集合、切面与矩阵证据。`main` 不再内联 G6t 块；禁跑路径仍保留报告所需默认字段。真实夹具 GATE JSON 与拆分前 `EQUAL`，`tests/test_bind_gate.py` 增至 153 项，夹具测试新增 G6t `measured`/骨/行数断言。
- **B1.6 已完成（静态门禁阶段抽取）**：新增 `PartitionGateResult`/`run_partition_gate`（G1）、`HeatCoverageResult`/`run_heat_coverage_gate`（G2，显式保留 `stuck` 位掩码供 G2b/G7 复用）、`PartWeightResult`/`run_part_weight_gate`（G2b）、`OwnerShareResult`/`run_owner_share_gate`（G4）、`BoneExtentResult`/`run_bone_extent_gate`（G5），以及纯格式化 `format_bone_live_log`（G3）与 `format_finger_count_log`（G10）；`main` 291 → 250 行，日志顺序与文本不变。真实夹具 JSON 与拆分前 `EQUAL`、GATE 日志逐行 `EQUAL`；`tests/test_bind_gate.py` 增至 159 项。
- **B1.7 已完成（入口装配阶段抽取）**：新增 `ScopeGateResult`/`resolve_gate_scope`（骨架选择与作用域结论，返回显式字段与日志，失败返回 None）、`run_engine_roundtrip`（--engine glb 复导日志）、`DeformModelResult`/`configure_deform_model`（形变模型选择与 B-Bone 折叠）、`ChainGateResult`/`run_chain_gate`（G9 封装）；`main` 250 → 193 行。真实夹具 JSON `EQUAL`、GATE 日志逐行 `EQUAL`；`tests/test_bind_gate.py` 增至 162 项。
- B1 收口状态：`bind_gate.main` 由 900 行降至 193 行，所有门禁阶段均有独立结果对象/显式输入输出；剩余主体为阶段调用编排、`GateReportState` 显式装配与写出，不再继续拆编排层（继续拆只会改行数、不产生新边界）。
- **B2 已完成**：`bind/bind_flow.py` 抽成 `FlowStageResult` + `stage_open_input`/`stage_inspect_input`/`stage_split`/`stage_split_contract`/`stage_head_follow`/`stage_defrig`/`stage_weight`/`stage_rigid`/`stage_clav`/`stage_contract`/`stage_audit`/`stage_gate`/`stage_views` 与 `FlowHealSession`（显式持有 audit/gate 路径与最新判词，保留 `_PENDING_MANIFEST` finally 语义与所有 `FLOW` 日志）；`main` 492 → 92 行；`tests/test_bind_flow.py` 22 → 26 项，新增 skip/refuse/head_follow/views 阶段边界测试。
- **B3 已完成**：`bind/bind_probe_deform.py` 抽成 `ProbeSetup`/`ProbeScanResult`、`parse_probe_deform_args`、`twist_axial_re`、`select_probe_bones`、`scan_single_bones`、`scan_named_poses`、`build_deform_report`、`print_probe_summary`；`main` 287 → 42 行；新增 `tests/test_bind_probe_deform.py`（参数/选骨/报告 BLOCKED 判定 + 真实 Blender 合成骨架单骨扫描冒烟）。
- **B4 已完成**：`bind/bind_views.py` 抽成 `ViewOptions`/`ViewRenderContext`、`parse_custom_states`、`parse_view_options`、`prepare_view_targets`、`configure_view_scene`、`aim_view`、`apply_pose_state`、`auto_heat_vmax`、`render_view_rows`、`finish_view_delivery`；`main` 370 → 约 90 行；`tests/test_bind_views.py` 25 → 30 项，`test_bind_views_iso.py` 6 项通过。
- **Part 2 已完成**（`236c3d20`）：`tools/glb/glb_gate.py::gate` 拆为 `scan_glb`（单次遍历测量事实）+ `apply_structure_findings`/`apply_split_findings`/`scan_animation_keys`/`apply_animation_findings`/`apply_anatomy_findings`；新增 `tests/test_glb_gate_stages.py` 6 项边界测试；真实夹具报告逐字段 EQUAL。
- **Part 3 已完成**（`e9e97f43`）：新增 `fixtures/make_gait_fixture.py`（17 骨 / 168 顶点 / 128 面，含跨膝 0.5/0.5 混合权重柱）与 `tests/test_anim_gait_blender.py`；`anim/anim_ik_gait.py` 报告新增 `knee_forward_min_mm`/`pelvis_z_range_mm`/`max_edge_ratio`（`--edge-metric` 可选，默认关闭不增常态开销）；真实 Blender walk/run `VERDICT PASS`，基线测试通过。
- **审核跟进（检测能力验证）**：步态判据抽到 `core/anim_ik_math.evaluate_gait_verdict`，将滑步、膝盖前向、异常拉伸纳入拒判，报告新增 `verdict`/`fail_reasons`；夹具增加 `--fault stretch` 负控，真实 Blender `run` 实测 `max_edge_ratio=1.851` → `VERDICT FAIL`、rc=1；纯判据测试覆盖滑步/反关节/拉伸/离地/裙摆注入。CI：`test_anim_gait_blender.py`、`test_bind_gate_blender.py`、`test_bind_probe_deform.py` 移入 `NATIVE_BLENDER_TESTS` 强制真实 Blender 执行（缺环境/跳过即失败），移除对应 ENV/BPY 跳过基线；步态测试去掉硬编码 pylib 路径。

## Phase B1：`bind/bind_gate.py`
目标：`main` 900 → ≤ 200 行；单个新 helper ≤ 150 行；不改变任何判词与 JSON 字段。

1. 选项解析：抽 `_parse_gate_options(argv)`，集中默认值、probe 列表、布尔开关、`probe-empty`；补纯 Python 测试覆盖默认值与显式覆盖。
2. 纯统计助手：
   - `_weight_coverage(meshes, deform_set)`：G2 覆盖与 `stuck` 位掩码；
   - `_deform_owner_totals(meshes, deform_set)`：G4 单骨权重；
   - `_rigid_part_rows(meshes)`：G6r 刚体/主导骨行。
   用假 mesh/vertex/group 对象测边界（0 顶点、无权重、跨件累加）。
3. G10 手指门：抽 `_run_finger_gate(o)`，返回 `(finger_rows, g10, finger_mode)`，保持“engine 复导前计算”的顺序。
4. 骨架选择与 scope：抽 `_select_gate_arm(o)` 与 `_gate_meshes(arm, o)`，保持无骨架/无网格时退出码 2 与打印行为。
5. `_auto_section` 从 `main` 内嵌函数提为模块级 helper。
6. 逐闸阶段提取：`_run_bone_live_gate`（G3）、`_run_rigid_gate`（G6r）、`_run_deform_gate`（G6）、`_run_torso_gate`（G6t）、`_run_penetration_gate`（G7）、`_run_clip_gate`（G8）；每个 helper 返回自身判词与报告所需数据，禁止在 helper 内直接写 `return 1/2`。
7. 报告组装：抽 `_build_gate_report(state)` 与 `_emit_gate_report(o, doc, quiet)`；用合成 state 测顶层字段、rounding、FAIL/WARN 汇总。

验证：
```bash
python3 tests/test_bind_gate.py
python3 infrastructure/ci/testrun.py test_bind_gate test_bind_flow test_bind_views
python3 tests/test_dep_direction.py
python3 infrastructure/inventory/architecture_census.py check
python3 toollint.py --tier fast
```
注意：`tests/test_bind_gate.py` 含源码字符串断言（如 `"ps.verdict(rows6, lim6)"`、`'("G6", g6)'`）；搬移时要么保留字面量，要么在同一提交里把断言改成行为级测试，不能静默删断言。

## Phase B2：`bind/bind_flow.py`
目标：`main` 492 → ≤ 150 行。
- 按顺序抽：`_stage_split`、`_stage_split_contract`、`_stage_head_follow`、`_stage_defrig`、`_stage_weight`（rebuild/reheat）、`_stage_rigid`、`_stage_clav`、`_stage_gate`、`_stage_report`。
- 保留 `_PENDING_MANIFEST` / `_flush_manifest` 的 finally 语义与每个阶段的 early-return rc；stage helper 返回 `(rc, manifest_stage)`，由 main 统一写 manifest 和打印 `FLOW ...`。
- 先用现有 `tests/test_bind_flow.py` 的 `_read`/`_V`/`_O` 假对象补 stage helper 测试，再动主流程。

## Phase B3：`bind/bind_probe_deform.py`
目标：`main` 287 → ≤ 120 行。
- 抽 `_parse_cli(argv)`、`_select_bones(arm, args)`、`_scan_single_bone(...)`、`_scan_named_poses(...)`、`_build_report(...)`、`_print_summary(...)`。
- 这是低风险试点：无 `return` 交织，适合用 `split_plan.py extract` 直接生成首版草案；需要补一个 Blender 合成骨架冒烟（单骨姿态 + 1 个命名姿态 + REPORT 字段）。

## Phase B4：`bind/bind_views.py`
目标：`main` 370 → ≤ 150 行。
- 拆 `_parse_view_options`、`_preset_states`、`_render_tiles`、`_build_sheet`；复用已有 `test_bind_views.py` / `test_bind_views_iso.py` 的契约。

## 停止条件
- 连续尝试仍无法把目标段拆出可独立测试的 helper（只得到参数搬运）→ 停止该文件，不刷行数。
- 改动会导致既有判词/JSON 不可复现且没有回归证据 → 回退，不合并。
- 上游并行会话正在大改同一文件，导致无干净 rebase 基线 → 让行，记录到 `bind/STANDARD.md`。

## 风险与护栏
- `bind_gate.main` 里有 Blender 依赖与 `try/finally` 恢复约束/相机状态；阶段提取后必须用真实 Blender 冒烟覆盖至少一条正常路径和一条 FAIL 路径（若本机有可用 `.blend`/合成夹具）。
- `bind_flow` 的 `_PENDING_MANIFEST` 是全局状态，拆 stage 后不能改变异常/早退时的 flush 时机。
- 新增脚本或测试文件需登记 `TOOL_CATALOG.txt`，并重新跑 `script_inventory.py --write-catalog`。
## 真实资产闭环（2026-12-21）

按审核意见冻结大规模拆分后，直接用仓库内真实资产跑 `bind_flow` / `bind_views`，抓到并修复两处只有端到端真跑才会暴露的问题：

- `bind/bind_flow.py::stage_contract` 仍写 `import assetrules`，模块早已下沉到 `core/assetrules`；真实入口一进契约段就 `ModuleNotFoundError`。改为 `from core import assetrules`，并新增 `tests/test_bind_flow_blender.py`（真实 `fixtures/foot_rigid.blend` + `rules/unicorn.json`，走 reheat→audit→gate→manifest，断言无 Traceback、manifest 阶段/判词/路径）。
- `bind/bind_views.py` 用包围盒最大边乘 margin 充当 `ortho_scale`，竖幅里横向可见宽度=跨度×aspect，2m 立方体真实资产一渲就被 `assert_framed` 判裁边。新增纯函数 `view_framing_span`（按各视角像平面投影求并集）并显式 `sensor_fit='VERTICAL'`；`tests/test_bind_views.py` 增竖幅/横幅/q34 取景断言，新增 `tests/test_bind_views_blender.py` 真渲两视角并校验汇总表与 manifest。

两个新测试已登记入 `NATIVE_BLENDER_TESTS`（现 12 项），由 native 车道强制真实 Blender 执行。复现：
```bash
env -u PYTHONPATH RIGCHECK_REQUIRE_BLENDER=1 python3 -m unittest \
  tests.test_bind_flow_blender tests.test_bind_views_blender \
  tests.test_anim_gait_blender tests.test_bind_gate_blender \
  tests.test_bind_probe_deform tests.test_ci_regression -v
```

### 补充：跨体型膝前向量法（2026-12-21）

`anim/anim_ik_gait.py` 原本用 `膝 - 髋踝中点` 直接点乘前向。对不等长腿（如大腿 220mm / 小腿 560mm），正常前迈腿也会被读成约 `-23.8mm` 反关节并误判 FAIL。现改用已在 `core/anim_ik_math.py::knee_forward_offset` 实现的「膝到髋-踝连线垂足」几何不变量；`fixtures/make_gait_fixture.py` 新增 `--leg-profile short_thigh`，`tests/test_anim_gait_blender.py` 增加正常短大腿夹具必须 `VERDICT PASS` 的回归。复跑：`python3 -m unittest tests.test_anim_gait_blender -v`。

### 补充：跨朝向步态回归（2026-12-21）

`fixtures/make_gait_fixture.py` 新增 `--facing neg_x`（整角色面向 -X：脚/趾骨与脚掌几何同步镜像）；`tests/test_anim_gait_blender.py` 断言自动前向解析为 `-X`、无冲突且 `walk` 真跑 `VERDICT PASS`，防止前向、膝脚侧别或 ground 计算再次写死 `+X`。

### 补充：滑步真实负控（2026-12-21）

`fixtures/make_gait_fixture.py` 新增 `--fault slide`：把脚骨/脚掌整体沿前向偏离踝关节 80mm（模拟小腿-脚骨关节错位），单支撑脚底读数仍 ≤2mm，但真实 `walk` 测得 `slide_max_mm=3.78 > 2.0` 并报 `VERDICT FAIL / GATE_FAIL slide_mm=3.78>2.0`；`tests/test_anim_gait_blender.py` 已加负控回归。

### 补充：反关节真实负控（2026-12-21）

`fixtures/make_gait_fixture.py` 新增 `--fault reverse_knee`：小腿骨 head 相对大腿尾后偏 50mm，同时重算踝高保持大腿 380mm / 小腿 400mm 骨长不变，网格几何与权重完全不动。真实 Blender `walk --edge-metric` 测得 `knee_forward_min_mm=-50.0`，仅 `knee_forward_min_mm` 一项超线，脚底/双支撑/滑步/边长比均正常，证明反关节被独立拒判；`tests/test_anim_gait_blender.py` 已加负控回归。

### 补充：bind_flow 正常资产完整成功链（2026-12-21）

新增 `fixtures/make_bind_flow_pass_fixture.py`：最小 7 件/518 顶点/18 骨真实 Blender 资产，部件名落在 zone 白名单、6 个 audit 回退骨与 9 个 G3 探针骨均有真实权重、带真实四元数 `walk_fixture` Action。该测试先暴露了真实缺陷：`bind_audit._pose`/`core.pose_sweep.sweep` 会把骨骼 rotation_mode 永久改成 XYZ，导致后续 `bind_gate` G8 读取四元数 Action 通道静默全 0（先 SKIP NO_MOTION，随后误判 SUSPECT/FAIL）；已在 bind_audit `_clear` 与 pose_sweep `_capture/_restore_rotation_modes` 修复为“体检/扫描结束恢复原始旋转模式”。`tests/test_bind_flow_blender.py` 成功链测试断言：`reheat → audit(VERDICT OK, warnings=[], xtalk_hits=[], pose_noop=[]) → gate(verdict OK, G1/G2/G2b/G3/G4/G6/G6r/G8 OK) → manifest(stages=reheat,audit,gate)`；逐项校验阶段文件存在、SHA256 与磁盘一致，并重复执行两次断言判词/阶段完全一致。

### 补充：检测器阈值边界证据（2026-12-21）

- 步态纯判据：`tests/test_anim_gait_contract.py` 新增精确压线（sole 2mm / dual 12mm / slide 2mm / knee -5mm / edge 1.5× / 裙摆 69）全部通过，且每个指标刚越线只触发对应单项拒判。
- 步态真实 Blender：`fixtures/make_gait_fixture.py` 支持 `--reverse-knee-mm`；`tests/test_anim_gait_blender.py` 验证 4mm 后偏（实测 knee=-4.0mm）正常 PASS，6mm 后偏（-6.0mm）仅膝前向项 FAIL，脚底/双支撑/滑步/边长比保持正常。

## 2026-12-21 检测链姿态状态统一保护（不改变任何 G1–G10 阈值/判词）

- 根因：姿态扫描/体检/取证会临时把目标骨 `rotation_mode` 切成 XYZ 来写欧拉角；只修正常退出路径不够，G6 特写、G6t 自动切面与异常退出仍会把四元数 Action 通道读成静默 0。
- 统一实现：新增 `core/pose_state.py`，提供唯一 `capture_rotation_modes` / `restore_rotation_modes` / `preserve_pose_state` 上下文管理器；退出时无条件 `clear -> restore -> flush`，清姿态或业务代码抛异常都继续恢复。
- 接入点：`core/pose_sweep.py`（`sweep`/`sweep_union`/`tear_marks`/`render_tear`/CLI 截图）、`bind/bind_audit.py`（各姿态体检及入口异常兜底）、`bind/bind_gate.py`（G3 探针、G6 特写、G6t 自动切面）、`core/section_matrix.py`、`core/section_compare.py`、`section/section_snapshot.py`。
- 真实 Blender 回归：`tests/test_pose_state_blender.py` + `tests/pose_state_gate_probe.py` 在四元数 `walk_fixture` 夹具上压阈值触发 G6/G6t FAIL → 特写 PNG + 自动切面 PNG → G8 仍 OK；执行前后 rotation_mode 全一致、Action 逐帧姿态矩阵一致、重复执行判词一致、`--no-section` 判词/G8 不变；并注入扫描/清姿态/切面/特写/audit 异常验证退出恢复。`tests/test_pose_state.py` 纯单测覆盖上下文异常语义；已登记 `NATIVE_BLENDER_TESTS`。

## 2026-12-21 检测无副作用事务：pose_shot 完整场景保护 + bind_audit 去全局状态

- `core/pose_state.py` 明确拆分职责：
  - `preserve_rotation_modes`（旧名 `preserve_pose_state` 保留兼容别名）：只保护 `rotation_mode` + 通过 `clear` 清临时姿态，**不恢复原 `matrix_basis`**；
  - `capture/restore/preserve_pose_transform`：保护完整姿态（`rotation_mode`、`matrix_basis`、约束 `mute`、`IK_FK`）；
  - `capture/restore/preserve_scene_state`：保护渲染引擎/分辨率/百分比/透明/输出路径/格式、相机、display shading、对象 `hide_render`/颜色与完整姿态。恢复使用嵌套 `finally`，渲染/相机/着色/对象/姿态任一子块失败都不会跳过其余恢复。
- `core/pose_shot.py` 整个主流程进入 `preserve_scene_state` 事务：
  - 保护/恢复 `rotation_mode`、`matrix_basis`、约束 `mute`、`IK_FK`、`render.engine`、分辨率与百分比、相机、shading、对象颜色与 `hide_render`；
  - 备份并恢复每个网格原有 `heat` color attribute（执行前没有则退出删除，有则恢复数据与 active_color）；
  - 记录进入前 `bpy.data` 的 objects/cameras/curves/meshes/materials/images 名单，退出统一删除本次新建的临时相机、字体对象、图例材质/对象与 `*_sheet` 图片，避免跨次调用累加；
  - 修复隐藏缺陷：`--res` 出图时显式设置 `resolution_percentage=100`，否则资产自带 77% 等缩放会让图集拼接尺寸与实际渲染不符并崩溃；退出恢复原百分比。
- `bind/bind_audit.py` 移除 `_ORIG_ROT_MODES`、`_AUDIT_ARM`、`SKIPPED`、`NOOP` 等模块全局：`modes/ik_fk/skipped/noop` 在主入口局部创建并显式传入各 audit 函数，`_main_impl` 整体 `try/finally` 恢复清理；直接调用 `audit_xtalk/audit_stretch/audit_hair` 且不传 modes 的旧诊断探针会在函数内局部捕获并恢复 rotation_mode，兼容不污染。未改动任何 G1–G10 阈值/判词。
- 其余检测链调用点统一改用语义准确的 `preserve_rotation_modes`。
- 新增真实 Blender 回归 `tests/test_pose_shot_blender.py` + `tests/pose_shot_state_probe.py`：带真实四元数 `walk_fixture` Action 的 PassRig 夹具上，基线故意设成 CYCLES / 321×456 / 77% / 非默认着色 / 原相机 / 对象色 / hide_render / 双约束一静音一启用 / 全部骨 IK_FK=0；运行会切 XYZ、`--fk 1`、`--isolate`、`--heat`、`--legend 1`、多状态图集的 pose_shot。断言正常两次 + 异常注入 + 异常后再跑：`rotation_mode` / `matrix_basis` / 约束 mute / IK_FK / 四元数 Action 逐帧矩阵、全部场景设置与对象显示完全恢复，bpy.data 无任何新增对象/相机/曲线/材质/图片，图集 480×440 与单图 160×220 产出正确，异常退出也全部恢复。已登记 `NATIVE_BLENDER_TESTS`（现 14 项）。
- `tests/test_pose_state.py` 新增完整姿态/场景快照纯单测（mode/basis/约束/IK_FK、渲染/相机/着色/对象、异常退出），`tests/test_bind_audit.py` 新增无全局姿态状态契约测试（现 17 项）。

复现命令：
```bash
cd /home/user/dev/_wt_archgov
python3 tests/test_bind_audit.py
python3 -m unittest tests.test_pose_state -v
python3 tests/test_anim_gait_contract.py
python3 tests/test_dep_direction.py
python3 toollint.py --tier fast
env -u PYTHONPATH RIGCHECK_REQUIRE_BLENDER=1 python3 -m unittest \
  tests.test_pose_state tests.test_pose_state_blender tests.test_pose_shot_blender \
  tests.test_bind_flow_blender tests.test_bind_views_blender tests.test_anim_gait_blender \
  tests.test_bind_gate_blender tests.test_bind_probe_deform tests.test_ci_regression -v
```

## 2026-12-21 检测链完整姿态事务：bind_audit + pose_sweep 恢复原始 matrix_basis

- `core/pose_state.py` 加固恢复路径：
  - `restore_rotation_modes` 逐骨 try/except，单骨失败只 WARN，不阻断其余骨；
  - `restore_pose_transform` 对每根骨分别保护 `rotation_mode`、逐约束 `mute`、`matrix_basis`、`IK_FK`：任一属性恢复失败只记录 WARN，后续属性/骨骼继续恢复；
  - 两函数都用外层 `try/finally` 保证 `flush` 无论恢复是否失败都会执行。
- `bind/bind_audit.py` 主入口进入时 `capture_pose_transform(arm)`，退出（正常/提前返回/异常）统一 `restore_pose_transform`：
  - 审计内部仍保留 `_clear(arm, modes)` 清临时姿态，但不再把进入前的非默认姿态统一清零；
  - 原始 `matrix_basis`、`rotation_mode`（含四元数/欧拉混合）、约束 `mute`、`IK_FK` 全部恢复。
- `core/pose_sweep.py` 全面迁移到 `preserve_pose_transform`：
  - `_preserve_pose` 装饰器覆盖 `sweep` / `sweep_union` / `tear_marks`，并用于 `_tpose_jump`；
  - `render_tear` 与 CLI `--shots` 摆姿块改用完整姿态事务；
  - `main()` 在选到骨架后整体捕获姿态，退出恢复：`--tpose` 的 `_tpose_jump`、扫描与出图都包含在事务内；退出恢复进入前矩阵而不是清零。
- 新增真实 Blender 回归 `tests/test_pose_transaction_blender.py` + `tests/pose_transaction_probe.py`（已登记 `NATIVE_BLENDER_TESTS`，现 15 项）：
  - PassRig 夹具预置非默认姿态：`DEF-upper_arm.L` 四元数旋转 25°、`DEF-spine.003` XYZ 欧拉、`DEF-thigh.L` 四元数+平移、双约束一启用一静音、`IK_FK` 0.25/0.75；
  - 连续执行 `bind_audit` 两次、`pose_sweep.sweep`、`sweep_union`、`tear_marks`、`pose_sweep.main(--tpose)`、`_pose2` 异常注入、异常后再扫；
  - 每次均断言 `matrix_basis`（1e-5 容差）、`rotation_mode`、约束 `mute`、`IK_FK`、逐骨求值世界矩阵与进入前完全一致（恢复非默认姿态，不是清空）。
- `tests/test_pose_state.py` 增补故障隔离单测（共 10 项）：模式 setter 抛错、矩阵 setter 抛错时其余属性/骨骼仍恢复、`flush` 必执行、WARN 记录。
- 顺带修复 CI 已知两项红测：
  - `core/verdicts.py` 明确映射 `CONSISTENT -> PASS`、`MISMATCH -> FAIL`（`tools/viewer/evidence_chain_audit.py` 新判词）；
  - 缩短 `defect_viewer/app.js` 一处 >100 字注释块，并按既有重基线入口更新 `comment_budget_baseline.json`（原因已记账）。

复现命令：
```bash
cd /home/user/dev/_wt_archgov
python3 tests/test_bind_audit.py
python3 -m unittest tests.test_pose_state -v
python3 tests/test_comment_budget.py
python3 tests/test_verdicts.py
python3 tests/test_anim_gait_contract.py
python3 tests/test_dep_direction.py
python3 toollint.py --tier fast
env -u PYTHONPATH RIGCHECK_REQUIRE_BLENDER=1 python3 -m unittest \
  tests.test_pose_state tests.test_pose_state_blender tests.test_pose_shot_blender \
  tests.test_pose_transaction_blender tests.test_bind_flow_blender \
  tests.test_bind_views_blender tests.test_anim_gait_blender tests.test_bind_gate_blender \
  tests.test_bind_probe_deform tests.test_ci_regression -v
```

## 2026-12-21 多骨架 A→B→A 连续审计隔离（真实 Blender 回归）

- `bind/bind_audit.py` 新增显式 `--arm <ArmatureName>`：
  - 多骨架文件（如 ArmA+ArmB 连续审计、Metarig+RIG）里按对象名精确选骨架，不再依赖“绑定顶点最多”的自动选择；
  - 指定 `--arm` 时仅以该骨架绑定的网格为本次审计作用域，其他骨架网格记入报告 `other_armatures` 供追溯但不触发 `OTHER_ARMATURE` 阻断；默认不传 `--arm` 仍保持原有自动选主骨架 + `OTHER_ARMATURE` 严格口径；
  - 审计报告新增 `selected_arm` 字段，便于核对每次实际审的是哪套骨架。
- `core/pose_state.py` 快照身份绑定：`capture_pose_transform` 返回的快照附带 Armature 对象引用，`restore_pose_transform` 若发现快照所属 Armature 与目标对象不一致，只记录 `WARN pose_state armature mismatch`、不按同名骨覆盖目标骨架（仍照常 flush）；旧的无 `arm` 键手工快照保持兼容。
- 新增多骨架真实 Blender 夹具与回归：
  - `fixtures/make_multi_arm_audit_fixture.py` 复用单骨架 PassRig 生成器，复制出 ArmA/ArmB 两套**同名 18 骨**、各自 7 个独立网格的骨架（骨名故意相同，跨骨架快照污染会立刻显形）；
  - `tests/multi_arm_audit_probe.py` 预置两套不同非默认姿态：ArmA 的 `DEF-upper_arm.L=QUATERNION` / `DEF-spine.003=XYZ`、约束 `A_ACTIVE` 启用 / `A_MUTED` 静音、`IK_FK` 0.25/0.75；ArmB 旋转模式互换、约束 `B_ON` 静音 / `B_OFF` 启用、`IK_FK` 0.6/0.1；
  - `tests/test_multi_arm_audit_blender.py` 连续执行三轮 A→B→A（共 9 次 `bind_audit --arm`），每步核验两套骨架的 `rotation_mode`、`matrix_basis`、约束 `mute`、`IK_FK`、逐骨求值世界矩阵分别等于各自基线，且活动对象/场景上下文不变；另验证只改 B 姿势并强制刷新依赖图时 A 的世界矩阵稳定、B 还原；对 B 的 `audit_hair` 注入中途异常后，A 与 B 均恢复各自基线，异常后继续 A/B 审计仍正常；
  - `tests/test_pose_state.py` 新增同名骨跨骨架快照拒绝纯单测（共 11 项）。
- 已登记 `core/ci_regression.py::NATIVE_BLENDER_TESTS`（现 16 项）；未修改任何 G1–G10 阈值/判词，未扩展非 Rigify 欧拉 Action、场景级清理或状态哈希。

复现命令：
```bash
cd /home/user/dev/_wt_archgov
python3 tests/test_bind_audit.py
python3 -m unittest tests.test_pose_state tests.test_bind_scope tests.test_ci_regression -v
python3 tests/test_comment_budget.py
python3 tests/test_verdicts.py
python3 tests/test_anim_gait_contract.py
python3 tests/test_dep_direction.py
python3 toollint.py --tier fast
env -u PYTHONPATH RIGCHECK_REQUIRE_BLENDER=1 python3 -m unittest \
  tests.test_multi_arm_audit_blender tests.test_pose_transaction_blender -v
```


## 2026-12-21 非 Rigify 欧拉 Action + NLA 混合审计隔离（真实 Blender 回归）

- 本轮先以真实 Blender 场景验证，不扩充 `core/pose_state.py` API；现有完整姿态事务在纯欧拉 Action/NLA 下无需生产代码改动即通过。
- 新增夹具 `fixtures/make_euler_action_fixture.py`：
  - `EulerArm`：非 Rigify、18 骨全部 `rotation_mode=XYZ`；3 个纯欧拉 Action（`euler_direct` / `euler_nla` / `euler_alt`），`euler_direct`（上半身/左手/左腿）与 `euler_nla`（脚/右侧肢体）分骨，避免 active Action 全通道覆盖 NLA；
  - 当前状态为 active `euler_direct` + 未静音 NLA Track `euler_nla_track`（`influence=1.0`）；
  - `MixedArm`：同骨名混合 `QUATERNION`/`XYZ` 姿态骨架（无 Action），与 `EulerArm` 交替审计。
- 新增真实 Blender 探针与回归 `tests/euler_action_audit_probe.py` + `tests/test_euler_action_audit_blender.py`：
  - 纯欧拉 Action+NLA 混合连续两次 `bind_audit --arm EulerArm`，再交替审计 `MixedArm` 与 `EulerArm`；
  - 切换 active Action（`euler_direct` → `euler_alt` → NLA-only → 切回 `euler_direct`），验证 Action/slot/use_nla/NLA track+strip、场景帧、活动对象与两套骨架完整姿态（mode/basis/约束/IK_FK/逐骨世界矩阵）保持/恢复；
  - 对 `audit_hair` 注入中途异常后验证恢复，并再次审计；
  - 每步用数值容差比较完整状态；正常/切换/混合/异常后审计的判词与读数摘要（`verdict/warnings/xtalk/stretch/weights/leaks` SHA256）一致；
  - 额外证明 NLA 确实影响求值：从干净姿态基线分别求值“直接 Action+NLA”与“仅直接 Action”，NLA 驱动骨的世界矩阵明显变化；仅 NLA 姿态非静止、strip `influence=1.0`；
  - 测试内部跨帧强制重算（避免同帧 `frame_set` 早退导致 NLA mute 求值滞后），并给所有无消息断言补充失败上下文；
  - 已登记 `NATIVE_BLENDER_TESTS`（现 17 项）。
- 未修改 G1–G10 阈值/判词；未做场景级副作用清理/状态哈希。
- CI 诊断：`core/ci_regression.py::native_errors` 的 gate 判词会附带失败详情（unittest 末行），避免只看到 `FAIL n=1` 无法定位；本次据此修复了欧拉回归里由浮点舍入噪声造成的 `muted_world_differs` 假阳性。

复现命令：
```bash
cd /home/user/dev/_wt_archgov
env -u PYTHONPATH RIGCHECK_REQUIRE_BLENDER=1 python3 -m unittest \
  tests.test_euler_action_audit_blender -v
```


## 2026-12-21 多 Track NLA + Strip 参数组合矩阵（真实 Blender 回归）

- 新增独立夹具 `fixtures/make_nla_matrix_fixture.py`（`NlaArm`，1 套非 Rigify 全 XYZ 18 骨、7 网格、4 个纯欧拉 Action、3 条 NLA Track）：
  - 直接 Action `nla_active` 驱动脊柱 `DEF-spine.002..005`；
  - `base_track`：`nla_base`，REPLACE，驱动左臂/左腿；
  - `add_track`：`nla_add`，ADD，与 base 在左臂重叠，并驱动 `DEF-spine.006`；
  - `time_track`：`nla_time`，REPLACE，action_frame 1..9，`repeat=2.0`、`scale=2.0`，驱动右侧肢体。
- 新增探针与回归 `tests/nla_matrix_probe.py` + `tests/test_nla_matrix_blender.py`，独立矩阵包括：
  - 语义矩阵：默认帧 9 的合成姿态分别与四路直接 Action 参考逐骨局部通道比较；ADD 重叠骨验证 `base+add` 逐通道加法，切到 REPLACE 后验证覆盖为 add-only；base-only/active/time 各层同时非零；
  - 时间矩阵：`repeat=2, scale=2` 下场景帧 1/5/9/17/21/25/33 映射 Action 帧 1/3/5/1/3/5/9，周期重启与首尾一致；临时 `scale=1`（帧5→Action5）与 `repeat=1`（帧17→Action9）验证参数确实改变真实求值；
  - 审计矩阵：默认组合、周期边界帧17、REPLACE 混合、仅 NLA、scale 中帧5 五种状态分别运行 `bind_audit --arm NlaArm`；每次比较进入/退出完整快照（姿态 mode/basis/世界矩阵、Action/NLA/Strip 全部参数、帧、活动对象），并在审计后跨帧回刷再比对基线；6 次正常审计读数摘要一致，5 种状态基线姿态摘要两两不同；异常注入与异常后重跑也完全恢复。
- 生产代码零修改：`bind/bind_audit.py` 与 `core/pose_state.py` 无需改动即通过复杂多 Track 组合；未修改 G1–G10 阈值/判词，未扩充姿态 API。
- 已登记 `core/ci_regression.py::NATIVE_BLENDER_TESTS`（现 18 项）。

复现命令：
```bash
cd /home/user/dev/_wt_archgov
env -u PYTHONPATH RIGCHECK_REQUIRE_BLENDER=1 python3 -m unittest \
  tests.test_nla_matrix_blender tests.test_euler_action_audit_blender \
  tests.test_multi_arm_audit_blender -v
python3 tests/test_ci_regression.py
python3 toollint.py --tier fast
```

## 2026-12-21 Animated Strip Time 非线性时间映射 + 审计隔离（真实 Blender 回归）

- 新增独立夹具 `fixtures/make_animated_time_fixture.py`（`AstArm`，1 套非 Rigify 全 XYZ 18 骨、7 网格、2 个 Action、1 条 NLA Track）：
  - `ast_walk` 覆盖 17 根运动骨（场景 101..149 对应 Action 帧 1..25）；
  - `ast_driver` 为 active Action，仅含一条驱动 F-Curve：`animation_data.nla_tracks["ast_time_track"].strips["ast_time_strip"].strip_time`，LINEAR 键 101→1、113→3、125→9、137→21、149→25；场景 101/107/113/119/125/131/137/143/149 对应 Action 帧 1/2/3/6/9/15/21/23/25（非均匀步长 `[1,1,3,3,6,6,2,2]`）；
  - Strip 明确 `use_animated_time=True`、`use_animated_time_cyclic=False`、`blend=REPLACE`、`extrapolation=HOLD`、`scale=1`、`repeat=1`，保存前确认帧区间 101..149。
- 新增真实 Blender 探针与回归 `tests/animated_time_audit_probe.py` + `tests/test_animated_time_audit_blender.py`：
  - 9 个时间点逐帧校验 `strip_time` 属性与完整骨架姿态（局部欧拉/location/scale、matrix_basis、逐骨世界矩阵）等于对应 Action 帧的直接 Action 求值；并对照证明 107 帧不等于线性映射的 Action 帧 4、关闭 Animated Strip Time 后姿态变化、驱动 F-Curve 路径/slot/5 个 LINEAR 键完整；
  - 场景帧 101/119/131/149 分别运行 `bind_audit --arm AstArm`：进入/退出完整快照（姿态、Action/Slot/use_nla、Track/Strip 全部参数含 animated time/cyclic、驱动 F-Curve 签名、帧、活动对象）完全一致；审计后跨帧回刷再比对基线；4 种状态姿态摘要两两不同，5 次正常审计读数摘要一致；`audit_hair` 异常注入后完整恢复，异常后再审计摘要一致；
  - 额外覆盖现有 `core.anim_action_eval` 真实求值链路：plan 识别 `nla_animated_scene`、`iter_plan_frames` 保留 `action_frame=None`、`action_evaluation_context` 保留 strip_time 驱动 Action+slot、5 个采样帧姿态与独立直接 Action 参考一致、退出上下文完整恢复 active Action/slot/NLA/姿态/驱动曲线；
  - 修复 `core/anim_action_eval.py` 三处真实缺陷（最小改动，不扩充 `core/pose_state.py` API）：`iter_plan_frames` 对 `None` action_frame 不再 `int(None)`；`prepare_action` 仅在普通 NLA 采样清 active Action，Animated Strip Time 保留驱动 Action/slot 并在绑定结果标记 `animated_time_driver_kept`；`ActionEvaluationContext.set_frame` 对 animated-time plan 同帧二次 `frame_set` 强制刷新（绕过 Blender 5.2 同帧求值缓存一帧滞后）。
  - 同时修正旧探针 `tests/blender_nla_semantics.py` 第 6 步的假阳性：此前 `strip.keyframe_insert("strip_time")` 在无 active Action/slot 时返回 True 但不建 F-Curve；现显式创建驱动 Action+slot、通过 armature 数据路径打键并校验 F-Curve 存在，再逐帧比较真实姿态与参考。
- 未修改任何 G1–G10 阈值/判词；未做场景级副作用清理或状态哈希。
- 已登记 `core/ci_regression.py::NATIVE_BLENDER_TESTS`（现 19 项）。

复现命令：
```bash
cd /home/user/dev/_wt_archgov
env -u PYTHONPATH RIGCHECK_REQUIRE_BLENDER=1 xvfb-run -a python3 -m unittest \
  tests.test_animated_time_audit_blender tests.test_anim_blender_semantics \
  tests.test_nla_matrix_blender tests.test_euler_action_audit_blender \
  tests.test_multi_arm_audit_blender -v
env -u PYTHONPATH python3 -m pytest -q tests/test_anim_action_contract.py
python3 toollint.py --tier fast
```


## 2026-12-21 真实 Rigify RIG + Metarig 混合资产审计与姿态名 fallback（真实 Blender 回归）

- 新增真实 Rigify 混合夹具 `fixtures/make_rigify_mixed_fixture.py`（Blender 5.2 内置 Rigify 插件真实生成，非手写伪命名）：
  - 同一 `.blend` 含 `Metarig`（159 骨默认 human metarig）与 Rigify 实际生成的 `RIG-Metarig`（706 骨：控制骨 + DEF 骨 + ORG/MCH + 384 根带约束骨 + 4 个 IK_FK 属性），并保留 Rigify 生成的 `WGTS_Metarig` 控件集合与 `RIG-Metarig_ui.py` 文本。
  - 两套骨架各绑定 8 件资产网格（7 件基础件 + `finger_R`：RIG 绑 `DEF-f_pinky.03.R`，Metarig 绑 `f_pinky.03.R`）；原始网格绑 RIG 的 DEF 骨，复制网格去掉 `DEF-` 前缀绑 Metarig，确保 6 项 audit 姿态全部真实驱动肉。
  - RIG 保留真实 active 分层 Action `rigify_wave`（4 根控制骨四元数关键帧，槽 `OBRIG-Metarig`，场景帧 9）；Metarig 无 Action，但设非默认欧拉/四元数姿态（`spine.003` XYZ、`thigh.L` QUATERNION）。
- 新增真实 Blender 探针与回归 `tests/rigify_mixed_probe.py` + `tests/test_rigify_mixed_blender.py`：
  - `resolve_pose_bone` 解析链补齐：控制名精确命中 → `DEF-` 变形骨（Rigify RIG / DEF-only 导出件）→ 去 `DEF-` 原始名（Metarig / 普通 Rig 的 `hand.R`、`spine.006` 等）。修复前 `--arm Metarig` 5/6 姿态被静默 skip，仅靠 `f_pinky.03.R` 一项就给 OK；修复后 6/6 全测。
  - `RIG-Metarig` → `Metarig` → `RIG-Metarig` 交替审计；两套骨架各做中途异常注入（`audit_hair` 抛错前改姿态）并恢复后重跑；正常审计 RIG 3 次 / Metarig 3 次读数摘要各自完全一致。
  - 每次比较两套骨架完整状态：全部骨 `rotation_mode` / `matrix_basis` / 求值世界矩阵、约束静音、`IK_FK`、active Action/Slot/F-Curve 签名、场景帧与活动对象、bpy.data 对象/文本/集合清单；审计后跨帧回刷（1→17→9）再比基线；RIG 706 骨与 Metarig 159 骨全部一致，无辅助对象/UI 文本/集合增减。
  - 显式 `--arm` 作用域隔离：每次仅审计目标骨架的 8 件网格，`other_armatures` 精确列出另一骨架的 8 件且不阻断判词；两套骨架 6 项 xtalk / stretch 全量执行、`pose_noop=[]`、无 `AUDIT skipped`，判词 `OK`。
- 生产代码只改 `bind/bind_audit.py::resolve_pose_bone` 的 fallback 链（不动 `core/pose_state.py` API，不改 G1–G10 阈值/判词）；`tests/test_bind_audit.py` 增补纯逻辑解析契约测试。
- 已登记 `core/ci_regression.py::NATIVE_BLENDER_TESTS`（现 20 项）。

复现命令：
```bash
cd /home/user/dev/_wt_archgov
env -u PYTHONPATH RIGCHECK_BLENDER=/home/user/dev/AI-3d-model-library/.rigcheck-runtime/blender-5.2.5-linux-x64/blender \\
  xvfb-run -a python3 -W ignore infrastructure/ci/testrun.py \\
  --single tests/test_rigify_mixed_blender.py --json /tmp/rigify_mixed.json
env -u PYTHONPATH python3 -m pytest -q tests/test_bind_audit.py
python3 toollint.py --tier fast
```


## 2026-12-21 NLA 混合模式 / influence（静态、blend 斜坡、Animated Influence）矩阵（真实 Blender 回归）

- 新增独立夹具 `fixtures/make_nla_blend_fixture.py`（`BlendArm`，1 套非 Rigify 全 XYZ 18 骨、7 网格、2 个 Action、2 条 NLA Track）：
  - `blend_base`（amp 0.30、phase 1，覆盖 `DEF-upper_arm.L`/`DEF-forearm.L`/`DEF-thigh.L`/`DEF-shin.L`/`DEF-foot.L`）挂 `base_track/base_strip`（REPLACE，`use_animated_influence=False`）；
  - `blend_mod`（amp 0.15、phase 3，覆盖左臂重叠骨 + `DEF-upper_arm.R`/`DEF-forearm.R`/`DEF-hand.R`）挂 `mod_track/mod_strip`（默认 ADD，`use_animated_influence=True`，Strip 本地 `fcurves["influence"]` 为 LINEAR 键 `(1,0.15),(9,0.85),(17,0.30),(25,0.70)`）；场景帧 1..25，默认帧 9，无 active Action。
  - 生成输出：`armatures=1 meshes=7 bones=18 actions=2 nla_tracks=2 animated_influence=True`。
- Blender 5.2.5 实测语义（已写入探针断言锁定）：
  - 混合模式（帧 9、影响 1.0）：REPLACE→mod；ADD→base+mod；SUBTRACT→base-mod（mod-only 骨为负）；MULTIPLY→base*mod（mod-only 骨为 0，base-only 未被 mod 触达的通道保持 base）；COMBINE 在 euler/location 通道上等于 ADD（文档 default 分支 `lower+(value-default)*infl`，default=0）。
  - 影响开关互斥：`use_animated_influence=True` 时权重取 `strip.fcurves["influence"]` 曲线值，`blend_in/blend_out` 斜坡被忽略；`use_animated_influence=False` 时影响曲线被忽略、权重恒 1.0（`strip.influence` 属性只读回显示值），`blend_in/blend_out` 斜坡生效（`blend_in=blend_out=6` 时帧 1/4/7/13/19/22/25 有效影响 = 0/0.5/1/1/1/0.5/0）。直接写 `strip.influence` 属性不会进入求值；静态影响需 `use_animated_influence=True` + 单键 CONSTANT 曲线。
  - 斜坡 REPLACE 姿态 = `base + w*(mod-base)`；Animated Influence 拟合 `base + w*(mod-base)`（REPLACE）与 `base + w*mod`（ADD），非均匀键下各帧 `strip.influence` 回读与曲线值一致（0.15/0.5/0.85/0.575/0.3/0.5/0.7）。
- 生产代码最小改动：`core/anim_action_eval.py::_strip_timing` 新增 `blend_in/blend_out/use_auto_blend/influence/use_animated_influence` 五字段，使 `build_action_plan()["timing"]` 完整记录影响语义，且只差影响参数的多引用会触发 `timing_differs`；`tests/test_anim_action_contract.py` 新增同名纯逻辑契约并登记 CASES（11 passed）。
- 新增探针与回归 `tests/nla_blend_probe.py` + `tests/test_nla_blend_blender.py`：
  - 语义/影响矩阵：5 种混合模式、静态影响 0/0.25/0.5/1.0、斜坡 7 帧、Animated Influence 2 模式 × 7 帧全部与直接 Action 参考逐通道公式一致；并锁定 `flag_off_ignores_curve`/`flag_on_ignores_ramp`（帧 4 权重取曲线 0.4125 而非斜坡 0.5）及模式两两姿态摘要互异（COMBINE 与 ADD 同摘要）。
  - 求值链：`build_action_plan("blend_mod")` 解析 `domain=nla_scene`、`timing.use_animated_influence=True`、`influence≈0.85`；`ActionEvaluationContext` 在 base 轨静音（lower=rest）下按 step=4 采样帧 1/5/9/13/17/21/25，姿态等于 `w*blend_mod(f)`，退出后完整快照与进入前一致。
  - 审计隔离矩阵：默认 Animated ADD 帧9、Animated REPLACE 帧13、静态影响 0.5 帧9、MULTIPLY 帧9、blend 斜坡帧4 五种状态分别运行 `bind_audit --arm BlendArm`；进入/退出完整快照（姿态 mode/basis/世界矩阵、Action/slot/NLA/Track/Strip 全部参数含 `blend_in/out/use_auto_blend/influence/use_animated_influence` 与 Strip 本地 F-Curve 键签名、帧、活动对象）完全一致，审计后跨帧回刷再比对基线；6 次正常审计读数摘要一致、5 种状态基线姿态摘要两两不同；`audit_hair` 异常注入后完整恢复，异常后再审计摘要一致。
  - 已登记 `core/ci_regression.py::NATIVE_BLENDER_TESTS`（现 21 项）；未修改 G1–G10 阈值/判词，未扩充 `core/pose_state.py` API。
- 残余风险（未覆盖）：`use_auto_blend=True` 且存在相邻重叠 Strip 的自动斜坡（无相邻 Strip 时实测不产生斜坡，仅记录参数）；Animated Influence 与 `blend_in/out` 原生不可叠加（开关互斥，已锁定实测语义）；多 Track 多条 Animated Strip Time 曲线与 `use_animated_time_cyclic`；Rigify/Metarig 资产下的 NLA 混合组合；场景级副作用清理与检测链统一状态哈希（P2 暂缓）。

复现命令：
```bash
cd /home/user/dev/_wt_nla_blend
env -u PYTHONPATH RIGCHECK_BLENDER=/home/user/dev/AI-3d-model-library/.rigcheck-runtime/blender-5.2.5-linux-x64/blender \\
  xvfb-run -a python3 -W ignore infrastructure/ci/testrun.py \\
  --single tests/test_nla_blend_blender.py --json /tmp/nla_blend.json
env -u PYTHONPATH python3 -m pytest -q tests/test_anim_action_contract.py
python3 toollint.py --tier fast
```


## 2026-12-21 NLA 复杂组合求值（Auto Blend / Cyclic Strip Time / 多轨 / 真实 Rigify）与 Python 源码增长审计

- Git 拓扑核对：开工时 `origin/master` 为 `3b41c5eb`；用户提到的 `ffd67b28`（viewer 同版证据核验）、`424702ab`（上一轮 NLA 混合/influence 矩阵）、`fe549247` 均为其祖先；本轮基于 `3b41c5eb` 新建隔离 worktree `_wt_nla_combo`，推送前再 fetch/rebase 并发 master。
- 新增 ComboArm 复杂组合夹具/探针/回归 `fixtures/make_nla_combo_fixture.py`、`tests/nla_combo_probe.py`、`tests/test_nla_combo_blender.py`：
  - `ComboArm`（18 骨全 XYZ、7 网格、6 Action、5 Track）：层叠时间栈 `layer_base`（REPLACE，非 cyclic，静态影响 1.0）、`layer_mid`（REPLACE，Animated Strip Time + cyclic + Animated Influence）、`layer_top`（ADD，Animated Strip Time 非 cyclic + Animated Influence）；另有两条默认静音的 Auto Blend 轨道 `auto_low`（REPLACE 1..13）/`auto_high`（ADD 8..18）在场景 8..13 跨轨重叠；active `combo_driver` 驱动 3 条 `strip_time` 曲线。
  - Blender 5.2.5 实测语义（均写入探针断言）：
    * **Auto Blend**：同一 Track 不能新增重叠 Strip；重叠需跨 Track。取消 track mute 后把 `use_auto_blend` 从 False→True 重新触发计算，Blender 给出 `low.blend_in=0/low.blend_out=5/high.blend_in=5/high.blend_out=0`，帧 8..13 对称线性交叉淡入 `low: 1→0`、`high: 0→1`；**每条 Strip 的斜坡独立生效**（`only_low_flag` 仅 low 有 `blend_out=5`、high 仍满权；`only_high_flag` 相反；四种组合姿态指纹两两不同）。
    * **Cyclic Animated Strip Time**：49 帧端到端拟合确认包裹公式为 `wrapped = (strip_time - action_frame_start) % (action_frame_end - action_frame_start)`（不再加回 `afs`；此前记录公式作废）；`strip_time` 小数部分按 Action 小数帧求值；`st=25(afs=1)` 得 Action 0 并 Hold 首帧。忽略 cyclic 直接钳制到 Action 范围（帧 133：st=33→实际映射 8，钳制 25）会使 mid 轨矩阵 max 0.6333、位移 max 300.60mm，已作为反例回归。
    * **一帧滞后与隔离姿态**：真实 Blender 单次 `frame_set(f)` 下 Animated Strip Time 姿态可能停在上一次 `strip_time`；`ActionEvaluationContext.set_frame` 的同帧二次刷帧已修正，context 采样 vs 原始 steady 参考全 0 误差。单轨隔离求值已含该 Strip 的 influence；全栈合成需对已加权隔离姿态做 `prev=(1-w_mid)*prev+mid_iso`（REPLACE，仅触达通道）与 `prev+=top_iso`（ADD，仅触达通道），49 帧全通道 local 精确一致、世界矩阵 max `1.2e-7`（位移 `1.1921e-4 mm`）。
  - 量化对照（18 骨 ×49 帧 ×3 单轨 =147 采样行；帧组 boundary={101,149}、cyclic_wrap={124,125,126,148,149}、anomaly_out_of_range={125,149}、regular 43 帧）：
    * raw/加权直接 Action 参考：矩阵 mean 0 / p95 0 / p99 `1e-8` / max `6e-8`；位移 mean `1.2e-7 mm` / p95 `4.7e-7 mm` / p99 `3.73e-6 mm` / max `5.96e-5 mm`；各分组矩阵 max ≤ `1e-8`、位移 ≤ `4.17e-6 mm`。
    * context 采样 vs raw 隔离：矩阵与位移误差全 0；context 退出三计划均 `equal=True`。
  - 审计隔离：7 个场景（默认帧113、边界帧149、cyclic 帧125、仅 base 帧137、Auto Blend 帧11、异常注入帧113、异常后帧113）进入/退出/跨帧回刷快照全部一致；6 次正常审计 `rc=0`、`selected_arm=ComboArm`、`verdict=["OK"]`、`warnings=["POSE_NOOP(1/6)","WEIGHT_LEAK"]`、`xtalk_rows=6`、摘要一致；5 种 NLA 状态姿态指纹两两不同；异常注入后完整恢复；最终恢复默认 `equal=True`。
- 新增真实 Rigify NLA 混合资产验收 `fixtures/make_rigify_nla_fixture.py`、`tests/rigify_nla_probe.py`、`tests/test_rigify_nla_blender.py`（复用真实 Rigify 706 骨 RIG + 159 骨 Metarig 与两套各 8 件资产网格）：
  - 原 `rigify_wave` 移入底层 `rig_wave_track/rig_wave_strip`（101..149，action1..25，scale=2，REPLACE）；上层 `rig_nla_swing_track`（REPLACE + cyclic Animated Strip Time + Animated Influence）与 `rig_nla_add_track`（ADD + Animated Strip Time + Animated Influence）；active `rig_nla_driver` **仅含 2 条 strip_time 曲线**（不放骨骼曲线，避免隔离采样被 active Action 姿态污染）；RIG 384 根带约束骨 + 4 个 IK_FK 属性保持不变。
  - 时间映射验收：ADD 对控制骨四元数是叠加合成，与直接 Action 覆盖写入本不等价；探针临时切 REPLACE + 关闭 influence 做时间映射对照，11 个采样帧 × 两计划、全部 706 骨世界矩阵（248,512 数值/指标）误差 mean/P95/P99/max 全 0，覆盖 cyclic 回卷帧 125/137、边界帧 101/149 与小数 `strip_time`；默认 influence 下 `ActionEvaluationContext` 采样 vs 隔离 NLA 同样全 0，退出完整快照一致。
  - 全栈 11 个采样帧姿态指纹全部两两不同；5 次审计（RIG 默认帧113、Metarig 帧113、RIG cyclic 帧125、RIG 异常注入、RIG 异常后）均通过：正常 4 次 `rc=0`、判词 `OK`、仅告警 `WEIGHT_LEAK`、6 项 xtalk/stretch、无 `POSE_NOOP`；进入/退出/跨帧回刷完整状态（NLA/strip/曲线/约束/IK_FK/姿态/清单/帧/活动对象）一致，异常后恢复，最终基线一致。
  - 数值细节：真实 Rigify 的 IK/约束链上，上下文/审计退出恢复后骨骼 basis 与基线相差 ≤`5.96e-8`、世界矩阵相差 ≤`2.29e-5`（float32 约束放大）；因此状态快照对 NLA/曲线/约束/帧/清单要求严格相等，仅对 pose basis/world 留 `5e-4` 容差；再次 `reset_pose + steady` 后为精确 0。**场景级统一状态哈希（P2）已实现**：新增 `core/scene_state_hash.py` + `tests/test_scene_state_hash.py`，统一 `full_digest`（全字段规范化摘要/状态指纹）、`split_state`（剥离姿态数值字段，保留 NLA/曲线/约束/IK_FK/模式/帧/活动对象/清单为语义状态）与 `compare_states`（语义摘要严格一致 + 姿态数值 max abs ≤ 容差）；两个 NLA 探针与 `tests/rigify_mixed_probe.py` 均已接入。实测 ComboArm 上下文与 7 个审计场景语义摘要全部一致，`default/final` 全摘要 `44b53d3d215c236c`，姿态最大残差为 boundary world `1.0e-5`、auto_blend euler `1.0e-5`（其余 0）；Rigify 上下文与 5 个审计场景语义摘要均一致，`baseline/final` 全摘要 `69c2e90f0a8e8f83` 且 full_equal=True，退出姿态 world 最大 `1.0e-4`（4 位快照量化口径；raw 约束链 ≤`2.29e-5`），全部在 `5e-4` 容差内。
- 组合语义补测（`tests/nla_combo_probe.py` 第 7 节 + `tests/test_nla_combo_blender.py` 断言，ComboArm 帧 8..13 跨轨 Auto Blend 重叠窗）：
  - **曲线覆盖斜坡**：两侧 `use_animated_influence=True`，influence 曲线低 `0.2→0.8`、高 `0.9→0.1` 时，实测有效权重逐帧等于曲线值，完全覆盖 Auto Blend 自动斜坡（低 `1→0`、高 `0→1`）；6 帧姿态与“直接 Action × 曲线权重”参考全匹配（diff 为空，姿态指纹两两不同）。
  - **单侧开关与回读陷阱**：仅低轨开 Animated Influence（constant `0.8`）、高轨关闭开关时，低轨有效权重恒 `0.8`，高轨恢复 Auto Blend 斜坡 `0→.2→.4→.6→.8→1`；但高轨 `strip.influence` 回读仍显示旧曲线值 `.74/.58/.42/.26/.1`，**不能作为有效权重**。同时确认 `use_auto_blend` 必须先置 False 并清 `blend_in/out`、求值一帧后再置 True 才会重算斜坡；只清零不重触发会让高轨回落有效权重 `1.0` 并产生系统性姿态偏差（探针已按正确顺序重触发）。
  - **与 Animated Strip Time 叠加**：低轨 cyclic 曲线 `strip_time 11→16`、高轨非 cyclic `2→7`，帧 8..13 映射 Action 帧低 `[10,11,0,1,2,3]`、高 `[2,3,4,5,6,7]`；低轨仅在 `strip_time≥13` 进入 cyclic 回卷（映射 0/1 时源 Action 值恰为 0，权重比值不可反推，但姿态与加权参考一致），高轨始终线性映射；6 帧全部匹配、姿态指纹两两不同。
  - 组合链验证后恢复默认状态，`final` 全摘要仍等于默认状态（无状态污染）。
- 已登记 `core/ci_regression.py::NATIVE_BLENDER_TESTS` 两项新回归（清单 23 项），并刷新 `TOOL_CATALOG.txt`。
- Python 近 15 天源码增长来源审计：新增只读可复现脚本 `diagnostics/experiment/python_growth_audit.py` 与纯逻辑回归 `tests/test_python_growth_audit.py`；报告见 `PYTHON_GROWTH_AUDIT_20261221.md` / `.json`（已刷新至 `d442e6d1`）：
  - 基线 `aac010c2`（2026-12-06 23:57，12-07 零点前最近提交）→ `d442e6d1`：树级 diff 净增 **379,647 行**（+400,256 / -20,609，2,668 个文件）；非 merge 提交逐条累加净增 384,461 行，比树级多 4,814 行（1.3%），差额来自测试/族目录整体搬迁等多轮复制删除 churn（Top：`bb1f6792` 复制测试 +42,378、`a8dd195d` 删根目录旧测试 -42,686）。
  - 树级净增分类：production 236,671 行（62.3%，1,566 变更文件）；tests 114,159 行（30.1%，904）；diagnostics 17,540 行（4.6%，92）；research_probes 4,578 行（1.2%，49）；archive_history 3,591 行（0.9%，34）；fixtures 2,048 行（0.5%，14）；reports_scripts 1,060 行（0.3%，9）。
  - 当前 Python 2610 个 / 470,014 行（基线 381 / 90,367）；严格生成标记文件 0 个；`reports/` 为手写分析脚本而非自动生成报告；重复内容仅 1 组（25 个多余空 `__init__.py`，无重复源码）；仓库跟踪 3090 文件 / 48.1MB；工作树 `rglob('*.py')` 2610 条 / 2.609s、`rglob('*')` 3489 条 / 3.597s。
- 审计脚本已统一走 `proc_io`：`git_run`/`run_capture`/`write_json`/`atomic_write_text`，不手拼 git argv、不直接 `subprocess`/`hashlib`、无重复路径字面量；审计报告文档从 `README.md` 与 `bind/REFACTOR_PLAN.md` 可达。
- viewer 守卫同步：`tools/viewer/evidence_identity.py`、`evidence_sha_closure.py`、`asset_admission.py`、`viewer_task_acceptance.py` 分别改用 `git_argv`/`run_capture`、`paths_hash.sha256_file`、`write_json`，消除 CI #1433 中遗留的 `subprocess.run`/手拼 git argv/`import hashlib`/薄封装/`write_text(json.dumps)` 违规；并同步修复上游后续新增的 `delivery_acceptance.py` 直接 `hashlib`、`core/ci_regression.py` `write_text(json.dumps)` 与 `viewer_serve.py` 自造 `os.replace`（改走 `atomic_write_bytes`）。
- 残余风险：`Animated Strip Time` 单次切帧一帧滞后要求采样侧维持同帧双刷；Rigify 上 ADD 四元数与直接 Action 不可直接对照；Rigify IK 约束恢复存在 float32 级世界矩阵抖动；统一状态哈希将控制语义摘要与姿态数值容差分开，姿态快照 4 位量化使 Rigify 退出 world max 显示为 `1e-4`（raw ≤`2.29e-5`）；`use_animated_influence=False` 时 `strip.influence` 回读可能是旧曲线值，读取方必须按开关选择曲线/Auto Blend 斜坡而非回读值；`use_auto_blend` 斜坡在清零 `blend_in/out` 后需 False→True 重触发，批量改配置的工具需遵守该时序；Auto Blend × Animated Influence × Cyclic/非 Cyclic Strip Time 已在 ComboArm 帧 8..13 与真实 Rigify 706 骨帧 108..113 验证，但任意 N 轨/多重叠区仍未穷举。

复现命令：
```bash
cd /home/user/dev/_wt_nla_combo
env -u PYTHONPATH RIGCHECK_BLENDER=/home/user/dev/AI-3d-model-library/.rigcheck-runtime/blender-5.2.5-linux-x64/blender \
  xvfb-run -a python3 -W ignore infrastructure/ci/testrun.py \
  --single tests/test_nla_combo_blender.py --json /tmp/nla_combo.json
env -u PYTHONPATH RIGCHECK_BLENDER=/home/user/dev/AI-3d-model-library/.rigcheck-runtime/blender-5.2.5-linux-x64/blender \
  xvfb-run -a python3 -W ignore infrastructure/ci/testrun.py \
  --single tests/test_rigify_nla_blender.py --json /tmp/rigify_nla.json
env -u PYTHONPATH python3 -m pytest -q tests/test_scene_state_hash.py tests/test_anim_action_contract.py tests/test_bind_audit.py tests/test_python_growth_audit.py tests/test_ci_regression.py
python3 diagnostics/experiment/python_growth_audit.py --repo . --end d442e6d1 --end-date 2026-12-21 --days 15 \
  --json bind/PYTHON_GROWTH_AUDIT_20261221.json --md bind/PYTHON_GROWTH_AUDIT_20261221.md
python3 toollint.py --tier fast
```

## 2026-12-21 真实 Rigify 混合资产 Auto Blend × Animated Influence/Time 组合验收

- 扩展夹具 `fixtures/make_rigify_nla_fixture.py`：真实 706 骨 `RIG-Metarig` 上新增 2 条默认静音 Auto Blend 轨道（总计 6 Action / 5 NLA Track / 4 条 strip_time 驱动曲线）：
  - `rig_auto_low_track/rig_auto_low_strip`：动作 `rig_auto_low`，REPLACE，101..113 / action 1..25 / scale 0.5，`use_animated_time=True` + cyclic，预置 influence 曲线 `0.2→0.8`，开关默认关闭；
  - `rig_auto_high_track/rig_auto_high_strip`：动作 `rig_auto_high`，ADD，108..120 / action 1..25 / scale 0.5，非 cyclic Animated Strip Time，预置 influence 曲线 `0.9→0.1`，开关默认关闭；
  - 重叠窗 108..113，Blender 重触发后 `blend_out_low=5 / blend_in_high=5`。
- 探针 `tests/rigify_nla_probe.py` 新增第 5 节（`auto_anim`）并写入断言，全部按 706 骨世界矩阵验收：
  - **Auto 时间映射**：低轨 `strip_time [25..30]` cyclic 映射 `[0,1,2,3,4,5]`（直接 Action 钳制到 `[1,1,2,3,4,5]`），高轨 `strip_time [4..9]` 线性映射 `[4..9]`；12 个采样行 vs 直接 Action 的矩阵 mean/P95/P99/max 全 0，位移全 0，`n_numeric=135,552`。
  - **计划/上下文**：`build_action_plan` 识别两条 Auto 轨道为 `in_nla=True`、`domain=nla_animated_scene`，窗口低轨 101..113 / 高轨 108..120；`ActionEvaluationContext` 12 个采样帧 vs 隔离 NLA 全 706 骨世界矩阵 max=0，退出完整状态一致。
  - **曲线覆盖斜坡**：两侧 Animated Influence 开启时，6 帧 vs 常量曲线参考 `world_vs_curve_max` ≤`1e-8`，vs Auto Blend 斜坡参考 `min=0.00763609 / max=3.015903`；6 个姿态摘要两两不同。
  - **单侧开关与回读陷阱**：低轨 constant 0.8、高轨开关关闭时，实际姿态 vs Auto Blend 斜坡参考 `world_vs_expected_max=0`；vs 高轨 `strip.influence` 回读值（`.9/.74/.58/.42/.26/.1`）参考差 `0.007636~0.069994`，证明真实 Rigify 上回读值同样不可用于权重判断。
  - **时间+影响叠加**：两侧 Animated Strip Time 与 Animated Influence 同时开启，低轨 cyclic / 高轨非 cyclic 全部 6 帧 vs 同时间映射常量权重参考 `world_vs_ref_max` ≤`1e-8`；恢复 Auto 轨道初始配置后完整状态 `full_equal=True`、语义/姿态摘要一致、姿态最大残差 0，最终 `final.diff=[]`。
- 回归 `tests/test_rigify_nla_blender.py` 更新夹具清单（6 Action/5 Track/4 驱动曲线）并新增 `auto_anim` 全量断言；既有 Rigify 默认影响/上下文/RIG-Metarig 与 Metarig 审计/异常恢复断言继续全部通过。
- 残余风险：真实 Rigify 只覆盖固定的 108..113 双轨重叠窗；任意 N 轨/多重叠区、外部工具错误清零 `blend_in/out` 或漏掉 `use_auto_blend` 重触发时序仍未自动检测；`strip.influence` 回读非有效权重的约定仍需调用方共同遵守。


复现命令（真实 Rigify Auto Blend 组合）：
```bash
cd /home/user/dev/_wt_nla_combo
BL=/home/user/dev/AI-3d-model-library/.rigcheck-runtime/blender-5.2.5-linux-x64/blender
rm -rf /tmp/rig_auto && mkdir -p /tmp/rig_auto
"$BL" -b --factory-startup --python-exit-code 1 \
  -P fixtures/make_rigify_nla_fixture.py -- --out /tmp/rig_auto/rigify_nla.blend
"$BL" -b /tmp/rig_auto/rigify_nla.blend --python-exit-code 1 \
  -P tests/rigify_nla_probe.py -- --root "$PWD" --work /tmp/rig_auto
env -u PYTHONPATH RIGCHECK_REQUIRE_BLENDER=1 RIGCHECK_BLENDER="$BL" \
  xvfb-run -a python3 -W ignore -m unittest tests.test_rigify_nla_blender -v
```
