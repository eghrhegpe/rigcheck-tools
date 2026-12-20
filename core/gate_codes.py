# -*- coding: utf-8 -*-
"""gate_codes.py — Gate 结构层行规格与阻断代码单源（g1gate / variant_select 共用）。"""

# 结构层三行：顺序即输出顺序；STRUCT_CODES 从这张表派生（严格模式/签收共用一份名单）。
# (code, detail, action, exec)
STRUCTURE_ROW_SPECS = (
    ("STRUCT_PARTS_PRESENT",
     "部件齐全（五官/耳/发饰/服饰）：无机器判据——读数只能证明「测到了什么」，"
     "证明不了「该有的件没生成」",
     "灰模正/背与参考图逐件对照（g1-white-model-check 清单 #1–#3 + viewcompare），"
     "缺肢缺件才回生成端（docs/704 §八）", "UNVERIFIED"),
    ("STRUCT_HAND_COUNT",
     "手指数：白模无 DEF-hand.* 权重，finger_count/hand_views 两件都 SKIP → 本项不可测"
     "（SKIP ≠ PASS，别当已验过）",
     "U2 绑骨后 python _rigcheck/run.py raw finger_count -- <绑定.blend> --side both；"
     "G1 出口体检阶段只能出证据不能出结论", "SKIPPED"),
    ("STRUCT_HAND_SPLIT",
     "指间分离：无机器判据（截面连通块/目视都只是旁证，判不了长短与关节）",
     "blender -b --factory-startup -P _rigcheck/hand/hand_closeup.py -- --src <件> "
     "--outdir <dir> --tag <版本> --json <dir>/hand.json；按清单 #2 记 完整/有嫌疑/不确定",
     "UNVERIFIED"),
)
STRUCT_CODES = tuple(spec[0] for spec in STRUCTURE_ROW_SPECS)
