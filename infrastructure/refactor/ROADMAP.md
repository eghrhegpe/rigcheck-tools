# 架构重构路线图（2026-12-21）

本文件只记录**下一批目标与进入条件**，避免把「函数拆小」本身当成成果。
每个目标必须满足：有行为契约/快照或真实 Blender/浏览器冒烟、拆分前后输出一致、每轮推送 `origin/master`。

## 候选盘点

| 目标 | 现状 | 已有验证 | 近期并行改动 | 建议 |
|---|---|---|---|---|
| `bind/bind_gate.py::main` | 588 行（原 900） | `tests/test_bind_gate.py` 148 项；真实 Blender 空场景冒烟 | 中（本轮主改） | **P0 继续拆完 B1** |
| `bind/bind_flow.py::main` | 492 行 | `tests/test_bind_flow.py` 阶段决策单测 | 高（近期 43 次提交） | P0 排在 B1 后，先对齐远端 |
| `bind/bind_views.py::main` | 370 行 | `test_bind_views*.py` | 中 | P0 B4 |
| `bind/bind_probe_deform.py::main` | 287 行 | 缺专门单测 | 低 | P0 B3，先补合成骨架冒烟 |
| `tools/glb/glb_gate.py::gate` | 329 行 | `test_glb_gate_split_gap.py`、`test_glb_gate_where.py` | 低 | **P1 下一族首选**：纯 Python、交付闸门、可合成 GLB 字典测试 |
| `anim/anim_ik_gait.py::run_gait` | 622 行 | 仅数学/源码契约测试；无步态资产夹具 | 中 | P2：先建 golden 快照与可复现步态夹具，再拆；否则触发停止条件 |
| `tools/weight/weight_geodesic_bind.py::main` | 360 行 | 1 个真实 Blender `foot_rigid` dry-run 冒烟 | 低 | 备选：需先补合成边界测试，收益偏实验工具 |
| `tools/viewer/viewer_contract_check.py::main` | 501 行（含内嵌 `run` 433） | 多个 viewer 路由/静态测试，活浏览器契约成本高 | 低 | 暂缓：CDP 回归成本高于拆分收益 |
| `core/manifest.py::main` | 467 行 | manifest 单测较多 | 低（但 core 目录并行活跃） | 暂缓：与并行会话协调后再动 |

## P0：收口 `bind/` 族

按 `bind/REFACTOR_PLAN.md` 执行，不新增规则或测试数量指标，只以可测边界和判词一致性收口。

1. **B1.3 `bind_gate.main`**：抽
   - G6r 刚体件阶段（标签/发束/手臂豁免 + `rigid_parts`/`dom_bad` 汇总）；
   - G8 真实动作阶段（action 选择、clip 行汇总与 `clip_info`）；
   - `_scope_fail` + `gate_verdict_summary` + `wsrc` 判定段。
   目标 `main` 588 → ≤ 400；每段至少补 1 个假对象单测，打印文本/JSON 字段不变。
2. **B1.4**：按阶段抽 G6/G6t/G7 helper，目标 `main` ≤ 200；保留 `build_gate_report` 字段顺序。
3. **B2–B4**：依次处理 `bind_flow`、`bind_probe_deform`、`bind_views`，沿用计划中的停止条件。
4. 每轮验证：
   ```bash
   export PYTHONPATH=/home/user/dev/_tools/pylib:$PWD
   python3 tests/test_bind_gate.py
   python3 infrastructure/ci/testrun.py test_bind_gate test_bind_flow test_bind_views
   python3 tests/test_dep_direction.py
   python3 infrastructure/inventory/architecture_census.py check
   python3 toollint.py --tier fast
   ```
   真实 Blender 空场景冒烟：`bind/bind_gate.py -- --finger-mode off --quiet` 应输出 `GATE arm 找不到骨架` 且 rc=2。

## P1：下一族目标 `tools/glb/glb_gate.py::gate`

选择理由：交付闸门直接决定资产能否出库，纯 Python 可构造合成 GLB 字典，回归快；近期无并行冲突。
拆分前先补/固定现有测试对 `findings`、`where`、`weight_sum`、`verdict` 的快照断言。

1. `_scan_glb_mesh_stats(g, binc, ...)`：遍历 primitives，返回顶点/bbox/权重和/骨质量/索引上限等统计，不产出 findings。
2. `_judge_rig_structure(...)`：生成 `RIG_NO_SKIN`、`RIG_NO_WEIGHTS`、`RIG_NO_JOINTS`、`JOINT_INDEX_OOR` 等结构类 findings。
3. `_judge_weights(...)`：生成 `UNWEIGHTED_VERTS`、`WEIGHT_SUM`、`MAX_INFLUENCES`、权重解剖 findings。
4. `_judge_delivery_extras(...)`：拆件闸门、动画常量、预算 INFO。
5. `gate` 保留为薄编排：parse → scan → judge → 汇总 verdict；目标 `gate ≤ 120` 行，单 helper ≤ 150 行。

验证：`python3 -m unittest tests.test_glb_gate_split_gap tests.test_glb_gate_where tests.test_glb_export` + 现有 GLB 必跑组（见 `tools/glb/STANDARD.md`）+ `architecture_census.py check`。
停止条件：若拆分只是搬运参数或 findings 顺序无法稳定复现，则停止并保留测试收益。

## P2：`anim/anim_ik_gait.py::run_gait`（先补验证再拆）

`run_gait` 622 行是当前最大业务函数，但现有测试只覆盖步态数学与源码字符串契约，仓库无步态 `.blend` 夹具。
进入条件未满足前不拆：
1. 建可复现的合成/夹具骨架步态输入，产出 `walk_ik.json` / `run_ik.json` 关键字段与关键帧姿态摘要的 golden 快照；
2. 用真实 Blender 跑通 walk/run 各一条基线；
3. 再按 CLI 参数解析、静息量/前向/pole、逐帧步态循环、idle 生成、导出与判词五段拆，禁止改变采样/数值口径。

## 暂缓项

- `core/manifest.py::main`：影响面大且 `core/` 有并行会话，先在任务边界外协调。
- `tools/viewer/viewer_contract_check.py::main`：真实浏览器/CDP 端到端验证成本高，拆函数不能替代活浏览器回归，暂缓。
- `tools/weight/weight_geodesic_bind.py::main`：实验工具，现有冒烟只验证 dry-run 契约；若纳入，先补合成网格测地线/孤岛/腿部锁定测试。

## 交接运行方式

```bash
cd /home/user/dev/_wt_archgov
git fetch origin master -q && git rebase origin/master
export PYTHONPATH=/home/user/dev/_tools/pylib:$PWD
# 通用扫描与抽函数草案
python3 infrastructure/inventory/split_plan.py scan bind --min-lines 80
python3 infrastructure/inventory/split_plan.py extract bind/bind_gate.py main <start> <end>
```