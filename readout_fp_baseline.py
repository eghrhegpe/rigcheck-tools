# -*- coding: utf-8 -*-
"""readout_fp_baseline.py — 规则 16 存量缺指纹白名单（2026-12-02 首建）。

    普查（2026-12-02）定案：reports/ 读数落盘最小契约 = src_sha*（源件指纹，sha256 short=16）
    + *rev*（判据版本）双键。已有契约：part_peek(src_sha+tool_rev)、uv_peek(同)、
    obj_diff(src_sha_a/b+tool_rev)、defect/anim_defect(src_sha256+defect_rev)、
    glb_uv_peek(rev+glb_sha256)、s3gate(src_sha+s3gate_rev)、ref_overlay(tool_version+双 sha)。

    名单语义与 reports_root_baseline 同型：**只减不增**——新增读数必须带指纹（toollint
    规则 16 拦），名单内是「判据升级前落盘、重算代价高（Blender 真机 / 108MB 点云）」的存量；
    重跑/补指纹后随手从名单删掉。
"""

# 单文件白名单（逐件列，同样只减不增）。规则 16 只管【逐件实读数】四域：
# parts / _diff_* / uv / defect（+texture/s3gate 前瞻）；聚合台账（selection/provenance/critique）
# 与点云料（three/selfint/deform/根级散件/legacy）不在此域。
FROZEN_FILES = [
    # R38-F8（2026-12-04）：规则 16 不再把裸 `rev` 当判据版本的同义词，要求 rev **说得出
    # 是谁算的**（具名键 `tool_rev`，或与 `tool`/`glb_sha256` 成对）。这两份是「一次性脚本
    # 直写 `{src_sha, rev}`、没记 `tool`」的存量：生产者脚本已归档进 `绑定过程石山/`，
    # 无从回溯是哪一版算的，值也不能代填 ⇒ 按存量冻结（名单只减不增）。要解冻就重跑
    # uv 读数（`uv_peek` 走 `tool_rev` 契约），跑完把这两条删掉。
    "uv/千恋万花-常陆茉子/island_stats_A_20261202.json",
    "uv/千恋万花-常陆茉子/island_stats_B_20261202.json",
    # part_peek 契约（src_sha+tool_rev）落地前的 2 份旧件——重算秒级，但重跑会带
    # `--force` 连锁语义，留给触碰它们的下一轮顺手补：
    "part/千恋万花-朝武芳乃/fangnai_plain.obj_parts.json",
    "part/闪耀星骑士-静羽-心愿/静羽-心愿-v2-局部重绘1-v1_parts.json",
]
# family 兜底白名单不再单独消费（规则 16 定性为逐件实读数域），defect 家族逐件列：
FROZEN_FILES += [
    'defect/千恋万花-丛雨/defect_congyu_quad.json',
    'defect/千恋万花-丛雨/defect_congyu_sym_seamverify.json',
    'defect/千恋万花-丛雨/defect_congyu_textured.json',
    'defect/千恋万花-常陆茉子/defect_matsuri_tri.json',
    'defect/千恋万花-朝武芳乃/animdefect_fangnai.json',
    'defect/千恋万花-朝武芳乃/animdefect_fangnai_seamverify.json',
    'defect/千恋万花-朝武芳乃/defect_fangnai_obj.json',
    'defect/千恋万花-朝武芳乃/defect_fangnai_sym.json',
    'defect/千恋万花-朝武芳乃/fangnai_sym_bend.json',
    'defect/千恋万花-鞍马小春/defect_koharu_sym.json',
    'defect/千恋万花-马庭芦花/defect_luhua_sym.json',
    'defect/千恋万花-马庭芦花/defect_luhua_sym_tpose.json',
    'defect/千恋万花-马庭芦花/defect_luhua_sym_yun.json',
    'defect/战舰少女-独角兽/defect_unicorn_tripo.json',
    'defect/战舰少女-独角兽/defect_unicorn_tripo_posed.json',
    'defect/战舰少女-独角兽/defect_unicorn_tripo_seam.json',
    'defect/永不枯萎的世界与终焉之花-莲/defect_lian_tri.json',
    'defect/永不枯萎的世界与终焉之花-莲/lian_pbr_xfer_probe.json',
    'defect/永不枯萎的世界与终焉之花-莲/lian_tri_bend.json',
    'defect/碧蓝航线-独角兽/defect_unicorn.json',
    'defect/碧蓝航线-独角兽/defect_unicorn_animated.json',
]
# uv 零 UV 件 62 份（{file,verdict,vt} 三键小件）——重算无信息增益；_selection 的
# freshness 判 unpinned 已显式标注。2026-12-02 盘点（普查快照 20 份过时，实盘 62）：
FROZEN_FILES += [
    'uv/千恋万花-丛雨/丛雨-和服1_uv.json',
    'uv/千恋万花-丛雨/丛雨-和服2_uv.json',
    'uv/千恋万花-丛雨/丛雨-和服3_uv.json',
    'uv/千恋万花-丛雨/丛雨-和服4_uv.json',
    'uv/千恋万花-丛雨/丛雨-居家服-v1_uv.json',
    'uv/千恋万花-丛雨/丛雨-居家服-v2_uv.json',
    'uv/千恋万花-丛雨/丛雨-居家服-v3_uv.json',
    'uv/千恋万花-丛雨/丛雨-校服-v1_uv.json',
    'uv/千恋万花-丛雨/丛雨-校服-v2_uv.json',
    'uv/千恋万花-丛雨/丛雨-校服-v3_uv.json',
    'uv/千恋万花-丛雨/丛雨-神刀服-v1_uv.json',
    'uv/千恋万花-丛雨/丛雨-神刀服-v2_uv.json',
    'uv/千恋万花-丛雨/丛雨-神刀服-v3_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-休闲服-v1_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-休闲服-v2_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-休闲服-v3_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-休闲服-v4_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-忍者服-v1_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-忍者服-v2_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-忍者服-v3_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-忍者服-v4_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-校服1_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-校服2_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-校服3_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-校服4_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-私服-v1_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-私服-v2_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-私服-v3_uv.json',
    'uv/千恋万花-常陆茉子/常陆茉子-私服-v4_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-v1_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-v2_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-v3_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-v4_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-居家服-v1_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-居家服-v2_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-居家服-v3_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-居家服-v4_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-私服-v1-全选-1_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-私服-v1-胸腰-2_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-私服-v1_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-私服-v2_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-私服-v3_uv.json',
    'uv/千恋万花-朝武芳乃/朝武芳乃-私服-v4_uv.json',
    'uv/千恋万花-马庭芦花/千恋万花-马庭芦花__生成源（tripo3d-p2）__智能网格__马庭芦花-v3_uv.json',
    'uv/千恋万花-马庭芦花/马庭芦花-v1_uv.json',
    'uv/千恋万花-马庭芦花/马庭芦花-v2_uv.json',
    'uv/千恋万花-马庭芦花/马庭芦花-v4_uv.json',
    'uv/战舰少女-独角兽/独角兽1_uv.json',
    'uv/战舰少女-独角兽/独角兽2_uv.json',
    'uv/战舰少女-独角兽/独角兽3_uv.json',
    'uv/战舰少女-独角兽/独角兽4_uv.json',
    'uv/永不枯萎的世界与终焉之花-莲/永不枯萎的世界与终焉之花-莲__生成源（tripo3d-p2）__智能网格__3-blender拆四边面模型__莲-水手服2 (1)_uv.json',
    'uv/碧蓝航线-独角兽/独角兽-幸福乐章1_uv.json',
    'uv/碧蓝航线-独角兽/独角兽-幸福乐章2_uv.json',
    'uv/碧蓝航线-独角兽/独角兽-幸福乐章3_uv.json',
    'uv/碧蓝航线-独角兽/独角兽-幸福乐章4_uv.json',
    'uv/闪耀星骑士-静羽-心愿/静羽-心愿-v1-局部重绘1_uv.json',
    'uv/闪耀星骑士-静羽-心愿/静羽-心愿-v1_uv.json',
    'uv/闪耀星骑士-静羽-心愿/静羽-心愿-v2-局部重绘1_uv.json',
    'uv/闪耀星骑士-静羽-心愿/静羽-心愿-v2_uv.json',
    'uv/闪耀星骑士-静羽-心愿/静羽-心愿-v3_uv.json',
    'uv/闪耀星骑士-静羽-心愿/静羽-心愿-v4_uv.json',
]
# 根级已冻结散件里的 2 份 bend（连 generated 都缺，同 defect 家族「料」处置）：
FROZEN_FILES += [
    "fangnai_sym_bend.json",
    "lian_tri_bend.json",
]
