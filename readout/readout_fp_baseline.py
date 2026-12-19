# -*- coding: utf-8 -*-
"""readout_fp_baseline.py — 规则 16 存量缺指纹白名单（2026-12-02 首建）。

    普查（2026-12-02）定案：reports/ 读数落盘最小契约 = src_sha*（源件指纹，sha256 short=16）
    + *rev*（判据版本）双键。已有契约：part_peek(src_sha+tool_rev)、uv_peek(同)、
    obj_diff(src_sha_a/b+tool_rev)、defect/anim_defect(src_sha256+defect_rev)、
    glb_uv_peek(rev+glb_sha256)、g1gate(src_sha+g1gate_rev)、ref_overlay(tool_version+双 sha)。

    名单语义与 reports_root_baseline 同型：**只减不增**——新增读数必须带指纹（toollint
    规则 16 拦），名单内是「判据升级前落盘、重算代价高（Blender 真机 / 108MB 点云）」的存量；
    重跑/补指纹后随手从名单删掉。
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

# 单文件白名单（逐件列，同样只减不增）。规则 16 只管【逐件实读数】四域：
# parts / _diff_* / uv / defect（+texture/g1gate 前瞻）；聚合台账（selection/provenance/critique）
# 与点云料（three/selfint/deform/根级散件/legacy）不在此域。
FROZEN_FILES = [
    # 2026-12-12 对账：73 → 4。删掉的 69 条里，两类都不该在名单里：
    #   · 23 条**幽灵豁免**——文件已不在盘上（defect/* 那批）。旧 `gone` 判据把
    #     "文件不存在"直接排除，所以这 23 条既不算缺项也不报警，名单永远对账平衡。
    #   · 46 条**判词卡**——`uv/*_uv.json` 只有 `vt` 一个数（"有没有 UV"的布尔判断），
    #     重扫一次就覆盖；判据升级不会让它们"旧值不重算"。把它们算进豁免，等于用
    #     73 条白条保护 0 个风险。
    # 规则 16 的范围也同步收窄：JSON 里除 `vt` 外没有任何数值字段 → 不进指纹契约。
    # 剩下这 4 条是真·测量读数（island_stats 两份 + parts 两份），重算要 Blender/点云，留白。
    "uv/千恋万花-常陆茉子/island_stats_A_20261202.json",
    "uv/千恋万花-常陆茉子/island_stats_B_20261202.json",
    "part/千恋万花-朝武芳乃/fangnai_plain.obj_parts.json",
    "part/闪耀星骑士-静羽-心愿/静羽-心愿-v2-局部重绘1-v1_parts.json",
]


# 出厂基线快照（2026-12-12）：`toollint` 用它区分「拿本仓基线对账」和「调用方自己塞的名单」。
# 只有前者需要 `run.py` 在场才敢判幽灵——外来树没有这份基线所指的文件，硬比会把
# 「他的树本来就没有」报成「名单缺项」（实测 4 条假幽灵）。后者（测试/临时校验）必须照判。
_SHIPPED = frozenset(FROZEN_FILES)
