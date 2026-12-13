# 图生 3D 模型体检工具（Tripo / 混元 · 千余脚本 + 网页控制台）

<!-- 别在这里写绝对数字：2026-12-11 实测这行写「120+」时盘上已是 1129 个脚本。
     实时数以 `python _rigcheck\run.py toollint` 的 `toollint/index` 行为准。 -->

花 100 积分智能拓扑 / 50 积分高精度生成之后、花钱绑骨之前——先把会让你返工的硬伤查出来。
每项检查都给下一步动作，不只报数字。

## 能查出什么

九项检查。每项先回答「这关不过会怎样」，再告诉你去哪看读数。

| 检查项 | 不过会怎样 | 它报什么 |
|---|---|---|
| **面数 / 骨数预算** | 手机上跑不动、VRChat 上传被拒 | 三角面 / 骨数 / 面骨比，按 PC·移动·VRChat·Quest·道具分档；超标直接说「先减面」还是「先补骨」 |
| **生成件拓扑** | 绑骨时骨骼窜到隔壁件、蒙皮一塌糊涂 | 连通块 / 边界边 / 重合顶点三个数。929 块、1.9 万边界边就别急着绑；0/0/0 也别瞎焊 |
| **白模逐件体检** | 一件坏壳拖垮整件权重 | 薄壳 / 负体积 / 碎裂 / 开壳 / 非流形五类，定位到「第几件」，回答「能不能整件绑」 |
| **跨关节长壳** | 整件权重给 1.0，弯关节就撕裂 | 按 bbox 跨度预警：这件必须 heat 权重 + 吸附，不能一把梭 |
| **多变体对照** | 挑了一版碰运气，另三版白花钱 | 四版同看 + 分色矩阵 + 部位对比，Tripo 一次出四版全部登记 |
| **形变与动作** | 抬个手肩膀就穿模，交付了才发现 | 单骨 ±45° 姿态排行、超线边真值（不是导出样本条数）、接缝错位、帧峰值；阈值按读数自身身高算，不跨资产搬 |
| **UV 热区** | 脸糊成一片，返工重展 UV | 最糊的 UV 岛投影到身高带——点一下就知道糊在胸还是腿，该扩 UV 还是改走结构型平涂 |
| **朝向** | 导入引擎面朝后，动画全反 | 不靠眼睛猜前后，用骨骼 / GLB 矩阵判 |
| **骨-网格兼容** | 某根骨头空转，蒙皮没跟上 | 每根 DEF 骨的空骨 / 自身权重顶点最近距离 / 凸包 / 覆盖比。**定位：体检报告，非闸门**——`REVIEW` 由人工摘进 `known_limits`，不阻塞交付 |

最后一项的阈值 `max(60mm, 0.35×骨长)` 按 1.16m 身高标定，换尺度资产必须重标，别把 `--far-mm` 当质量旋钮。细节见 `_rigcheck/fit_probe.py` 的 docstring，接入位置见 `.agents/skills/3d-asset-pipeline/references/s6-delivery.md`。

## 口径规约：面集为权威，启发式只做体检

部件范围（头发集、贴片组、拆分账）一律落成**可版本化的面集清单**（`_rigcheck/fixtures/*.json`），
manifest 记 sha16 与数量；工具按清单切，切完必须过面账（hair + body = total）。

- 任何"按高度 / 面积 / 壳数 / UV 岛"的自动规则只能当体检，**不能当作部件口径**，
  选不全时在 manifest 里如实报数，不许静默截断；
  实例：独角兽常服头发按壳选只到 7,793 面，真值 9,558 要靠 faceset。
- **跨资产不搬数字**：442 面是「朝武芳乃-私服」（29,807 面 / 65 壳）的 face 贴片面数，
  独角兽常服没有独立贴片组（眼睛画在 2,991 面脸壳的贴图上），拿 442 去断言会永远失败。
- 清单缺失时断言必须写 `unverified`，不许用启发式凑一个通过。

### 破坏性动作要过拓扑守卫

针类缺陷默认建议「删面重建」，但**建议不是许可**。`core/actiongate.py` 在动手前判三件事：

- 原网格水密（开边=0 且非法边=0）→ 拒，降级为「翻回/重建」
- 候选面 1 环内有非流形边 → 拒（本仓 19/22 件带全局非法边，但只有 3/22 件的非法边贴着候选面，所以只看局部）
- 删后壳数增加 / 非法边增加 → 回滚，不提交

全库 3982 个候选面实测：**3418（85.8%）可安全删，564 必须拒**（56% 面自身挂非法边、35% 1 环内有、9% 会劈开壳）。
检出精度（`quadq`，对负例分离 449 倍）与操作许可是两回事，分别验收。

判据与回放在 `../docs/845`；负控 `tests/test_actiongate.py`（8 组，<1s）。

### 夹具清单（互不可混用）

| 夹具 | 资产 | 面数 | 说明 |
|---|---|---|---|
| `fixtures/hair958_faces.json` | 独角兽常服 | 9,558 | 真头发面集（头壳 6,349 + 发饰 3,209），sha16 `f8b0aa2bbb68f0a5` |
| `fixtures/fanai_face_442_faces.json` | **千恋万花-朝武芳乃 私服** | 442 | 眼/眉/嘴贴片；面 id 是「9 件合并体」里的区间 `[10968, 11410)`，拼接规范见 `fanai_face_442_spec.json` |

**禁止混用**：`fanai_face_442_faces.json` 只能配私服合并体（29,807 面 / 65 壳），
拿去断言独角兽会永远 fail —— 独角兽没有独立贴片组，眼睛画在 2,991 面脸壳的贴图上。

## 出图取景统一入口

**渲染不是调相机，是先把坐标烘对。** 模型在 Blender 里常带一个不显示的 `matrix_world`（缩放/旋转），
你直接量 `me.vertices` 拿到的是局部坐标，跟世界坐标对不上——同一个月踩过两次：一次让球穿出画面 2cm，一次让相机对着空气拍。

正确顺序就三步：`bake_world(obj)` 把 `matrix_world` 烘进网格 → `world_bounds()` 取真实 bbox → `ortho_setup()` + `shot()` 对准。
**不要用 `me.vertices` 直接算 bbox，也不要手写相机欧拉角。** 12 条单测钉住朝向、取景与守门。

出图之后还有四道闸（空图 / 裁边 / 基线冻结 / 同帧+N视图），一页纸见主仓 `docs/1166-shot_pipeline_onepager`；
哪些出图点该接、哪些不接，见 `docs/1167-render_site_triage`。三种入口：

- 单帧成品：`render_common.render_to(scene, path)`——特写/局部图显式 `guard=False`
- 剪影链：`shotlib.render()` 自带 alpha 全 0 自检（只判有没有东西）
- 序列：`shot_util.assert_sequence_samples(首/中/尾)`——只判空，不判构图（绕圈贴边合法）

## 门禁分层：两层职责 + 三级执行

门禁分为**两层**，它们是不同职责边界，**不是包含关系**，也不能互相塞规则：

| 层 | 规则数 | 管什么 | 怎么跑 |
|---|---|---|---|
| 基础层 `run_tree` | 9 | 一棵工具树是否满足**项目无关**的完整性要求（入口能跑、引导块不重复、公共层不断供…） | `toollint.py --tree <目录>`，可量任意第三方树 |
| 项目层 | 30 | rigcheck-tools **自身**的资产、索引、报告与仓库约定（016 收录、基线增量、stdio 兜底…） | `toollint.py` / `--tier fast\|full` |

项目层内部再按**执行时机**分三级 —— 这是工程取舍，不是严格性取舍：

| 时机 | 跑什么 | 代价 | 为什么装在这里 |
|---|---|---|---|
| pre-commit | 只跑本次 staged 的定向检查（bypass 留痕 / `testrun --staged` / 路径归属） | 秒级 | 提交要快，否则人学会 `--no-verify` |
| **pre-push** | **`--tier fast`：项目层 9 条**（契约 `tier=fast`，合计约 9.7s 边际 / 独立跑约 21s） | 十秒级 | push 是「这段代码要出去了」的第一个真实出口 |
| 定时任务 / CI | `--tier full`：项目层 30 条全部 | 约 60s | 慢检查按天跑；CI 建好后再叠一层集成验证 |

规则集合**只从 `rule_contract.py` 取**（`tier` 是唯一分层来源）。契约里登记了却没接上入口 ⇒ `rc=2`，**不许静默跳过**——漏跑一条比跑得慢严重得多。

返回码：`0` 通过 / `1` 规则违规 / `2` 没判成（契约漏接、工具不可用、**判定输入不稳定**）。**`rc=2` 同样阻止 push**：不知道干不干净，就不能当作干净。

关于「判定输入可信性」——`run_tier` 会在扫描前后各取一次收据（`workspace_stability_check`：git 视图 + 被扫文件内容摘要）。有变化即 `rc=2`，明说结论不可信。**它的边界要记住**：前后摘要相同不代表扫描期间没发生「改了又改回」，真正的原子保证只能对固定 git tree / 独立 worktree 跑门禁。所以它叫 stability，不叫 atomic。

## 快速开始

工具仓要作为 `_rigcheck` 子目录放进工作根（手册 `docs/` 在主仓 `AI-3d-model-library`，不在本仓）。**工具+账两仓缺一不可**：
本仓只放代码，读数与台账在账仓 `rigcheck-data` 里，各仓的生成块与 `status` 都从它取数。

```bash
git clone https://github.com/eghrhegpe/AI-3d-model-library.git
cd AI-3d-model-library
git clone https://github.com/eghrhegpe/rigcheck-tools.git _rigcheck
git clone https://github.com/eghrhegpe/rigcheck-data.git  _rigcheck/reports
```

资产工作以**资源区 `rigcheck-assets`（或成品区 `rigcheck-dist`）为工作根**——仓根即资产根，工具链直接在里面跑：

```bash
git clone https://github.com/eghrhegpe/rigcheck-assets.git ../rigcheck-assets
cd ../rigcheck-assets
git clone https://github.com/eghrhegpe/rigcheck-tools.git _rigcheck
git clone https://github.com/eghrhegpe/rigcheck-data.git  _rigcheck/reports
python _rigcheck/run.py status                 # 秒级刷状态（权威台账在 rigcheck-dist）
python _rigcheck/run.py brief . --asset 资产名  # 单个资产
python _rigcheck/run.py doctor --public        # 公开 clone 形态体检（见下）
python _rigcheck/run.py serve --port 9000      # 网页控制台：7 个页签（含台账）
```

### 公开 clone 上 `doctor` 为什么会红

公开仓只收 `*.md` + `asset.json`，模型二进制、`.work/` 与「料」（探针可重跑的 png/dump）都不进任何库。
所以 `status`/`docslint`/`table`/`critique` 在无件 clone 上**必然红**，红项与真回归混在一起，闸门就没有信号了。

`doctor --public` 把这些**已登记**的缺件条降级成 `·` 并标注 `[public] 预期缺件：原因`，单列豁免计数；
**没登记的 red 一律照红**（例如「命名不合规」、以及账仓没 clone 到位时的「真源塌缩」——后者是装错，不是缺件）。
判据放宽到「已知缺件」，不放宽到「所有红」。登记表在 `run.py` 的 `PUBLIC_EXPECTED`，新增类别要写进那里并配回归用例。

有二进制的机器请跑不带 `--public` 的 `doctor`，两种模式不互相代替。

读数全部落盘为 JSON，可脚本直读。给 AI 用：三仓都在时，`../docs/` 就是操作手册，它能自己跑检查、按台账出结论。

## 缺陷查看器（defect_viewer）

`defect_viewer/` 是本仓的网页控制台：读 `reports/` 下的 JSON 与图片，用缩略图墙 + 3D 舞台看缺陷分布，点进单个资产能逐条看警告。

```sh
python3 run.py serve      # 起本地服务，浏览器打开提示的地址
```

警告分三档：红 = 关键错误（如交付件缺失）、黄 = 可操作警告（如冻结指纹不一致）、灰 = 信息级（存量件普遍缺、不是坏件）。

改警告配色、严重度判定或概览页布局之前，先读
[`defect_viewer/OPTIMIZATION_LOG.md`](defect_viewer/OPTIMIZATION_LOG.md)——那里记了每一档为什么这么分、哪些代码是「规则未记/未冻结」这类**存量普遍缺**，以及 2026-12-10 那轮验证过的 bug。别把灰色调回黄色：12 个资产 8 个超线时，「满屏警报」等于「没有警报」。

## 兼容性

支持 Tripo / 混元生成的 OBJ / GLB 模型，按项目分类存放。本机需装 Python 3 + Blender 5.x（只在某些渲染 / 探针里用）；Blender 不在 PATH 就设 `RIGCHECK_BLENDER`。

## 不做什么

不自动修模、不替你绑骨、不判美丑。只回答「哪里有问题、该往哪走」；生成阶段就缺件 / 坏拓扑的，回生成端局部重绘。



**说明手册已迁到 `docs/001-RIGCHECK.md`**（2026-11-28）。为什么要迁：经验写在 `_rigcheck/reports/*.md` 里没人会去翻，
同一条结论被两路各自重验了一遍；现在**所有 `*.md` 一律进 `docs/`**，这里只留脚本和数据。

| 你想要的 | 去哪 |
|---|---|
| 怎么跑闸门、判据口径、五条检测、基线、坑 | `docs/001-RIGCHECK.md` |
| 每条结论的原始读数（`*_gate.json` / `*_seam_slip.json` / `*_obj_peek.json`） | 本目录 `reports/` |
| 目检渲染（`*.png`） | 本目录 `reports/`（含 `reports/honami/`、`reports/luhua/`、`reports/ds/`） |
| 项目级标准与决策记录 | `../docs/` |
| 入口宪法（死路表 / 预算 / 目录约定） | `../AGENTS.md` |

一条命令出结果（cwd 在资产根目录）：

```powershell
python _rigcheck\run.py deliver --asset ch_x --blend x.blend --glb x.glb --out 资产目录\asset.json
python _rigcheck\run.py budget .          # 入场预算
python _rigcheck\run.py gate .            # 整棵树结构闸门
```

新写文档请直接写进 `../docs/`，不要在本目录留 `*.md`（本文件是唯一的例外，因为它必须对得上目录名）。
