# -*- coding: utf-8 -*-
"""bone 族：骨架检测工具链（2026-12-12 分层；命名自证由 registry.family_dirs 校验）。

职责四层，先问「哪一层的问题」，再选工具，避免拿同一个词（inside/cover/solid）互相替代：

  1. 骨架自身合不合格 —— 不看网格也可以先查的
       census       这份骨架含哪些 DEF 语义（L-min / L-hand / L-face）            [lib]
       geom_audit   左右骨长对称？骨链端点接上了？（--strict 可作闸门）          [gate]
       map_check    标准语义骨有没有映射到对的那根（L0–L4，含驱动验证）        [verdict]
       ledger       同角色多件之间骨长台账（污染嫌疑分诊，跨件）                [report]
  2. 骨与皮/肉的关系 —— 「一动就穿模」的第一现场
       extent       每根骨实际主导了哪块顶点领地（顶点数/包围盒/离轴）          [report]
       inside       骨段到最近皮的距离 + 闭合壳包含证明（主判据，--strict）     [gate]
       cover        骨轴四周按方位分桶，有几成方向有皮（开口/翻面更稳，--strict）[gate]
       solid        广义缠绕数 GWN，对开口/多层/自交三角汤成立（--strict）      [gate]
       align_audit  骨到最近表面距离 + 壳内率（无闭合壳时仅为参考）            [report]
       inside_parity 射线奇偶 vs 法线符号交叉对照，冲突标 ?                     [report]
       fit          顶点到其主骨骨段的静态错配分位（thigh/shin/foot）           [report]
  3. 动起来对不对
       liveness     转探针骨，量被驱动顶点的位移占比与偏移方向                  [report]
  4. 修 / 看 / 配置
       trim         收长 shoulder/breast/pelvis 尾端（不改头与朝向）           [edit]
       views        骨链渲染图（分段配色 + 跨区权重检查）                       [render]
       tags         资产标签单数据源（G6r 豁免 / spring 链，被 bind_gate 等读） [lib]
  0. 共享内核
       geom         世界坐标口径 / 壳拓扑 / 骨段采样 / 统一选骨架               [lib]

kind 口径：gate=支持 --strict 失败返 1；verdict=自带 OK/PARTIAL/BAD 判词；
report=只出读数（rc 0，出错返 2）；edit=会改产物；render=出图；lib=只被 import。
"""

FAMILY = {
    "geom":          {"layer": "内核",     "kind": "lib",     "question": "世界坐标/壳拓扑/骨段采样/统一选骨架"},
    "census":        {"layer": "骨架结构", "kind": "lib",     "question": "这份骨架含哪些 DEF 语义（level）"},
    "geom_audit":    {"layer": "骨架结构", "kind": "gate",    "question": "左右骨长对称？骨链端点接上了？"},
    "map_check":     {"layer": "骨架结构", "kind": "verdict", "question": "标准语义骨映射是否落对（L0–L4）"},
    "ledger":        {"layer": "跨件",     "kind": "report",  "question": "同角色多件骨长是否一致"},
    "extent":        {"layer": "骨-皮",    "kind": "report",  "question": "每根骨主导的顶点领地"},
    "inside":        {"layer": "骨-皮",    "kind": "gate",    "question": "骨段到最近皮距离 + 闭合壳包含证明"},
    "cover":         {"layer": "骨-皮",    "kind": "gate",    "question": "骨轴四周被皮包了几成方位"},
    "solid":         {"layer": "骨-皮",    "kind": "gate",    "question": "广义缠绕数：开口/多层里骨在不在内"},
    "align_audit":   {"layer": "骨-皮",    "kind": "report",  "question": "骨-表面距离与壳内率（无闭合壳仅供参考）"},
    "inside_parity": {"layer": "骨-皮",    "kind": "report",  "question": "射线奇偶 vs 法线符号交叉对照"},
    "fit":           {"layer": "骨-皮",    "kind": "report",  "question": "顶点到主骨骨段的静态错配分位"},
    "liveness":      {"layer": "驱动",     "kind": "report",  "question": "转探针骨，被驱动顶点动没动/往哪偏"},
    "trim":          {"layer": "修复",     "kind": "edit",    "question": "收长 shoulder/breast/pelvis 尾端"},
    "views":         {"layer": "可视化",   "kind": "render",  "question": "骨链渲染图 + 跨区权重检查"},
    "tags":          {"layer": "配置",     "kind": "lib",     "question": "资产标签单源（G6r 豁免/spring 链）"},
    # 下面 4 件是分层布局时迁入 bone/ 的（b4b6760a / 3825839c / 3e334056），
    # 迁入时没同步补族职责登记表，骨族覆盖闸（test_bone_p0_pure）因此判红。
    # 四件都无 CLI 判决出口（不走 emit_rc），按现有约定归 lib。
    "measure_joints":       {"layer": "内核", "kind": "lib", "question": "焊接导入 + 从顶点分布反推关节位置（只打印读数）"},
    "skeleton_chain_check": {"layer": "骨架结构", "kind": "lib", "question": "骨架摊派体检：带权重的骨必须挂在带权重的骨下"},
    "skeleton_link":        {"layer": "骨架结构", "kind": "lib", "question": "把 Tripo 扁平骨架的散根骨挂回语义父骨（不改骨位、不改权重）"},
    "skeleton_readout":     {"layer": "跨件", "kind": "lib", "question": "把 rest 骨树与逐件权重摘要落成可 diff 的 JSON"},
}

CLI_KINDS = ("gate", "verdict", "report", "edit", "render")
GATE_KINDS = ("gate",)
