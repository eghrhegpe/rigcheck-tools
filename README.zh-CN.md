# 图生 3D 模型体检工具（Tripo / 混元 · 数百个专项检查脚本 + 网页控制台）

[English](README.md) · [工具目录](TOOL_CATALOG.txt) · [MIT 许可](LICENSE)

## 只检查一个 GLB

在 Python 3.10+ 虚拟环境中执行以下命令。只需要本仓，无需安装 Blender。可编辑安装后请保留源码目录。

```sh
git clone https://github.com/eghrhegpe/rigcheck-tools.git
cd rigcheck-tools
python -m pip install -e .
rigcheck quickcheck fixtures/demo/demo_bad_rig.glb --target quest
```

样例故意带有缺陷，预期返回 `FAIL` 和退出码 `1`。打开 `.quickcheck/quickcheck.json`，在 `structure.findings` 中找 `UNWEIGHTED_VERTS`，其 `where.verts` 应为 0 到 7。换成自己的 GLB 时只需替换文件路径。下文以 `_rigcheck/` 开头的命令按多仓目录布局编写。

<!-- 别在这里写绝对数字：脚本数每天在涨，实时数以 `python3 _rigcheck/run.py toollint` 的 toollint/index 行为准。 -->

花积分生成、花钱绑骨之前，先把会让你返工的硬伤查出来。
每项检查都给下一步动作，不只报数字；跑不了的检查会明写「跳过」，不会被当成通过。

> **本仓只是代码**。操作手册、判据证据、逐资产验收记录都在主仓
> [`AI-3d-model-library`](https://github.com/eghrhegpe/AI-3d-model-library) 的 `docs/`；
> 读数与台账在账仓 [`rigcheck-data`](https://github.com/eghrhegpe/rigcheck-data)。
> 只看代码不看手册，能把命令跑起来，但判不出结论对不对。

## 工具目录和登记

当前脚本路径见 [TOOL_CATALOG.txt](TOOL_CATALOG.txt)。增删或移动脚本时，先暂存路径，再运行
`python infrastructure/inventory/script_inventory.py --write-catalog`，把更新后的目录一并暂存。不需要修改主仓旧索引。
`python infrastructure/inventory/script_inventory.py --check-staged-catalog` 会对照同一个暂存区拒绝漏项、残留项和格式漂移。
目录只说明文件存在，不替代脚本入口登记或真实验收。

### 复跑跨仓 CI

CI 先解析主仓、账仓、成品区和资源区的提交，再让常规闸与 Blender 验收使用同一组已解析的版本。资源区仍只取说明索引。
GitHub Actions 的摘要与 `gate-workspace-*` / `binding-workspace-*` 附件记录**实际检出并通过身份核对**的 SHA。
要按一组输入重跑，手动启动 CI 时选择指向原工具提交的 ref，并把 `gate-workspace-*` 里的四个外部 SHA 全部填入
`docs_sha`、`reports_sha`、`dist_sha` 和 `assets_sha`；四项都不填则解析当次上游版本。此回执固定仓库输入，不表示运行器镜像或网络依赖已锁定。

全量回归分三组独立检出，组内串行，避免测试互写读数。
`baselines/ci_regression_weights.json` 是排程估计，不是允许跳过的名单；新文件仍进全量。

保留两类独立验证：真实 CLI 接线与小夹具字段契约，常规闸与 Blender 验收。固定参数或状态映射不必重复做全仓探测；回归分片也不复用旧通过判词。

## 能查出什么

九项检查。每项先回答「这关不过会怎样」，再告诉你去哪看读数。

| 检查项 | 不过会怎样 | 它报什么 |
|---|---|---|
| **面数 / 骨数预算** | 手机上跑不动、VRChat 上传被拒 | 三角面 / 骨数 / 面骨比，按 PC·移动·VRChat·Quest·道具分档；超标直接说「先减面」还是「先补骨」 |
| **生成件拓扑** | 绑骨时骨骼窜到隔壁件、蒙皮一塌糊涂 | 连通块 / 边界边 / 重合顶点三个数。929 块、1.9 万边界边就别急着绑；0/0/0 也别瞎焊 |
| **白模逐件体检** | 一件坏壳拖垮整件权重 | 薄壳 / 负体积 / 碎裂 / 开壳 / 非流形五类，定位到「第几件」，回答「能不能整件绑」 |
| **跨关节长壳** | 整件权重给 1.0，弯关节就撕裂 | 网页分件表按 bbox 覆盖的身高带数标出长壳并提示 heat 权重 + 吸附（**展示读数，不进 g1gate 判词**）；g1gate 的 `JOINT_LOOPS`「关节带」行只判连通与密度，属读数行、不阻断（四版实测 WARN 0） |
| **多变体对照** | 挑了一版碰运气，另三版白花钱 | 四版同看 + 分色矩阵 + 部位对比，Tripo 一次出四版全部登记 |
| **形变与动作** | 抬个手肩膀就穿模，交付了才发现 | 单骨 ±45° 姿态排行、超线边真值（不是导出样本条数）、接缝错位、帧峰值；阈值按读数自身身高算，不跨资产搬 |
| **UV 热区** | 脸糊成一片，返工重展 UV | 最糊的 UV 岛投影到身高带——点一下就知道糊在胸还是腿，该扩 UV 还是改走结构型平涂 |
| **朝向** | 导入引擎面朝后，动画全反 | 不靠眼睛猜前后，用骨骼 / GLB 矩阵判 |
| **骨-网格兼容** | 某根骨头空转，蒙皮没跟上 | 每根 DEF 骨的空骨 / 自身权重顶点最近距离 / 凸包 / 覆盖比。**定位：体检报告，非闸门**——`REVIEW` 由人工摘进 `known_limits`，不阻塞交付 |

最后一项的阈值 `max(60mm, 0.35×骨长)` 按 1.16m 身高标定，换尺度资产必须重标，别把 `--far-mm` 当质量旋钮。细节见 [`diagnostics/probes/fit_probe.py`](diagnostics/probes/fit_probe.py) 的 docstring，接入位置见主仓 [`g4-delivery.md`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/.agents/skills/3d-asset-pipeline/references/g4-delivery.md)。

### 白模埋入近线复采（可选）
`python _rigcheck/run.py g1gate sample.obj --buried-area-recheck --json review.json`（也支持 GLB）。
仅复采旧读数在 [3%, 5%) 的件对，优先接近 5% 的候选，每模型最多 8 对，绕数预算按实际送入的点×目标三角形计。
JSON 只新增 `buried_area_recheck`，不改检查行、门禁判词或退出码；`above` 须经目标壳局部自交检查后才保留，仍不是几何确证。
跨线区间、未可信壳和预算限制都不能作干净结论，不以本报告替代独立几何复测或目检。
每段用双侧 97.5% Wilson（α/2），两段按 union bound 给出家族 95% 置信；第二段使用独立随机种子，其条件覆盖率不单独承诺。合成几何 400 种子在 5% 真值处实测错判 20/400（=5%，压线），4.5%/5.5% 处 0 错判；详见 `diagnostics/experiment/buried_recheck_coverage.py`。候选带下沿 3%（`BURIED_RECHECK_MIN_FRAC`）是诊断范围常量，尚未做真实资产标定。

## 快速开始

**以下命令都在资产根目录执行**（clone 完成后 `cd` 到仓根；路径统一用 `/`，Windows 下同样可用）。

### 先试一个模型（零配置，不用 Blender）

```bash
pip install -e _rigcheck                             # 装出 rigcheck 命令；也可直接 python3 _rigcheck/run.py
python3 _rigcheck/fixtures/demo/make_demo_glb.py     # 270 KB 样例，已入库，跳过也行
rigcheck quickcheck _rigcheck/fixtures/demo/demo_bad_rig.glb --target quest
```

样例故意埋了三种常见病（权重和 0.5 / 8 个顶点权重全零 / 7,938 面超 quest 档）：

```
结论        FAIL
面数        7,938 / 7,500  超 438：引擎压力上升…
  [FAIL] UNWEIGHTED_VERTS  有顶点完全没被骨骼影响
        → 这些点会钉在原地：在 Blender 里逐个查权重
  [FAIL] WEIGHT_SUM  顶点权重和不是 1
        → 导出前归一化权重（Normalize All），否则形变会缩
跳过        形变探针｜截图回归｜动作可用性（需 Blender）
```

判词带**定位**：能指到具体位置的 finding 会多一个 `where` 字段（`{"verts":[顶点号],"count":8}` / `{"rows":[...]}` / `{"joint":i}` / `{"bones":["Head"]}`），样例只存前 64 个、总数在 `count`——给查看器/自动化留高亮入口，又不把报告撑大。指数是全件全局索引（多 primitive 不重号），算不出来就没有 `where`，不编占位。

退出码：`0` 过 / `1` 没过 / `2` 没跑成（路径、格式、探针崩溃）。接 CI 加 `--strict` 把 WARN 也算失败；机器可读报告在 `./.quickcheck/quickcheck.json`。

改完文档、样例或打包配置，跑一条 `python3 _rigcheck/run.py pkgcheck` 自检：它会重新核依赖声明、console 入口、样例 sha、样例真跑结果，以及英文 README 里命令指向的文件是否还在。红项会直接砸掉上面这段快速开始。加 `--venv` 更狠：现建一个空 venv、`pip install -e` 装一遍、再用装出来的 `rigcheck` 跑样例（需联网，约半分钟）。

### 换机器开发：先跑所需档位

在工具仓目录，用实际开发的 Python 执行。默认只预检，不拉仓、不修改读数；退出 1 表示所选档位缺前置。

| 我要做什么 | 启动前跑什么 |
|---|---|
| 单仓试用 | `python infrastructure/ci/devcheck.py demo`：公开样例与打包 |
| 改工具并跑专项 | 虚拟环境的 Python 跑 `infrastructure/ci/devcheck.py tools --install`：安装并校验开发依赖、检查完整注册表；和 CI 同入口 |
| 跨仓跑真实资产 | 六仓按 REPO_MAP 选 A 或 B，然后跑 `python infrastructure/ci/devcheck.py assets`：另核独立仓、模型字节和实际选中的 Blender 5.2+ 可执行文件 |

`--install` 必须用已创建的虚拟环境解释器（`python -m venv .venv`，再用 `.venv/bin/python`；
Windows 用 `.venv\Scripts\python.exe`）。它不安装系统软件或下载模型。装了兼容 Blender 后可用
`RIGCHECK_BLENDER` 指定；也可将官方便携版解压到主仓 `.rigcheck-runtime/blender-版本-平台/`。
显式路径不合格会拒绝；自动查找会跳过旧版。预检和 `run.py` 的资产命令用同一选择器。

复现交给下一台机器时，用 `python infrastructure/ci/devcheck.py assets --json > workspace.json` 保存六仓 HEAD；
换机检出相同提交后用 `python infrastructure/ci/devcheck.py assets --expect workspace.json` 拒绝缺仓、SHA 漂移或脏树。
这不是整仓质量验收，后续仍按需要跑 `doctor` 或资产闸门。`bpy` 环境能读工程并不代表 `blender -b` 可执行文件到位。

### 跑整仓（需要资源区或成品区仓）

```bash
git clone https://github.com/eghrhegpe/AI-3d-model-library.git
cd AI-3d-model-library
git clone https://github.com/eghrhegpe/rigcheck-tools.git _rigcheck
git clone https://github.com/eghrhegpe/rigcheck-data.git  _rigcheck/reports
git clone https://github.com/eghrhegpe/rigcheck-assets.git ../rigcheck-assets   # 资产根（平级）
git clone https://github.com/eghrhegpe/rigcheck-dist.git   ../rigcheck-dist     # 成品区 / 权威台账

python3 _rigcheck/run.py status                 # 秒级刷状态（权威台账在 rigcheck-dist）
python3 _rigcheck/run.py brief . --asset 资产名  # 单个资产
python3 _rigcheck/run.py doctor --public        # 公开 clone 形态体检（见下）
python3 _rigcheck/run.py serve --port 9000      # 网页控制台（浏览器打开提示地址）
```

只想跑 `status` / `brief` 的话，在资源区仓根 clone 工具仓与账仓即可；**`doctor` 会读主仓 `docs/`（docslint / entrycheck），单靠资源区仓跑必然红那几项**——那不是坏件，是没 clone 主仓。

**工具+账两仓缺一不可**：本仓只放代码，读数与台账在账仓，各仓的生成块与 `status` 都从它取数。
想看完整工程（`.blend`）而不是只有台账，再 clone 成品区 `rigcheck-dist` 与绑定工作区 `rigcheck-binding`；
落点表见主仓 [`REPO_MAP.md`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/REPO_MAP.md)。

### 公开 clone 上 `doctor` 为什么会红

公开仓只收 `*.md` + `asset.json`，模型二进制、`.work/` 与「料」（探针可重跑的 png/dump）都不进任何库。
所以 `status`/`docslint`/`table`/`critique` 在无件 clone 上**必然红**，红项与真回归混在一起，闸门就没有信号了。

`doctor --public` 把这些**已登记**的缺件条降级成 `·` 并标注 `[public] 预期缺件：原因`，单列豁免计数；
**没登记的 red 一律照红**（例如「命名不合规」、以及账仓没 clone 到位时的「真源塌缩」——后者是装错，不是缺件）。
登记表在 `run.py` 的 `PUBLIC_EXPECTED`，新增类别要写进那里并配回归用例。有二进制的机器请跑不带 `--public` 的 `doctor`，两种模式不互相代替。

## 缺陷查看器（defect_viewer）

`defect_viewer/` 是本仓的网页控制台：读 `reports/` 下的 JSON 与图片，用缩略图墙 + 3D 舞台看缺陷分布，点进单个资产能逐条看警告。
工具页把全部脚本按能力域、文档热度、台账登记情况列成一张可搜索的表：

![工具清单页：脚本按能力域与台账状态分档](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/docs/assets/viewer-tools.png?raw=true)

```bash
python3 _rigcheck/run.py serve --port 9000     # 在资产根执行
```

警告分三档：红 = 关键错误（如交付件缺失）、黄 = 可操作警告（如冻结指纹不一致）、灰 = 信息级（存量件普遍缺、不是坏件）。


顶点高亮前先过一道**身份对拍**：`tools/viewer/viewer_vertex_correspondence.py` 核 GLB 与舞台（obj-three）的顶点总数、逐索引坐标、primitive 分段、三角形表，分别给 `vertex_mapping_safe` / `face_mapping_safe`。数量相同不算同序——顶点重排、非三角 primitive 让闸门号空间多算顶点，都会被这条判红。

```bash
python3 _rigcheck/tools/viewer/viewer_vertex_correspondence.py x.glb            # 同源：GLB 对 obj_three
python3 _rigcheck/tools/viewer/viewer_vertex_correspondence.py x.glb --stage x.obj --json
```

查看器里，带 `where` 的判词行可点：点一下在「3D 定位」页用点云标出异常顶点，并出追溯块
（读数 / 显示前 N 个 · 实际异常数 / 全局索引口径 / 数据来源 / 映射判据）；再点取消。
`vertex_mapping_safe === false` 或索引越界一律不画，追溯块写明拒绝原因。
判据由 `GET /api/vcorr?path=<glb>&data=<读数>` 现算：核 GLB 与 defect 读数的顶点数、逐索引坐标、
`meshes` 分段；结果按文件 mtime 缓存，缺数据回 UNKNOWN（前端保持「未固化」）。
存量 findings 没有 `where` 时，前端按 GLB 现算一次 `GET /api/gate_where`（只回 code→where，不改资产文件），合并后行才可点。

判读：`SAFE`（可点顶点）/ `REJECT`（号空间不同，别映射）/ `UNKNOWN`（sparse 顶点或舞台生成失败，**不默认通过**）。实测：公开样例 4,096 顶点、真资产 54,464 顶点均 SAFE，最大归一误差 7.5e-5（float32 打包精度内）。

结构闸门的判词已经过一层白话（`js/finding_glossary.js`）：每条显示「出了什么事 → 下一步去哪做什么 → 原始读数」。`WEIGHT_SUM` 不再只写“权重和偏离 1.0”，而是“权重和不是 1：形变会缩小 → 导出前 Normalize All”，数字仍原样留在读数行；词条未收录的码按原 msg 回落，不硬翻。

改警告配色、严重度判定或概览页布局之前，先读
[`defect_viewer/OPTIMIZATION_LOG.md`](defect_viewer/OPTIMIZATION_LOG.md)——那里记了每一档为什么这么分、哪些代码是「规则未记/未冻结」这类**存量普遍缺**，以及 2026-12-10 那轮验证过的 bug。别把灰色调回黄色：12 个资产 8 个超线时，「满屏警报」等于「没有警报」。

## 目录地图（改哪类逻辑去哪找）

| 目录 / 文件 | 职责 |
|---|---|
| `run.py` | 唯一编排入口：约百个子命令，串闸门与出库链路，不含判据 |
| `core/` | 跨脚本共用的原子能力：取参、几何域、动作闸、判据契约 |
| `glb/` | GLB/VRM 容器：结构闸门、导出、UV/贴图/动画探针 |
| `weight/` · `bind/` · `rig/` | 权重体检、绑前适配、骨架读数与骨族判词 |
| `part/` · `uv/` · `head/` · `hair/` | 拆件、UV 岛与面集、头部对齐、发束 |
| `anim/` · `pose/` · `hand/` · `skirt/` | 动作探针、姿态重生、手部验收、裙骨 |
| `probes/` · `shot/` | Blender 侧读数探针、渲染与取景 |
| `tests/` | 全部单测（`run.py selftest` 唯一执行入口） |
| `fixtures/` | 面集 / 金值 / 公开样例（`fixtures/demo/`） |
| `defect_viewer/` | 网页控制台前端 + 契约 |
| `reports/` | 账仓挂载点：读数 JSON 与渲染 png（不在本仓 git 里） |

按名字找脚本：`run.py tools`；按符号反查：`run.py symbols <函数名>`；按引用反查：`run.py refs <脚本名>`。

## 工程规范（维护者 / 贡献者）

### 口径规约：面集为权威，启发式只做体检

部件范围（头发集、贴片组、拆分账）一律落成**可版本化的面集清单**（`fixtures/*.json`），
manifest 记 sha16 与数量；工具按清单切，切完必须过面账（hair + body = total）。

- 任何"按高度 / 面积 / 壳数 / UV 岛"的自动规则只能当体检，**不能当作部件口径**，
  选不全时在 manifest 里如实报数，不许静默截断；
  实例：独角兽常服头发按壳选只到 7,793 面，真值 9,558 要靠 faceset。
- **跨资产不搬数字**：442 面是「朝武芳乃-私服」（29,807 面 / 65 壳）的 face 贴片面数，
  独角兽常服没有独立贴片组（眼睛画在 2,991 面脸壳的贴图上），拿 442 去断言会永远失败。
- 清单缺失时断言必须写 `unverified`，不许用启发式凑一个通过。

#### 破坏性动作要过拓扑守卫

针类缺陷默认建议「删面重建」，但**建议不是许可**。`core/actiongate.py` 在动手前判三件事：

- 原网格水密（开边=0 且非法边=0）→ 拒，降级为「翻回/重建」
- 删后壳数增加 → 回滚，不提交（**删面不会让非法边增加**，那条不是理由）
- 未登记的动作 → 拒绝，必须在 `SAFE_ACTIONS` / `GUARDED_ACTIONS` 里先分类

全库 3395 个待删面实测：**3346（98.6%）可安全删，49 必须拒，0 件未判定**。
检出精度（`quadq`，对负例分离 449 倍）与操作许可是两回事，分别验收。
判据与回放在主仓 [`845-action_safety_gate`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/docs/845-action_safety_gate_2026-12-13.md)；负控 [`tests/test_actiongate.py`](tests/test_actiongate.py)（8 组，<1s）。

#### 夹具清单（互不可混用）

| 夹具 | 资产 | 面数 | 说明 |
|---|---|---|---|
| `fixtures/hair958_faces.json` | 独角兽常服 | 9,558 | 真头发面集（头壳 6,349 + 发饰 3,209），sha16 `f8b0aa2bbb68f0a5` |
| `fixtures/fanai_face_442_faces.json` | **千恋万花-朝武芳乃 私服** | 442 | 眼/眉/嘴贴片；面 id 是「9 件合并体」里的区间 `[10968, 11410)`，拼接规范见 `fanai_face_442_spec.json` |

**禁止混用**：`fanai_face_442_faces.json` 只能配私服合并体（29,807 面 / 65 壳），
拿去断言独角兽会永远 fail —— 独角兽没有独立贴片组，眼睛画在 2,991 面脸壳的贴图上。

### 出图取景统一入口

**渲染不是调相机，是先把坐标烘对。** 模型在 Blender 里常带一个不显示的 `matrix_world`（缩放/旋转），
你直接量 `me.vertices` 拿到的是局部坐标，跟世界坐标对不上——同一个月踩过两次：一次让球穿出画面 2cm，一次让相机对着空气拍。

正确顺序就三步：`bake_world(obj)` 把 `matrix_world` 烘进网格 → `world_bounds()` 取真实 bbox → `ortho_setup()` + `shot()` 对准。
**不要用 `me.vertices` 直接算 bbox，也不要手写相机欧拉角。** 12 条单测钉住朝向、取景与守门。

出图之后还有四道闸（空图 / 裁边 / 基线冻结 / 同帧+N视图），一页纸见主仓
[`1166-shot_pipeline_onepager`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/docs/1166-shot_pipeline_onepager_2026-12-08.md)；
哪些出图点该接、哪些不接，见主仓 [`1167-render_site_triage`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/docs/1167-render_site_triage_2026-12-08.md)。三种入口：

- 单帧成品：`render_common.render_to(scene, path)`——特写/局部图显式 `guard=False`
- 剪影链：`shotlib.render()` 自带 alpha 全 0 自检（只判有没有东西）
- 序列：`shot_util.assert_sequence_samples(首/中/尾)`——只判空，不判构图（绕圈贴边合法）

### 门禁分层：两层职责 + 三级执行

门禁分为**两层**，它们是不同职责边界，**不是包含关系**，也不能互相塞规则：

| 层 | 规则数 | 管什么 | 怎么跑 |
|---|---|---|---|
| 基础层 `run_tree` | 9 | 一棵工具树是否满足**项目无关**的完整性要求（入口能跑、引导块不重复、公共层不断供…） | `toollint.py --tree <目录>`，可量任意第三方树 |
| 项目层 | 30 | rigcheck-tools **自身**的资产、索引、报告与仓库约定（016 收录、基线增量、stdio 兜底…） | `toollint.py --tier fast\|full` |

项目层内部再按**执行时机**分三级 —— 这是工程取舍，不是严格性取舍：

| 时机 | 跑什么 | 代价 | 为什么装在这里 |
|---|---|---|---|
| pre-commit | 只跑本次 staged 的定向检查（bypass 留痕 / `testrun --staged` / 路径归属） | 秒级 | 提交要快，否则人学会 `--no-verify` |
| **pre-push** | **`--tier fast`：项目层 9 条** + `pkgcheck` 6 项 | 十秒级 | push 是「这段代码要出去了」的第一个真实出口 |
| 定时任务 / CI | `--tier full`：项目层 30 条全部 | 约 60s | 慢检查按天跑，CI 另叠 `pkg` 作业：`pip install -e .` 装一遍再跑 `pkgcheck` |

规则集合**只从 `rule_contract.py` 取**（`tier` 是唯一分层来源）。契约里登记了却没接上入口 ⇒ `rc=2`，**不许静默跳过**——漏跑一条比跑得慢严重得多。

返回码：`0` 通过 / `1` 规则违规 / `2` 没判成（契约漏接、工具不可用、**判定输入不稳定**）。**`rc=2` 同样阻止 push**：不知道干不干净，就不能当作干净。

关于「判定输入可信性」——`run_tier` 会在扫描前后各取一次收据（`workspace_stability_check`：git 视图 + 被扫文件内容摘要）。有变化即 `rc=2`，明说结论不可信。**它的边界要记住**：前后摘要相同不代表扫描期间没发生「改了又改回」，真正的原子保证只能对固定 git tree / 独立 worktree 跑门禁。所以它叫 stability，不叫 atomic。

### 本地启用 hooks（clone 后一次）

`.githooks/` 是版本化钩子入口，不随 clone 自动生效：

```bash
git config core.hooksPath .githooks     # 每个 clone 各设一次（主仓、工具仓、账仓）
```

挂上后 pre-commit 做本次 staged 的定向检查，pre-push 跑 `--tier fast`，再跟一条 `run.py pkgcheck`（判 README 快速开始、依赖声明、公开样例三者是否还自洽）。要临时放过用 `SKIP_PRECOMMIT=1`（会记进 `.git/precommit_skips.log`，不会静默），别用 `--no-verify`。

## 文档在哪

本仓的阅读入口是这份 README 与各目录组的 `STANDARD.md`（见下表「分组标准」行）；判断「为什么这么判、当时踩了什么坑」都在主仓 `docs/`，GitHub 上直接点：

| 你想要的 | 链接 |
|---|---|
| 闸门手册、`run.py` 子命令说明 | [`001-RIGCHECK.md`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/docs/001-RIGCHECK.md) |
| 工具全景索引（逐脚本用途） | [`016-tool_index`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/docs/016-tool_index_2026-11-29.md) |
| 死路总表（同一坑不踩第二遍） | [`149-agents_slim`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/docs/149-agents_slim_2026-11-30.md) |
| 出图链路一页纸 / 渲染接入取舍 | [`1166`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/docs/1166-shot_pipeline_onepager_2026-12-08.md) · [`1167`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/docs/1167-render_site_triage_2026-12-08.md) |
| 拓扑安全守卫（删面许可判据） | [`845`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/docs/845-action_safety_gate_2026-12-13.md) |
| 全库文档总索引 | [`docs/README.md`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/docs/README.md) |
| 入口宪法（预算 / 目录约定 / 十条红线） | [`AGENTS.md`](https://github.com/eghrhegpe/AI-3d-model-library/blob/master/AGENTS.md) |
| 分组标准（各组入口、边界与验证命令） | [根级 `ROOT_STANDARD`](ROOT_STANDARD.md) · [`anim`](anim/STANDARD.md) · [`bench_round2_b`](bench_round2_b/STANDARD.md) · [`bind`](bind/STANDARD.md) · [`bone`](bone/STANDARD.md) · [`core`](core/STANDARD.md) · [`diagnostics/probes`](diagnostics/probes/STANDARD.md) · [`diagnostics/experiment`](diagnostics/experiment/STANDARD.md) · [`hair`](hair/STANDARD.md) · [`hand`](hand/STANDARD.md) · [`head`](head/STANDARD.md) · [`infrastructure/ci`](infrastructure/ci/STANDARD.md) · [`infrastructure/docs`](infrastructure/docs/STANDARD.md) · [`infrastructure/lint`](infrastructure/lint/STANDARD.md) · [`infrastructure/registry`](infrastructure/registry/STANDARD.md) · [`infrastructure/reports`](infrastructure/reports/STANDARD.md) · [`mesh`](mesh/STANDARD.md) · [`parts`](parts/STANDARD.md) · [`pose`](pose/STANDARD.md) · [`seam`](seam/STANDARD.md) · [`shell`](shell/STANDARD.md) · [`shot`](shot/STANDARD.md) · [`skirt`](skirt/STANDARD.md) · [`split`](split/STANDARD.md) · [`tex`](tex/STANDARD.md) · [`tools/asset`](tools/asset/STANDARD.md) · [`tools/body`](tools/body/STANDARD.md) · [`tools/gate`](tools/gate/STANDARD.md) · [`tools/geometry`](tools/geometry/STANDARD.md) · [`tools/glb`](tools/glb/STANDARD.md) · [`tools/part`](tools/part/STANDARD.md) · [`tools/rig`](tools/rig/STANDARD.md) · [`tools/uv`](tools/uv/STANDARD.md) · [`tools/viewer`](tools/viewer/STANDARD.md) · [`tools/weight`](tools/weight/STANDARD.md) · [`workflows/binding`](workflows/binding/STANDARD.md) · [`infrastructure/inventory` 架构测绘](infrastructure/inventory/ARCHITECTURE_CENSUS_STANDARD.md) · [`infrastructure/inventory` 路径架构](infrastructure/inventory/PATH_ARCHITECTURE_STANDARD.md) |

读数与台账不住在本仓：`reports/` 是账仓 [`rigcheck-data`](https://github.com/eghrhegpe/rigcheck-data) 的挂载点，clone 到位才有数。

## 兼容性

- **Python 3.10+**；`status` / `doctor` / `gate` / `quickcheck` / `toollint` 为纯标准库，**不需要 Blender**。
- **Blender 5.x 仅渲染 / 形变 / 动作探针需要**（当前基线 5.2.5）。查找顺序：`RIGCHECK_BLENDER` → `BLENDER_EXE` → 主仓便携版 → `PATH` → `~/dev/_tools/blender*` → `~/blender*` → `~/opt/blender*` → `/opt/blender*` → `/usr/local/bin`·`/snap/bin`。没装不影响 quickcheck，相关检查会明写「跳过」。
- 输入：Tripo / 混元生成的 OBJ / GLB，以及 VRM 1.0（容器即 glTF 二进制，读数口径不变）。
- **`numpy` 是运行依赖**（`pip install -e` 会自动装）：全链路几何与权重扫描都要它；`rigcheck_util` 对缺少 numpy 的环境做了兜底，保证报错出现在真正用到它的功能上，而不是启动期。`glb` 单文件闸门本身不依赖 numpy。

## 不做什么

不自动修模、不替你绑骨、不判美丑。只回答「哪里有问题、该往哪走」；生成阶段就缺件 / 坏拓扑的，回生成端局部重绘。

## 许可

代码用 **MIT**（见 [LICENSE](LICENSE)）：可以商用、修改、再分发，保留版权声明即可。`fixtures/demo/` 里的公开样例是用 `make_demo_glb.py` 程序生成的坏件，同样在这份协议下，可随教程一起转发。

MIT 只覆盖**本工具仓的代码与样例**，不覆盖主仓里的角色资产：那些模型与贴图的版权归原 IP 方，见主仓 README「许可与边界」一节。

### 组合姿态接触 A/B（按需诊断，不进默认闸门）

比较同一模型的两份 `.blend` 绑权候选。用 JSON 显式列出要检查的件对和姿态；不依赖具体角色的命名，也不扫描所有件对。

```json
{
  "pairs": {"coat-skirt": ["coat", "skirt"], "sleeve-arm": ["coat", "arm_L"]},
  "poses": {"rest": [], "bend-and-turn": [["spine", -20, -35, -18], ["upper_arm.L", 45, 0, 0]]}
}
```

```sh
blender -b --disable-autoexec --python-exit-code 2 -P pose/pose_pair_delta.py -- --contact-ab \
  --baseline base.blend --candidate trial.blend --spec poses.json --out contact-ab.json
```

每条姿态记录是 `[骨名, 局部X°, 局部Y°, 局部Z°]`，每次从清零姿态起步；不同骨架的局部轴含义要先核对。两份输入的骨架、静息坐标、三角形顺序和单位须一致。缺件、缺骨、活动动画或不支持的修改器会中止，不报零相交。输入文件不写回，输出必须是新文件。

每个姿态和件对分别报告确认相交、可见相交、较大相交及可见较大相交，并按三角形对照新增和消失的接触。`--max-evidence` 只限制每个方向保存的证据数，不影响计数。可见性是 64 方向射线取样；5 mm 是诊断代理值，不是穿透深度测量或发布阈值。组合采样也不能证明帧间无碰撞。
