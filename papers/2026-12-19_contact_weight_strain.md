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
| B | 裙摆高置信度权重迁移与补全 | P0 | `bind/bind_weight_repair.py` 高置信度迁移 + 调和 inpainting + 局部平滑，5/5 测试通过；尚未接真实 lena 绑定流程 |
| C | 多姿态驱动局部权重优化 | P1 | 预留候选评估/未见姿态回归选择接口（`select_non_regressing_candidate`），过拟合 walk 候选会被淘汰测试通过 |
| D | 三角形应变张量检测 | P1 | `core/strain_metrics.py` 2D 变形梯度/SVD 与 Defect 证据，4/4 测试通过；尚未接入逐帧 clip 报告 |

## 参考边界说明

- Weight Inpainting 不能凭空提供缺失的裙摆驱动骨骼；若骨架自由度不足，
  仍需专用裙骨或可导出的形变方案。
- 本文档只记录论文与映射，不代表上述算法已经在 lena 上验证通过。
