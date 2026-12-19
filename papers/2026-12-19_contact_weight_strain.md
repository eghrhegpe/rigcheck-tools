# 论文与技术记录：足部接触、蒙皮权重与三角形应变（2026-12-19）

本轮针对 lena 的剩余问题（run 单支撑离地 2.4 mm、walk `mesh_gate=2.54`、裙摆无专用骨）记录
以下论文与开源实现，作为实验 A–D 的参考；这些算法尚未全部在 lena 上验证。

## 1. 足部接触约束

- **Footskate Cleanup for Motion Capture Editing**
  - 作者：Lucas Kovar, John Schreiner, Michael Gleicher
  - 会议：ACM SCA 2002
  - 论文主页：<https://graphics.cs.wisc.edu/Papers/2002/KSG02/>
  - PDF：<https://pages.cs.wisc.edu/~kovar/footskateCleanup.pdf>
  - 要点：确定足部接触约束 → 反推脚踝位置/朝向 → 调整根节点使腿部可达 → 解析 IK →
    接触/非接触之间平滑过渡；不在固定髋高上逐帧试错。
  - 对应实验：Experiment A（动态髋高与足底接触约束）。

## 2. 形状感知蒙皮权重

- **Bounded Biharmonic Weights for Real-Time Deformation**
  - 作者：Alec Jacobson, Ilya Baran, Jovan Popović, Olga Sorkine
  - 会议：SIGGRAPH 2011
  - 算法说明/实现：<https://libigl.github.io/tutorial/#bounded-biharmonic-weights>
  - 要点：约束 $0 \le w_{vi} \le 1$、$\sum_i w_{vi}=1$，在几何表面上最小化双调和能量，
    比按距离分配权重更平滑、更局部。
  - 对应实验：Experiment B（B4 BBW / 局部双调和候选）。

- **Transferring Skin Weights to 3D Scanned Clothes**
  - 期刊：ETRI Journal, 2016
  - 全文：<https://onlinelibrary.wiley.com/doi/full/10.4218/etrij.16.2716.0019>
  - 要点：最近人体表面权重迁移在贴身区域有效，腋下等远离人体的区域可能错误；
    裙摆属于需要谨慎处理的非贴身区域。
  - 对应实验：Experiment B（B2 最近表面权重迁移对照）。

## 3. 权重补全（Weight Inpainting）

- **Robust Skin Weights Transfer via Weight Inpainting**
  - 机构/会议：Epic Games, SIGGRAPH Asia 2023 (Technical Communications)
  - 项目主页：<https://www.dgp.toronto.edu/~rinat/projects/RobustSkinWeightsTransfer/>
  - 开源实现（MIT）：<https://github.com/rin-23/RobustSkinWeightsTransferCode>
  - 要点：高置信度区域直接迁移，低置信度区域通过拓扑上的权重补全插值；
    针对非贴身服装的权重迁移失败设计。
  - 对应实验：Experiment B（B3 高置信度迁移 + Inpainting）与
    Pose-aware Weight Optimization（动作驱动局部修复）。

## 4. 布料/应变约束

- **Position Based Dynamics**
  - 作者：Matthias Müller, Bruno Heidelberger, Marcus Hennix, John Ratcliff
  - 期刊：Journal of Visual Communication and Image Representation, 2007（VRIPhys 2006）
  - DOI：<https://doi.org/10.1016/j.jvcir.2007.01.005>
  - 要点：用位置约束直接修正顶点，适合参考应变限制与碰撞处理；本轮仅借鉴度量，不引入完整物理引擎。

- **Strain Based Dynamics**
  - 作者：Matthias Müller, Nuttapong Chentanez, Tae-Yong Kim, Miles Macklin
  - 会议：ACM SCA 2014, pp. 149–157
  - 要点：对三角形/四面体计算变形梯度并做 SVD，用主拉伸/压缩/剪切作为约束；比单边长比更细致。

- **A Survey on Position Based Dynamics, 2017**
  - 作者：Jan Bender, Matthias Müller, Miles Macklin
  - 会议：EUROGRAPHICS 2017 Tutorials
  - 要点：PBD 约束投影、碰撞、应变限制与 XPBD 的工程实现参考。

## 对应实验矩阵

| 实验 | 内容 | 优先级 | 本轮状态 |
| --- | --- | --- | --- |
| A | 动态髋高与足底接触约束 | P0 | `core/contact_solver.py` 纯逻辑 6/6 通过，已接入 `anim_ik_gait` run；lena 24 帧单支撑离地 2.4mm → 0.1mm PASS |
| B | 裙摆高置信度权重迁移与补全 | P0 | 已接入真实 lena：`bind/bind_weight_candidate.py` 生成 W0–W4，`bind/bind_weight_repair.py` 测试 8/8；W1–W4 在 walk/run/turn/jump 均回归，选择器保留原始 W0 |
| C | 多姿态驱动局部权重优化 | P1 | `bind/bind_weight_select.py` 已消费真实 clip_suite 多动作证据并拒绝全部候选（`selected=None, preserve_original=True`） |
| D | 三角形应变张量检测 | P1 | `core/strain_metrics.py` 已扩展批量/过滤/聚类，7/7 测试通过；已接入 `anim_clip_suite` 与 `anim_defect_export --strain`，lena walk 输出 162497 事件 / 618 簇 |

## 参考边界说明

- Weight Inpainting 不能凭空提供缺失的裙摆驱动骨骼；若骨架自由度不足，
  仍需专用裙骨或可导出的形变方案。
- 本文档只记录论文与映射，不代表上述算法已经在 lena 上验证通过。


## 2026-12-19 真实闭环实测更新（P0）

- **缺陷证据链**：`anim_clip_suite` 在 lena walk 上输出应变证据，`cloth_skirt_material` 前 3 个缺陷簇（worst frame 11/27/11）
  共覆盖 745 个修复区域顶点；`anim_defect_export --strain` 在 `g_lian.glb` 5 个动作上跑通。
- **真实候选**：W0 原始 / W1 局部平滑 / W2 最近身体表面权重迁移 / W3 锚点+调和补全 / W4 骨族约束+补全；
  每个候选只修改缺陷区域（745 顶点），`outside_region_changed=0`，记录权重指纹。
- **真实多姿态非回归**：walk 为优化目标，run/turn/jump 为保留验证集，原阈值 `criteria/anim_clip.json mesh_gate=1.2` 不变。
  W1–W4 的 walk gate 分别为 3.048 / 8.659 / 8.170 / 8.205（W0=2.540），全部 holdout 也劣于基线，
  自动选择器输出保留原始资产。
- **根因判断**：局部修复在 1.5–2 mm 短边与修复边界处引入新的权重不连续，是高倍拉伸尖峰来源；
  lena 裙摆没有 SKIRT 骨、仅 4 个骨组，下一步应优先研究 L2 专用裙骨或可导出的姿态修正形变，
  而不是继续局部平滑或把裙摆统一绑定到骨盆。

完整证据、命令、截图与风险见项目目录 `lena_weight_repair/README.md`。


## 2026-12-19 L2 专用裙骨探索（真实 lena）

- 复用 `skirt/skirt_rig.py` + `skirt/skirt_follow.py`：直接 8 链×3 层 + follow 权重失败（walk cloth p99=3.37），
  根因是内层靠近中心轴的极坐标权重跳变及 4 影响截断。
- 单层 8 链（`--segs 1 --follow 0`）+ 中心两片内层绑 hips + `CLIP_SKIRT_FOLLOW=1`：
  walk cloth p99 2.540→1.1515（低于 1.2），整体 gate 2.540→1.385；四动作 cloth 均约减半。
- 整体仍 GATE，剩余瓶颈为未改动身体肢体（leg_R 1.595 等）；外层运动响应 30° 大腿→p95 24.56 mm，
  内层当前 0 mm 为待解决风险。证据见项目目录 `lena_skirt_bone_L2/README.md`。
