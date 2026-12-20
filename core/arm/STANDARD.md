# arm/ 手臂共享库标准（拆分规范）

面向「手臂（手以外：肩—上臂—肘—前臂—腋下—腕）」相关脚本的拆分与收口约定。
`core/arm/` 是 **core 下的子领域共享库**，不是顶层 domain 包：`architecture.json`
契约规定 domain→core only，`pose/` 等 domain 若 import 顶层 `arm` 会触发
`test_dep_direction` 越界；放进 `core/` 后 tools/domain/diagnostics 都可合法复用。
它同样不是 TOOLS 脚本族：文件名不带 `arm_` 前缀，`registry.family_dirs()` 不会把它
当 canonical 脚本，因此不进入 `TOOL_CATALOG.txt` / `rigcheck_tools.TOOLS` 台账。

## 1. 判定：什么进 `core/arm/`，什么留在原位

**进 `core/arm/`（四条同时满足）**

1. 语义只属于手臂：换到腿/头/躯干即不成立（通用网格工具不进）；
2. 纯逻辑：只依赖标准库或 numpy，不 import `bpy` / `mathutils` / `BVHTree` /
   文件系统 / 渲染；输入是 numpy 数组或简单点/命名序列；
3. 至少被一个生产脚本或测试复用，或者承载必须单源的口径（公式、阈值、分类表）；
4. 依赖方向合规：domain→core（`architecture.json` `contract.layers`）；可以导入
   `core` / `core.*`，不得导入 `hand` / `parts` / `bind` / `tools` / `infrastructure`
   —— 需要部位语义或环境数据时，由调用脚本传参进来。

**留在原位（任一即留）**

- 部位语义/骨链定义：`core/parts/arm.py`（`Arm` 类）+ `parts/arm.py`（旧路径
  shim）留在 `core/parts`，供 skirt/hand/工具共用，搬进 `core/arm/` 会破坏依赖方向。
- 绑定/权重门禁耦合：`tools/weight/weight_arm.py` 依赖 `bind.bind_lab` 与
  `core.uv_island` → 脚本留在 `tools/weight`，纯数学进 `core/arm/weight_core.py`。
- 骨架修/建脚本：`tools/rig/arm_mirror_fix.py`、`tools/rig/rig_arm_build.py`
  留在 `tools/rig`；后者为已停用 legacy，不扩写、不追加测试资产。
- 姿态采样入口：`pose/pose_arm_pose_sweep.py`、`pose/pose_arm_sweep.py` 归
  `pose/STANDARD.md`（关节/脚滚/手臂姿态扫描），入口留在 `pose/`。
- 流程编排/一次性探针/运维辅助：`diagnostics/experiment/arm_lab.py`（诊断层编排）、
  `diagnostics/probes/measure_arm.py`（资产专用探针）、`scripts/arm_profile.py`、
  `scripts/arm_profile_obj.py`（`architecture.json` → `auxiliary.scripts` 已声明
  「手臂轮廓」）均留在原位；`pose/pose_arm_sweep.py` 的进程调用/拼图也留原位，只抽解析口径。
- bpy 采集/驱动壳：`tools/rig/rig_arm_torso_probe.py`、
  `tools/rig/rig_armpit_constraint_probe.py` 留在 `tools/rig`，只把纯判据抽进 `core/arm/`。

## 2. 归属表（2026-12-20 基线）

| 原文件 | 去向 | 抽出的 `core/arm/` 模块 | 说明 |
|---|---|---|---|
| `tools/weight/weight_arm.py` | 留原位（tools/weight） | `weight_core.py` | 距离场、同侧/锚骨掩码、1/d^p top-k 归一、肩带窗、肘 smoothstep |
| `scripts/arm_profile_obj.py` | 留原位（auxiliary） | `profile_core.py` | OBJ 读入、轴向剖面、极小（肘/腕）、三段比例 |
| `tools/rig/rig_arm_torso_probe.py` | 留原位（tools/rig） | `torso_rules.py` | 臂/躯干骨分类、骨对键/侧别、环条形状判据、band 换算 |
| `pose/pose_arm_pose_sweep.py` | 留原位（pose） | `pose_rules.py` | 轴系识别、躯干保护区、位移/边长应变统计 |
| `tools/rig/arm_mirror_fix.py` | 留原位（tools/rig） | `mirror_rules.py` | 臂骨名单、DEF-*.R 筛选、YZ 镜像坐标/roll |
| `tools/rig/rig_armpit_constraint_probe.py` | 留原位（tools/rig） | `armpit_rules.py` | 袖骨常量、袖底候选、袖面判定、overlap 对去重（合并两处重复实现） |
| `tools/rig/rig_arm_build.py` | 留原位（tools/rig） | 无 | 已停用 legacy（默认 exit 4），待删/待定 |
| `pose/pose_arm_sweep.py` | 留原位（pose） | `sweep_rules.py` | `--extra` 解析、rig_parts2 读数抽取、基线拉伸行匹配（进程/拼图留脚本） |
| `diagnostics/experiment/arm_lab.py` | 留原位（diagnostics） | 无 | 批量编排 + 报告，不属共享库 |
| `diagnostics/probes/measure_arm.py` | 留原位（diagnostics） | 无 | 「小春」资产专用一次性探针 |
| `scripts/arm_profile.py` | 留原位（auxiliary） | 无 | Blender 渲染手动描点壳 |
| `core/parts/arm.py` + `parts/arm.py` | 留原位（core/parts） | 无 | 共享部位语义 `Arm`；新增 `tests/test_arm_parts.py` 补行为测试 |

## 3. 命名与代码规范

- `core/arm/` 内按主题命名：`*_core.py`（数值/测量）或 `*_rules.py`（分类/筛选/阈值），
  **不加 `arm_` 前缀**（加了会被 `registry.family_dirs()` 认成脚本族，需要补
  `TOOL_CATALOG` / 台账 / argv 金样）。
- 阈值、词表、常量集中在对应模块顶部（如 `AR.SLEEVE`、`PR.TORSO_V_MAX`），调用脚本
  只引用不复制；禁止在脚本里留第二份公式（由各 `test_arm_*.py` 的
  `t_scripts_use_shared_core` 守卫）。
- 纯模块不持有 bpy 对象、不读盘、不打印；异常输入（零长段、零长边、空作用域、
  总长为 0）返回确定的零值/空值而非 nan 或抛错。
- 需要 bpy/mathutils 的新逻辑留在调用脚本；不得为了搬目录 import bpy。

## 4. 测试规范

- 每个 `core/arm/` 模块对应 `tests/test_arm_<topic>.py`，沿用仓内风格
  （`t_*` 函数 + `testkit.sweep` + `emit_rc`），无需 Blender 即可运行。
- 每模块至少覆盖：正常路径、阈值恰等/刚过边界、退化或空输入、`t_scripts_use_shared_core`
  （调用脚本确实走共享口径）。部位语义用 `tests/test_arm_parts.py` 守 `Arm` 类行为。
- 现状对比（拆前 → 拆后）：
  - 拆前：无任何 `tests/test_arm_*.py`；仅 `test_pure_script_entrypoints`（`arm_lab`
    导入卫生）、`test_core_shared_round9`（`parts.arm` 导入别名）、`test_part_merge` /
    `test_part_roles`（zone 归属）、`argv_scanners_golden`（`arm_mirror_fix._args`）
    等间接覆盖 → 行为口径零保护。
  - 拆后：9 个 `tests/test_arm_*.py`（`weight_core` / `profile_core` / `torso_rules` /
    `pose_rules` / `mirror_rules` / `armpit_rules` / `sweep_rules` / `parts` / `standard`），共 56 项检查。
- 运行：`for f in tests/test_arm_*.py; do python3 "$f" || break; done`。

## 5. 拆除流程（后续继续拆时照此执行）

1. 先写 characterization test 冻结原脚本输出/公式（TDD，先红）；
2. 纯函数搬入 `arm/<topic>_core.py` 或 `arm/<topic>_rules.py`；
3. 原脚本改为 `from arm import ...`，CLI 参数、stdout/JSON 文案与数值保持逐字节一致；
   文件未搬目录则不产生 shim；
4. 若将来确实要把 arm 专属 CLI 脚本整体迁进 `core/arm/`：文件名必须改成 `arm_*.py`，
   同步 `rigcheck_tools.py` / `infrastructure/registry/ledger_appended.py` /
   `TOOL_CATALOG.txt`（`script_inventory --write-catalog`）/ `tests/fixtures/argv_scanners_golden.json` /
   架构普查，旧路径留转发 shim，并更新 `pose/STANDARD.md`、`tools/rig/STANDARD.md`、
   `tools/weight/STANDARD.md` 的边界声明；
5. 跑完第 6 节验证且全绿才提交。

## 6. 验证

```bash
for f in tests/test_arm_*.py; do python3 "$f" || exit 1; done
python3 tests/test_dep_direction.py
python3 tests/test_architecture_census.py
python3 tests/test_family_ownership.py
python3 tests/test_tool_catalog.py
python3 tests/test_pure_script_entrypoints.py
```