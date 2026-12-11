# AI生成
"""rigcheck_tools.py — run.py 编排工具的集中台账（唯一来源，纯数据，不 import 任何东西）

R15-F1/F8 落地（2026-11-30 架构锐评）：此前 run.py 用字符串字面量散落地引用引擎脚本
（DIGEST 表 7 处 + 十余处内联 `HERE/"x.py"`），脚本名一改就得全局搜替换；「哪个脚本由
哪个子命令驱动」只藏在函数体里，新人读代码要靠全文搜索。这里把 run.py 编排的
**按文件路径驱动的引擎脚本**收进一张表，run.py 与 toollint（规则 7）都读它——
**改脚本名只改这张表**。

（R17-F3 范围澄清）run.py 以 **模块 import** 驱动的工具——status_scan、blender_path、
rigfit、obj_diff、docs_lint、toollint、docdup、docgen、critique_log、flowcheck——**不在本表**：
模块改名会当场 loud ImportError，不靠字符串契约，无需台账。所以「改了模块名」不归这张表管。

字段：
  file      文件名（HERE / file 即路径）
  runner    调用方式：
              py          —— 直接 `python <file>`
              blender_file—— `blender -b <blend> --python <file>`（探针读 .blend）
              blender_script —— `blender -b --python <file>`（脚本自己 import 资产，如 glb_probe 读 GLB）
              module      —— 进程内 `import`
              None        —— run.py 不直接调用（遗留摘要/被别的脚本用）
              （历史上还混着 blender / lib / node / none 等写法，语义由 runner_kind() 归一：
               九个写法 → 七个 kind；消费方不要再自己 in ("blender_file","blender_script")）
  digest    子进程 stdout 摘要回显关键词（run() 用）；None=全打印
  entry     这个脚本怎么从 run.py 进来，只有三种合法值（词表唯一实现 subcommands.py，
            校验走 subcommands.check()）：
               "gate" —— 有专用子命令（首选：写清是哪条）
               "raw"  —— 没有专用子命令，但 `run.py raw <台账键>` 能直跑
                         （runner 是 python / blender_file / blender_script 时恒成立）
               None   —— run.py 不直接调（lib / module / node / none，或纯数据基准）
            2026-12-11 之前允许写 "main"/"-"/"none" 这类假值，36 条全错：下游
            （code_index / script_inventory / refgraph）读到一个「看起来有入口、实际
            没有」的子命令名。假值现在由 subcommands.check() 直接判红。
  purpose   一句话职责（人读）

toollint 规则 6 会校验三方一致：文件在盘上存在 / entry 是真实子命令 / 盘上脚本要么在本表、
要么被别的 `_rigcheck/*.py` 引用（否则报「孤儿候选」）。
"""
from __future__ import annotations

# ── runner 词表（唯一出处）────────────────────────────────────────────────────
# 历史上同一个意思写成了九种：py / python / blender_file / blender_script / blender /
# module / lib / node / none（还有真 None）。两份消费者各自写 if 判断，于是
#   · toollint 的 BLENDER_RUNNERS 只认 blender_file/blender_script → 5 个 runner="blender"
#     的件（body_meter / head_split / cut_head …）从来没被 bpy 一致性检查过；
#   · run.py raw 同样不认 "blender"，`run.py raw body_meter` 直接报「不支持」。
# 这里给一份别名表，消费者一律走 runner_kind()，数据一个都不改（改数据要 365 处，改读法一处）。
KINDS = ("python", "blender_file", "blender_script", "module", "lib", "node", "none")

ALIASES = {
    "py": "python",
    "python": "python",
    "blender": "blender_script",       # 未注明要不要传 .blend 的旧写法，按"脚本自己 import 资产"解释
    "blender_file": "blender_file",
    "blender_script": "blender_script",
    # 两趟工具（blender 跑数 + `python3 --draw` 出页）：dispatch 先走 blender 那趟。
    # 2026-12-11 之前没有这条别名，runner_kind 直接 ValueError，toollint.run() 整条崩。
    "blender+python": "blender_script",
    # 纯数据基准（`fixtures/pose/golden_lian.json` 这类）：没有 runner 可跑，只有 digest 供回显。
    # 归一为 none = 「run.py 不直接调用」。2026-12-11：这条缺失时 check_blender_dep 抛 ValueError，
    # toollint.run() 在最后一条规则上整条崩（退出码是 traceback，不是判词）。
    "data": "none",
    "module": "module",
    "lib": "lib",
    "node": "node",
    "none": "none",
    "": "none",
}

BLENDER_KINDS = ("blender_file", "blender_script")


def runner_kind(meta):
    """台账条目 → KINDS 里的一个。未知值直接报错，不静默当归类（旧代码默认当"不是 blender"）。"""
    raw = (meta or {}).get("runner")
    if raw is None:
        return "none"
    key = str(raw).strip().lower()
    if key not in ALIASES:
        raise ValueError("未知 runner %r（合法：%s）" % (raw, ", ".join(KINDS)))
    return ALIASES[key]


def is_blender(meta):
    return runner_kind(meta) in BLENDER_KINDS


TOOLS = {
    "shot_report": {"file": "shot_report.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "渲染帧→报告图：自动裁主体、metrics 角标、缺陷热区投影点、部位框标注"},
    "skeleton_link": {"file": "skeleton_link.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Tripo 扁平骨架缝回语义父骨（10 条边，保世界矩阵），导出 GLB；--groups legs|arms 归因"},
    "batch_link_probe": {"file": "batch_link_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "15 件批量缝合+前后三项读数（转根脚/转腿脚/转脊柱手）对比"},
    "pose_probe": {"file": "pose_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按槽位转一根骨，量骨尾/下游/顶点位移，判 NOT_FOUND/NO_WEIGHT/NO_FOLLOW/ROOT_NO_LEG/PASS"},
    "rename_apply": {"file": "rename_apply.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按槽位表把骨与顶点组改成 vrm1/mmd 命名导出 GLB，用于换名驱动实测"},
    "rig_name_map": {
        "file": "rig_name_map.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "骨名族→VRM1/Unity Humanoid 槽位别名：交付前自检必填槽覆盖，不改骨",
    },
    "bone_trim": {
        "file": "bone_trim.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "收长骨：只缩 shoulder/breast/pelvis 尾端、方向不动；实测 GLB 不存骨长，仅 Blender 内有效",
    },
    "bone_fit": {
        "file": "bone_fit.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "骨架贴合检查：逐骨采样点六向射线判内外 + 最近表面距离 + 骨长；可出骨管叠加图",
    },
    "boundary_step": {
        "file": "boundary_step.py", "runner": "blender_file", "digest": ["PAIRS", "R0_MM", "JACCARD"], "entry": "step",
        "purpose": "块界/件界位移阶跃（只读）：跨件近邻对在 4 个极端姿态下的位移比与绝对 mm，按 rest 间距分桶；body 块间单独统计（docs/1071 廿五轮）",
    },
    "mesh_health": {
        "file": "mesh_health.py", "runner": "blender_script", "digest": ["HEALTH"], "entry": "health",
        "purpose": "入口网格健康检查（只读）：顶点/面/三角比/重复顶点率/连通岛中位，判 HEALTHY-WARN-BAD，只建议 weld 不执行（docs/1071 廿三轮）",
    },
    "bone_map_check": {
        "file": "bone_map_check.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "骨骼映射五层体检：L0 单根树/L1 15 必需骨（直名-推演-副本）/L2 父链与脚链接续/L3 膝踝比例/L4 转 15° 量权重位移（docs/1071）",
    },
    "spike_saliency": {
        "file": "spike_saliency.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "尖刺分类：测地显著度分出「贴真结构」与「孤立三角噪声」，engine 口径摆姿",
    },
    "finger_count": {
        "file": "finger_count.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "数手指：手部测地极大+指管去重，判多指/连蹼（白模阶段最容易漏的一类）",
    },
    "hand_views": {
        "file": "hand_views.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "手部取景+分指构造：PCA法线环拍 8 方位，四通道剪影/线框/测地/分区，出 sheet 与分区计数 JSON（不可达顶点不计入分区）",
    },
    "hand_stub_mound": {
        "file": "hand_stub_mound.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "多指临时处置：把最瘦那根指管按局部轴仿射压成肉垫，自带触边边长比/自交判据与指尖重数",
    },
    "hand_geo_guard": {
        "file": "hand_geo_guard.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "手部改件反向判据：与基线同拓扑比对，触边边长比 p95>1.30 或自交>0 判 FAIL（防把指头「做少」蒙过闸门）",
    },
    "hand_stub_del": {
        "file": "hand_stub_del.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "多指真处置：删掉多余指管全部面 + 洞口环 pointmerge 成一点封洞（改拓扑，产 5 指手）",
    },
    "hand_finger_bones": {
        "file": "hand_finger_bones.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "从测地中轴自动放指骨（每管 3 节，父 DEF-hand），自验骨中点入管与摆骨零串扰",
    },
    "hand_follow": {
        "file": "hand_follow.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "中节跟随率三路对照（只转.03/只转.01/只转.02）+ 抓握口径中节/末端比（ADR 二十.97）",
    },
    "hand_accept": {
        "file": "hand_accept.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "手部验收一条命令：指数量/蹼比/跨链串/指骨覆盖/20°动作档，五判据一表一总判（见 ADR 二十.96）",
    },
    "mesh_si": {
        "file": "mesh_si.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "真三角求交自交探针（BVH）：rest/姿势都能量，并按指对分组带穿深与跨度，补粗检漏读（ADR 二十.105）",
    },
    "hand_web_cut": {
        "file": "hand_web_cut.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "分离蹼实验：删掉顶点跨 ≥2 指链的面，让手指成独立筒，量屈曲 p95/自交（切口开洞，见 ADR 二十.95）",
    },
    "hand_web_blend": {
        "file": "hand_web_blend.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "蹼区权重过渡：指家族内 N 轮 Laplacian 平滑，分类报同指/蹼/掌三类边 p95",
    },
    "hand_joint_ring": {
        "file": "hand_joint_ring.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "指关节插支撑环（跨关节平面边细分，保 deform 层），量屈曲卫生（实验：无效，见 ADR 二十.93）",
    },
    "hand_pose": {
        "file": "hand_pose.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "手骨姿势试跑：三段屈曲/过伸、可选弧长高斯过渡重刷指骨权重，出 p95/自交/管外位移读数并可存盘",
    },
    "weight_cross": {
        "file": "weight_cross.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "指骨串权重探针：几何判据数跨链串点、可选按 frac 搬权重并一环平滑、修后复核（台阶 p95 与姿态差）",
    },
    "bone_views": {
        "file": "bone_views.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "单骨/单链绑定三视图：骨笼（xray 蒙皮+骨轴锥柱）与权重热图×俯/侧/轴向视角，出 sheet",
    },
    "eye_island_probe": {
        "file": "eye_island_probe.py", "runner": "py", "digest": None, "entry": "eyeprobe",
        "purpose": "眼部 UV 岛准入探针：眼睛是独立件/独立岛，还是画在脸贴图的像素（docs/778）",
    },
    "spring_probe": {
        "file": "spring_probe.py", "runner": "py", "digest": None, "entry": "spring",
        "purpose": "VRM SpringBone 探针：解析 humanoid/链节参数/collider；node 无头测垂落/阶跃超调/收敛（docs/1114）",
    },
    "eyediag": {
        "file": "eyediag.py", "runner": "blender_file",
        "digest": ("眼部诊断", "深度 min", "位移", "判读", "JACCARD", "R0_MM"), "entry": "eyediag",
        "purpose": "眼部闭合件诊断：件到头壳的有符号深度(mm)、骨通道实测位移(px)、出标注图（docs/842）",
    },
    "eyediag_cover": {
        "file": "eyediag_cover.py", "runner": "py", "digest": ("覆盖", "用法错误"), "entry": None,
        "purpose": "覆盖量：件按行程露出来后投影框内真有卡的像素占比（PIL 两版差，docs/842）",
    },
    "eyediag_draw": {
        "file": "eyediag_draw.py", "runner": "py", "digest": ("→ 诊断图",), "entry": None,
        "purpose": "eyediag 读数画成带描边/色标/数值的诊断图（PIL，跑在系统 python）",
    },
    # ── 对照出图（人工复核用，不参与交付判词）───────────────────────────────
    "shots_compare": {
        "file": "shots_compare.py", "runner": "blender_file",
        "digest": ("红线", "PREVIEW", "METRICS", "MUTED", "CAM", "DIST", "PREVIEW_SKIP"), "entry": None,
        "purpose": "同机位静息/现状/预期三态对照图：逐边拉伸差染红橙（gate 9mm，>2x 记尖峰），预期态用带状加环线代理",
    },
    "stereo_pair": {
        "file": "stereo_pair.py", "runner": "py", "digest": ("STEREO",), "entry": None,
        "purpose": "L/R 视差对转三种观看形态：并排/红青/抖动 GIF（单图看不出远近时用）",
    },
    "shots_compare_sheet": {
        "file": "shots_compare_sheet.py", "runner": "py",
        "digest": ("SHEET",), "entry": None,
        "purpose": "把 shots_compare 的三态图拼成带判词的对照表（PIL；判词读 metrics.json，不重算）",
    },
    # ── 出库闸门 / 探针（deliver / gate / audit / where 驱动）─────────────────
    "hooks_guard": {
        "file": "hooks_guard.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "六仓 pre-commit 生效体检：版本化 hook 存在/执行位/hooksPath/实际来源四读数，"
                   "跑 run.py hooks 查，--fix 设 core.hooksPath（进库 ≠ 生效）"},
    "assets_purity_gate": {
        "file": "assets_purity_gate.py", "runner": "py", "digest": None, "entry": "gate",
        "purpose": "资源区纯度闸：.blend / 带 skin 的 glb 一律不得落 rigcheck-assets（生成源目录例外），"
                   "目录名黑名单拦不住的复发路径由内容判"},
    "uv_from_2kpbr": {
        "file": "uv_from_2kpbr.py", "runner": "blender_file", "digest": ("RESULT ", "Traceback"),
        "entry": "raw", "purpose": "把资源区 2Kpbr 原件的 UV 与单材质搬上已绑定件（按面内三点位置匹配，"
                                 "不改骨架/权重；103 材质 → 1 材质）",
    },
    "glb_gate": {
        "file": "glb_gate.py", "runner": "py", "digest": None, "entry": "gate",
        "purpose": "GLB 结构闸门（纯 Python 直读，含主骨承载硬判）",
    },
    "check_bind": {
        "file": "check_bind.py", "runner": "blender_file", "digest": None, "entry": "deliver",
        "purpose": "绑定体检：顶点组/权重覆盖/修改器（deliver 第 2 步）",
    },
    "probe_deform": {
        "file": "probe_deform.py", "runner": "blender_file", "digest": ("ASSET ", "FAILED_POSES", "VERDICT_BLOCKED", "max=", "report →", "NAMED_POSE_UNMATCHED"),
        "entry": "deliver", "purpose": "单骨/复合姿态形变探针（deliver 第 3 步）",
    },
    "glb_probe": {
        "file": "glb_probe.py", "runner": "blender_script", "digest": None, "entry": "deliver",
        "purpose": "GLB 侧权威探针：deliver 链 deform/anim 环最终读数源（AGENTS 硬规矩「只认 GLB」）",
    },
    "glb_export": {
        "file": "glb_export.py", "runner": "blender_file", "digest": ("PACK|", "EXPORT|", "DONE|"),
        "entry": "glb_export",
        "purpose": "blend→glb 轻导出（12-04 新政策）：云端拿到 blend 后重建 glb 跑探针，不重跑 deliver、不洗 known_limits",
    },
    "anim_probe": {
        "file": "anim_probe.py", "runner": "blender_file", "digest": ("ASSET ", "  ACTION ", "report →"),
        "entry": "deliver", "purpose": "自带动作逐帧形变探针（deliver 第 4 步）",
    },
    "glb_to_obj": {
        "file": "glb_to_obj.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "交付 GLB → 开发 OBJ（保留 UV）补缺 OBJ 的三问件；人工 blender -P 调用，非 run.py 子命令（docs/750）",
    },
    "pack_textures": {
        "file": "pack_textures.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "贴图打包（R45）：把能解析的贴图 pack 进绑定工程 blend 并原路径重存，"
                   "dist 自包含、clone 即能渲；--dry-run 报表 / --apply 打包+回读校验（docs/016）",
    },
    "texture_transfer": {
        "file": "texture_transfer.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "跨拓扑贴图迁移（R46）：24 旋转群×镜像对齐 → Cycles 射线烘焙 → 最近表面投影补洞 → "
                   "两路一致性合成；--save-blend 接 pack（docs/016）",
    },
    "manifest": {
        "file": "manifest.py", "runner": "py", "digest": None, "entry": "deliver",
        "purpose": "闸门/探针读数 → asset.json 固化（known_limits/refs 坑见 AGENTS 出库节）",
    },
    "weight_audit": {
        "file": "weight_audit.py", "runner": "blender_file", "digest": ("MESH ", "influences_per_vertex", "单骨100%", "world_bbox"),
        "entry": "audit", "purpose": "权重分布体检：硬分段还是平滑",
    },
    "misbind_audit": {
        "file": "misbind_audit.py", "runner": "blender_file", "digest": ("MISBOUND", "max_dist"),
        "entry": "audit", "purpose": "错绑体检：顶点离主导骨超阈",
    },
    "hair_follow_sweep": {
        "file": "hair_follow_sweep.py", "runner": "blender_file", "digest": None,
        "entry": None,
        "purpose": "头发跟头条件穷举：7 变体 × 7 姿势，LBS 读数 follow/lag50/str/seam（docs/1113）",
    },
    "hair_lock": {
        "file": "hair_lock.py", "runner": "blender_file", "digest": ("束：", "HEAD 兜底", "SEAT", "SEAT_SKIP", "SAVED"),
        "entry": None,
        "purpose": "按束建发骨链：连通块分束(前垂发/后马尾) + 脊线弧长参数分权重，替代按 z 平面横切（505 边 → 10 边）",
    },
    "hair_pen_shot": {
        "file": "hair_pen_shot.py", "runner": "blender_file",
        "digest": ("PENSHOT", "PENSHOT_FAIL", "SHOT", "SHEET_RC"),
        "entry": None,
        "purpose": "穿插取证图：穿透顶点放红球（越大越深）+ 最深点标尺，实体图与标记图两遍渲染后 X 光叠加；拼表交 make_pen_sheet.py（系统 python3，Blender 无 PIL）",
    },
    "hair_cross": {
        "file": "hair_cross.py", "runner": "blender_file", "digest": ("CROSS", "CROSS_POSE", "CROSS_BANDS", "CROSS_FAIL"),
        "entry": None,
        "purpose": "发束穿插测量：内外测试（+X 射线奇偶）判 A 组顶点是否落进 B 组壳内，贴面单列；--pose 走 evaluated mesh 量摆姿后",
    },
    "spring_penetrate": {
        "file": "spring_node/penetrate.mjs", "runner": "node", "digest": ("MESH", "REST", "HEAD", "FATAL"),
        "entry": None,
        "purpose": "网格级穿插：蒙皮后头发顶点 vs 躯干壳（射线奇偶），含弹簧模拟；collider 只推骨，这一层才能证明顶点脱出",
    },
    "hair_spring": {
        "file": "hair_spring.py", "runner": "blender_file", "digest": ("HUMANOID", "HUMANOID_MISSING", "COLLIDERS", "SKIRT_COLLIDERS", "SPRINGS", "ARGS", "EXPORT", "NECK_ADDED", "SKIRT_CHAINS"),
        "entry": None,
        "purpose": "发骨链接 VRM SpringBone 并导出 .vrm（joint.node.bone_name 才是导出读的字段；非人形骨架要放行）",
    },
    "weight_inventory": {
        "file": "weight_inventory.py", "runner": "blender_file", "digest": None,
        "entry": None,
        "purpose": "任意骨架命名的配骨盘点：每件有权率/权重和/影响骨数/主导骨分布/总权重 top 骨，不认骨名（docs/1108）",
    },
    "leak_preview": {
        "file": "leak_preview.py", "runner": "blender_file", "digest": ("LEAK tol=", "PREVIEW", "ISLANDS", "ONLY", "SAVED"),
        "entry": None,
        "purpose": "修权重前的可视化预览：红=将被收走的越区顶点，绿=收回最近躯干/颈骨后（只读不写盘，docs/1106）",
    },
    "shell_method_assign": {
        "file": "shell_method_assign.py", "runner": "py", "digest": ("MERGE", "REPACK_UV"),
        "entry": None,
        "purpose": "壳级配法判定树 v2：MERGE/REPACK_UV/FLAT/GROUP，阈值可调，不按绝对开边判修（docs/1120）",
    },
    "fix_tiny_islands": {
        "file": "fix_tiny_islands.py", "runner": "blender_file", "digest": ("FIX", "__FIX_RC__"),
        "entry": None,
        "purpose": "一次性修复：单面碎屑岛 + 零面积面（FACES 删除、不并点、不并距离），另存不覆盖源件（docs/1137）",
    },
    "asset_contract": {
        "file": "asset_contract.py", "runner": "blender_file", "digest": ("CONTRACT", "FAIL"),
        "entry": None,
        "purpose": "资产卫生契约五项：变换/枢轴/零面积面/缺材质/微小孤岛，一次全出（docs/1137）",
    },
    "part_gap": {
        "file": "part_gap.py", "runner": "blender_file", "digest": ("PART_GAP", "FAIL"),
        "entry": None,
        "purpose": "件间最小距离闸：抓剪影层看不见的悬浮/脱离，阈值可按件名前缀分类（docs/1121 C7）",
    },
    "response_probe": {
        "file": "response_probe.py", "runner": "blender_file",
        "digest": ("RESPONSE", "OWNER_OFF", "CLASS_HINT"),
        "entry": "response", "purpose": "件×骨召回体检：转这根骨，这件动没动（docs/1067 §六点十二）",
    },
    "deform_controls_sweep": {
        "file": "deform_controls_sweep.py", "runner": "blender_file",
        "digest": ("CONTROLS_SWEEP", " via "),
        "entry": "controls", "purpose": "控制骨口径形变复测：摆 DEF-x → x_fk 跑整轮姿态（docs/763）",
    },
    "anim_playback": {
        "file": "anim_playback.py", "runner": "blender_file",
        "digest": ("ARM ", "CLIP ", "AFTER ", "FIX "),
        "entry": "playback", "purpose": "动作播后体检：腿/臂/脚摆 + IK_FK/slot 修复（docs/764）",
    },
    "normals_audit": {
        "file": "normals_audit.py", "runner": "blender_file",
        "digest": ("PIECE ", "NORMALS ", "FIXED ", "WROTE "), "entry": "normals",
        "purpose": "布片朝向体检：整片翻面 / 片内局部翻面 / 重复面（docs/780）",
    },
    "bone_cover": {
        "file": "bone_cover.py", "runner": "blender_file", "digest": ("COVER ",),
        "doc": "docs/782", "what": "骨周围有没有皮：方位分桶覆盖率（单层壳也能判）",
    },
    # ---- 001 手册在用的错绑定位/改权重五件（2026-12-06 从「存量未收编」转正）----
    "bone_extent": {
        "file": "bone_extent.py", "runner": "blender_file", "digest": ("MESH ", "far>"),
        "doc": "001", "what": "每根骨实际占了哪块空间（顶点数 / 离骨轴距离 / 包围盒），改判权重前先看它",
    },
    "binding_sanity": {
        "file": "binding_sanity.py", "runner": "blender_file", "digest": ("主导骨 == 最近骨: ", "BONES (head"),
        "doc": "001", "what": "权重到底是不是「就近分骨」：主导骨 vs 空间最近骨对照表",
    },
    "component_audit": {
        "file": "component_audit.py", "runner": "blender_file", "digest": ("坏点骨", "块内骨"),
        "doc": "001", "what": "连通块拆分：错绑的点是成片的还是散点",
    },
    "geodesic_bind": {
        "file": "geodesic_bind.py", "runner": "blender_file", "digest": ("islands=", "孤岛 n="),
        "doc": "001", "what": "测地线分骨：沿表面距离重分骨 + 孤岛归属 + 接缝平滑（改权重，试验中）",
    },
    "fix_weights": {
        "file": "fix_weights.py", "runner": "blender_file", "digest": ("PAIRS ", "CONFLICT_EDGES"),
        "doc": "001", "what": "定点修硬分段绑定的交界权重（过渡带，--pairs/--alpha）",
    },
    "smoke_start": {
        "file": "smoke_start.py", "runner": "python", "digest": ("SMOKESTART", "启动冒烟"),
        "doc": "1203",
        "what": "启动冒烟：每个登记脚本空参跑一次，只判「起不起来」。"
                "testrun 按文件 import 测不到 CLI 启动路径，这条补的是导入期错误"
                "（ModuleNotFoundError / ImportError / SyntaxError）。",
    },
    "testrun": {
        "file": "testrun.py", "runner": "python", "digest": ("TESTRUN ", "PASS_INLINE", "NOTEST "),
        "doc": "1203",
        "what": "全仓测试统一入口：unittest / pytest 裸 assert / 无守卫脚本式三种跑法；"
                "--fast 跳慢测、--known-fails 只红新增",
    },
    "tex_probe": {
        "file": "tex_probe.py",
        "runner": "blender_file",
        "digest": ("TEX ", "TEX_SUMMARY"),
        "doc": "808",
        "what": "blend 里的贴图还在不在（packed 或 size>0）；重导 GLB 前的门禁",
        "entry": "texprobe",
    },
    "tex_link": {
        "file": "tex_link.py",
        "runner": "blender_file",
        "digest": ("TEXLINK ", "save →"),
        "doc": "809",
        "what": "按 tripo「贴图生成*」包给材质补 PBR 四通道并打包（默认另存）",
        "entry": "texlink",
    },
    "part_peek": {
        "file": "part_peek.py", "runner": "python", "digest": ("可疑件", "v="),
        "doc": "docs/751", "what": "OBJ/GLB 逐件结构：件数/材质/岛/UV（技能包 s3 检查在直调）",
    },
    "weight_spatial": {
        "file": "weight_spatial.py", "runner": "blender_file", "digest": ("SPATIAL", "grad "),
        "entry": None,
        "purpose": "整件按空间半径平滑指定骨权重（治 top-4 截断台阶）；cloth_top 用 40mm×3",
    },
    "mesh_sweep": {
        "file": "mesh_sweep.py", "runner": "blender_file", "digest": ("SWEEP cells", "seconds="),
        "entry": None,
        "purpose": "全骨×角度×件大扫描：1080 格分布特征（p99.9/尖刺/位移）+ 自动疑点清单",
    },
    "mesh_stats": {
        "file": "mesh_stats.py", "runner": "blender_file", "digest": ("STAT DEF", "p99="),
        "entry": None,
        "purpose": "网格级大统计：探针姿态下逐边拉伸/权重跳变分布（p50–p99.9、>2x 占比、>10mm 尖刺）",
    },
    "tear_pred": {
        "file": "tear_pred.py", "runner": "blender_file", "digest": ("TEAR verdict", "worst="),
        "entry": None,
        "purpose": "撕裂预判：探针骨逐边拉伸 + 权重跳变 + 近重合缝，动画前给 TEAR_RISK/CLEAN",
    },
    "skirt_waist_profile": {
        "file": "skirt_waist_profile.py", "runner": "blender",
        "digest": ("腰", "分界", "WAIST_PROFILE", "WAIST_CREASE", "WAIST_FLIP", "WAIST_ROW"),
        "purpose": "上装/裙分界的结构信号剖面（半径拐点 / 折痕峰 / UV 缝占比 / 主导骨换手），判「裙从哪开始」有没有网格依据；--draw 用系统 python3 出图（ADR 二十.193）",
    },
    "skirt_shape_probe": {
        "file": "skirt_shape_probe.py", "runner": "blender",
        "digest": ("裙", "改模型", "SHAPE_SAVED"),
        "purpose": "试「改模型要多少」：FLARE/LEN/FLARE_MM+MODE(taper|uniform|top) 直接改裙面几何，改完必须重跑 skirt_rig（ADR 二十.197）",
    },
    "skirt_follow_measure": {
        "file": "skirt_follow_measure.py", "runner": "blender",
        "digest": ("裙", "follow", "FOLLOW_READ", "POKE_DBG"),
        "purpose": "一个 blend 一个角度量三件事：位移 / 边长伸长 / 髋部穿模方位格数（半径对比，不做内外判定）；用来扫 follow（ADR 二十.194）",
    },
    "skirt_spring_probe": {
        "file": "skirt_spring_probe.py", "runner": "blender",
        "digest": ("裙", "弹簧", "SKIRT_READ", "POKE_AT_HOLD", "SKIRT_PART", "SKIRT_SHOTS", "SKIRT_SPRING", "SKIRT_SPRING_FAIL", "SKIRT_TIPS"),
        "purpose": "裙骨接 VRM SpringBone 后的动态读数（下垂/峰值滞后/顶点位移）与三条轨取证图；PART= 可加外裙所在的上衣件（ADR 二十.190–191）",
    },
    "skirt_verdict": {
        "file": "skirt_verdict.py", "runner": "blender+python",
        "digest": ("裙", "判词", "VERDICT", "VERDICT_TURN", "VERDICT_PAGE"),
        "purpose": "一页判词：静止违背热图 / 拖僵撕穿四个失效签名 / 极限角度表 / 重影叠图；先 blender 跑数再 `python3 --draw` 出页（ADR 二十.208）",
    },
    "pose_canonical": {
        "file": "pose_canonical.py", "runner": "blender_script",
        "digest": ("动作库", "POSE_CANONICAL", "canonical"),
        "purpose": "通用动作库：按解剖语义（髋屈/髋外展/屈膝）摆姿，轴由 facing 正面向量生成，摆完断言方向不变量（膝朝前/踝朝后）并记 pose_hash；不成立即 refuse（ADR 二十.214）",
    },
    "axis_guard": {
        "file": "axis_guard.py", "runner": "blender+python", "digest": ("轴", "AXIS", "跨度"),
        "entry": "raw",
        "purpose": "轴只有一个来源（facing）：左右轴由正面向量生成，断言 T-pose 左右跨度 > 前后×1.3；用错轴必红（2026-12-11 审计脚本 abs(co.x) 把手臂判成不存在）",
    },
    "test_axis_guard": {
        "file": "tests/test_axis_guard.py", "runner": "py", "digest": ("轴", "回归"),
        "entry": "raw",
        "purpose": "轴回归：四向/斜向轴定义 + 合成点云错轴必红 + 真件手臂区 1641 顶点在肩高、排除 glTF_not_exported 的 r=1.0 球",
    },
    "coverage_lian": {
        "file": "coverage_lian.py", "runner": "py", "digest": ("覆盖", "COVERAGE", "GAP"),
        "entry": "coverage-lian",
        "purpose": "交付声明→判据→状态覆盖表：实测/构建记录/无判据 三分，GAP 与 KNOWN 显式列出，防「闸 PASS 就全绿」的错觉",
    },
    "hair_wind_test": {
        "file": "hair_wind_test.py", "runner": "py", "digest": ("风", "HAIRWIND", "gust"),
        # entry 合法值只有「专用子命令名 / raw / None」。它有自己的 argparse（必填 blend），
        # run.py 不调它 —— 是 raw，不是 "main"（subcommands.check 明确把 "main" 判非法）。
        "entry": "raw",
        "purpose": "头发风测试：重力方向扫 40°（VRM 弹簧唯一力入口）跑物理，按「束」给 sag/gust 读数——均值会掩盖单片 50mm 离群",
    },
    "mesh_hygiene": {
        "file": "mesh_hygiene.py", "runner": "py", "digest": ("法线", "HYGIENE", "朝内"),
        "entry": "raw",
        "purpose": "发件法线卫生：量「整片翻面/壳内打架」的面积占比并一键修；33.7% 朝内就是渲染里那片方块暗斑",
    },
    "hair_weight_field": {
        "file": "hair_weight_field.py", "runner": "py", "digest": ("权重场", "WEGFIELD", "连续"),
        "entry": "raw",
        "purpose": "发件权重改按 z 连续过渡（hairF/B_01..03 + Head 锚）：0/1 硬权重会让相邻卡撕开 30mm 的缝",
    },
    "hair_seam": {
        "file": "hair_seam.py", "runner": "py", "digest": ("张缝", "pairs", "SEAM"),
        "entry": "raw",
        "purpose": "量「邻壳张缝」：bind 时相邻 ≤2.5mm 的不同壳顶点对，开弹簧后张开多少（交付件 p99 30mm / 权重场 0.05mm）",
    },
    "seam_budget": {
        "file": "seam_budget.py", "runner": "py", "digest": ("缝预算", "SEAMBUDGET", "budget"),
        "entry": "main",
        "purpose": "静态算邻壳张缝：|Σ Δw_b·dv_b|，不摆姿势不跑碰撞；给出哪根骨超预算、超多少（交付 1575 对 / 权重场 4 对）",
    },
    "postbuild_gate": {
        "file": "postbuild_gate.py", "runner": "py", "digest": ("重建", "POSTBUILD"),
        "entry": "raw",
        "purpose": "重建后一步闸：方向不变量+物理静止+golden 对账，11s 出 POSTBUILD PASS/FAIL；rc 0/1/2 可直接 && 挂重建命令后",
    },
    "test_pose_negative": {
        "file": "tests/test_pose_negative.py", "runner": "py",
        "digest": ("动作库", "负向用例", "WRONGAXIS ", "MUTATED "),
        "entry": "raw",
        "purpose": "判据必须会红：轴错(绕世界X)/碰撞体过粗(头球0.12)/基准漂移(×1.5) 三个已知坏件，检查必须 FAIL",
    },
    "pose_golden": {
        "file": "fixtures/pose/golden_lian.json", "runner": "data", "digest": ("动作库", "基准"),
        "entry": None,
        "purpose": "莲的方向读数基准（髋屈30/45、屈膝90 + 裙发静止垂落）；读数漂移超容差即 FAIL，替代口头记忆",
    },
    "test_pose_canonical": {
        "file": "tests/test_pose_canonical.py", "runner": "py", "digest": ("动作库", "回归"),
        "entry": "raw",
        "purpose": "动作库方向不变量回归：前抬必须为正且 45°>30°、后踢必须为负、屈膝必须踝朝后（防绕错轴）",
    },
    "skirt_metrics": {
        "file": "skirt_metrics.py", "runner": "lib",
        "digest": ("裙", "度量"),
        "purpose": "裙绑定共用度量（骨局部系穿透 / 边长伸长 / 位移），被 clearance_probe 与 verdict 共用，避免两套实现漂移",
    },
    "skirt_clearance_probe": {
        "file": "skirt_clearance_probe.py", "runner": "blender",
        "digest": ("裙", "穿透", "CLEAR", "CLEAR_LEG", "CLEAR_TOP"),
        "purpose": "在**大腿骨局部系**里量裙面陷进腿肉的深度（随腿动，不受世界 z 变化干扰）；旧 POKE 的 z 带×方位格口径会被 collider 推裙「骗过」（ADR 二十.198）",
    },
    "skirt_pose_shot": {
        "file": "skirt_pose_shot.py", "runner": "blender",
        "digest": ("裙", "取证图", "SHOT_DONE"),
        "purpose": "固定抬腿角 + 弹簧跑到稳态后出 正面/侧面/斜前 三视图，判「露腿」是下摆露还是腰线内穿（ADR 二十.198）",
    },
    "skirt_cloth_ref": {
        "file": "skirt_cloth_ref.py", "runner": "blender",
        "digest": ("裙", "布料", "CLOTH_READ", "CLOTH_REF", "CLOTH_VIS"),
        "purpose": "裙摆布料参考轨（焊连续皮 + 腰口 pin + 腿碰撞）；莲这件实测锥面塌成筒，只作诊断用（ADR 二十.192）",
    },
    "skirt_schematic": {
        "file": "skirt_schematic.py", "runner": "blender+python", "digest": ("裙", "示意", "SKIRT_SCHEMA", "SKIRT_SCHEMA_DUMP"),
        "purpose": "裙骨三视图（正视/侧视/俯视）：环向几条链、每条几节、各节点半径，并叠裙件顶点投影，判骨在不在裙面里（ADR 二十.189）",
    },
    "skirt_rig": {
        "file": "skirt_rig.py", "runner": "blender_file", "digest": ("SKIRT chains", "bones="),
        "entry": None,
        "purpose": "长裙裙骨环 8 链×3 节 + 腰口锁根骨 + 扇区权重（无碰撞/无解算，ADR-009 L0）",
    },
    "glb_unpack": {
        "file": "glb_unpack.py", "runner": "blender_file", "digest": ("UNPACK OK", "bytes="),
        "entry": "unpack",
        "purpose": "meshopt/draco 压缩 glb → 纯字节 glb（下游渲染器兼容；Blender 内置解码器，零新依赖）",
    },
    "gap_offset": {
        "file": "gap_offset.py", "runner": "blender_file", "digest": ("GAP ", "moved="),
        "entry": None,
        "purpose": "单层壳安全间隙：布件径向外推 3mm、腿内缩 1.5mm（不引入碰撞/解算）",
    },
    "geo_rig": {
        "file": "geo_rig.py", "runner": "blender_file", "digest": ("GEO_RIG", "→"),
        "entry": None,
        "purpose": "确定性比例骨架：包围盒 + 宽度带 → DEF-* 关节，无 joints.json/ARP/Tripo 依赖（ADR-009 L0）",
    },
    "rig_from_joints": {
        "file": "rig_from_joints.py", "runner": "blender_file", "digest": ("RIGU",),
        "entry": None,
        "purpose": "按外部关节坐标（参照件/扫描件）建 DEF-* 骨架并挂网格，不猜比例",
    },
    "part_split": {
        "file": "part_split.py", "runner": "blender_file", "digest": ("SPLIT parts", "→"),
        "doc": "docs/1003", "what": "按连通壳拆部件件（保权重/UV/材质/父子）+ 长壳刚性回头（长壳绑骨前置）",
    },
    "weight_rebind": {
        "file": "weight_rebind.py", "runner": "blender_file",
        "digest": ("白名单重绑", "→", "BREADTH", "AUTOBREADTH", "SNAP", "PROBE"),
        "doc": "docs/1003", "what": "件级骨白名单重绑（逐点按主导骨定侧）+ 归一 + 平滑；报告越区权重",
    },
    "bind_flow": {
        "file": "bind_flow.py", "runner": "blender_file", "digest": ("FLOW ", "FLOW verdict"),
        "doc": "docs/1003", "what": "一条命令跑完整条绑定链（拆件→按件 reheat→判词），产物带 sha256 清单；输入已拆过则拒跑",
    },
    "bind_audit": {
        "file": "bind_audit.py", "runner": "blender_file", "digest": ("AUDIT ", "VERDICT "),
        "doc": "docs/1003", "what": "一条命令跑完绑定体检（权重和/串扰/拉伸/头发/归类余量）+ 判词，--shots 只给越线姿态出热力图",
    },
    "pose_shot": {
        "file": "pose_shot.py", "runner": "blender_file", "digest": ("SHEET", "→", "STAMP_ERROR"),
        "doc": "docs/1003", "what": "任意骨姿态→正交多视图→一张拼图（行=视角列=状态，首列 rest；无 action 的姿态也看得到）",
    },
    "head_follow": {
        "file": "head_follow.py", "runner": "blender_file", "digest": ("BEFORE", "⇒"),
        "doc": "docs/1003", "what": "头到底跟不跟颈：读生成器开关 torso[head_follow] 并实测三向判据（颈吃旋转=NECK_EATEN）",
    },
    "obj_peek": {
        "file": "obj_peek.py", "runner": "python", "digest": ("OBJ", "焊"),
        "doc": "docs/714", "what": "OBJ 焊接三数：顶点/边/碎块（技能包 s3 检查在直调）",
    },
    "glb_uv_peek": {
        "file": "glb_uv_peek.py", "runner": "python", "digest": ("UV", "岛"),
        "doc": "docs/751", "what": "GLB UV 岛/重叠/缩放（技能包在直调）",
    },
    "uv_peek": {
        "file": "uv_peek.py", "runner": "python", "digest": ("UV", "岛"),
        "doc": "docs/727", "what": "UV 岛统计：岛数/面积占比/密度（技能包在直调）",
    },
    "uv_regen": {
        "file": "uv_regen.py", "runner": "python", "digest": ("UV", "重出", "UVREGEN"),
        "purpose": "一条命令重出 UV：清点孤立点/退化面 → optcuts|xatlas|smart → pack → 当场出读数；--protect \"y0:y1[:front]\" 写 OptCuts 的 _weights sidecar（-s 权重上限）做缝规避带（ADR 二十.109/118）",
    },
    "uv_chart_shape": {
        "file": "uv_chart_shape.py", "runner": "python", "digest": ("UV", "形状", "UVSHAPE"),
        "purpose": "量岛的胖瘦：紧凑度 4πA/P²、包围盒填充率、PCA 细长比、图集利用率——片少不等于好打包",
    },
    "uv_seam_metrics": {
        "file": "uv_seam_metrics.py", "runner": "python", "digest": ("UV", "缝", "UVSEAM", "PNG"),
        "purpose": "缝/UV 质量读数：岛数（走 uv_peek 唯一口径）、面积畸变分位、缝长密度、缝压折边比例、可见缝（正交 z-buffer，只算两侧都露的）；--xatlas 可现场对照一轮（ADR 二十.107/114）",
    },
    "uv_swap": {
        "file": "uv_swap.py", "runner": "python", "digest": ("UV", "装回"),
        "purpose": "把重出的 UV 装回原 .blend（只改 UV 层，权重/形态键零改动），并按面把旧贴图重采样到新 UV；--verify 装完复核岛数缝长（ADR 二十.113，茉子八件全 0 失配）",
    },
    "seam_zones": {
        "file": "seam_zones.py", "runner": "python", "digest": ("UV", "分区", "SEAMZONES"),
        "purpose": "把缝按分区记账并出图（含浓缩比＝可见缝占比÷可见面积占比）：head 档走器官语义（眼/眉/鼻/嘴/发际/耳侧，测地最近锚点，锚点按人像比例估）；limb 档走长轴三段×前后六带；body 档走领口/胸/腹/髋摆/下缘五段×前后；回答「这条缝糊在哪儿」（ADR 二十.118）",
    },
    "uv_shot": {
        "file": "uv_shot.py", "runner": "python", "digest": ("UV", "出图", "UVSHOT"),
        "purpose": "UV 变体出图（可复现）：checker = 把 UV 当棋盘渲染读「有没有切缝线/方格被拉歪」（Blender 正交，--view front|side|back），heat = 逐面面积畸变热图（口径直接调 uv_seam_metrics.measure，--json 存分位）；多 --obj 自动并排成一张对照图（ADR 二十.118）",
    },
    "shell_weld_probe": {
        "file": "shell_weld_probe.py", "runner": "blender", "digest": ("头发", "焊接", "SHELLS", "PAIR", "WELD"),
        "purpose": "判「碎壳是同一张皮被切开、还是本来独立的片」：边界顶点到别的壳的最近距离分位 + 逐阈值实焊后的壳数/边界边数/非流形边；莲发件 98.5% 为 0.0000mm 精确配点（ADR 二十.184）",
    },
    "hair_weld": {
        "file": "hair_weld.py", "runner": "blender", "digest": ("头发", "焊接", "HAIRWELD", "HAIRWELD_SAVED", "HAIRWELD_SHARP", "HAIRWELD_WEIGHTS"),
        "purpose": "把按片切开后复制顶点的发件焊回连续皮（绑骨前第一步）；SHARP_DEG 按二面角补回硬边，否则切口法线并成一体会「化掉」。莲实测 813 壳→1、边界边 7707→221、静止外观不变（ADR 二十.184）",
    },
    "uv_seam_atlas": {
        "file": "uv_seam_atlas.py", "runner": "python", "digest": ("UV", "缝位", "UVSEAM_ATLAS"),
        "purpose": "把「缝切在头发的哪一处」画到 3D 背面：出 UV 空间两图（逐片上色 charts / 缝线 seams，黑=压在折边、红=落在平面），再用 uv_shot.py tex 贴回身上看。发件碎壳露缝的根因判读用它（ADR 二十.183）",
    },
    "uv_tex_check": {
        "file": "uv_tex_check.py", "runner": "python", "digest": ("UV", "保真", "UVTEX"),
        "purpose": "真实贴图搬迁的逐面保真度：同三角在旧 UV 从源图取色、新 UV 从烘后图取色，报 Δ 分位与超阈面占比；恒等对照钉下限（p50≈0.001）。棋盘替身验不出角错配，搬迁一律用它复算（ADR 二十.118 十四）",
    },
    "uv_topology": {
        "file": "uv_topology.py", "runner": "python", "digest": ("UV", "拓扑", "TOPO"),
        "purpose": "拓扑底账：按面连通块分壳，报边界环数/环长/环围面积占壳面积比/非流形边/蝴蝶结顶点，判 OPEN|MIXED|PINHOLE。判开口只用「围面积÷壳面积」，不数边界边（二十.118 曾把 234 条边界边当脖口，翻成「主壳是圆盘」）",
    },
    "uv_verdict": {
        "file": "uv_verdict.py", "runner": "python", "digest": ("UV", "判决", "UVDEC", "UVDENS"),
        "purpose": "UV 缝/畸变轨的共享判决：一条命令出八件一张表（片数/缝与可见缝除√A/p95/p99/逐面纹素密度/翻面），码 SEAM_CLEAN|OK|KNOWN|WARN|FAIL_GEOM|INVALID_SCALE；闸门值一律取 mesh_guard，--base 加回归轨（二十.118 十五）",
    },
    "body_meter": {
        "file": "body_meter.py", "runner": "blender", "digest": ("体量", "METER"),
        "purpose": "体量测量：上游源件与交付分件同尺子量（z 分带稳健宽深、尺度自检 mm/m、最宽水平轴拧到 x、--norm 身高归一），逐带对照出 DIVERGED；另报分件 bbox、跨件权重组、head 壳归属（到其它对象表面 p50 距离）。内核在 body_meter_core.py（纯 numpy，可 CI 单测），页面渲染在 body_meter_page.py",
    },
    "body_meter_page": {
        "file": "body_meter_page.py", "runner": "python", "digest": ("体量", "PAGE"),
        "purpose": "把 body_meter 的 JSON 渲成单文件 HTML（轮廓 SVG + 逐带表 + 壳归属 + 权重域），页内数字全取自 JSON，不许手抄",
    },
    "head_split": {
        "file": "head_split.py", "runner": "blender", "digest": ("头", "HEADSPLIT"),
        "purpose": "头壳分件：按面连通块拆壳，到其它对象表面 p50 < --foreign-mm 的壳判外件（本件 216 面贴在腕端）；主壳再按「沿折角区域生长」--face-split 度从正中最前一片长出前壳（刘海+脸，宽 195.6/深 101.1/z 976.8–1151.6）/后壳（侧发+后发+下颌）；--face-patch 扫参看面积平台定阈值；贴图冷暖/亮度分类均已证伪（发丝高光是暖色，与皮肤同侧），仅保留 --tex 作反例。可 --render 出材质色正/侧视图、--report 出 JSON",
    },
    "bleed_diag": {
        "file": "bleed_diag.py", "runner": "python", "digest": ("UV", "串色", "BLEED"),
        "purpose": "串色类型诊断：岛内像素按离岛边像素距分层（0-2/2-4/4-8/8-16/16-32/32+），与岛核中位色比欧氏距（DEV=60）算脏占比；判码 EDGE_BLEED(padding 可修)|GHOST(内层被邻岛盖写，回生成端)|CLEAN|NOT_APPLICABLE(内层>30% 脏=岛内不止一色，判据不适用)。原在绑定区 uvfix，算法与常量未改，手撸 argv 换 argparse、写死岛 164 改 --island、判读规则落成码。局限：1024 栅格像素距，换 4096 图集阈值要÷4；一次只诊断一个岛",
    },
    "salvage_triage": {
        "file": "salvage_triage.py", "runner": "python", "digest": ("清点", "TRIAGE"),
        "purpose": "绑定区/归档区脚本清点：按可判事实分成已上图(PROMOTED)/一次性(ONESHOT)/待抽(CANDIDATE)三档——出证用 argparse、写死资产名、写死绝对路径、写盘调用、短探针、能力词撞共享台账；撞到 ≥2 个共享工具且无写死资产路径即判已上图。桩在 test_salvage_triage.py（4 桩）",
    },
    "cut_head": {
        "file": "cut_head.py", "runner": "blender", "digest": ("头", "CUTHEAD"),
        "purpose": "本地头身分离：包围盒最长轴判 up，按 --cut 高度分数 bisect，切面 holes_fill 封口，导出 Y-up 的 head_part.obj / body_part.obj + cut_stats.json（壳数/面积/点数）。原在绑定区 uv_conncomp_20261202，随清理迁入，算法未改只换 argparse。用途上限：切几何不改比例，头件单独重生成前先跑 head_ratio",
    },
    "uv_overlap": {
        "file": "uv_overlap.py", "runner": "python", "digest": ("UV", "重叠", "UVOVL"),
        "purpose": "GLB 的 UV 壳重叠读数（uv_verdict 缺的那一条）：逐 primitive 取 TEXCOORD_0，同材质内才判重叠，网格桶 + AABB 预筛 + SAT/半平面裁剪算真实重叠面积，尘埃阈 1e-6（@4096² 约 17px²）；另报镜像复制壳与利用率。判码 NO_UV|TOO_BIG|NO_OVERLAP|DUST|OVERLAP。原在绑定区 uv_overlap_probe.py，随绑定区清理迁入，算法未改，只加 CLI 与两道闸门（无 UV / 超 --max-tris 直接拒，不静默报干净）",
    },
    "uv_transfer": {
        "file": "uv_transfer.py", "runner": "blender", "digest": ("UV", "搬UV", "UVT"),
        "purpose": "按顶点坐标把 UV 从 A 件搬到 B 件，**允许目标面数是源的子集**（uv_swap 是同拓扑装回，删过面/拆过壳会失配）。命中率 < --min-hit(0.98) 判 FAIL 不写文件。本件 head 8508→8292 面命中 1.0000，装完 uv_verdict 回 charts=1/缝0",
    },
    "weight_move": {
        "file": "weight_move.py", "runner": "blender", "digest": ("权重", "WMOVE"),
        "purpose": "脏权重并组：把对象上指定组（支持 * 通配）的权重并到目标组并逐顶点归一（直接删会让权重和 <1 塌形变）；--min-weight 可只搬大于阈值的；--tol 闸门查归一残差。本件把 head 上 DEF-breast.*（779 权重）与 shoulder/upper_arm（200 权重）并入 DEF-spine.005，head 从 7 组降到 3 组",
    },
    "head_ratio": {
        "file": "head_ratio.py", "runner": "python", "digest": ("头", "HEADRATIO"),
        "purpose": "从 body_meter 的逐带剖面读头：0.86–0.98H 宽度剖面 + 最大头宽/峰位 + 头身比（条件判据：颈缩两侧各瘦 10%、颈/头宽 ≤0.80、比值落 4–8，否则写 —）；分件件另给 head bbox 口径（含颈圈重叠，偏小）。--png 出叠图。桩在 test_head_ratio.py（4 桩：可判/纯 taper/平剖面/分件污染）",
    },
    "render_ortho_views": {
        "file": "render_ortho_views.py", "runner": "blender_script", "digest": ("RV",),
        "purpose": "四向正交渲染（所有像素尺的取景器）：bbox 用 p1–p99 不用 min/max（min/max 会被游离顶点/薄片撑开，head 曾被 169 顶点腕端片从 262mm 撑到 380mm）；--focus head 取顶部 0.11H、正交宽 max(0.26H, 0.5×水平跨度)；四向 ny/py/nx/px 固定、不猜朝向（人形 glb 的臂展轴与朝向轴会互换，猜错就拿侧影当正影）；FORCETEX 换图集 / NOTEX 出剪影 / FLIPV 翻 V。stdout 一行 RV 带 ortho 与 mm/px，供下游换算",
    },
    "claim_ledger": {
        "file": "claim_ledger.py", "runner": "python", "digest": ("CLAIM",),
        "purpose": "结论台账：把每条读数做成带口径/证据/复跑命令/依赖的节点，撤回一个节点后所有依赖它的节点自动 STALE 并报错（多跳）。check 报 DUP_ID / MISSING_EVIDENCE / NO_REPLAY / DRIFT（同量两套口径并存）/ STALE / EXTREMUM_NO_SPREAD（极值结论没给空间分布）/ BAD_SUPERSEDE，退出码 1 可挂 CI。台账本体 docs/claims/claims.jsonl，CLAIMS.md 由 --md 生成、不手改。桩用 --selftest（干净链 / 撤回传播 / 口径漂移 / 极值无分布 / 证据丢失）",
    },
    "eye_ruler": {
        "file": "eye_ruler.py", "runner": "python", "digest": ("EYE",),
        "purpose": "正视图量虹膜宽/眼距/眼线高，全部折成尺度无关比值（iris_over_dist、iris_per_mille_H、eye_y_from_top_per_mille_H）。不继承原 measure_eye_width.py 的写死像素框（L 250–410 / R 560–720、ortho 0.17634、固定 PASS 文案）——那只对一张图成立；改按连通域自动挑左右对称的一对眼。掩膜两档：dark（默认，亮度阈+开运算去睫毛眉毛，色相无关）/ blue（原 B>R+0.03 规则，复现旧读数）。--overlay 画检出框与宽度线，尺子先过眼睛再谈结论。局限：只吃正视图，侧倾>10° 读数会偏；虹膜若与睫毛同色连成一片会并成一团（调 --thr/--open）。桩用 --selftest（两档各一组同比例双分辨率）",
    },
    "uv_atlas_match": {
        "file": "uv_atlas_match.py", "runner": "python", "digest": ("UVATLAS",),
        "purpose": "判「这份 UV 和这张图集是不是一对」——uv_verdict 只看缝长/畸变/翻面，UV 可以在几何上满分却和图集完全不对应（贴上去满身黑斑错色，渲一张才知道）。把 UV 三角形栅格化得 U，图集非纯黑像素得 P，报 cover=|U∩P|/|U|（腐蚀 --erode 像素后算，避抗锯齿虚高）与 fill=|U∩P|/|P|，判码 MATCH|MISMATCH|NO_UV，另出洋红/绿/白三色叠图。局限：footprint 吻合但内容错位（例如同一团岛形、逐面偏移）时 cover 仍可能 >0.95，只靠 cover 判不出——要坐实得配镜像一致性（对称件上镜像顶点采到的色应相近，实测交付 head ΔR 0.225 vs 随机 0.272）。桩用 --selftest（自洽对 / 平移失配 / 纯黑图）",
    },
    "uv_area_budget": {        "file": "uv_area_budget.py", "runner": "python", "digest": ("UV", "预算"),
        "doc": "docs/727", "what": "UV 面积预算：部件面积占比 vs 配额（技能包 s4a 在直调）",
    },
    "glb_texture_peek": {
        "file": "glb_texture_peek.py", "runner": "python", "digest": ("贴图尺寸", "总 texel="),
        "doc": "docs/751", "what": "GLB 贴图槽位/尺寸/外链（技能包在直调）",
    },
    "ref_audit": {
        "file": "ref_audit.py", "runner": "python", "digest": ("REF", "参考"),
        "doc": "docs/775", "what": "参考图审计：分辨率/主体占比/可用性（技能包在直调）",
    },
    "long_shell_chain": {
        "file": "long_shell_chain.py", "runner": "blender_file", "digest": ("[long_shell]", "[chain "),
        "doc": "docs/173", "what": "下垂长壳自动手术：找壳 + 建 2 级 DEF- 链骨（技能包 u2 在用）",
    },
    "fbx_to_obj": {
        "file": "fbx_to_obj.py", "runner": "blender_file", "digest": ("OBJ", "焊", "IMPORT"),
        "doc": "docs/714", "what": "FBX → 焊后 OBJ（工具链输入，技能包 s2 在用）",
    },
    "view_compare": {
        "file": "view_compare.py", "runner": "blender_file", "digest": ("VIEW", "grid", "FACING", "RENDER", "STAMP_ERROR", "VIEWCOMPARE_GRID"),
        "doc": "docs/1022", "what": "多版对比拼图：参考图顶行 + 每版一行（run.py viewcompare）",
    },
    "split_gate": {
        "file": "split_gate.py", "runner": "blender_file", "digest": ("件数", "判词"),
        "doc": "docs/793", "what": "拆件门禁：六条判据任一 ERROR 即非零退出（G1–G6）",
    },
    "skill_cmd_check": {
        "file": "skill_cmd_check.py", "runner": "python", "digest": ("C1", "C2", "判词", "SKILLCMDS_FAIL"),
        "doc": "docs/1022", "what": "技能包命令对账：skill 里写的 run.py 子命令与 *.py 是否真的存在",
    },
    "ikfk_wire": {
        "file": "ikfk_wire.py", "runner": "blender_file", "digest": ("WIRE", "VERIFY", "判词", "USAGE"),
        "doc": "docs/1022", "what": "修控制层空转：FK/IK 成对拷贝去重（FK=1、IK=0）并双模验证",
    },
    "test_limb_geom": {
        "file": "tests/test_limb_geom.py", "runner": "python", "digest": ("判词",),
        "doc": "docs/1022", "what": "部位探针纯函数判据：侧别/词干/色带/投影/取景（裸 python，9 例）",
    },
    "mesh_topo": {
        "file": "mesh_topo.py", "runner": "none", "digest": (),
        "doc": "docs/1022", "what": "并查集唯一实现（union_find / component_labels），三处内联收口",
    },
    "test_mesh_topo": {
        "file": "tests/test_mesh_topo.py", "runner": "python", "digest": ("判词",),
        "doc": "docs/1022", "what": "并查集判据 5 条（同边同根/跨块不并/孤立点/union 返回值）",
    },
    "weight_util": {
        "file": "weight_util.py", "runner": "none", "digest": (),
        "doc": "docs/1022", "what": "逐顶点权重的唯一读法（主导组 / 链权重和），八处循环收口（dupe_audit 一簇）",
    },
    "test_weight_util": {
        "file": "tests/test_weight_util.py", "runner": "python", "digest": ("判词",),
        "doc": "docs/1022", "what": "权重读法判据：并列取先出现 / 0 权不算主导 / allow 排除选区组",
    },
    "test_bone_name_scope": {
        "file": "tests/test_bone_name_scope.py", "runner": "python", "digest": ("判词",),
        "what": "骨名归属判据：MMD 数字后缀指骨（人指１/親指０/手捩3）算本链、跨侧不算、足先EX 归脚",
    },
    "dupe_audit": {
        "file": "dupe_audit.py", "runner": "python", "digest": (),
        "doc": "docs/1022", "what": "重复窗口扫描：找出同一段逻辑抄了几份（按 长度×份数 排序，只报候选）",
    },
    "mesh_tint": {
        "file": "mesh_tint.py", "runner": "none", "digest": (),
        "doc": "docs/1022", "what": "把可疑顶点直接染到网格上（顶点色，sRGB→线性），供各涂色脚本共用",
    },
    "test_mesh_tint": {
        "file": "tests/test_mesh_tint.py", "runner": "python", "digest": ("判词",),
        "doc": "docs/1022", "what": "顶点色公共件纯函数判据（7 例）",
    },
    "limb_geom": {
        "file": "limb_geom.py", "runner": "none", "digest": (),
        "doc": "docs/1022", "what": "部位探针纯函数唯一实现（不 import bpy，可单测）",
    },
    "limb_probe": {
        "file": "limb_probe.py", "runner": "blender_file", "digest": ("DISP", "MODE", "CONTAM", "判词", "FACING", "NO_EFFECT", "NO_REGION_VERTEX", "USAGE"),
        "doc": "docs/1022", "what": "肢体件特写探针：只动一根骨、只框这段、出静息/摆后/差异三联图",
    },
    "export_assert": {
        "file": "export_assert.py", "runner": "blender_file", "digest": ("A1", "A2", "A3", "A4", "VERDICT"),
        "doc": "docs/1003", "what": "导出前断言：影响数≤4/无PreserveVolume/手单骨刚性/肢体链骨长≤0.35H（glTF=LBS）",
    },
    "chain_gap": {
        "file": "chain_gap.py", "runner": "blender_file", "digest": ("CHAIN", "VERDICT", "GATE"),
        "doc": "docs/1003", "what": "骨链覆盖闸：肢体长件跨了几段骨就必须有对应顶点组，缺链即 FAIL",
    },
    "split_audit": {
        "file": "split_audit.py", "runner": "blender_file", "digest": ("SPLIT ",),
        "doc": "docs/793", "what": "拆没拆件：对象数/材质数/最大连通壳占比",
    },
    "bone_solid": {
        "file": "bone_solid.py", "runner": "blender_file", "digest": ("SOUP ", "BONE ", "SOLID "),
        "entry": "solid",
        "purpose": "广义缠绕数（GWN）判骨在皮里，开口/多层三角汤可加（docs/778）",
    },
    "bone_inside": {
        "file": "bone_inside.py", "runner": "blender_file",
        "digest": ("BONE ", "INSIDE ", "SHOTFACE ", "CHAINBONE ", "CHAIN ", "SHOT "),
        "entry": "inside",
        "purpose": "骨在不在皮里：骨段采样到最近表面的有符号距离（docs/778）",
    },
    "bone_inside_parity": {
        "file": "bone_inside_parity.py", "runner": "blender_file", "digest": ("BONEINSIDE ",),
        "entry": "raw",
        "purpose": "距离口径的对照：射线奇偶+法线符号双判，只采信一致结论（2026-12-11）",
    },
    "weight_probe": {
        "file": "weight_probe.py", "runner": "blender_file", "digest": ("CHAIN ", "PROBE "),
        "entry": "weights",
        "purpose": "动态权重探针：转控制骨量差分位移，purity 判权重是否被布/腿抢走（docs/774）",
    },
    "anim_fkwalk": {
        "file": "anim_fkwalk.py", "runner": "blender_file",
        "digest": ("FKWALK ", "status"),
        "entry": "fkwalk", "purpose": "非 Rigify 骨架的 FK 走循环：骨名族自动映射 + 逐骨实测摆动轴 + 落地读数（2026-12-09）",
    },
    "anim_limits": {
        "file": "anim_limits.py", "runner": "blender_file", "digest": ("CLIP ",),
        "entry": "limits", "purpose": "动作可用性体检：关节超限/左右同相/骨长拉伸（docs/765）",
    },
    "anim_walkgen": {
        "file": "anim_walkgen.py", "runner": "blender_file",
        "digest": ("KNEE_SIGN", "GEN ", "DROP_STILLS", "WROTE"),
        "entry": "walkgen", "purpose": "程序化步态：轨迹+数值IK+脚掌压平（docs/766）",
    },
    "worst_edges": {
        "file": "worst_edges.py", "runner": "blender_file", "digest": ("BONE ", "EDGES ", "d=", "OVER_LIMIT", " | "),
        "entry": "where", "purpose": "指定骨/轴/角度定位最坏的边",
    },
    # ── 验收出图 / 控制台 ────────────────────────────────────────────────
    "shot_turnaround": {
        "file": "shot_turnaround.py", "runner": "blender_script", "digest": None, "entry": "shots",
        "purpose": "EEVEE 正交三视图 + 拼图（观感裁定统一输入）",
    },
    "ref_overlay": {
        "file": "ref_overlay.py", "runner": "py", "digest": None, "entry": "overlay",
        "purpose": "设定图叠模型正视图：轮廓 IoU/分带/长宽比（辅助尺子，不进闸门）",
    },
    "viewer_serve": {
        "file": "viewer_serve.py", "runner": "module", "digest": None, "entry": "serve",
        "purpose": "资产控制台服务本体（run.py serve 正式入口）",
    },
    "backup_manifest": {
        "file": "backup_manifest.py", "runner": "py", "digest": None, "entry": "doctor",
        "purpose": "重算不进 git 的大文件指纹 sha256（doctor 串跑）",
    },
    # ── 一次性回填工具（run.py 不直接调；docs/754 §二收口后不再需要，留档）──────
    "batch_shots_backfill": {
        "file": "batch_shots_backfill.py", "runner": None, "digest": None, "entry": None,
        "purpose": "批量补 UV 热区底图 front/side/back/grid + facing sidecar（dry-run 默认，--apply 真渲）",
    },
    "hot_sidecar_backfill": {
        "file": "hot_sidecar_backfill.py", "runner": None, "digest": None, "entry": None,
        "purpose": "已有三视图但缺 _facing.json 的存量热区件补 sidecar（调 facing.py --json，不重渲）",
    },
    # ── 遗留 DIGEST（run.py 不直接调用，保留原摘要表以免行为变化）──────────────
    "frame_worst": {
        "file": "frame_worst.py", "runner": None, "digest": ("ACTION ", "WORST", "d=", "loc="),
        "entry": None, "purpose": "（遗留）逐帧最坏边摘要关键词",
    },
    "pose_check": {
        "file": "pose_check.py", "runner": None, "digest": ("REST", "POSE ", "head="),
        "entry": None, "purpose": "（遗留）姿态检查摘要关键词",
    },
    # ---- 2026-12-11 自动草稿入账：purpose 取自各脚本 docstring 首句（run.py tools --draft 生成）
    # 生成判据见 test_tool_draft.py；缺 docstring 的 8 个未入账，补一句再跑同一命令。
    "add_toe_bones": {"file": "add_toe_bones.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "给单刚体脚加 toe 骨（DEF-toe.L/R）并按＂脚骨局部前向比例＂拆前掌权重。"},
    "align_rig": {"file": "align_rig.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "骨架朝向拟合：在 4 个 Z 旋 × 2 个镜像里按远端手链 A0 总和选最优（§二十.134）。"},
    "anim_check": {"file": "anim_check.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "blend 动画干扰体检（§二十.152）。"},
    "anim_clip_suite": {"file": "anim_clip_suite.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Phase 2 动作能力：解析 IK 生成 walk / run / idle，逐帧量＂能不能用＂"},
    "anim_matrix": {"file": "anim_matrix.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "动作测试矩阵执行器：把 anim/test_matrix.json 的声明跑成可复算的表。"},
    "ankle_rim_smooth": {"file": "ankle_rim_smooth.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把靴口那一圈「短边但权重硬切」的边权重拉平。"},
    "arm_lab": {"file": "arm_lab.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "手臂环节批量驱动（§二十.165）。"},
    "atlas_class": {"file": "atlas_class.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "全库体检定级 + 出图（§二十.159）。"},
    "atlas_summary": {"file": "atlas_summary.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "全库体检汇总（§二十.158）：读 atlas_batch 的 jsonl，出分类表 + 一张图。"},
    "bind_cov": {"file": "bind_cov.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "绑定覆盖体检（任意 blend）：每骨 wsum/wmax + 未加权率 + BIND_RISK 判词"},
    "bind_sweep": {"file": "bind_sweep.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "一批候选件过同一副骨架、同一套 heat，产出「绑定是否真生效」的分布"},
    "body_xray": {"file": "body_xray.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "去掉衣裙 + x 光透视，把骨柱画进体块里看位置。"},
    "bone_ledger": {"file": "bone_ledger.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "P1 跨件一致性（骨长台账 + 污染嫌疑骨分诊）。"},
    "chain_prune": {"file": "chain_prune.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "删除＂零权重发链＂：骨建了、网格没跟上（骨在转、顶点不动）。"},
    "crotch_fan": {"file": "crotch_fan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "裆区对称扇形权重（＂虚拟裆骨＂的 LBS 等价写法）。"},
    "ctrl_bind": {"file": "ctrl_bind.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "受控绑定：同一骨架 + 同一权重算法 + 同一探针，只换网格（CLI）"},
    "decomp_probe": {"file": "decomp_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "残差归因分解：把「实测偏差」拆成「异骨权重贡献」与「数值/归一化误差」。"},
    "densify_band": {"file": "densify_band.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "给小腿带补环线（接缝峰值软化靠网格密度，不靠继续压权重）。"},
    "densify_strain": {"file": "densify_strain.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按应变自适应补环线——只补「抬脚后真的被拉长」的那几圈面。"},
    "endpoint_probe": {"file": "endpoint_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "骨端点离体探针（§二十.161）：两侧全部 deform 骨，一律查。"},
    "export_baseline": {"file": "export_baseline.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把当前 blend 导出成「基准件」三件套（GLB + manifest + 四视图）。"},
    "follow_rate": {"file": "follow_rate.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "单件「跟脚率」读数（不换骨架，用件自己的 rig）"},
    "foot_roll_probe": {"file": "foot_roll_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "走路脚掌滚动（heel strike → flat → toe-off → swing）探针。"},
    "glb_motion_probe": {"file": "glb_motion_probe.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "glb 动作/蒙皮探针（§二十.160）：只读 JSON chunk，不起 Blender。"},
    "hair_motion_shot": {"file": "hair_motion_shot.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把＂真的会动＂渲染成一段视频（逐帧 workbench + ffmpeg）"},
    "hair_spring_sweep": {"file": "hair_spring_sweep.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "发链弹簧参数可行域扫描（纯 python，不需要 Blender）"},
    "hair_weld_diag": {"file": "hair_weld_diag.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "焊接到底「动了什么」：位移 / 法线夹角 / 主导骨分歧"},
    "hand_gate": {"file": "hand_gate.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "手区五条门禁（§二十.129 冻结 + §二十.129.2 实施口径）。"},
    "hip_anchor_probe": {"file": "hip_anchor_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "大腿顶骨有没有锚到臀部曲线：髋屈逐档量「髋褶间隙 + 膝高 + 转轴高」"},
    "hip_pivot": {"file": "hip_pivot.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 DEF-thigh.L/R 的骨头（髋关节）上下移到指定 z，尾端（膝）不动。"},
    "hip_shift": {"file": "hip_shift.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 DEF-thigh.L/R 的骨头沿 X（前后）平移，尾端（膝）不动。"},
    "ik_shot": {"file": "ik_shot.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把小腿/踝带在 40mm 抬脚姿态下真渲出来（灰模 + 脚骨权重带两张口径）。"},
    "island_pick": {"file": "island_pick.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "UV 岛浏览器 / 点选器（§二十.156）。"},
    "island_plot": {"file": "island_plot.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "岛级点选图（§二十.156）：读 island_pick.py 的 npz，出带编号的双视图。"},
    "joint_band": {"file": "joint_band.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "沿关节轴加宽「上段骨 ↔ 下段骨」的过渡带（膝/髋/肘通用）。"},
    "joint_probe": {"file": "joint_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "关节接缝探针（§二十.169）。"},
    "leg_axis": {"file": "leg_axis.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "补腿链（thigh/shin/foot L/R）并把腿从＂刚性 hips＂改成分段权重"},
    "limb_axis": {"file": "limb_axis.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把手/脚骨的方向重指到各自体块的＂中轴＂上（骨头不动，只改尾端方向）。"},
    "neck_bind": {"file": "neck_bind.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 DEF-neck 从＂零权重结构骨＂变成能弯的脖子。"},
    "obj_scan": {"file": "obj_scan.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "obj 侧体检（纯 Python，不起 Blender）。"},
    "obj_xform": {"file": "obj_xform.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "给 obj 施加已知刚体变换（做鲁棒性负向用例用）"},
    "p1_report": {"file": "p1_report.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "P1a 同源先决 + P1b 双峰检测（纯分析，不开 blend，读 reports/bone_ledger.json）"},
    "pair_scan": {"file": "pair_scan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "一个进程里跑完多对候选：绑定 + 覆盖 + 双侧 40mm 形变读数"},
    "part_audit": {"file": "part_audit.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "拆分件体检——按 `part` 属性与 Tripo 材质两种口径，看＂一件里混了多少东西＂。"},
    "pmx_fit": {"file": "pmx_fit.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "拿 PMX 骨架当**参照模板**，量它落到别的网格上还差多少"},
    "pose_metrics": {"file": "pose_metrics.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "一个姿态一张表：位移分布 + 边长伸长分布 + 最差点落在哪根骨"},
    "pose_scan": {"file": "pose_scan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "全库姿态扫描 + A-pose 隔离清单（§二十.149）。"},
    "probe_b15_helpers": {"file": "probe_b15_helpers.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批15 四组「同名同体」合并的等价性。"},
    "probe_b16_split": {"file": "probe_b16_split.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "批16：iris_mask / pick_by_side / script_argv 三簇旧体 vs 新实现。"},
    "probe_b17_dead": {"file": "probe_b17_dead.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批17：两处 `return` 之后的死代码删掉，行为必须一字不变。"},
    "probe_b20_girth": {"file": "probe_b20_girth.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批20：把 body_metrics 的围长数学搬进 core.proportions 后逐位对数。"},
    "probe_b21_metrics": {"file": "probe_b21_metrics.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "批21：边长/应变度量收进 core.metrics 后逐位对数。"},
    "probe_b22_pose": {"file": "probe_b22_pose.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批22：底姿铺开 / 叠角原语收进 core.pose 后逐位对数（需 Blender）。"},
    "probe_b23_parts": {"file": "probe_b23_parts.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "批23：件分类 / 扫掠判词 / 区间解析收进 core 后逐位对数（纯 python）。"},
    "probe_b24_bind_audit_ab": {"file": "probe_b24_bind_audit_ab.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批24：bind_audit 的件分类改走 core.partclass 之后，真件前后对照（需 Blender）。"},
    "probe_b26_foreign_rig": {"file": "probe_b26_foreign_rig.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批26：姿态空转（no-op pose）——门禁的 6 个姿态里，有几根真的动了肉？"},
    "probe_b28_xside_effect": {"file": "probe_b28_xside_effect.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批28：跨侧串权——不是＂权重有没有超 0.30＂，是＂对侧骨一动，这边跟着走多远＂。"},
    "probe_b29_xside_sweep": {"file": "probe_b29_xside_sweep.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批29：跨侧串权的全库普查（效果口径 = 顺带把权重口径一起出）。"},
    "probe_batch7_equiv": {"file": "probe_batch7_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "第七批五个助手搬家的对账（需 Blender，用真件顶点）。"},
    "probe_bvh_equiv": {"file": "probe_bvh_equiv.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "9 处 `def tr` 合并到 core.skirt.bvh_tris 的等价性。"},
    "probe_cap_equiv": {"file": "probe_cap_equiv.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "cap_hair / hair_cap 合并到 shell_key.cap_top 的等价性。"},
    "probe_collide_equiv": {"file": "probe_collide_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "四个「evaluated 世界坐标 + 两组面集求交」函数合并到 core.skirt.collide。"},
    "probe_eval_copies_equiv": {"file": "probe_eval_copies_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "三处「evaluated 世界坐标数组」合并到 core.eval.vert_array。"},
    "probe_hair_arc_equiv": {"file": "probe_hair_arc_equiv.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "hair_arc 合并的等价性（4 份旧实现 → 1 份）。"},
    "probe_helpers_equiv": {"file": "probe_helpers_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "第六批三个＂搬进 core＂的助手，逐项对账（需 Blender）。"},
    "probe_pose_equiv": {"file": "probe_pose_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "setpose / hinge 收敛的等价性证据（Blender 内跑）"},
    "probe_selfoverlap_equiv": {"file": "probe_selfoverlap_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "三份 `self_pairs` 合并到 core.skirt.self_overlap。"},
    "probe_snap_equiv": {"file": "probe_snap_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "`snap` 家族收敛的等价性证据（Blender 内跑）"},
    "probe_testkit_equiv": {"file": "probe_testkit_equiv.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "把 25 个 test_*.py 的 runner 换成 testkit 之后，逐字节对账。"},
    "probe_verdict_batch2": {"file": "probe_verdict_batch2.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "B4 第二批的等价性探针：14 个工具接上 `RESULT` 末行。"},
    "probe_verdict_batch3": {"file": "probe_verdict_batch3.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "证明＂只补出口、没动判据＂，把 B4 第三批全部 101 个文件过一遍。"},
    "probe_verdict_equiv": {"file": "probe_verdict_equiv.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "B4 第一步的等价性探针：`core/verdict.py` 的出口与词表。"},
    "rig_arm_build": {"file": "rig_arm_build.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "【已停用 §二十.149】A-pose 基座禁止使用。"},
    "rig_structure": {"file": "rig_structure.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "绑定结构体检（纯结构，不看姿态）。"},
    "seam_open_probe": {"file": "seam_open_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "「缝到底张开多少」的逐帧读数（同拓扑两版可直接逐顶点比）"},
    "shared_check": {"file": "shared_check.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "绑定阶段「共享脚本」体检（2026-12-10 医学生物阶段开工前）"},
    "short_edge_align": {"file": "short_edge_align.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "短边权重对齐：把＂两端都只受同两根骨影响、但权重跳变＂的短边抹成均值。"},
    "shoulder_band": {"file": "shoulder_band.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "肩带 clavicle|upper_arm 硬切改渐变（只动权重）"},
    "shoulder_probe": {"file": "shoulder_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "肩长测定探针（§二十.170）。"},
    "skirt_drag_probe": {"file": "skirt_drag_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "「抬腿把裙子拖走多少」的逐顶点读数（blend 侧，不分 GBL）"},
    "skirt_flare_probe": {"file": "skirt_flare_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "「外扩（flare）」校正量的可行性探针（ADR 二十.211）。"},
    "skirt_gt_merged": {"file": "skirt_gt_merged.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "多物体合并后的 GT 复量：MMD 是多物体（裙常单独成模），只取最大 mesh 会截断 GT。"},
    "skirt_iso": {"file": "skirt_iso.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "只留裙层 + 画出裙骨，逐角度看裙子自己的变形（无身体遮挡）。"},
    "skirt_mode_qa": {"file": "skirt_mode_qa.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "同一裙岛、同一 60° 姿态，多种权重方案的并排渲染 QA。"},
    "skirt_phys_probe": {"file": "skirt_phys_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "裙摆物理探针：把裙岛挂成布料、身体做碰撞体，跑 60 帧，逐帧量穿透。"},
    "skirt_push_panel": {"file": "skirt_push_panel.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "裙后片外扩（最小建模修补试验）：只推「后侧下摆」，不动其他区域。"},
    "skirt_rim_spine": {"file": "skirt_rim_spine.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "只给裙口一圈（z 窗口 + hips 主导）少量 spine 份额，缓解弯腰时衣身沉进裙子。"},
    "skirt_rule_eval": {"file": "skirt_rule_eval.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "四条裙判据的跨资产批量评估：同一次 blender 进程里循环跑，逐件输出 JSON 行。"},
    "skirt_swing_sim": {"file": "skirt_swing_sim.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "裙摆「弹簧链」探针（顶点级，不做骨）——回答＂裙物理到底有没有量级＂。"},
    "skirt_thighbind": {"file": "skirt_thighbind.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "裙片选点 + 整片绑 thigh + 穿模读数 + 渲染 QA（一步到位，不建骨）。"},
    "split_atlas": {"file": "split_atlas.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "拆法图谱：把现有全部分件手段并排量一遍（§二十.157）。"},
    "split_atlas_plot": {"file": "split_atlas_plot.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "拆法图谱出图：读 split_atlas.py 的 npz，四宫格并排（§二十.157）。"},
    "torso_axis": {"file": "torso_axis.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "补躯干轴（hips/spine/neck）并把裙/领/腿按 z 分带绑上"},
    "torso_field": {"file": "torso_field.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把躯干（hips→spine→chest）权重改成「位置的连续函数」，覆盖所有岛。"},
    "unify": {"file": "unify.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "手区统一审计入口（大统一）。"},
    "v8_hit_target_probe": {"file": "v8_hit_target_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "v8 命中目标探针：把 525 个命中的「目标面」按连通岛归类，判是裙片互穿还是插进身体。"},
    "verdict_plan": {"file": "verdict_plan.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "B4 第三批：谁该接 `RESULT` 末行，**跑出来**再决定，不靠猜。"},
    "verify_weld_mapping": {"file": "verify_weld_mapping.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "离线校验器：未焊 obj（152868 顶点）→ 41 骨 FBX（26344 焊接顶点）的顶点对应是否可建立。"},
    "vrm_patch": {"file": "vrm_patch.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "给已导出的 GLB 注入 VRMC_vrm(V1.0) 扩展，产出可被 VRM 生态识别的 .vrm.glb。"},
    "vrt_calib": {"file": "vrt_calib.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "每资产夹具标定 + VRT 出图：自动判左右轴/朝向/踢腿轴，再按自适应相机渲染。"},
    "wcompress": {"file": "wcompress.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按高度把「远端骨」的权重斜坡压回去（收窄毛发式的大半径过渡带）。"},
    "wgrad_limit": {"file": "wgrad_limit.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按边长限幅权重的空间梯度（Lipshitz 投影）。"},
    "wprofile": {"file": "wprofile.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把小腿带权重换成「纯 z 的设计剖面」再测接缝——单进程扫描，不反复载入 blend。"},
    "wshort_avg": {"file": "wshort_avg.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "只对「短边」两端做权重平均（Jacobi 收缩），压低短边的相对应变。"},
    "wsmooth_worst": {"file": "wsmooth_worst.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "只在最差接缝边的顶点环内做局部权重平滑（不改几何、不全局重投）。"},
    "action_probe": {"file": "action_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "看清动作到底有几个、各自改了什么"},
    "anim_prep": {"file": "anim_prep.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Tripo 线 blend 的动画前置清理（装 clip 之前跑）"},
    "anim_rot_probe": {"file": "anim_rot_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "量动作里每个骨的实际峰值旋转角（相对 rest）"},
    "animlib_apply": {"file": "animlib_apply.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 animlib 的 clip JSON 装到任意自家骨架上（动画库第二步）"},
    "animlib_export": {"file": "animlib_export.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "从 .blend 导交付 GLB（装完 clip 之后的最后一步）"},
    "arp_graft": {"file": "arp_graft.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 ARP 的自动权重「接回」自建 24 骨骨架。"},
    "arp_trial": {"file": "arp_trial.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "ARP（Auto-Rig Pro）对照实验：把 ARP 生成的整套人形骨架套到已交付的同一份网格上。"},
    "attach_mat": {"file": "attach_mat.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 Tripo 打包 MTL 的 PBR 材质接到已绑网格上，出带贴图 GLB。"},
    "attribute_deform": {"file": "attribute_deform.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "形变归因（绑定 vs 动作）：输出临界角 θ_crit / 峰值角 / 比值"},
    "bend_probe": {"file": "bend_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "形变的第二读数：折角突变与三角塌陷（需 Blender 无头运行）"},
    "fbx_rig_dump": {"file": "fbx_rig_dump.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Blender 无头导入 FBX，把「骨架/权重/动画/静止姿」四件事一次读全。"},
    "fix_anim_modes": {"file": "fix_anim_modes.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把骨架的 rotation_mode 归一为 QUATERNION，保姿态"},
    "gen3d_fetch": {"file": "gen3d_fetch.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "把 gen3d_drive.py 的 JSON 结果落成规范命名的资产件。"},
    "nla_diag": {"file": "nla_diag.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "诊断 NLA 驱动结构（afraid/angry 全零根因排查）"},
    "paint_by_bone": {"file": "paint_by_bone.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按主导骨给整个网格上色，正交渲染四视图"},
    "pmx_band_run": {"file": "pmx_band_run.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "20 样本 PMX→GLB→glb_probe 一键跑批（商用基线带，docs/100 待办 3）"},
    "pmx_band_summary": {"file": "pmx_band_summary.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "把 pmx_baseline_band/ 的 manifest 聚成「商用基线带」表"},
    "pmx_joint_band_summary": {"file": "pmx_joint_band_summary.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "关节交接带：PMX 带 vs 自家件 同位对照（docs/1085 §九）"},
    "pose_edge_by_obj": {"file": "pose_edge_by_obj.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "摆一根骨，按物体报“边长绝对增量”最坏值"},
    "redo_idlewalk": {"file": "redo_idlewalk.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "同构链 idle/walk 打键公共版（docs/120 第 4 步）"},
    "redo_weld": {"file": "redo_weld.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "生成件焊接清理公共版（docs/120 同构链第 1 步）"},
    "rig_anatomy": {"file": "rig_anatomy.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "权重解剖：每根骨背多少权重，主骨是不是空的。"},
    "rig_fixup": {"file": "rig_fixup.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "公共绑定修复工具（从 某资产 .work/stageA|stageB 提取, 2026-11-28）."},
    "rtt_tripo": {"file": "rtt_tripo.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Tripo 41 骨 FBX 库存动画 → 自家骨架重定向（docs/115，芦花试点泛化）"},
    "samecheck": {"file": "samecheck.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "「同件检测」：新 OBJ 生成源 vs 主指针 GLB 是否同一网格。"},
    "show_island": {"file": "show_island.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "只把「某个连通块」涂红，其余灰色，四视图渲染"},
    "smart_metarig": {"file": "smart_metarig.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "ARP AI 关节 → Rigify metarig 自动摆位（smart_metarig 流程第 3 步）"},
    "split_head_body": {"file": "split_head_body.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "本地头身分离（Blender bisect + 补洞），产出可单独上传 Tripo 的头件。"},
    "tripo_finale": {"file": "tripo_finale.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Tripo 重做线 finale 通用管线（2026-11-29 收拢）"},
    "uv_layout_png": {"file": "uv_layout_png.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "OBJ 的 UV 布局图导出（Blender 5.2 uv.export_layout）。"},
    "xfer_weights": {"file": "xfer_weights.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "零重绑「搬权重」：新网格 ← 旧 blend 已绑网格（莲 2026-12-02 实测的通用化）。"},
    # ---- 2026-12-11 第二批：docstring 缺失、从文件头注释取到用途的件
    "bl_pose": {"file": "bl_pose.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Blender 侧同一姿态的形变读数（按三角形边长，规避 GLB 顶点分裂导致的边集差异）"},
    "chain_cov": {"file": "chain_cov.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "骨链覆盖与段间过渡扫描：找出最容易＂铁板一块＂的件"},
    "shell_scan": {"file": "shell_scan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "碎片度扫描：连通壳数量 / 最大壳占比 / 中位壳尺寸 —— 判断＂铁板＂是拓扑必然还是权重失误"},
    "strain_scan": {"file": "strain_scan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "全网格撕裂扫描：不设 band、不设门槛，直接用抬脚 40mm 的形变找最差边"},
    # ---- 2026-12-11 人工补一句（无 docstring 的 4 件：用途读了代码才写，不让机器猜）
    "ik_ref_mmd": {"file": "ik_ref_mmd.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "IK 解算参考量采集（mm 档）：逐侧取参考姿态下的读数并打 REF JSON。"},
    "ik_zprofile": {"file": "ik_zprofile.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "IK 抬腿的 z 剖面：按 mm 档量各高度段的最差边与权重构成（ZPJSON）。"},
    "neighbor_scan": {"file": "neighbor_scan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "邻骨剖面扫描：逐骨 z 剖面同时算两侧，只打印本侧主导骨 + 邻骨（PROFILE）。"},
    "xside_scan": {"file": "xside_scan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "跨侧串扰扫描：以两脚质心中点为中轴，量一侧权重落进另一侧的量（朝向不假设）。"},
}

# ── 12-05：按桶收编第一层 —— 15 个「无台账、能直接跑」的独立 CLI ─────────────
# toollint 的「有入口」口径（台账/被引用/test_*/viewer_*_check）意味着这 15 个按定义都无引用：
# 人点得开、机器读不了（15 个里只有 3 个有 --json）。这里先登记成 py / entry=None ——
# 有主、无子命令，把「孤儿」变成「待接线的点」；第二步再逐个补 --json 接到 run.py。
# （gen3d_drive 不在这里：它 import bpy，归 Blender 桶，见 04aca18。）
_BUCKET_CLI_12_05 = {
    "dimension_check": "验证资产次级维度选择器（docs/159）：服装/生成源从 status 派生、切服装联动封",
    "e1_gate": "e1_gate.py — E1 闸门聚合：跑完生成端一条命令出全部判据（docs/603 E",
    "e1_synthetic_test": "e1_synthetic_test.py — 合成极端案例轰炸 part_peek：已知缺陷",
    "head_split_scan": "head_split_scan.py — 头身分离可行性扫描（连通域口径）。",
    "hy31_bind_lab": "Run and compare candidate bindings for one Hua",
    "normalize_asset_paths": "normalize_asset_paths.py — 把存量 asset.json 的绝对路",
    "parts_tab_check": "验证「分件预期」收敛为变体页第五 tab（docs/161）：阶段轴无独立分件入口、",
    "redraw_candidates": "局部重绘候选 JSON 的只读体检（docs/119 §五.3 登记规范的机器校验）。",
    "render_registry_check": "验证渲染落点单一事实源（docs/158）：封面主图=3D 分色、设计基准降角标、清单字段完",
    "smart_joints": "smart_joints.py — ARP AI 关节反解（smart_metarig 流程",
    "tab_insights_check": "验证 167 三项「补进现有 tab」的运行时行为：预算汇总 / 跨关节跨度预警 / 边界边",
    "variant_redesign_check": "验证变体页重做（C 白模面板 / A 四版同看 / B 全版矩阵）。",
    "variant_selection_check": "验证「选版线索图表」在真浏览器里渲染的是落盘读数，不是前端现算。",
    "vtabs_config_check": "验证变体页五 tab 的配置驱动与能力门控（164）。",
}
for _stem, _purpose in _BUCKET_CLI_12_05.items():
    TOOLS.setdefault(_stem, {"file": f"{_stem}.py", "runner": "py",
                            "digest": None, "entry": None, "purpose": _purpose})
# gen3d_drive 有 def main，但 import bpy（条件 import，不在行首）——它只能进 Blender：
# 登记成 py 的话，进程内 import 当场炸，toollint 的 blender-dep 也会判红（分桶按「碰不碰 bpy」优先）。
TOOLS["weight_ops"] = {"file": "weight_ops.py", "runner": "lib", "digest": None, "entry": None,
    "purpose": "权重链共享算子：读/写顶点组、邻接与分岛、件内/岛内平滑、薄带混权、按前缀选件（空前缀即 EMPTY-MATCH）"}
TOOLS["pose_transfer"] = {"file": "pose_transfer.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "姿态传递：dump 参照解算后的骨姿态增量 -> apply 到 DEF 骨，解决「转某根骨量不到形变」（IK/约束/平行链驱动）"}
_B_PROBES = {
    "probe_b30_shell_side": "单壳件几何侧判据：拆件/不拆同读数，缝带 5mm vs 20mm 双条 + 敏感性曲线（批30）",
    "probe_b31_bone_side": "骨级左右核对：镜像骨对定轴后逐件数冲突，近轴骨与 IK 控骨单列（批31）",
    "probe_b33_seam_band": "比例缝带扫参：eps=k×半胯宽 + 近轴骨降级，--attr 逐点归因到骨对（批33）",
    "probe_b35_ownership": "顶点归属契约普查：OK/BLEED/SIDE/UNDECIDED 四判词全库 22 件台账（批35）",
    "probe_b36_bleed_attr": "BLEED 落点归因：按网格×主导骨×最近骨聚族，看残差长在哪个部位（批36）",
    "probe_b37_restpose": "rest pose 体检：臂下垂角、手骨→腿骨距、手皮-腿皮最小间隙与 30mm 内接触比例（批37）",
    "probe_b38_maskfix": "事后掩码清洗 A/B：硬掩码/羽化扫参，量 BLEED 与邻边伸长（否定结果，批38）",
    "probe_b39_pose_sep": "外展扫角探针：证明串权件上「手感/腿皮」两把尺互相打架、不可测（批39）",
}
for _k, _v in _B_PROBES.items():
    TOOLS[_k] = {"file": "probes/" + _k + ".py", "runner": "blender_script", "digest": None, "entry": "raw",
                 "purpose": _v}
TOOLS["prebind_check"] = {"file": "prebind_check.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "绑前闸门：臂下垂角 + 手骨→腿骨距 → OK/WARN/FAIL（只读骨架，不看权重/网格；串权件上量网皮会被污染）"}
TOOLS["prebind_selftest"] = {"file": "prebind_selftest.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "绑前闸门的闸：合成骨架造 T 姿 5°/A 姿 80°，钉住 prebind_guard 的 OK/FAIL（零资产，CI bpy-bind 跑）"}
TOOLS["rig_snapshot"] = {"file": "rig_snapshot.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "骨架/权重快照与差分：按(骨名→权重)字典比、骨表只增不改，加骨前钉住非目标件逐位不变"}
TOOLS["weight_influence_audit"] = {"file": "weight_influence_audit.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "逐顶点权重数审计：VRM 只解析 4 个，>max 即退出码 1（离线绿/运行态不一致的入口）"}
TOOLS["weight_prune4"] = {"file": "weight_prune4.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "裁到每顶点 <=N 权重（默认 4）后重新归一：导出前置，不进拟合环节"}
TOOLS["ref_static_check"] = {"file": "ref_static_check.py", "runner": "py",
    "digest": None, "entry": "raw",
    "purpose": "参照快照静态区自检：量「该姿态下不该动的部位」在参照快照里的位移，POLLUTED 时先修参照再归因"}
TOOLS["back_panel_fix"] = {"file": "back_panel_fix.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "背板错主骨修复：整岛单骨+主骨属臂链+岛心在背面 -> 改绑躯干骨（G01-G05 挂件链缺口的窄口径补法）"}
TOOLS["arm_sweep"] = {"file": "arm_sweep.py", "runner": "py", "digest": None, "entry": "raw",
    "purpose": "肩/肘参数扫掠：逐档跑 rig_parts2（SH_T/SPAN/LOOPN/ARMPIT/SHW），收 DISP/STRETCH，自动拼对比图 + summary.json"}
TOOLS["body_proportion"] = {"file": "body_proportion.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "体型比例标尺：头宽(全宽/颅骨带)/身体肩宽/臂切片，全部折成头宽倍数；--render 出头三视图"}
TOOLS["armpit_constraint_probe"] = {"file": "armpit_constraint_probe.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "腋下推离约束证伪：拆 P(parity raycast+推离) 与 S(袖壳 BVH 自交)，判「约束有没有作用面」；--paint 染自交面"}
TOOLS["anim_min"] = {"file": "anim_min.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "动作层最小验证：建 walk_cycle/idle + 逐帧几何断言（裙×腿 0 对、裙骨不动）+ 导出 + 重载校验"}
TOOLS["anim_idle_control"] = {"file": "anim_idle_control.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "idle 零抬腿负控：逐帧比裙×腿/裙×躯干/袖壳自交/裙骨相对骨盆/形变，判「恒等」而非「好看」"}
TOOLS["anim_ik_walk"] = {"file": "anim_ik_walk.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "真踩地步态：CCD 两骨 IK + 实测脚掌 z 闭环压髋 + 脚掌 basis 旋转压平；含裙×腿/裙×躯干逐帧断言"}
TOOLS["anim_diag_suite"] = {"file": "anim_diag_suite.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "部位归因套件：一档一 DOF（髋屈/外展/膝/踝/肩下放/肩前屈/肘/脊柱扭转前屈/骨盆/颈转），"
               "逐档读裙×腿/腰口/袖自交/腋下/发丝/腿顶，AXIS_CHECK 自校准，自动 DIFF 归因，可渲染姿态"}
TOOLS["proportion_rings"] = {"file": "proportion_rings.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "三围光环：按主导骨剔裙/发后量腰围/臀围/腿长，画光环标量点，--apply 按目标围长做径向平滑缩放并复量"}
# ── 12-10：绑定区（石山）清空前抽入的通用件（逐条留源路径）────────────
TOOLS["probe_glb"] = {"file": "probe_glb.py", "runner": "python", "digest": None, "entry": None,
    "purpose": "纯 Python 解析 GLB：不经 Blender 直接查动画轨道/节点真相（轨道数、逐帧是否真动）"}
TOOLS["measure_joints"] = {"file": "measure_joints.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "焊接导入后从顶点分布反推关节位置（髋/膝/踝/肩/肘/腕），只打印读数不写文件"}
TOOLS["side_audit"] = {"file": "side_audit.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "左右标注审计：每根 DEF 骨的命名侧 vs 顶点实际所在侧，抓 L/R 写反"}
TOOLS["isl_report"] = {"file": "isl_report.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "连通块画像：每岛顶点数/bbox/优势骨分布，判断哪些岛是没有骨链的裸壳"}
TOOLS["edge_weights"] = {"file": "edge_weights.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "超线边两端权重构成：区分硬跳变与梯度（拉伸边缘是哪种）"}
TOOLS["anim_probe_nonla"] = {"file": "anim_probe_nonla.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "按文件里真实动作逐帧量形变（不走 NLA/合成姿态），比合成姿态更接近交付现实"}
TOOLS["shell_render_blender"] = {"file": "shell_render_blender.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "按连通壳染色渲染并出逐壳高度/面积表——无 UV 白模也能看结构，专治不封闭壳资产"}
TOOLS["tex_render_blender"] = {"file": "tex_render_blender.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "贴图正交全身 + 头部特写渲染，目视判定贴图挂载与 UV 对齐"}
TOOLS["export_obj_solid"] = {"file": "export_obj_solid.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "开放壳实心化：补洞 → 统一法线 → 体素重网格，导出可做布尔/体素流程的实心件"}
TOOLS["fix_obj_yup"] = {"file": "fix_obj_yup.py", "runner": "python", "digest": None, "entry": None,
    "purpose": "OBJ 轴向归一：Blender Z-up ↔ 仓库约定 Y-up（height 在 ±Y）"}
TOOLS["measure_arm"] = {"file": "measure_arm.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "手臂剖面测量：沿 +X 看 y 厚度剖面，定位肩/肘/腕的 x —— 关节位置的几何依据"}
TOOLS["decimate_mobile"] = {"file": "decimate_mobile.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "移动档减面：quad decimate 到目标三角数，交付前的档位换算"}
TOOLS["bone_liveness"] = {"file": "bone_liveness.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "骨活性检验：转一根 DEF 骨，统计被驱动顶点的位置——骨在不在肢体里，一眼看穿"}
# ── 12-10：绑定区清空前的抽入（他人石山里的通用件 + 三围量具三件）───────────
TOOLS["detach_hand"] = {"file": "detach_hand.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "把手掌/手指骨权重从裙摆·胯区摘下来，改判给最近的腿/髋骨（--apply 落盘）"}
TOOLS["handskirt"] = {"file": "handskirt.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "量手掌/手指骨权重落在裙摆·胯区的顶点数与占比（判据是「谁带动它」不是几何重叠）"}
TOOLS["leg_halo"] = {"file": "leg_halo.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "腿链关节高度光环渲染，出 3/4 正背两视图，作台账视觉凭证（只读）"}
TOOLS["peak_band"] = {"file": "peak_band.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "40mm 抬脚的峰值边打「分带 + 左右」标签，定位拉伸落点（先验，零成本）"}
TOOLS["pose_pair_delta"] = {"file": "pose_pair_delta.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "两个 blend 同姿态逐顶点位移差；--deg 0 是正对照，不为 0 说明拓扑不同读数无效"}
TOOLS["ik_edge_field"] = {"file": "ik_edge_field.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "IK抬脚40mm后全边排序：--band 复刻 ik_mode_probe 踝带，定位 abs_max 落在哪条边及两端权重"}
TOOLS["ankle_endpoints"] = {"file": "ankle_endpoints.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "踝带内 d>3.69 边的两端顶点坐标与权重（判「错绑」还是「缺过渡带」）"}
TOOLS["ankle_reclaim"] = {"file": "ankle_reclaim.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "踝区错绑纠正：z<zmax 且 shin 占优的顶点改判同侧 DEF-foot（只改权重）"}
TOOLS["ankle_blend"] = {"file": "ankle_blend.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "踝区 foot/shin 权重按 z 渐变（扩 N 环；副作用是 foot_verts 下降，仅作对照）"}
TOOLS["ik_cross_audit"] = {"file": "ik_cross_audit.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "跨侧/胯混合边全量审计：z带、|x|、d 分布，反推所需 pelvis 权重下界"}
TOOLS["thigh_release"] = {"file": "thigh_release.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "按 z 渐变把 thigh 权重让给 pelvis（cz/hw 扫描；已验证对 abs_max 无效，留作对照）"}
TOOLS["lbs_field"] = {"file": "lbs_field.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "手工 LBS 位移场（不依赖 pose 求值），定位 pose.bones.matrix 被约束覆盖时的替代量具"}

TOOLS["topo_gate"] = {"file": "topo_gate.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "白模拓扑准入：臂-裙同壳边密度阈值（全库 14 件分布定阈，不搬单件）"}
TOOLS["topo_probe"] = {"file": "topo_probe.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "拓扑探针：臂-裙同壳边计数与分布原始读数（供 topo_gate 定阈）"}
TOOLS["vis_strain"] = {"file": "vis_strain.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "形变拉伸取证：给指定姿态/模式的顶点应变量打标签出图"}
TOOLS["xside_legs"] = {"file": "xside_legs.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "跨侧对打修正：站在左侧却带右腿骨权重的顶点改判回同侧同名骨（--apply 落盘）"}
TOOLS["body_sheet"] = {"file": "body_sheet.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "三围量具出处六格图（穿衣/剥衣 × 正/侧/45°）：橙=参与计算顶点、环=周长多边形"}
TOOLS["ref_proportions"] = {"file": "ref_proportions.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "同类参考件「可见比例」对照：未绑定源网格的臀/腰周长比，不涉及权重与动作"}

TOOLS["body_metrics"] = {"file": "body_metrics.py", "runner": "blender_script",
                          "digest": None, "entry": "raw",
    "purpose": "三围/腿长唯一量具：本体掩码+该 z 切片 XY 凸包周长+五点中位；--selftest 合成椭圆与 0.937/1.05 缩放负控（误差 0.00%）；无权重时拒量并 WARN"}
TOOLS["body_adjust"] = {"file": "body_adjust.py", "runner": "blender_script",
                        "digest": None, "entry": "raw",
    "purpose": "比例调整器：--leg 做分段 z-warp（总高恒 1.0，躯干反向压缩）改腿长，--waist/--hip 用单一 k(z) 曲线闭环改围长（裙整件按腰口 k 缩放）；输出含给生成器的 --hip-prior"}
TOOLS["anim_shots"] = {"file": "anim_shots.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "动画逐帧出图：按 action:frames 规格渲染 front ortho 序列，供拼对比带"}
TOOLS["skirt_constraint_probe"] = {"file": "skirt_constraint_probe.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "裙摆推离约束适用性：裙×腿 / 裙×躯干分开数（含腰口嵌合），六档姿态 + 推离清零率/间隙/撕裂Δ"}
TOOLS["gen3d_drive"] = {"file": "gen3d_drive.py", "runner": "blender_script",
                        "digest": None, "entry": None,
                        "purpose": "通用 3D 生成驱动：本地参考图 -> WorkBuddy 内置 3D 接口（混元）"}
# 既然改成 Blender 语义，就别让它留在 CLI 表里自相矛盾
_BUCKET_CLI_12_05.pop("gen3d_drive", None)

# ── 12-10：IK 交付验收（四条口径 + 双侧取最差）──────────────────────────────
# blender 带 CLI：`blender -b --factory-startup -P ik_accept.py -- <glb> <out.json> [--mm 40]`。
# 它 2026-12-09 就发源在 .work 里，一直没进 TOOLS（台账读它的 json 也只抄了 L 侧）。
TOOLS["ik_accept"] = {"file": "ik_accept.py", "runner": "blender_script",
                      "digest": ("IK_ACCEPT", "IK_SKIP"), "entry": None,
                      "what": "IK 交付验收四条（跟手/拉伸/闭合/对称），输出双侧结论 res[both]"}

# ── 12-06：判据判别力体检（docs/738 的可复算版）──────────────────────────────
# 只读 reports/*.json，不开 Blender、不读资产字节：审的是「已落盘的判断分不分得开」。
# 走 raw 通用启动器，不单独占子命令（它是体检，不是闸门；同 retire 只报不红）。
TOOLS["discrim_power"] = {"file": "discrim_power.py", "runner": "py", "digest": None,
                          "entry": "raw",
                          "purpose": "判据判别力：命中率/饱和/结构死字段（哪条判据真能分辨两件资产）"}
TOOLS["verdict_audit"] = {"file": "verdict_audit.py", "runner": "py", "digest": None,
                          "entry": "raw",
                          "purpose": "首屏判定出口体检：每条 return 有没有真读数/网格反例，同标签几条来路"}
TOOLS["part_scan"] = {"file": "part_scan.py", "runner": "blender_script", "digest": None,
                      "entry": "raw",
                      "purpose": "易混部位统一摸排：跨类权重/薄片/裙域逐件扫描（2026-12-09 文档）"}
TOOLS["criterion_probe"] = {"file": "criterion_probe.py", "runner": "py", "digest": None,
                            "entry": "raw",
                            "purpose": "判据方向/灵敏度受控扰动标定：已知坏扰动下 worse 该不该亮、剂量是否单调"}
TOOLS["comment_audit"] = {"file": "comment_audit.py", "runner": "py", "digest": None,
                          "entry": "raw",
                          "purpose": "查看器注释体量体检：按文件量注释字数/均长/编号引用，给文本预算一个可复算的口径"}
TOOLS["comment_prune_py"] = {"file": "comment_prune_py.py", "runner": "py", "digest": None,
                            "entry": "raw",
                            "purpose": "Python 注释预算：docstring 只留第一句、整行 # 删掉（指令行保留），只动文本不动代码"}
TOOLS["comment_prune"] = {"file": "comment_prune.py", "runner": "py", "digest": None,
                          "entry": "raw",
                          "purpose": "注释压成「一节一句」：只动文本不动代码，按 spec 保留分节导读与少数硬约束"}
TOOLS["mesh_view"] = {"file": "mesh_view.py", "runner": "py", "digest": None,
                      "entry": "raw",
                      "purpose": "纯 Python 正交着色渲染：无 Blender 时把边界边/非流形边画出来（读数与 obj_peek 同源）"}

TOOLS["bind_views"] = {"file": "bind_views.py", "runner": "blender_file",
                       "digest": ("TILE", "INDEX", "VIEWS"), "entry": "views",
                       "purpose": "姿态矩阵×视角×热力 → 一格一标题的对照表（数字只看被问到那格，没问到的靠这张）"}
TOOLS["repose"] = {"file": "repose.py", "runner": "blender_script",
                   "digest": ("AUDIT after", "EXPORTED", "MANIFEST", "MATERIALS", "SKELETON"), "entry": "repose",
                   "purpose": "姿态重生：A 类只拉直骨架（网格/权重哈希断言不变）+ B 类拿无动作 OBJ 重绑"}


TOOLS["section_compare"] = {"file": "section_compare.py", "runner": "blender_file",
                            "digest": ("SECTION ", "section 找不到"),
                            "entry": "section",
                            "purpose": "横切面对比：沿水平面切开布料、从上往下拍切口，撕裂处会飞出一圈尖刺（ADR §二十.15）"}
TOOLS["section_matrix"] = {"file": "section_matrix.py", "runner": "blender_file",
                           "digest": ("MATRIX ", "matrix 找不到"),
                           "entry": None,
                           "purpose": "多骨×多角度切片矩阵：一次跑完 18 格切片+读数，供一眼扫全（ADR §二十.20）"}

TOOLS["weight_heat"] = {"file": "weight_heat.py", "runner": "blender_file",
                        "digest": ("HEAT ", "weight_heat"),
                        "entry": None,
                        "purpose": "权重/拉伸热力图：固定正交机位出图，证明宽混合是设计、拉伸落在哪（ADR §二十.27）"}
TOOLS["heat_dump"] = {"file": "heat_dump.py", "runner": "blender_file",
                      "digest": ("DUMP ", "heat_dump"),
                      "entry": None,
                      "purpose": "取权重四元组 + 角度阶梯读数，供 heat_figs 出图（ADR §二十.27）"}

TOOLS["weight_diff"] = {"file": "weight_diff.py", "runner": "blender_file",
                        "digest": ("dispHot", "weight_diff", "TOPO_MISMATCH"),
                        "entry": None,
                        "purpose": "四同对照：两版权重同姿势顶点位移差/热边/翻面，抓「和=1 但已塌」（ADR §二十.29）"}

TOOLS["weight_group_audit"] = {"file": "weight_group_audit.py", "runner": "blender_file",
                               "digest": ("WEIGHT_AUDIT|", "DROP_ORPHANS|"),
                               "entry": None,
                               "purpose": "顶点组↔骨对账 + 孤儿组清理 + 形变骨口径影响数/权重和复检（XF_Tools merge 后清场，2026-12-09）"}

TOOLS["script_inventory"] = {"file": "script_inventory.py", "runner": "py",
                             "digest": ("INVENTORY|", "JSON|"),
                             "entry": None,
                             "purpose": "脚本治理三源对账：盘/registry/docs016 差集与状态分类，只读出 JSON/Markdown（2026-12-09）"}

TOOLS["ruler_compare"] = {"file": "ruler_compare.py", "runner": "blender_file",
                         "digest": ("RULER ", "JSON|"), "entry": None,
                         "purpose": "多参数判尺对比：min_edge × 量尺 × bbone × 姿势，出敏感度表（ADR §二十.45）"}

TOOLS["glb_ruler"] = {"file": "glb_ruler.py", "runner": "blender_file",
                      "digest": ("GLB ", "JSON|"), "entry": None,
                      "purpose": "交付口径探针：导出 glb → 重导入 → 同姿势并列 blend/glb 读数（ADR §二十.45 方案 A）"}

TOOLS["weight_bind_probe"] = {"file": "weight_bind_probe.py", "runner": "blender_file",
                              "digest": ("WBPROBE ", "JSON|"), "entry": None,
                              "purpose": "权重绑定诊断：影响数/权重和体检 + 跨骨对 p99.9 + L1 分桶 + 最坏长边（ADR §二十.48）"}

TOOLS["weight_fix_probe"] = {"file": "weight_fix_probe.py", "runner": "blender_file",
                             "digest": ("WBFIX ", "JSON|"), "entry": None,
                             "purpose": "权重修复可用性实验：归一化 / 拉普拉斯平滑，量在 glb 交付口径（ADR §二十.48）"}

TOOLS["long_edge_probe"] = {"file": "long_edge_probe.py", "runner": "blender_file",
                            "digest": ("LONGE ", "JSON|"), "entry": None,
                            "purpose": "跨关节长边定位：按件边长分布 + 长边两端主导骨 + 跨件同坐标重复顶点（ADR §二十.49）"}

TOOLS["long_edge_cut"] = {"file": "long_edge_cut.py", "runner": "blender_file",
                          "digest": ("CUT ", "JSON|"), "entry": None,
                          "purpose": "拓扑侧实验：切 >阈值 长边后量 glb 形变与面数代价（ADR §二十.49）"}

TOOLS["procedural_weight_probe"] = {"file": "procedural_weight_probe.py", "runner": "blender_file",
                                    "digest": ("PROC ", "JSON|"), "entry": None,
                                    "purpose": "算法权重对照：按顶点到骨段距离 exp(-(d/σ)²) 重算权重，验「换权重能否救」（ADR §二十.49）"}

TOOLS["spine_split_probe"] = {"file": "spine_split_probe.py", "runner": "blender_file",
                             "digest": ("SPLIT ", "JSON|"), "entry": None,
                             "purpose": "整链摊派实验：总角均摊到 N 节脊柱后量 glb 形变（回答「要不要整条骨架」）（ADR §二十.50）"}

TOOLS["chain_gate"] = {"file": "chain_gate.py", "runner": "blender_file",
                       "digest": ("CHAIN ", "JSON|"), "entry": None,
                       "purpose": "整链摊派口径读数：总角均摊到 6 节脊柱，glb 上出 p999/ELS/abs + 判词（ADR §二十.51）"}

TOOLS["seam_bone_audit"] = {"file": "seam_bone_audit.py", "runner": "blender_file",
                             "digest": ("SEAMBONE ", "JSON|"), "entry": None,
                             "purpose": "切缝 vs 骨位：缝点最近骨、两侧主导骨、是否与最近骨一致——判「谁没跟上」（ADR §二十.59）"}

TOOLS["seam_audit"] = {"file": "seam_audit.py", "runner": "blender_file",
                        "digest": ("SEAM ", "JSON|"), "entry": None,
                        "purpose": "切缝体检：按件对统计贴合点权重 L1 与摆后间隙，定位白牙落在哪两件（ADR §二十.58）"}

TOOLS["seam_weight_lock"] = {"file": "seam_weight_lock.py", "runner": "blender_file",
                              "digest": ("SEAMLOCK", "Saved|"), "entry": None,
                              "purpose": "拆件切缝权重锁定实验：贴合点权重取平均(+外圈平滑)，压白牙（ADR §二十.54）"}

TOOLS["weight_format_check"] = {"file": "weight_format_check.py", "runner": "blender_file",
                                 "digest": ("WFC ", "JSON|"), "entry": None,
                                 "purpose": "权重格式化体检：≤4 影响 / Σ=1 / 无 0 权 / 已绑 / 组名对骨（blend 与 glb 双尺）（ADR §二十.56）"}

TOOLS["skeleton_chain_check"] = {"file": "skeleton_chain_check.py", "runner": "blender_file",
                                  "digest": ("SKCHK", "JSON|"), "entry": None,
                                  "purpose": "骨架摊派体检：带权重的骨必须挂在带权重骨下，否则引擎转脊柱时臂腿胸冻结（ADR §二十.65）"}

TOOLS["weight_fix_apply"] = {"file": "weight_fix_apply.py", "runner": "blender_file",
                             "digest": ("WFIX ", "Saved|"), "entry": None,
                             "purpose": "权重修复落盘：归一化+拉普拉斯平滑（保 top4），写新 blend（ADR §二十.51）"}

TOOLS["stretch_view"] = {"file": "stretch_view.py", "runner": "blender_file",
                          "digest": ("FOCUS", "Saved"),
                          "entry": None,
                          "purpose": "按判定格出拉伸图（只动一根骨、顶点按最大边比上色），让图与判词对齐（ADR §二十.38）"}

TOOLS["zone_split"] = {"file": "zone_split.py", "runner": "blender_file",
                       "digest": ("ZONE ", "PART ", "→ ", "ARM ", "SKIP "),
                       "entry": None,
                       "purpose": "单壳全身件按主导骨族+高度带切成可测件，破 G1 单件 100%（ADR §二十.33）"}

TOOLS["bind_gate"] = {"file": "bind_gate.py", "runner": "blender_file",
                      "digest": ("G1 ", "G2 ", "G3 ", "G4 ", "GATE", "SECTION"), "entry": "bindgate",
                      "purpose": "绑定存在性闸门：G1 最大件占比/G2 heat 覆盖/G3 死骨/G4 单骨占比（抓假绿）"}

# ── 12-07：形态档案与四边面重展（docs/1077、1097）────────────────────────────
# 三个都不占 run.py 子命令：asset_profile 是逐件 sidecar，quad_seam/xatlas_quad 是
# 四边面路线对照脚本（结论已进 docs/1077，留给下一件复算）。登记只为让「盘上有、台账无」
# 的增量归零，不改变调用方式（entry=None / raw）。
TOOLS["asset_profile"] = {"file": "asset_profile.py", "runner": "blender_file",
                          "digest": None, "entry": None,
                          "purpose": "一件资产的形态档案：壳数/壳大小/T姿/UV 岛/texel 密度/超长骨 → sidecar JSON"}
TOOLS["quad_seam"] = {"file": "quad_seam.py", "runner": "blender_script", "digest": None,
                      "entry": "raw",
                      "purpose": "四边面 OBJ 重展：焊接 → 可见性缝 → 逐岛圆盘补缝 → 密度归一（占用 76.3%）"}
TOOLS["xatlas_quad"] = {"file": "xatlas_quad.py", "runner": "py", "digest": None,
                        "entry": "raw",
                        "purpose": "四边面 OBJ 三角化后跑 xatlas，量占用/自重叠/密度（对照线，占用 56.7%）"}
TOOLS["gate_snap"] = {"file": "gate_snap.py", "runner": "py", "digest": None, "entry": None,
                      "purpose": "闸门对拍：拍输出快照 / 改完逐字比（耗时与绝对路径归一化，判据文本一字不动）"}
TOOLS["ledger"] = {"file": "ledger.py", "runner": "py", "digest": ("ledger",),
                   "entry": "ledger",
                   "purpose": "账仓健康读数：脏件分类 / 已跟踪却不在盘的件 / RED·YELLOW 判词（D11）"}
TOOLS["freeze"] = {"file": "freeze_prune.py", "runner": "py", "digest": ("freeze_prune",),
                   "entry": "freeze",
                   "purpose": "三份冻结名单的体检与裁剪：缺项率判失真 / --prune 逐行删已失效条目（D12）"}
TOOLS["gate_cache"] = {"file": "gate_cache.py", "runner": "module", "digest": None, "entry": None,
                       "purpose": "判词缓存：六仓 (HEAD,status) 指纹一致就复用上次输出（按闸门收窄到它真读的仓）"}
TOOLS["fsmemo"] = {"file": "fsmemo.py", "runner": "module", "digest": None, "entry": None,
                   "purpose": "进程内目录快照：一次体检里目录只 scandir 一遍，写/删/改名即整表失效（doctor 专用）"}
TOOLS["fastast"] = {"file": "fastast.py", "runner": "module", "digest": None, "entry": None,
                    "purpose": "AST 复用：按内容 sha 一只文件只 parse 一次、一棵树只 walk 一次（6 条 AST 规则共用）"}
TOOLS["skel_readout"] = {"file": "skeleton_readout.py", "runner": "blender_script",
                         "digest": ("SKEL ",), "entry": "skel",
                         "purpose": "骨骼读数：蒙皮骨 rest/逐件权重/镜像基线 → 可 diff 的 sidecar（改骨、挪权重在 JSON 里看得见）"}
TOOLS["joints_from_skeleton"] = {"file": "joints_from_skeleton.py", "runner": "blender_script",
                                 "digest": ("joints_from_skeleton",), "entry": None,
                                 "purpose": "从现成骨架(Tripo FBX/GLB)反解 smart_metarig 的 joints.json——替代 smart_joints 里调 ARP AI exe 那一步；42 骨 GLB 系谱走 --yaw/--swap 逃生舱（docs/2026-12-08-joints_from_skeleton）"}

# ── 12-07：绑定后一键回归与出图底座（docs/1067 §绑定后）────────────────────
# 两个都由绑定技能包直接点名（`python3 _rigcheck/postbind_suite.py` /
# `papers/*` 里 `import shotlib`），不占 run.py 子命令；登记只为让
# toollint 规则 17「新增未收编」归零，调用方式不变。
TOOLS["verdict_map"] = {"file": "verdict_map.py", "runner": None, "digest": None,
                         "entry": None,
                         "purpose": "六档 QA 结论归一（docs/1157）：把 contract/view/gate/suite/W0 的散装判词映射成 pass/conditional pass/untested/na/fail/input_error，只读不改 rc"}
TOOLS["postbind_suite"] = {"file": "postbind_suite.py", "runner": "py", "digest": None,
                           "entry": None,
                           "purpose": "绑定后「无脑跑一轮」总编排：9 阶段顺序与判词归属写死一次，致命 FAIL 退 1，出 suite.json/suite.md"}
TOOLS["shotlib"] = {"file": "shotlib.py", "runner": None, "digest": None, "entry": None,
                    "purpose": "Blender 侧出图公共底座（相机/清 basis/取景并集/剪影/拼图唯一实现 + 出图清单 manifest），papers 三脚本共用"}
TOOLS["shot_audit"] = {"file": "shot_audit.py", "runner": "py", "digest": ("SHOT_AUDIT",),
                       "entry": None,
                       "purpose": "出图清单体检/两轮比对：png↔manifest 覆盖、像素指纹、blend 血缘、机位；--compare 分「几何变/换 blend/机位变」"}
TOOLS["bind_priority"] = {"file": "bind_priority.py", "runner": "blender_file",
                          "digest": ("PRIORITY ", "PRIORITY_OUT"), "entry": None,
                          "purpose": "绑定对象优先级：S0 骨架对齐 + P0 皮肤/P1 内层/P2 外层/P3 饰品/P4 装饰的分级与违规（同壳跨中线判 SHELL_MIXED）"}
TOOLS["seam_core"] = {"file": "seam_core.py", "runner": None, "digest": None, "entry": None,
                      "purpose": "切袖缝三条几何口径 + 缝长统计的唯一实现（纯 numpy），sleeve_seam_probe/cut 共用"}


def tool_file(name: str) -> str:
    """按台账键取文件名；未知键直接 KeyError，逼调用方登记。"""
    return TOOLS[name]["file"]


# ── deliver 出库链三向映射（R15-F2/F9）─────────────────────────────────────
# 出库链里「探针 → 报告文件名后缀 → manifest 参数」三处原本各写各的（cmd_deliver 拼路径、
# manifest argparse 另定义 —— 字符串契约无共享 schema，探针改字段就静默丢块）。
# 收进这张表：cmd_deliver 从这拼报告名与 manifest 参数，doctor 的 deliver-contract 检查
# 校验「probe 在 TOOLS 里 / report 后缀不撞 / manifest_flag 确实在 manifest argparse 中」。
# 注：bind 不是文件而是 check_bind 的裁决字符串，不走本表（deliver 里单列）。
DELIVER_CHAIN = [
    # 拆件闸排第一：`skillxref` ④ 点过名——deliver 链原来不含拆件闸，U1 第 3 步 FAIL 也照交。
    {"role": "split",  "probe": "split_gate",   "report": "split",  "manifest_flag": "--split"},
    {"role": "gate",   "probe": "glb_gate",     "report": "gate",   "manifest_flag": "--gate"},
    {"role": "deform", "probe": "probe_deform", "report": "deform", "manifest_flag": "--probe"},
    # R21-F2：anim 环权威读数源 = glb_probe --probe anim（交付件是 GLB，blend 侧动作集
    # 与导出后的 GLB 动作集不重合——test_anim_side.py 实测 14/40 覆盖 + 4 幻影名）。
    {"role": "anim",   "probe": "glb_probe",    "report": "anim",   "manifest_flag": "--anim"},
]

# ── 2026-12-09 批量收编：纯 Python 未收编件（runner=py，digest 暂 None，entry None）──
# 只补台账不改行为；日后各自有稳定判词再补 digest、有子命令再补 entry。
TOOLS["align_workbench"] = {"file": "align_workbench.py", "runner": "py", "digest": None, "entry": None,
                           "purpose": "生成「分件对位工牌·图版」单文件 HTML（免 OBJ 兜底）。"}
TOOLS["baseline_readings"] = {"file": "baseline_readings.py", "runner": "py", "digest": None, "entry": None,
                             "purpose": "同一批次取健康基线 + 待验证资产的 C6 读数（跑表当场落盘，不吃旧数据）。"}
TOOLS["check_path_literals"] = {"file": "check_path_literals.py", "runner": "py", "digest": None, "entry": None,
                               "purpose": "源码路径字面量告警：reports/shots、reports/visual_proof、reports/vrt。"}
TOOLS["compact_glb"] = {"file": "compact_glb.py", "runner": "py", "digest": None, "entry": None,
                       "purpose": "把 GLB 里没被引用的 bufferView/accessor/image 剥掉，重建 BIN。"}
TOOLS["dual_evidence_audit"] = {"file": "dual_evidence_audit.py", "runner": "py", "digest": None, "entry": None,
                               "purpose": "双写并行验证：旧读法 vs view_evidence 新读法。"}
TOOLS["enrich_shot_manifest"] = {"file": "enrich_shot_manifest.py", "runner": "py", "digest": None, "entry": None,
                                "purpose": "给已有 shot_manifest 加法补 view_evidence/check_meta。"}
TOOLS["hair_attr"] = {"file": "hair_attr.py", "runner": "py", "digest": None, "entry": None,
                     "purpose": "hair 归属规则（ANG 可配置，默认 50°）。语义见 docs/1128。"}
TOOLS["head_align_apply"] = {"file": "head_align_apply.py", "runner": "py", "digest": None, "entry": None,
                            "purpose": "U1c 头件对位的通用入口：前置检测 → 反推 → 报告（平均倍数/位移/是否非等比）"}
TOOLS["head_align_report"] = {"file": "head_align_report.py", "runner": "py", "digest": None, "entry": None,
                             "purpose": "头件对位「审计单」：图上带数值/标尺/坐标轴/图例，不只靠颜色"}
TOOLS["head_align_search"] = {"file": "head_align_search.py", "runner": "py", "digest": None, "entry": None,
                             "purpose": "U1c 头件对位海选：先量立绘头部框，再量模型头部框，再反推缩放/位移"}
TOOLS["head_align_viz"] = {"file": "head_align_viz.py", "runner": "py", "digest": None, "entry": None,
                          "purpose": "U1c 对位：锚点检测 + 把怎么算的画出图"}
TOOLS["loc_budget"] = {"file": "loc_budget.py", "runner": "py", "digest": None, "entry": None,
                      "purpose": "截图簇行数预算账本（T0 的一部分，纯 python，不开 Blender）"}
TOOLS["manifest_check"] = {"file": "manifest_check.py", "runner": "py", "digest": None, "entry": None,
                          "purpose": "breadth_manifest/1 闭环检查（ADR §十八.5）：切换 klass_for 前必须全绿。"}
TOOLS["proof_marks"] = {"file": "proof_marks.py", "runner": "blender_file", "digest": None, "entry": None,
                       "purpose": "把超线边打成红点再出图（取证：同一机位、同一姿势）"}
TOOLS["repack_export"] = {"file": "repack_export.py", "runner": "py", "digest": None, "entry": None,
                         "purpose": "把重打包结果落成文件：新 UV + 重烘焙贴图，导出到独立目录，绝不动原件。"}
TOOLS["rig_gate"] = {"file": "rig_gate.py", "runner": "py", "digest": None, "entry": None,
                    "purpose": "判据聚合器：读各层 --out 的 json，合成一份带「层:原因」的 report。"}
TOOLS["shell_list_audit"] = {"file": "shell_list_audit.py", "runner": "py", "digest": None, "entry": None,
                            "purpose": "核「壳清单」与源 OBJ 是否同源，并复核 P1/P2/P5。"}

# ── 2026-12-09 批量收编（二）：有 __main__ 的 Blender 探针（runner=blender_script，digest 暂 None）──
# 依据：文件里有 __main__ 且不依赖外部 --blend；无 __main__ 的 7 件留待人工确认后再登记。
TOOLS["apply_align_card"] = {"file": "apply_align_card.py", "runner": None, "digest": None, "entry": None,
                            "purpose": "把 align-workbench 导出的卡落到 Blender（通用版）。"}
TOOLS["arm_mirror_fix"] = {"file": "arm_mirror_fix.py", "runner": "blender_file", "digest": None, "entry": None,
                          "purpose": "用左臂镜像修复右臂 DEF 骨（Rigify DEF 层）"}
TOOLS["bone_align_audit"] = {"file": "bone_align_audit.py", "runner": "blender_file", "digest": None, "entry": None,
                            "purpose": "骨-网格对齐度体检（骨在不在肉里）"}
TOOLS["bone_geom_audit"] = {"file": "bone_geom_audit.py", "runner": "blender_file", "digest": None, "entry": None,
                           "purpose": "骨架几何体检：左右骨长不对称 + 骨链断开"}
TOOLS["deform_extreme_probe"] = {"file": "deform_extreme_probe.py", "runner": "blender_script", "digest": None, "entry": None,
                                "purpose": "极限姿态下的形变体检（Blender 入口，只读）。"}
TOOLS["head_hair_fit"] = {"file": "head_hair_fit.py", "runner": "py", "digest": None, "entry": None,
                         "purpose": "头件与 T-pose 原图的头发轮廓拟合（通用工具）。"}
TOOLS["neck_ramp"] = {"file": "neck_ramp.py", "runner": "blender_file", "digest": None, "entry": None,
                     "purpose": "颈部过渡带重建：把 head 件里「跨整条脊柱」的宽混合换成 004→005→006 的单链斜坡。"}
TOOLS["pis_probe"] = {"file": "pis_probe.py", "runner": "blender_file", "digest": None, "entry": None,
                     "purpose": "姿态插值平滑度（PIS）探针：中点姿态形变 vs 两端形变的线性平均。"}
TOOLS["seam_band_probe"] = {"file": "seam_band_probe.py", "runner": "blender_file", "digest": None, "entry": None,
                           "purpose": "切缝权重台阶的量化 + 「窄带重分配」离线试算（不改文件）"}
TOOLS["section_snapshot"] = {"file": "section_snapshot.py", "runner": "blender_file", "digest": None, "entry": None,
                            "purpose": "切面出图的现状快照（改口径前先钉一张基线）"}
TOOLS["shot_compare"] = {"file": "shot_compare.py", "runner": "blender_script", "digest": None, "entry": None,
                        "purpose": "固定相机对比报告（基准版 vs 重绑版）"}
TOOLS["side_sanitize"] = {"file": "side_sanitize.py", "runner": "blender_file", "digest": None, "entry": None,
                         "purpose": "清掉「分侧件」里的对侧骨权重（跨侧串权）"}
TOOLS["sleeve_isolate"] = {"file": "sleeve_isolate.py", "runner": "blender_file", "digest": None, "entry": None,
                          "purpose": "袖口壳隔离试验：整壳只跟臂链，消除跨躯干撕扯"}
TOOLS["uv_pack_groups"] = {"file": "uv_pack_groups.py", "runner": "blender_script", "digest": None, "entry": None,
                          "purpose": "把切好的组 OBJ 逐组重打包到 0–1，不重展 UV。"}
TOOLS["uv_weld_pack"] = {"file": "uv_weld_pack.py", "runner": "blender_script", "digest": None, "entry": None,
                        "purpose": "先按 0.1mm 量化焊重合顶点，再把组 UV pack 到 0–1（不重展）。"}
TOOLS["weight_slot_fix"] = {"file": "weight_slot_fix.py", "runner": "blender_file", "digest": None, "entry": None,
                           "purpose": "热区带权重平滑（「错骨小格」重分配）"}
TOOLS["deliver_snapshot"] = {"file": "deliver_snapshot.py", "runner": "py", "digest": ("SNAPSHOT",), "entry": None,
                            "purpose": "deliver 四环读数现状快照：改 deliver 前钉基线，改完 --check 判零漂移"}
TOOLS["sheet_usage"] = {"file": "sheet_usage.py", "runner": "py", "digest": ("台账",), "entry": None,
                         "purpose": "拼图版式用量台账汇总：按 caller 数 sheet.py 出了多少张（频率不再靠数文件）"}
TOOLS["deliver_shots_audit"] = {"file": "deliver_shots_audit.py", "runner": "py", "digest": ("交付现状图",), "entry": None,
                               "purpose": "交付现状图体检：contact sha / 账 / asset.json 三方对得上（补 shot_audit 扫不到的那块）"}
TOOLS["deliver_whitelist"] = {"file": "deliver_whitelist.py", "runner": "py", "digest": ("交付现状图",), "entry": None,
                                "purpose": "老件重交付白名单：每件今天过不过拆件闸（GLB + 源 blend 都实测），决定补图分母"}

# ── 2026-12-09 批量收编（三）：剩余 7 件，runner 按 docstring 的 blender 调用式判定 ──
# 带 x.blend 的用 blender_file；--factory-startup 的用 blender_script。
TOOLS["frame_heat"] = {"file": "frame_heat.py", "runner": "blender_file", "digest": None, "entry": None,
                      "purpose": "指定动作帧的「边长伸长」热力证据图（逐顶点色 = 相邻边最大伸长 mm）"}
TOOLS["group_color"] = {"file": "group_color.py", "runner": "blender_script", "digest": None, "entry": None,
                       "purpose": "把按壳清单切出的组 OBJ 逐组涂纯色，渲四视图（P6 目检件）。"}
TOOLS["leg_probe"] = {"file": "leg_probe.py", "runner": "blender_file", "digest": None, "entry": None,
                     "purpose": "腿姿可靠性探针：摆单骨（可多根）→ 全 62 件边长伸长扫描 + 热力/素模各一张。"}
TOOLS["mirror_band"] = {"file": "mirror_band.py", "runner": "blender_file", "digest": None, "entry": None,
                       "purpose": "把髋部带的权重按 X=0 镜像（近邻匹配）+ 归一，验左右对称性有没有回到一条线。"}
TOOLS["param_sweep"] = {"file": "param_sweep.py", "runner": "blender_file", "digest": None, "entry": None,
                       "purpose": "单进程内批量扫「空间平滑」参数，按客观读数选最佳档"}
TOOLS["part_zone_rebind"] = {"file": "part_zone_rebind.py", "runner": "blender_file", "digest": None, "entry": None,
                            "purpose": "只对指定件按白名单重算距离权重（历史件 A/B 取证用）"}
TOOLS["shell_map"] = {"file": "shell_map.py", "runner": "blender_script", "digest": None, "entry": None,
                     "purpose": "连通壳着色渲染（分件图实证）"}

# ── 2026-12-09 增量收编（分件/UV/pose 线；docs/016 均有索引行）────────────────
# 这 16 件是规则 17「新增未收编」红项：均为直跑件（entry=None，非 run.py 子命令）。
# runner 按代码实测：9 个 blender 件都在已打开场景上操作 bpy.data.objects、不自行开文件
# （blender -b <blend> --python），故 blender_file；heat_figs/plot_sweep 虽无 __main__ 守卫，
# 但模块顶层即 argparse/argv 直跑且不碰 bpy，归 py（docs/016 的「lib」是分类列不是 runner）。
TOOLS["asset_index"] = {"file": "asset_index.py", "runner": "py", "digest": None, "entry": None,
                       "purpose": "资产素材索引 / 槽位审计 / 分件图专属检查 / 重复几何检测"}
TOOLS["breadth_ab"] = {"file": "breadth_ab.py", "runner": "blender_file", "digest": None, "entry": None,
                       "purpose": "件级宽/窄白名单 A/B：用判据同款探针给每个布件测两档真实读数（ADR §十八 §4/§5）"}
TOOLS["cache_drift"] = {"file": "cache_drift.py", "runner": "py", "digest": None, "entry": None,
                       "purpose": "整链复核 vs A/B 缓存：逐件漂移 + 突发保护（ADR §十八.6）"}
TOOLS["fit_probe"] = {"file": "fit_probe.py", "runner": "blender_file", "digest": None, "entry": None,
                     "purpose": "骨-网格兼容性体检（预警器，不是裁判）"}
TOOLS["heat_figs"] = {"file": "heat_figs.py", "runner": "py", "digest": None, "entry": None,
                     "purpose": "读 heat_data.json 出热力图（PIL，系统 python 直跑）"}
TOOLS["part_join"] = {"file": "part_join.py", "runner": "blender_file", "digest": None, "entry": None,
                     "purpose": "U1d 分件装配通用工具：开口环配对→桥接→复测→审计单"}
TOOLS["part_sheet"] = {"file": "part_sheet.py", "runner": "py", "digest": None, "entry": None,
                      "purpose": "part_suite 的图册：图+数据卡，按难度/空间关系排序（系统 python，要 PIL）"}
TOOLS["part_suite"] = {"file": "part_suite.py", "runner": "blender_file", "digest": None, "entry": None,
                      "purpose": "按部位跑标准测试动作：固定顺序、自动隔离、出读数+出图素材"}
TOOLS["plot_sweep"] = {"file": "plot_sweep.py", "runner": "py", "digest": None, "entry": None,
                       "purpose": "读 sweep_full.json 画 p99.9 拉伸/尖峰扫描图（matplotlib Agg，系统 python）"}
TOOLS["pose_evidence"] = {"file": "pose_evidence.py", "runner": "blender_file", "digest": None, "entry": None,
                       "purpose": "同机位摆一根骨：出图+逐件分布读数（历史推演取证用）"}
TOOLS["preflight"] = {"file": "preflight.py", "runner": "py", "digest": None, "entry": None,
                      "purpose": "跑表前硬前置：截图判据链回归全绿才算可跑表"}
TOOLS["preview_parts"] = {"file": "preview_parts.py", "runner": "blender_file", "digest": None, "entry": None,
                        "purpose": "分件/拆除预览：对象/壳/面集三模式+三视图原生拼图（--shell-def face|v…）"}
TOOLS["region_rebind"] = {"file": "region_rebind.py", "runner": "blender_file", "digest": None, "entry": None,
                         "purpose": "按肢体分区重绑整模权重（不依赖件名白名单）"}
TOOLS["split_risk"] = {"file": "split_risk.py", "runner": "blender_file", "digest": None, "entry": None,
                      "purpose": "拆件前的结构风险体检（只报数，不判语义）"}
TOOLS["stress_shot"] = {"file": "stress_shot.py", "runner": "blender_file", "digest": None, "entry": None,
                       "purpose": "极限姿态特写：把 walk 循环换不出来的破绽用深折姿态逼出来"}
TOOLS["suspect_render"] = {"file": "suspect_render.py", "runner": "py", "digest": None, "entry": None,
                          "purpose": "可疑件定位渲染：把拓扑缺陷投影成图，供人目检/圈选局部重试"}
TOOLS["skirt_collide"] = {"file": "skirt_collide.py", "runner": "blender_script", "digest": None, "entry": "raw",
                          "purpose": "裙-腿 BVH 穿模探针：island 裙面 + legs= 腿面缓存 + rest/pose 双测出 delta"}
TOOLS["skirt_weight_clip"] = {"file": "skirt_weight_clip.py", "runner": "blender_script", "digest": None, "entry": "raw",
                              "purpose": "把自动裙骨权重裁回裙片岛；--takeover 清旧硬绑（PROTECT 腿部链不动）"}
TOOLS["skirt_autobone"] = {"file": "skirt_autobone.py", "runner": "blender_script", "digest": None, "entry": "raw",
                           "purpose": "无头跑 ColeHu 裙骨插件：岛筛裙片→8 链×4 节，导出带 AutoSkirt 的 GLB"}
TOOLS["semantic_bind_audit"] = {"file": "semantic_bind_audit.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                "purpose": "岛级语义体检：裙摆绑手骨（SKIRT_ON_ARM）/头绑腿（HEAD_ON_LEG），一次扫全库"}

TOOLS["stride_probe"] = {"file": "stride_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
                         "purpose": "分腿探针：±0.6D 分腿 + 单挪本侧足 IK，逐顶点对本侧足骨 pose∘rest⁻¹ 残差（比站立口径灵敏约 3×）"}
TOOLS["foot_scale_probe"] = {"file": "foot_scale_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
                             "purpose": "足区对角线归一口径：分腿 ±0.6D 抬脚 0.15D，输出 p99/D 供跨尺寸比较"}
TOOLS["foot_dual_probe"] = {"file": "foot_dual_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
                            "purpose": "足部双口径：shipped（B-Bone 生效）与 lbs（关段纯 LBS）同件对照，附 e_full 量化 B-Bone 干扰"}
TOOLS["bbone_strip_test"] = {"file": "bbone_strip_test.py", "runner": "blender_script", "digest": None, "entry": "raw",
                             "purpose": "B-Bone 剥离单侧实验：原状 vs bbone_segments=1 的 e_own/e_full 对照，验证关段后 e_full→0"}

TOOLS["cross_contrib_probe"] = {"file": "cross_contrib_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                "purpose": "足区跨侧贡献 D_cross=|p_all−p_same|：纯权重项，干净件恒 0，与足骨段数/B-Bone 无关"}
TOOLS["foot_cross_repair"] = {"file": "foot_cross_repair.py", "runner": "blender_script", "digest": None, "entry": "raw",
                              "purpose": "足区跨侧权重定点修复：关段量 D_cross→移对侧组→本侧归一→限 4 影响，APPLY=1 落盘"}

TOOLS["foreign_weight_probe"] = {"file": "foreign_weight_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                 "purpose": "肢体异链权重探针 REGION=foot|hand：D_foreign=|p_all−p_local| + 三桶质量（对侧/他肢/躯干），"
                                            "run_probe() 返 dict 供 run.py wforeign 与参照回归共用"}
TOOLS["hand_dead_probe"] = {"file": "hand_dead_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
                            "purpose": "手区响应归因 SIDE/DISP：走 rigify 控制骨平移，量盒内顶点位移，反查不动顶点的实际绑定；"
                                       "用于区分「本链赋权少」与「本链零权重、几何被别人接管」"}
TOOLS["foreign_clean"] = {"file": "foreign_clean.py", "runner": "blender_script", "digest": None, "entry": "raw",
                          "purpose": "异链权重定点清理 REGION/SIDE/APPLY：按质量（非残差）移对侧+他肢→归一→空则回填锚骨，"
                                     "与探针共用 local 定义，专治「修完不绿」的个位数漏点"}

TOOLS["src_vs_bind"] = {"file": "src_vs_bind.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "源件/绑定件同口径形状差：裆高、可见腿长拉长比、臂高、逐层宽度差（顶点不配对，只走形状）"}
TOOLS["anthropometry"] = {"file": "anthropometry.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "未绑定源网格人体测量：头高/肩宽/裆高/膝/踝/臀腰围，对参考带只做 sanity 不入闸"}
TOOLS["script_audit"] = {"file": "script_audit.py", "runner": "python", "digest": None, "entry": "raw",
    "purpose": "工具仓现状盘点：脚本数/LOC、函数体哈希副本组、入口方言、台账覆盖；出 reports/script_unify.json"}
TOOLS["script_snapshot"] = {"file": "script_snapshot.py", "runner": "python", "digest": None, "entry": "raw",
    "purpose": "重构安全绳：7452 个函数体哈希 + 关键读数快照，--check 报 CHANGED/MISSING/READOUT 漂移"}
TOOLS["hand_fit"] = {"file": "hand_fit.py", "runner": "blender_script", "digest": None, "entry": "raw",
    "purpose": "手部骨-顶点错配：hand 骨 head 到权重质心距离 + >0.5/>0.2 覆盖计数"}

TOOLS["mesh_struct"] = {"file": "mesh_struct.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "网格结构统计：壳/开口/非流形 + 每带环距与可容纳带宽(need=ring×disp/target) + 权重硬切边分带"}

TOOLS["spine_probe"] = {"file": "spine_probe.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "躯干骨对硬切的只读定位：骨对/左右/壳/z 跨度/边长/worst 明细（先不动权重）"}
TOOLS["spine_blend"] = {"file": "spine_blend.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "脊柱相邻两段建单带渐变（只改权重，走 add REPLACE）"}
TOOLS["spine_chain"] = {"file": "spine_chain.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "脊柱链每处骨交界 ±band 线性重分配，--only 可只对指定交界建带（只改权重，段内不动）"}
TOOLS["lbs_bend"] = {"file": "lbs_bend.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "手工 LBS 位移场量具：上半身绕枢轴旋 X，出 d_p99/d_max/over_3.69 与最差边两端权重"}
TOOLS["arm_torso_probe"] = {"file": "arm_torso_probe.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "臂×躯干硬切边只读定位：骨对/左右/壳/跨度/判 ring|strip，可导 npz"}
TOOLS["head_reclaim"] = {"file": "head_reclaim.py", "runner": "blender_script", "digest": None, "entry": None,
    "purpose": "头部高程却被绑在 shoulder/upper_arm 的顶点改判回颈/头骨（只改权重，按 0.859H 分 spine.005/006）"}

# 2026-12-11：零骨架建骨线此前无台账（TOOLS/run.py/skill 全 0），precommit 一直判"未收编"，
# 结果是这条线没人走、有人手搓。入口统一收在 run.py skel（U2 前置）。
TOOLS["rig_build_tpose"] = {"file": "rig_build_tpose.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "T-pose 分件基座 → 手臂骨位（分件跨度认件，医学比例只取段间比例不取绝对长度）"}
TOOLS["rig_build_lian"] = {"file": "rig_build_lian.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "[DEPRECATED 2026-12-11] 与 rig_from_obj + joints_from_skeleton 重复；仅留作对照，不得作为建骨入口"}
TOOLS["rig_from_obj"] = {"file": "rig_from_obj.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "单件手臂链兜底（网格侧）：剖面定肩/腕（厚度≤0.085H、段内最薄）+ 回归臂轴；肘按比例注入并标注"}
TOOLS["joint_prior"] = {"file": "joint_prior.py", "runner": "lib",
    "digest": None, "entry": None,
    "purpose": "关节落点口径模块：肘 0.560 / 膝 0.499（按肢体内部比例，不按 z 高度），容差 ±0.10"}
TOOLS["pose_render"] = {"file": "pose_render.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "指定姿态/帧出多视图（u2-bind-core 第 2 步取证）；出图口径归 shotlib"}

TOOLS["rig_stub"] = {"file": "rig_stub.py", "runner": "blender_script",
    "digest": None, "entry": "raw",
    "purpose": "凭空立骨：biped 19 骨 / chain n 段，关节全部由网格测量派生（docs/1073）；stub:true 不宣称 humanoid 合规"}

TOOLS["importability_audit"] = {"file": "importability_audit.py", "runner": "python", "digest": None, "entry": "raw",
    "purpose": "全仓脚本可 import 性审计：GUARDED/BARE_MAIN/RUNNER/LIBRARY/NOMAIN + 顶层裸取 argv 标记，只读"}

TOOLS["glb_rig_probe"] = {"file": "glb_rig_probe.py", "runner": "py",
    "digest": None, "entry": "raw",
    "purpose": "同源带骨件关节实测（只解析 glb JSON，不起 Blender）：肩/肘/腕的 d 与上下臂占比，网格侧兜底的真值源"}

TOOLS["part_retarget"] = {"file": "part_retarget.py", "runner": "blender_script",
    "digest": None, "entry": "retarget",
    "purpose": "权重改派：把被外链骨吃掉的权重按距离场收回指定骨链，质量守恒；扭骨默认不作目标（§二十.168）"}

TOOLS["dupfunc_scan"] = {"file": "dupfunc_scan.py", "runner": "python", "digest": None, "entry": "raw",
    "purpose": "函数体级重复实现现算扫描（同名+归一化体哈希），对 core/riglib 已有同名函数标 HOISTED，只读"}
TOOLS["samename_scan"] = {"file": "samename_scan.py", "runner": "python", "digest": None, "entry": "raw",
    "purpose": "同名函数分叉扫描：体近似但不同 → SPLIT，按改动行数分 LOGIC/COSMETIC/ENTRY，抓「一份修了另一份没跟上」，只读"}
TOOLS["capability_scan"] = {"file": "capability_scan.py", "runner": "python", "digest": None, "entry": "raw",
    "purpose": "能力画像扫描：按 core.*/bpy.ops/modifier/产出/量纲的原子集合成簇，抓「同能力不同实现」；另出能力族分布与共享层接入率（裸脚本 246 件）"}

TOOLS["hair_arc"] = {"file": "hair_arc.py", "runner": "lib",
    "digest": None, "entry": None,
    "purpose": "发束脊线参数化唯一实现：pos_at(折线, 归一参数) 取点（标量/数组）、arc_param(折线, 顶点) 投影取弧长；原 hair_bind/hair_bind2/hair_lock 各写一遍"}
