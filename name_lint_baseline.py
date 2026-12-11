# -*- coding: utf-8 -*-
"""规则 25 的冻结清单：**按字面量计数**，不按「每文件 N 处」（docs/1017 §七）。

为什么不是每文件一个总数：名字表从 `status.json` 派生，数据一改名，存量代码里的旧字面量
可能突然多匹配一个名字（实测 `obj_facing.py` 的「和服 指反」历史注记：数据加了「和服」，
那行一个字没动，按总数就会从 1 变 2 而报红）。这是「判据随数据变」的假红，比漏报更伤信任。

口径：`{文件: {字面量: 允许次数}}`。原样保留即不红；多出来的一处、改过的字面量、
新写的一条都算新增；少了的会提示收紧。
"""
from __future__ import annotations

FROZEN = {
    "batch_shots_backfill.py": {
        "千恋万花-朝武芳乃/私服/生成源（tripo3d-p2）/贴图生成（2Kpbr）/朝武芳乃-私服-v4_2K.glb": 2,
        "千恋万花-朝武芳乃/私服/生成源（tripo3d-p2）/贴图生成（4Kpbr）/朝武芳乃-居家服-v4_4K.glb": 1,
        "千恋万花-朝武芳乃/私服/生成源（tripo3d-p2）/贴图生成（4K）/朝武芳乃-私服-v4-4k.glb": 1,
        "千恋万花-鞍马小春/生成源（tripo3d-p2）/智能网格/鞍马小春-带贴图.glb": 1,
        "朝武芳乃-居家服-v4_4K": 1,
        "朝武芳乃-私服-v4-2k": 1,
        "朝武芳乃-私服-v4-4k": 1,
        "朝武芳乃-私服-v4_2K": 1,
        "永不枯萎的世界与终焉之花-莲/生成源（tripo3d-p2）/原始/莲-水手服三角面_带动作.glb": 1,
        "永不枯萎的世界与终焉之花-莲/生成源（tripo3d-p2）/原始/莲-水手服三角面_贴图.glb": 1,
        "独角兽_幸福乐章": 1,
        "百可花-v2-拆件-贴图-动作": 1,
        "碧蓝航线-独角兽/幸福乐章/生成源（tripo3d-h3.1）/高精度/独角兽_幸福乐章.glb": 1,
        "闪耀星骑士-百可花/生成源（tripo3d-p2）/贴图/百可花-v2-拆件-贴图-动作.glb": 1,
        "鞍马小春-带贴图": 1,
    },
    "fix_joints_sym.py": {
        "  （参考 千恋万花-鞍马小春/.work/tripo_redo/build_joints_geom.py）": 1,
    },
    "graft_summary.py": {
        "../../永不枯萎的世界与终焉之花-莲/生成基础建模/莲-50k-最终绑定.glb": 1,
        "ch_lian_deform.json": 1,
    },
    "hy31_bind_lab.py": {
        "战舰少女-独角兽/.work/hy31_trial": 1,
        "战舰少女-独角兽/.work/hy31_trial/lab": 1,
    },
    "inspect_koharu.py": {
        "千恋万花-鞍马小春": 1,
        "鞍马小春_四边面测试.glb": 1,
        "鞍马小春_四边面测试_OBJ.zip": 1,
    },
    "layout_scan.py": {
        "常服-分件图": 1,
    },
    "obj_facing.py": {
        "参考（2026-12-01 丛雨实测指反，已退出判定）": 1,
        "参考（和服前腰蝴蝶结会顶成反号，已退出判定）": 1,
    },
    "outfit_scope.py": {
        "和服": 1,
        "常服": 1,
        "神刀服": 1,
        "私服": 1,
    },
    "run.py": {
        "丛雨": 1,
    },
    "toollint.py": {
        "常服.back=b.png": 2,
    },
    "uv_hot_check.py": {
        "千恋万花-丛雨": 1,
        "千恋万花-蕾娜": 1,
    },
    "vtabs_config_check.py": {
        "千恋万花-丛雨": 1,
        "千恋万花-蕾娜": 3,
        "闪耀星骑士-百可花": 1,
    },
}

# 2026-12-09 冻结登记：并发会话脚本新增字面量（owner: 现场脚本组）。
# 只登记、不代表认可；各自收编时改成从 status 派生，再把这里对应条目删掉。
FROZEN.update({
    "build_head_crop.py": {".work/trials/t3_shells/fanai_私服_weld_packed": 1},
    "build_head_crop_shells.py": {".work/trials/t3_shells/fanai_私服_weld_packed": 1},
    "classify_shots.py": {"朝武芳乃": 1},
    "rebake_probe.py": {"rigcheck-dist/永不枯萎的世界与终焉之花-莲/常服/绑定工作区（tripo-p2.0）/lian_tri_atlas_animated.glb": 1},
    "repack_scale_probe.py": {"千恋万花-鞍马小春": 1, "常服": 1,
                              "永不枯萎的世界与终焉之花-莲": 1, "私服": 1, "莲·常服": 1},
    "uv_diag_viz.py": {"丛雨·刀服": 1, "刀服": 1, "千恋万花-丛雨": 1,
                       "千恋万花-鞍马小春": 1, "常服": 1,
                       "永不枯萎的世界与终焉之花-莲": 1, "私服": 1, "莲·常服": 1},
})

# 2026-12-11：status.json 重跑后名字表多了几件资产（数据变、代码没变），
# 存量字面量被新名字命中。按「按字面量冻结」口径把存量原样记下，不动代码。
FROZEN.update({'body_meter_page.py': {'<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8">\n<meta name="viewport" content="width=device-width,initial-scale=1">\n<title>体量测量 · 上游 vs 交付</title>\n<style>\n:root{--bg:#0f1216;--fg:#e7ecf3;--dim:#8b98a9;--line:#232a33;--card:#161b22;--ok:#4ee3a6;--warn:#ffb95c;--bad:#ff7b72;}\n*{box-sizing:border-box}\nbody{margin:0;background:var(--bg);color:var(--fg);font:15px/1.65 -apple-system,"PingFang SC","Noto Sans SC",system-ui,sans-serif}\n.wrap{max-width:1060px;margin:0 auto;padding:36px 22px 72px}\nh1{font-size:26px;margin:0 0 6px;font-weight:650;letter-spacing:.3px}\nh2{font-size:17px;margin:38px 0 12px;font-weight:600;border-left:3px solid var(--ok);padding-left:10px}\n.sub{color:var(--dim);font-size:13px}\n.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:24px 0 8px}\n.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}\n.kpi .v{font-size:26px;font-weight:650;letter-spacing:.5px}\n.kpi .k{font-size:12.5px;color:var(--dim);margin-top:2px}\n.kpi .n{font-size:12px;color:#6f7b8a;margin-top:6px}\n.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:14px 0}\n.chart{width:100%;height:auto;display:block}\n.gl{stroke:#242c36;stroke-width:1}\n.ax{fill:#74808f;font-size:11px}\n.lg{fill:#b6c1cf;font-size:12px}\n.tag{fill:#9fb0c2;font-size:11px}\n.band{fill:#4ee3a61a;stroke:#4ee3a640;stroke-width:1}\ntable{width:100%;border-collapse:collapse;font-size:13.5px}\nth,td{padding:7px 9px;border-bottom:1px solid var(--line);text-align:left}\nth{color:var(--dim);font-weight:500;font-size:12.5px}\ntd.n{font-variant-numeric:tabular-nums;text-align:right}\ntr.hot td{background:#ff7b721a}\ncode{background:#1d242d;padding:1px 5px;border-radius:4px;font-size:12.5px}\nul{margin:8px 0;padding-left:20px}\nli{margin:5px 0}\n.note{color:var(--dim);font-size:13px}\n.ok{color:var(--ok)} .warn{color:var(--warn)} .bad{color:var(--bad)}\npre{background:#11161c;border:1px solid var(--line);border-radius:8px;padding:12px;overflow:auto;font-size:12.5px;color:#a9b6c6}\n.foot{margin-top:44px;color:#65707e;font-size:12px;border-top:1px solid var(--line);padding-top:14px}\n</style></head><body><div class="wrap">\n<h1>体量测量 · 上游 vs 交付</h1>\n<div class="sub">千恋万花 · 常陆茉子（制服）｜交付件 <code>chain_koharu_pin3_fix_wrist_v3.blend</code>｜\n读数由 <code>_rigcheck/body_meter.py</code> 生成，页面由 <code>body_meter_page.py</code> 渲染，页内数字全部取自 JSON</div>\n\n<div class="kpis">\n': 1, ' 倍。</li>\n<li><b>head 3 片里有 2 片是腕端复制片</b>（到手臂 0.0 mm），先删再重跑 UV 与判决，删完 head 应为 1 片。</li>\n<li><b>下颌被绑到胸骨</b>（breast p95 0.46 / max 0.62，257 个顶点 w&gt;0.1），做下颌张合动作会跟胸走。</li>\n<li>薄片<b>不是这两轮手臂手术带来的</b>：`chain_koharu_auto_split.blend`（切件阶段）里 head 已是 F8508 / 169 个越界顶点，之后四个 blend 完全一致。</li>\n</ul>\n\n<div class="foot">\n复跑：\n<pre>cd /home/user/dev/AI-3d-model-library\nblender -b --factory-startup --python _rigcheck/body_meter.py -- --norm \\\n  --set "tp9=obj:rigcheck-assets/…/生成源（tripo3d-p2）/智能网格/常陆茉子-制服-全身-v9.obj" \\\n  --set "hy1=obj:rigcheck-assets/…/生成源（混元3d-3.1）/原始/常陆茉子-校服-混元v1.obj" \\\n  --set "v2=blend:.work/tripo_h35_miko_2026-12-08/chain_koharu_pin3_fix_wrist_v2.blend" \\\n  --set "deli=blend:.work/tripo_h35_miko_2026-12-08/chain_koharu_pin3_fix_wrist_v3.blend" \\\n  --cmp tp9:deli --cmp hy1:deli --cmp v2:deli --json out.json --md out.md\npython3 _rigcheck/body_meter_page.py --json out.json --out body_meter.html</pre>\n口径：分带 1% 身高；宽/深取 p1–p99 稳健范围；越线阈值 5‰；尺度自检（mm/m 自动识别）；轴归一（最宽水平轴 → x）。\n已知局限：颈点无法纯几何判定（垂发把颈段撑宽，自动颈点会落到下颌），故本页不给颈粗单一数值；\n发际线与三庭五眼依赖特征点/贴图，几何量不出。\n</div>\n</div></body></html>': 1}, 'export_obj_solid.py': {'D:\\GameDev\\assets-3d-model\\千恋万花-丛雨\\生成源（tripo3d-p2）\\智能网格\\丛雨-和服1.obj': 1, 'D:\\GameDev\\assets-3d-model\\千恋万花-丛雨\\.work\\asprobe': 1}, 'salvage_triage.py': {'丛雨': 1, '所长': 1, '独角兽': 1, '百可花': 1, '蕾娜': 1}, 'vrm_patch.py': {'莲-常服': 1}})
