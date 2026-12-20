# -*- coding: utf-8 -*-
"""uv_terms.py — UV 指标术语单源（规范名 / 单位 / 口径 / 计算位置），附禁用别名表。

为什么存在：`docs/017-GLOSSARY.md` 是叙述版词表，但 UV 链上的数常被「同一个词算两个量」：
  · 「覆盖率」既有解析 UV 面积占比（0.4299），又有格心栅格 `covered_frac`（0.4300），
    还有 PIL 多边形填充口径（0.5073，碎片 chart 多时虚高 18%）；
  · 「膨胀率」在基准脚本里被写成 `actual_charts/charts_in`（chart 数比，不是面积膨胀）；
  · 「密度」同时指 `densities_*`（3D 面积/UV 面积）与 `rho_area_px_per_mm`（纹素/毫米）；
  · 「零缩放」只对**标定后图集**成立，相对原始资产是 k（蛋糕 k=0.90）。
本模块把这些量做成可被测试校验的注册表：名字 → 单位 → 阶段 → 公式 → 代码位置。
`tests/test_uv_metric_terms.py` 把各公开函数的真实返回键与注册表对账，漏登记即 FAIL。

用法：
  python _rigcheck/core/uv_terms.py --doc     # 打印 markdown 表（贴进 017 §十二）
  python _rigcheck/core/uv_terms.py --check   # 自检：别名指向、必填字段、键名冲突
"""
from __future__ import annotations

import argparse
import json
import sys

# 规范名 → 规格。unit/stage/formula/source 四项必填，缺一项 --check 就报。
# stage：any=任意阶段；pre_pack=排料前；post_pack=排料后；pack=排料过程；repair=修复过程。
METRICS = {
    # ---- 面积与覆盖 ----
    "uv_area_frac": dict(
        zh="UV 面积占比（解析）", unit="比值（可 >1，重叠按面累加）", stage="any",
        formula="Σ 面 UV 面积 / 画布面积；不栅格化、不含 padding",
        source="解析计算（基准脚本 uvarea / calibrate 的 uvarea_after），与 covered_frac 互为对照",
        note="唯一能直接和 target_uvarea 比的口径"),
    "covered_frac": dict(
        zh="格心覆盖率（栅格）", unit="比值 0–1", stage="any",
        formula="G×G 格心采样，有任意三角覆盖的格 / G²；重叠只计 1 次",
        source="tools/uv/uv_raster_coverage.py::raster_coverage", note="与解析面积占比差 <0.3%"),
    "coverage_fill": dict(
        zh="覆盖面占比（PIL 填充，已弃用）", unit="比值 0–1", stage="any",
        formula="PIL polygon 填充，res-1 缩放，边界整格计入",
        source="基准脚本 _coverage()（历史口径）",
        note="碎片 chart 多时虚高：蛋糕 0.5073 vs 格心 0.4300（+18%）"),
    "overlap_cells_over_covered": dict(
        zh="覆盖格内重叠格比例", unit="比值 0–1", stage="any",
        formula="counts>1 的格 / covered 格",
        source="tools/uv/uv_raster_coverage.py::raster_coverage", note="同 UV 岛自重叠也计入"),
    "max_stack": dict(
        zh="单格最大覆盖层数", unit="层", stage="any",
        formula="counts.max()", source="tools/uv/uv_raster_coverage.py::raster_coverage",
        note="合法图集应为 1"),
    "occ": dict(
        zh="膨胀掩膜占用格数", unit="px（1024² 画布）", stage="pack",
        formula="排料掩膜按 padding 膨胀后的非零格计数",
        source="tools/uv/uv_global_pack.py::pack_charts_global → stats.occupied_cells",
        note="含 padding，不能当覆盖率用；比例看 occupancy_dilated"),
    "occupancy_dilated": dict(
        zh="膨胀占用率", unit="比值 0–1", stage="pack",
        formula="occupied_cells / resolution²",
        source="tools/uv/uv_global_pack.py::pack_charts_global → stats.occupancy_dilated",
        note="蛋糕 0.762（pad=1，3×3 膨胀）；与 covered_frac 差一个 padding 量级"),
    # ---- 密度与纹素 ----
    "density_area": dict(
        zh="面积密度", unit="unit²/UV²", stage="any",
        formula="Σ 3D 面积 / Σ UV 面积（逐 chart）",
        source="tools/uv/uv_global_pack.py::calibrate_chart_density → densities_before/after",
        note="越小 = 单位 UV 承载的 3D 面积越少 = UV 给得越足"),
    "rho_area_px_per_mm": dict(
        zh="纹素密度（面积向）", unit="px/mm", stage="any",
        formula="(res/unit_to_mm)·sqrt(A_UV/A_3D)",
        source="tools/uv/uv_texel_metrics.py::atlas_texel_stats", note="与 density_area 互为倒数式，别混叫「密度」"),
    "rho_min_px_per_mm": dict(
        zh="最差方向纹素密度", unit="px/mm", stage="any",
        formula="(res/unit_to_mm)·σ_min(J)，J=UV 对 3D 的雅可比",
        source="tools/uv/uv_texel_metrics.py::atlas_texel_stats", note=""),
    "min_altitude_px": dict(
        zh="面边最小高度（等效）", unit="px", stage="any",
        formula="按面：min_e(2·A_uv/(n·L_e))·res，跨面取 5/50/95 分位（面按 1/n 分摊面积）",
        source="tools/uv/uv_texel_metrics.py::chart_texel_stats",
        note="最窄面边高代理，不是 chart 物理有效宽度；<1px 即采样会漏"),
    "min_altitude_px_per_face_p95": dict(
        zh="每 chart 最小边高再取低端 5 分位", unit="px", stage="any",
        formula="取各 chart 的 min_altitude_px['5'] 后再做 5 分位：np.percentile(alt_px, 5)",
        source="tools/uv/uv_texel_metrics.py::atlas_texel_stats",
        note="⚠ 键名写 p95 但实现是 5 分位低尾（95% 的 chart 高于此值），新代码勿按字面理解"),
    "target_density": dict(
        zh="标定目标面积密度", unit="unit²/UV²", stage="pre_pack",
        formula="由 target_uvarea 反解，可带 density_weights 分区加倍",
        source="tools/uv/uv_global_pack.py::calibrate_chart_density", note=""),
    "density_scale_k": dict(
        zh="标定线性缩放 k", unit="倍数", stage="pre_pack",
        formula="k = sqrt(target_uvarea / 当前 uvarea)",
        source="调用侧（基准脚本 k 逐档下探）",
        note="面积与纹素密度按 k² 变；k=0.90 ⇒ 面积 0.81（−19%），线性 −10%"),
    # ---- 合法性 ----
    "degenerate_triangles": dict(
        zh="退化三角数", unit="个", stage="any",
        formula="|area2| ≤ zero_tol_eff（默认 1e-12，或 zero_tol_rel×chart UV 面积）",
        source="tools/uv/uv_injectivity.py::audit_faces",
        note="绝对/相对两套阈值，报告须写用了哪套；绝对 1e-12 与 1e-6 网格 UV 的最小非零 area2 同量级，"
             "贴阈值三角在 12 位落盘后可能翻成退化（蛋糕 final 记录 0 非法、回读 4 chart）"),
    "flipped_faces": dict(
        zh="翻面数", unit="个", stage="any",
        formula="signed area2 < 0 的面数",
        source="tools/uv/uv_injectivity.py::audit_faces", note=""),
    "canonical_flipped_faces": dict(
        zh="绕序归一翻面数", unit="个", stage="any",
        formula="对 3D 绕序相对邻面反置的面（winding_reversed）把 UV 有向面积取负号（抵消 3D 绕序局部反置），"
                "再计 signed area2 < −zero_tol 的面数",
        source="tools/uv/uv_injectivity.py::audit_faces",
        note="⚠ 同名异义：这里的 `canonical` 前缀=3D 绕序归一（winding-normalized），不是 017 §七 的「朝向轴合规 / 左右标注」；§七 2026-12-19 已把本义登记为第三义「绕序归一」，写文档一律写「绕序归一」"),
    "overlap_pairs": dict(
        zh="重叠三角对数", unit="对", stage="any",
        formula="2D 正面积相交三角对（精确裁剪，非采样）",
        source="tools/uv/uv_injectivity.py::audit_faces", note=""),
    "whole_pairs": dict(
        zh="全图重叠对数（含跨 chart）", unit="对", stage="any",
        formula="全图精确 2D 相交三角对；跨 chart 的另计入 cross_chart_pairs",
        source="tools/uv/uv_legalize.py::whole_atlas_audit",
        note="合法图集必须为 0；⚠ max_pairs 截断上限（whole_atlas_audit 默认 200000）：值等于 200000 "
             "表示「≥200000（已截断）」不是精确对数，cross_chart_pairs 同限，whole_area 只累计已收对；"
             "全图扫描跳过 |area2| ≤ 2·area_tol 的三角（自身面积 ≤ area_tol，不可能成对），"
             "whole_atlas_audit.triangles 是扫描数不是总三角数（蛋糕合法图集 46651 面只扫 46646）"),
    "dormant_pairs": dict(
        zh="灰区重叠对（休眠重叠）", unit="对", stage="any",
        formula="0 < 精确 2D 相交面积 ≤ area_tol 的三角对（被绝对容忍阈值放行的正重叠）",
        source="tools/uv/uv_legalize.py::subthreshold_overlap_audit",
        note="whole_atlas_audit 只把 >area_tol 的对计入 whole_pairs，这类对仍判「合法」但确有重叠；"
             "实测蛋糕合法图集 49 对（全在同 chart 内，最大 0.98×tol；chart 2119 的 17402×2009=0.66×tol，"
             "17402 一半面积埋在 2009 里，放大 1.24× 即翻非法；修复 SAT/clip_area 浅重叠漏判前 39 对）；"
             "⚠ truncated=True 时是枚举到 max_pairs 的下界不是全量"),
    "dormant_cross_chart": dict(
        zh="跨 chart 灰区重叠对", unit="对", stage="any",
        formula="dormant_pairs 中 chart_a != chart_b 的对数",
        source="tools/uv/uv_legalize.py::subthreshold_overlap_audit",
        note="同 chart 折叠 vs 跨 chart 贴边；蛋糕合法图集 49 对全为同 chart（0 跨 chart）"),
    "dormant_max_area": dict(
        zh="最大灰区重叠面积", unit="UV²", stage="any",
        formula="max(area) over 0 < area ≤ area_tol 的相交对；无则 0",
        source="tools/uv/uv_legalize.py::subthreshold_overlap_audit",
        note="与 area_tol 比：越接近 1 越易在缩放/重摊/舍入后翻成 whole_pairs"),
    "dormant_flagged": dict(
        zh="高危灰区重叠对数", unit="对", stage="any",
        formula="area > flag_frac·area_tol 的休眠重叠对数（默认 flag_frac=0.25，离翻线不足 4×）",
        source="tools/uv/uv_legalize.py::subthreshold_overlap_audit",
        note="0 才说明灰区余量充足；>0 的 chart 属于「合法但不稳」（蛋糕合法图集 5 对）"),
    "overlap_faces": dict(
        zh="参与重叠的面数", unit="个", stage="any",
        formula="至少命中一对重叠三角的面去重计数",
        source="tools/uv/uv_injectivity.py::audit_faces", note=""),
    "whole_island_mirrored": dict(
        zh="整 chart 镜像", unit="布尔", stage="any",
        formula="chart 内 signed area 求和 < 0",
        source="tools/uv/uv_injectivity.py::audit_faces", note=""),
    "audit_legal": dict(
        zh="合法（精确）", unit="布尔", stage="any",
        formula="退化=0 且 翻面=0 且 重叠对=0（whole_atlas_audit 含跨 chart）",
        source="tools/uv/uv_legalize.py::whole_atlas_audit / uv_injectivity.exact_legal",
        note="只说「合法」不写这三个分项，等于没给口径；内存判定后须对落盘 OBJ 重读复算（重算 legal 才算数）"),
    "legal_stable": dict(
        zh="回读合法一致性", unit="布尔", stage="any",
        formula="内存 audit_legal == write_uv_obj(12 位)→load_obj 重读后的 audit_legal",
        source="tools/uv/uv_legalize.py::roundtrip_audit",
        note="False = 落盘舍入把合法性判定翻了；交付须 reload_legal=True 且 legal_stable=True"),
    "min_abs_area2": dict(
        zh="最小 |area2|", unit="UV²（area2 口径）", stage="any",
        formula="min over triangles |signed UV area2|",
        source="tools/uv/uv_legalize.py::roundtrip_audit",
        note="对照退化阈值 1e-12：≈1× 即刀锋（1e-6 网格 UV 的最小非零 area2 就是 1e-12）"),
    "critical_triangles": dict(
        zh="临界三角数（刀锋区）", unit="个", stage="any",
        formula="0 < |area2| ≤ margin_mult·area_tol 的三角数（默认 4×1e-12，含已退化 ≤area_tol 的）",
        source="tools/uv/uv_legalize.py::roundtrip_audit",
        note=">0 表示有三角离退化阈值不足 margin_mult 倍，再导出/舍入可能翻非法"),
    "bad_charts": dict(
        zh="非法 chart 数", unit="个", stage="any",
        formula="按 UV 连通域分组后 audit_legal=false 的组数",
        source="tools/uv/uv_legalize.py::whole_atlas_audit",
        note="拆点网格上连通域=面，这个数会等于面数，禁用于拆点件"),
    # ---- 修复 / 合并 ----
    "charts_in": dict(zh="输入 chart 数", unit="个", stage="repair",
                      formula="按 UV 连通域计的输入组数",
                      source="tools/uv/uv_legalize.py::repair_illegal_charts → stats", note=""),
    "actual_charts": dict(zh="输出 chart 数", unit="个", stage="repair",
                          formula="修复后 chart 数（拆片后）",
                          source="tools/uv/uv_legalize.py::repair_illegal_charts → stats", note=""),
    "chart_count_ratio": dict(
        zh="chart 数比", unit="倍数", stage="repair",
        formula="actual_charts / charts_in",
        source="基准脚本（旧键 expansion_rate，命名有误已弃用）",
        note="不是面积膨胀率；面积膨胀看 uvarea_after/uvarea_before"),
    "subcharts": dict(zh="拆出子片数", unit="个", stage="repair",
                      formula="Σ 非法 chart 切出的子片",
                      source="tools/uv/uv_legalize.py::repair_illegal_charts → stats", note=""),
    "fixed_single_faces": dict(zh="单面就地修复数", unit="个", stage="repair",
                               formula="负面积/退化单面用 make_positive_face_uv 修好的个数",
                               source="tools/uv/uv_legalize.py::repair_illegal_charts → stats", note=""),
    # ---- 排料 ----
    "padding": dict(zh="chart 间距", unit="px（1024 画布）", stage="pack",
                    formula="掩膜膨胀半径，两 chart 至少隔 2·padding",
                    source="tools/uv/uv_global_pack.py::pack_charts_global", note="≠ margin"),
    "margin": dict(zh="画布边缘留白", unit="px", stage="pack",
                   formula="画布四周保留带",
                   source="tools/uv/uv_global_pack.py::pack_charts_global", note="≠ padding"),
    "dilation_ratio": dict(zh="掩膜膨胀面积比", unit="倍数", stage="pre_pack",
                           formula="膨胀后掩膜面积 / 原 UV 面积",
                           source="tools/uv/uv_global_pack.py::estimate_pack_target_range", note=""),
    "scale_all": dict(zh="统一排料缩放", unit="倍数", stage="pack",
                      formula="shrink_count=0 时为 1.0，否则取最小 chart 缩放",
                      source="tools/uv/uv_global_pack.py::pack_charts_global → stats", note=""),
    "shrink_count": dict(zh="被缩小的 chart 数", unit="个", stage="pack",
                         formula="scale < 1 的 chart 数",
                         source="tools/uv/uv_global_pack.py::pack_charts_global → stats", note=""),
    "zero_scale": dict(
        zh="零缩放排料", unit="布尔", stage="pack",
        formula="shrink_count=0（scale 全 1）——只相对**标定后图集**成立",
        source="tools/uv/uv_global_pack.py::pack_charts_global → stats", note="相对原始资产是 k，不是 1"),
    "interior_ratio_pad": dict(
        zh="有效内部像素率", unit="比值 0–1", stage="post_pack",
        formula="扣除 pad 环后的内部像素 / 填充像素（按 pad 分别给键 pad1/pad2…）",
        source="tools/uv/uv_texel_metrics.py::atlas_texel_stats → interior_ratio_padN",
        note="这才是「能不能被采到」的口径，比 covered_frac 小一个 padding 量级"),
    "effective_uv_area_pad": dict(
        zh="有效 UV 面积", unit="比值 0–1", stage="post_pack",
        formula="interior_px / res²（按 pad 分别给键）",
        source="tools/uv/uv_texel_metrics.py::atlas_texel_stats → effective_uv_area_padN", note=""),
    "fraction_rho_min_below": dict(
        zh="纹素密度不足三角占比（未加权）", unit="比值 0–1", stage="any",
        formula="rho_min < 阈值（0.5 / 1.0 px/mm）的三角数 / 全部三角数（np.mean，未加权）",
        source="tools/uv/uv_texel_metrics.py::atlas_texel_stats → fraction_rho_min_below_0_5 / _1",
        note="三角数占比，不是 3D 面积加权；与 rho_min 分位（3D 面积加权）不是同一口径"),
    "utilization": dict(
        zh="xatlas 自报利用率", unit="比值 0–1", stage="pack",
        formula="xatlas 内部口径（排料后 chart 面积/画布）",
        source="tools/uv/uv_legalize.py::xatlas_pack_existing → meta.utilization",
        note="外部算法口径，禁与 covered_frac / occupancy_dilated 并列比较"),
    # ---- 语义质量（针状面 / 可再变换性 / 越界）----
    "needle_faces": dict(
        zh="针状面数（按 aspect 分级）", unit="面", stage="any",
        formula="逐面 aspect = 最长 UV 边² / |UV 面积²|（面积²=2·面积）；键后缀 _gt_<L> 为 aspect>L 的面数（默认 100/1000/10000），退化面另计 collapsed_faces",
        source="tools/uv/uv_semantic_check.py::needle_stats",
        note="上游 xatlas repack 退化三角债：蛋糕输入 616 个>10000 → 链条 225 个；春琉/道具 0 个，莲 1 个(4px)"),
    "needle_max_aspect": dict(
        zh="最大面长宽比", unit="比值（无量纲）", stage="any",
        formula="max over 面 (最长 UV 边² / |UV 面积²|)",
        source="tools/uv/uv_semantic_check.py::needle_stats", note=""),
    "needle_max_edge_px": dict(
        zh="最长 UV 边", unit="px（图集边长 res）", stage="any",
        formula="max over 面 max_edge_uv × res",
        source="tools/uv/uv_semantic_check.py::needle_stats",
        note="蛋糕 guard4 1060px（上游 1419px）；跨整张画布=1060+"),
    "needle_uv_area_frac": dict(
        zh="针状面 UV 面积占比", unit="比值 0–1", stage="any",
        formula="aspect>最小阈值(默认100)的面 UV 面积 / 全部面 UV 面积（解析，重叠累加）",
        source="tools/uv/uv_semantic_check.py::needle_stats",
        note="蛋糕上游 7.2e-2 → 链条 5.4e-3；面积占比小但会拖出休眠重叠"),
    "collapsed_faces": dict(
        zh="零面积 UV 面数", unit="面", stage="any",
        formula="|UV 面积²| <= 0 的面数",
        source="tools/uv/uv_semantic_check.py::needle_stats", note="不计入 aspect 分级"),
    "rescalable_max_scale": dict(
        zh="翻线倍率", unit="倍", stage="any",
        formula="sqrt(area_tol / 最大休眠重叠面积) = sqrt(1 / dormant_max_frac)；无休眠重叠为 null",
        source="tools/uv/uv_semantic_check.py::semantic_audit",
        note="chart 均匀放大到该倍率即越过 area_tol（蛋糕 1.010，chart 2715）；<1.25 禁止再变换"),
    "out_of_canvas_faces": dict(
        zh="UV 越界面数", unit="面", stage="any",
        formula="任一 UV 角点 < -eps 或 > 1+eps 的面数（eps 默认 1e-12）",
        source="tools/uv/uv_semantic_check.py::semantic_audit",
        note="不是合法性问题，但贴图/采样直接不成立 → FAIL"),
    "semantic_verdict": dict(
        zh="语义档位", unit="枚举 PASS/WARN/FAIL", stage="any",
        formula="FAIL=硬非法|回读不稳|越界；WARN=休眠重叠>0|枚举截断|aspect>1000 针状面>0；否则 PASS",
        source="tools/uv/uv_semantic_check.py::semantic_audit",
        note="audit_legal=True 不等于 PASS；交付请报 semantic_verdict + reasons"),
    # ---- 本轮新增：最小干预 / 局部松弛（repair）----
    "self_overlap_px": dict(
        zh="同 chart 自交重叠（面积等效纹素）", unit="px（面积等效：UV 重叠面积 × res²）", stage="repair",
        formula="Σ 精确裁剪的同 chart 重叠三角对交集面积（UV²）× res²；按面积等效纹素计，非栅格计数",
        source="tools/uv/uv_minimal_repair.py::minimal_repair_uv / relax_self_overlaps",
        note="同一几何重叠在 4K 下是 2K 的 4 倍；跨分辨率比较用 overlap_pair_area_frac_of_uv / 归一化 UV 面积"),
    "cross_overlap_px": dict(
        zh="跨 chart 超容差重叠（面积等效纹素）", unit="px（面积等效：UV 重叠面积 × res²）", stage="repair",
        formula="Σ 精确裁剪的跨 chart 重叠三角对交集面积（仅计 > area_tol 的对，UV²）× res²",
        source="tools/uv/uv_minimal_repair.py::minimal_repair_uv",
        note="与 self_overlap_px 分开统计，不许合并成一个「重叠 px」"),
    "overlap_budget_px": dict(
        zh="重叠预算（面积等效纹素）", unit="px（面积等效）", stage="repair",
        formula="调用方传入的 self-overlap-budget-px；仅决定 WARN/FAIL 风险档位，不改变几何事实",
        source="tools/uv/uv_minimal_repair.py / uv_policy.py 参数",
        note="预算只能改风险标签，不能当放宽闸门；跨分辨率结论须看归一化重叠面积"),
    "overlap_reduction_pct": dict(
        zh="重叠减少百分比", unit="%", stage="repair",
        formula="100 × (1 − overlap_px_after / overlap_px_before)",
        source="tools/uv/uv_minimal_repair.py::relax_self_overlaps 日志",
        note="同 res 下比较；4K/2K 同几何的百分比不变但绝对 px 变 4 倍"),
    "overlap_px_before": dict(
        zh="松弛前重叠面积（面积等效纹素）", unit="px（面积等效：UV 面积 × res²）", stage="repair",
        formula="逐 chart：松弛前该 chart 同 chart 重叠交集面积 × res²；顶层为各 chart 求和",
        source="tools/uv/uv_minimal_repair.py::relax_self_overlaps", note="与 overlap_px_after 同口径"),
    "overlap_px_after": dict(
        zh="松弛后重叠面积（面积等效纹素）", unit="px（面积等效：UV 面积 × res²）", stage="repair",
        formula="逐 chart：接受/回滚后的同 chart 重叠交集面积 × res²；顶层为各 chart 求和",
        source="tools/uv/uv_minimal_repair.py::relax_self_overlaps", note=""),
    "max_displacement_px": dict(
        zh="局部松弛最大节点位移", unit="px（res 下）", stage="repair",
        formula="max over 可动节点 ||pos − pos_orig||₂ × res；chart 级为实际位移，顶层预算键为 max_move_px_budget",
        source="tools/uv/uv_minimal_repair.py::relax_self_overlaps",
        note="与顶层预算 max_move_px_budget 分开命名，避免同名异义"),
    "movable_nodes": dict(zh="可动 UV 节点数", unit="个", stage="repair",
                          formula="按 ring 邻域选取且非锁定边界的节点数",
                          source="tools/uv/uv_minimal_repair.py::relax_self_overlaps", note=""),
    "moved_nodes": dict(zh="实际移动的 UV 节点数", unit="个", stage="repair",
                        formula="最终位移 > 1e-15 的可动节点数",
                        source="tools/uv/uv_minimal_repair.py::relax_self_overlaps", note=""),
    "charts_attempted": dict(zh="尝试松弛的 chart 数", unit="个", stage="repair",
                             formula="含自交重叠的 chart 数（有重叠才会进入松弛）",
                             source="tools/uv/uv_minimal_repair.py::relax_self_overlaps", note=""),
    "charts_accepted": dict(zh="松弛被接受的 chart 数", unit="个", stage="repair",
                            formula="严格重叠下降且无翻面/无退化、位移在预算与 bbox 内",
                            source="tools/uv/uv_minimal_repair.py::relax_self_overlaps", note=""),
    "charts_rejected": dict(zh="松弛被回滚的 chart 数", unit="个", stage="repair",
                            formula="charts_attempted − charts_accepted",
                            source="tools/uv/uv_minimal_repair.py::relax_self_overlaps", note="失败自动回滚原 chart，不改变 UV 岛数"),
    # ---- 本轮新增：缝合诊断 / 小型 UV 岛吸收漏斗 ----
    "shared_edges": dict(zh="共享网格边数", unit="条", stage="repair",
                         formula="两个 chart 面集合间共享的无向 3D 边数（按顶点索引对）",
                         source="tools/uv/uv_chart_merge.py::stitch_pair_diag", note=""),
    "chain_edges": dict(zh="边界链边数", unit="条", stage="repair",
                        formula="最大共享边连通分量内、角点收集后进入链的边数",
                        source="tools/uv/uv_chart_merge.py::stitch_pair_diag", note=""),
    "same_direction_edges": dict(zh="共享边同向数", unit="条", stage="repair",
                                 formula="共享边在两 chart 面绕序中遍历方向相同的条数",
                                 source="tools/uv/uv_chart_merge.py::stitch_pair_diag", note="镜像/翻面对称的早期信号，暂不设门"),
    "shared_components": dict(zh="共享边连通分量数", unit="个", stage="repair",
                              formula="共享边按 chart 内连通性分组的组数",
                              source="tools/uv/uv_chart_merge.py::stitch_pair_diag", note=""),
    "components_dropped": dict(zh="未纳入主链的共享边数", unit="条", stage="repair",
                               formula="shared_edges − chain_edges（只取最大分量）",
                               source="tools/uv/uv_chart_merge.py::stitch_pair_diag", note=""),
    "skipped_corner_missing": dict(zh="缺角点而跳过的链边数", unit="条", stage="repair",
                                   formula="共享边端点不在对应面角点表里的条数",
                                   source="tools/uv/uv_chart_merge.py::stitch_pair_diag", note=""),
    "skipped_corner_inconsistent": dict(zh="角点不一致而跳过的链边数", unit="条", stage="repair",
                                        formula="同一 3D 顶点在 A/B 边界链内对应多个不同 VT 角点",
                                        source="tools/uv/uv_chart_merge.py::stitch_pair_diag", note=""),
    "before_charts": dict(zh="输入 chart 数（小型 UV 岛吸收）", unit="个", stage="repair",
                          formula="吸收前按 UV 连通域计的 chart 数",
                          source="tools/uv/uv_micro_absorb.py::absorb_micro_charts", note="同 charts_in"),
    "after_charts": dict(zh="输出 chart 数（小型 UV 岛吸收）", unit="个", stage="repair",
                         formula="吸收后 chart 数",
                         source="tools/uv/uv_micro_absorb.py::absorb_micro_charts", note="同 actual_charts"),
    "absorbed": dict(zh="吸收小型 UV 岛数", unit="个 chart", stage="repair",
                     formula="成功并入邻接 UV 岛并计入 log.accepted 的合并次数",
                     source="tools/uv/uv_micro_absorb.py::absorb_micro_charts", note="log.accepted 为前 50 条明细，长度为 absorbed 但截断存储"),
    "micro_charts_total": dict(zh="初始小型 UV 岛 chart 总数", unit="个", stage="repair",
                               formula="初始 groups 中面数 ≤ max_faces 的 chart 数（固定漏斗分母）",
                               source="tools/uv/uv_micro_absorb.py::absorb_micro_charts → log.funnel", note=""),
    "with_geometric_adjacency": dict(zh="有几何邻接的初始小型 UV 岛数", unit="个", stage="repair",
                                     formula="初始拓扑上存在共享焊接 3D 边的邻 chart 的小型 UV 岛数",
                                     source="tools/uv/uv_micro_absorb.py::absorb_micro_charts → log.funnel", note="在初始拓扑一次性分类"),
    "with_larger_neighbor": dict(zh="有更大邻接 UV 岛的初始小型 UV 岛数", unit="个", stage="repair",
                                 formula="初始邻接 UV 岛中面数严格大于自身的小型 UV 岛数",
                                 source="tools/uv/uv_micro_absorb.py::absorb_micro_charts → log.funnel", note=""),
    "semantic_allowed": dict(zh="语义/材质允许的初始小型 UV 岛数", unit="个", stage="repair",
                             formula="未被保护规则命中、且存在非保护且材质一致的更大邻接 UV 岛的小型 UV 岛数",
                             source="tools/uv/uv_micro_absorb.py::absorb_micro_charts → log.funnel", note=""),
    "semantic_blocked": dict(zh="语义/材质被拒的初始小型 UV 岛数", unit="个", stage="repair",
                             formula="无更大邻接 UV 岛，或目标/全部更大邻接 UV 岛被保护规则或材质不一致拦下",
                             source="tools/uv/uv_micro_absorb.py::absorb_micro_charts → log.funnel", note=""),
    "evaluated_pairs": dict(zh="进入 merge_engine 的候选对数", unit="次/对", stage="repair",
                            formula="实际调用 evaluate_pair 的 (小型 UV 岛, 邻接 UV 岛) 对次数（过程计数）",
                            source="tools/uv/uv_micro_absorb.py::absorb_micro_charts → log.funnel", note="可与固定分母小型 UV 岛数不同"),
    "stitch_candidates": dict(zh="通过缝合生成进入 gate 的候选数", unit="次", stage="repair",
                              formula="absorbed + gate_failed（stitch_failed 不计入）",
                              source="tools/uv/uv_micro_absorb.py::absorb_micro_charts → log.funnel", note=""),
    "stitch_failed": dict(zh="候选生成失败次数", unit="次", stage="repair",
                          formula="evaluate_pair 返回 reason=stitch_failed 的评估次数",
                          source="tools/uv/uv_micro_absorb.py::absorb_micro_charts → log.funnel", note="按原因拆到 stitch_causes"),
    "gate_failed": dict(zh="质量门拒绝次数", unit="次", stage="repair",
                        formula="候选生成成功但全部被 gate 拒绝（reason=all_failed）的评估次数",
                        source="tools/uv/uv_micro_absorb.py::absorb_micro_charts → log.funnel", note="按原因拆到 gate_causes"),
    "skipped_protected": dict(zh="保护规则跳过次数", unit="次", stage="repair",
                              formula="目标或邻 island 命中保护正则（表情/眼高光/透明/特殊材质）而跳过的计数",
                              source="tools/uv/uv_micro_absorb.py::absorb_micro_charts", note="按邻接 UV 岛候选尝试计次，不是去重 chart 数"),
    "skipped_material": dict(zh="材质不一致跳过次数", unit="次", stage="repair",
                             formula="候选邻接 UV 岛材质集合与目标不一致的跳过计数",
                             source="tools/uv/uv_micro_absorb.py::absorb_micro_charts", note="按候选对计次"),
}

# 禁用/易混别名 → (规范名, 说明)。规范名必须是 METRICS 的键，--check 校验。
ALIASES = {
    "膨胀率": ("chart_count_ratio", "旧基准键 expansion_rate 实为 chart 数比；面积膨胀须用 uvarea_after/uvarea_before"),
    "expansion_rate": ("chart_count_ratio", "命名不副实，历史 JSON 保留，新代码用 chart_count_ratio"),
    "覆盖率": ("covered_frac", "必须限定口径：解析面积占比 uv_area_frac / 格心 covered_frac / 已弃用 coverage_fill"),
    "占用率": ("occupancy_dilated", "含 padding 膨胀；不含 padding 的是 covered_frac"),
    "利用率": ("utilization", "xatlas 专用，禁跨口径比较"),
    "util": ("utilization", "同上"),
    "occ": ("occ", "stats.occupied_cells 的简称，写报告时用 occupied_cells 或 occupancy_dilated"),
    "密度": ("density_area", "必须限定：面积密度 density_area / 纹素密度 rho_area_px_per_mm"),
    "合法": ("audit_legal", "须同时给出退化/翻面/重叠三项计数"),
    "退化": ("degenerate_triangles", "阈值口径（绝对 1e-12 或 zero_tol_rel）必须写明"),
    "零缩放": ("zero_scale", "必须带「相对标定后图集」；相对原始资产是 k"),
    "padding": ("padding", "与 margin 不同：padding=chart 间距，margin=画布边缘"),
    "灰区重叠": ("dormant_pairs", "被 area_tol 放行的 (0,tol] 正重叠；须与 whole_pairs 分开写"),
    "休眠重叠": ("dormant_pairs", "同「灰区重叠」"),
    "针状面": ("needle_faces", "须写 aspect 阈值（>100/>1000/>10000），否则三个数混叫"),
    "针状三角": ("needle_faces", "同「针状面」；按面计，aspect=最长边²/面积²"),
}

# 公开函数真实返回键（运行时由测试对账；这里登记期望集合，供文档生成与静态核对）
API_KEYS = {
    "audit_faces": [
        "faces", "triangles", "zero_tol_eff", "zero_tol_rel", "flipped_faces",
        "flipped_triangles", "degenerate_triangles", "mixed_sign_faces",
        "total_signed_area", "total_abs_area", "whole_island_mirrored",
        "winding_bad_edges", "winding_nonmanifold_edges", "winding_reversed_faces",
        "edge_components", "canonical_flipped_faces", "canonical_flipped_face_ids",
        "canonical_mixed_sign_faces", "canonical_mixed_sign_face_ids",
        "canonical_total_signed_area", "canonical_whole_island_mirrored",
        "winding_reversed_face_ids", "flip_uv_area", "flip_uv_area_frac",
        "canonical_flip_uv_area", "canonical_flip_uv_area_frac", "flip_3d_area_mm2",
        "overlap_pairs", "overlap_pair_area", "overlap_pair_area_frac_of_uv",
        "overlap_faces", "flipped_face_ids", "mixed_sign_face_ids",
        "overlap_face_ids", "face_overlap_counts",
    ],
    "whole_atlas_audit": ["charts", "faces", "triangles", "within", "bad_charts",
                          "whole_pairs", "cross_chart_pairs", "whole_area", "audit_legal"],
    "calibrate_chart_density": ["VT", "FT", "groups", "scales", "densities_before",
                                "densities_after", "target_density", "target_densities",
                                "density_weights", "area3_total", "uvarea_before",
                                "uvarea_after", "scales_unguarded", "clamped_charts",
                                "clamp_reasons", "degenerate_charts"],
    "pack_charts_global.stats": ["resolution", "padding", "margin", "charts",
                                 "shrink_count", "scale_all", "scale_min", "scale_mean",
                                 "rotate_counts", "occupancy_dilated", "occupied_cells",
                                 "new_vt", "elapsed_s"],
    "repair_illegal_charts.stats": ["charts_in", "bad_in", "bad_faces_in",
                                    "max_bad_parent_faces", "charts_out", "actual_charts",
                                    "bad_out", "subcharts", "split_nodes", "split_audits",
                                    "max_depth", "greedy_parents", "spatial_parents",
                                    "greedy_max_faces", "fixed_single_faces", "elapsed_s",
                                    "split"],
    "subthreshold_overlap_audit": ["scanned_triangles", "area_tol", "flag_frac", "dormant_pairs",
                                   "dormant_cross_chart", "dormant_max_area", "dormant_max_frac",
                                   "dormant_flagged", "dormant_flagged_detail", "truncated"],
    "roundtrip_audit": ["in_memory_legal", "reload_legal", "legal_stable",
                        "bad_charts_in_memory", "bad_charts_reload",
                        "degenerate_in_memory", "degenerate_reload",
                        "whole_pairs_reload", "min_abs_area2", "critical_triangles"],
    "needle_stats": ["faces", "collapsed_faces", "needle_max_aspect", "needle_max_edge_px",
                      "needle_uv_area_frac", "needle_faces_aspect_gt_100",
                      "needle_faces_aspect_gt_1000", "needle_faces_aspect_gt_10000"],
    "semantic_audit": ["semantic_verdict", "reasons", "audit_legal", "legal_stable",
                       "charts", "faces", "bad_charts", "whole_pairs", "cross_chart_pairs",
                       "degenerate_triangles", "flipped_faces", "canonical_flipped_faces",
                       "dormant_pairs", "dormant_cross_chart", "dormant_flagged",
                       "dormant_max_frac", "dormant_truncated", "rescalable_max_scale",
                       "needle_faces_aspect_gt_100", "needle_faces_aspect_gt_1000",
                       "needle_faces_aspect_gt_10000", "needle_uv_area_frac",
                       "needle_max_edge_px", "collapsed_faces", "out_of_canvas_faces",
                       "risky_charts", "res", "area_tol", "flag_frac"],
    "atlas_texel_stats": ["res", "unit_to_mm", "rho_area_px_per_mm", "rho_min_px_per_mm",
                          "min_altitude_px_per_face_p95", "fraction_rho_min_below_0_5",
                          "fraction_rho_min_below_1", "charts", "interior_px_pad1",
                          "filled_px_pad1", "interior_ratio_pad1", "effective_uv_area_pad1",
                          "interior_px_pad2", "filled_px_pad2", "interior_ratio_pad2",
                          "effective_uv_area_pad2"],
    "gate_tier": ["schema", "raw", "defects", "verdict", "thresholds",
                  "faces", "zero_uv", "charts", "flipped_faces", "canonical_flipped_faces",
                  "mixed_sign_faces", "degenerate_triangles", "overlap_pairs",
                  "cross_chart_pairs", "overlap_pair_area", "total_signed_area",
                  "total_abs_area", "flip_uv_area", "dist_p50", "dist_p95", "dist_p99",
                  "coverage_analytical", "density_p5_ratio", "defect_area_frac",
                  "out_of_canvas_faces", "needle_faces_gt_1000", "needle_uv_area_frac",
                  "collapsed_faces", "islands", "micro_islands", "micro_island_rate",
                  "island_quality_target", "seam_len_mm", "part_complete"],
}

# 本轮新增结构化诊断/漏斗的输出键契约：测试逐项检查运行时键集合，新增/改名必须同步这里。
# 每个键都必须是 METRICS 规范名或 STRUCTURAL_KEYS 中的结构键（check() 校验）。
DIAGNOSTIC_KEYS = {
    "stitch_pair_diag.diag": [
        "reason", "shared_edges", "chain_edges", "skipped_corner_missing",
        "skipped_corner_inconsistent", "same_direction_edges", "shared_components",
        "components_dropped", "allow_scale", "detail",
    ],
    "evaluate_pair.new_structured": [
        "reason", "stitch_failure", "failure_stage", "attempts", "stitch_diags",
        "candidate_reasons",
    ],
    "absorb_micro_charts.log": [
        "before_charts", "after_charts", "absorbed", "skipped_protected", "skipped_material",
        "rejects", "accepted", "funnel", "stitch_causes", "gate_causes", "attempt_reasons", "note",
    ],
    "absorb_micro_charts.funnel": [
        "population", "micro_charts_total", "with_geometric_adjacency", "with_larger_neighbor",
        "semantic_allowed", "semantic_blocked", "evaluated_pairs", "stitch_candidates",
        "stitch_failed", "gate_failed", "absorbed",
    ],
    "absorb_micro_charts.accepted_entry": [
        "target_faces", "neighbor_faces", "union_faces", "ratio", "dist_p95_before",
        "dist_p95_after", "same_direction_edges",
    ],
    "relax_self_overlaps.log": [
        "ring", "res", "max_sweeps", "max_move_px_budget", "charts_attempted",
        "charts_accepted", "charts_rejected", "overlap_px_before", "overlap_px_after",
        "overlap_reduction_pct", "charts",
    ],
    "relax_self_overlaps.chart_entry": [
        "chart", "ring", "faces", "movable_nodes", "moved_nodes", "overlap_px_before",
        "overlap_px_after", "overlap_reduction_pct", "max_displacement_px", "sweeps", "accepted",
    ],
    "roundtrip_compare_meshes": [
        "n_faces_a", "n_faces_b", "n_verts_a", "n_verts_b", "n_vt_a", "n_vt_b",
        "vertex_max_abs_diff", "uv_max_abs_diff", "faces_identical", "corner_uv_identical",
        "signed_uv_area_max_abs_diff",
    ],
}

# 已在注册表里给出中文名的键之外，允许出现的结构性/标识类键（不是指标，不需要口径）
STRUCTURAL_KEYS = {
    "VT", "FT", "groups", "scales", "split", "per_chart", "pads", "res", "unit_to_mm",
    "rotate_counts", "new_vt", "elapsed_s", "within", "faces", "triangles",
    "charts", "greedy_max_faces", "max_depth", "zero_tol_eff", "zero_tol_rel",
    "face_overlap_counts", "canonical_flipped_face_ids", "canonical_mixed_sign_face_ids",
    "winding_reversed_face_ids", "flipped_face_ids", "mixed_sign_face_ids",
    "overlap_face_ids", "total_signed_area", "total_abs_area",
    "canonical_total_signed_area", "winding_bad_edges", "winding_nonmanifold_edges",
    "winding_reversed_faces", "edge_components", "mixed_sign_faces",
    "flipped_triangles", "canonical_mixed_sign_faces",
    "canonical_whole_island_mirrored", "flip_uv_area", "flip_uv_area_frac",
    "canonical_flip_uv_area", "canonical_flip_uv_area_frac", "flip_3d_area_mm2",
    "overlap_pair_area", "overlap_pair_area_frac_of_uv", "cross_chart_pairs",
    "whole_area", "bad_in", "bad_faces_in", "max_bad_parent_faces", "charts_out",
    "bad_out", "split_nodes", "split_audits", "greedy_parents", "spatial_parents",
    "target_densities", "density_weights", "area3_total", "uvarea_before",
    "uvarea_after", "scales_unguarded", "clamped_charts", "clamp_reasons",
    "degenerate_charts", "scale_min", "scale_mean", "resolution",
    "densities_before", "densities_after", "occupied_cells",
    "in_memory_legal", "reload_legal", "bad_charts_in_memory", "bad_charts_reload",
    "degenerate_in_memory", "degenerate_reload", "whole_pairs_reload",
    "scanned_triangles", "area_tol", "flag_frac", "dormant_max_frac",
    "dormant_flagged_detail", "truncated",
    "reasons", "risky_charts", "dormant_truncated",
    # 新一轮结构化诊断的容器/枚举键（非指标，已在下方 DIAGNOSTIC_KEYS 登记形状）
    "population", "reason", "detail", "allow_scale", "stage", "causes", "attempts",
    "stitch_failure", "stitch_diags", "failure_stage", "ok", "cand", "before", "after",
    "union", "cross", "big", "small", "candidate_reasons", "rejects", "gate_causes",
    "stitch_causes", "attempt_reasons", "note", "accepted", "ring", "max_sweeps",
    "res", "max_move_px_budget", "charts", "chart", "sweeps", "reject_reason",
    "target_faces", "neighbor_faces", "union_faces", "ratio", "dist_p95_before",
    "dist_p95_after", "funnel",
    "n_faces_a", "n_faces_b", "n_verts_a", "n_verts_b", "n_vt_a", "n_vt_b",
    "vertex_max_abs_diff", "uv_max_abs_diff", "faces_identical", "corner_uv_identical",
    "signed_uv_area_max_abs_diff",
    # uv_gate_tier 结构与缺陷类别/定位字段
    "schema", "raw", "defects", "verdict", "thresholds", "not_evaluated_tiers",
    "mapping_evidence", "l1_tier", "categories", "overlap_scan_complete",
    "coverage_diagnostic", "unique_raster", "grid", "sampling", "clipped_to_unit_square",
    "analytic_bounds", "lower", "upper", "coverage_only_tier", "certified_cell_lower",
    "category", "severity", "face_ids", "chart_ids", "bbox", "evidence",
    "zero_uv", "nonfinite_uv", "nonfinite_vertex", "missing_corner", "illegal_index",
    "invalid_face", "local_fold", "degenerate", "unexpected_overlap",
    "whole_island_mirror", "legal_reuse", "out_of_canvas", "needle", "dormant_overlap",
    "reuse_candidate", "pair_count", "dist_p50", "dist_p95", "dist_p99",
    "coverage_analytical", "density_p5_ratio", "defect_area_frac",
    "needle_faces_gt_1000", "micro_islands", "micro_island_rate",
    "island_quality_target", "seam_len_mm", "part_complete", "islands",
}


# 带后缀的族：真实键名带 pad/阈值后缀，仍归属同一个指标
KEY_PREFIX = (
    ("interior_px_pad", "occ"),
    ("filled_px_pad", "occ"),
    ("interior_ratio_pad", "interior_ratio_pad"),
    ("effective_uv_area_pad", "effective_uv_area_pad"),
    ("fraction_rho_min_below", "fraction_rho_min_below"),
    ("needle_faces_aspect_gt_", "needle_faces"),
)


def resolve(key):
    """真实返回键 → 规范名（未登记返回 None）。"""
    if key in METRICS:
        return key
    for pre, target in KEY_PREFIX:
        if key.startswith(pre):
            return target
    return None


def documented(key):
    return resolve(key) is not None or key in STRUCTURAL_KEYS


def check():
    """注册表自检，返回问题列表（空 = 通过）。"""
    bad = []
    for name, spec in METRICS.items():
        for f in ("zh", "unit", "stage", "formula", "source"):
            if not spec.get(f):
                bad.append(f"{name}: 缺字段 {f}")
        if spec.get("stage") not in ("any", "pre_pack", "post_pack", "pack", "repair"):
            bad.append(f"{name}: stage 非法 {spec.get('stage')}")
    for alias, val in ALIASES.items():
        if not isinstance(val, tuple) or len(val) != 2:
            bad.append(f"别名 {alias}: 值须为 (规范名, 说明)")
            continue
        target, why = val
        if target not in METRICS:
            bad.append(f"别名 {alias}: 指向未登记规范名 {target}")
        if not why:
            bad.append(f"别名 {alias}: 缺说明")
        if alias in METRICS and alias != target:
            bad.append(f"别名 {alias}: 与规范名同名但指向 {target}，会造成同名异义")
    for api, keys in API_KEYS.items():
        for k in keys:
            if not documented(k):
                bad.append(f"{api}.{k}: 既未登记指标也未列为结构键")
    for api, keys in DIAGNOSTIC_KEYS.items():
        for k in keys:
            if not documented(k):
                bad.append(f"{api}.{k}: 诊断契约键未登记为指标/结构键")
    return bad


def undocumented(api, keys):
    """给定某 API 的真实返回键，返回既不在 METRICS 也不在 STRUCTURAL_KEYS 的。"""
    return sorted(k for k in keys if not documented(k))


def _cell(x):
    """markdown 表格单元格转义：公式里的 `|area2|` 这种绝对值竖线会把列切断（实测一行 10 个 |）。"""
    return str(x).replace("|", "\\|")


def to_markdown():
    """生成 markdown 表（docs/017-GLOSSARY.md §十二 的生成块 auto:uv-terms 真源）。"""
    lines = ["| 规范名 | 中文 | 单位 | 阶段 | 公式 / 口径 | 代码位置 | 坑 |",
             "|---|---|---|---|---|---|---|"]
    for name, s in METRICS.items():
        lines.append("| `{n}` | {zh} | {u} | {st} | {f} | `{src}` | {note} |".format(
            n=name, zh=_cell(s["zh"]), u=_cell(s["unit"]), st=_cell(s["stage"]),
            f=_cell(s["formula"]), src=_cell(s["source"]), note=_cell(s.get("note", ""))))
    lines.append("")
    lines.append("**禁用/易混别名**")
    lines.append("")
    lines.append("| 别写 | 改写为 | 理由 |")
    lines.append("|---|---|---|")
    for a, (t, why) in ALIASES.items():
        lines.append(f"| 「{_cell(a)}」 | `{t}` | {_cell(why)} |")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", action="store_true", help="打印 markdown 表")
    ap.add_argument("--check", action="store_true", help="注册表自检")
    ap.add_argument("--json", action="store_true", help="打印注册表 JSON")
    a = ap.parse_args(argv)
    if a.doc:
        print(to_markdown())
        return 0
    if a.json:
        print(json.dumps(dict(metrics=METRICS, aliases={k: v[0] for k, v in ALIASES.items()}),
                         ensure_ascii=False, indent=1))
        return 0
    bad = check()
    for b in bad:
        print("ERR", b)
    print("uv_terms: metrics=%d aliases=%d problems=%d" % (len(METRICS), len(ALIASES), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())