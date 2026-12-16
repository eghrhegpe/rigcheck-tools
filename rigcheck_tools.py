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
    "devcheck": {
        "file": "devcheck.py", "runner": "python", "entry": "raw", "digest": None,
        "purpose": "开发环境只读预检：按试用、工具开发、全资产列出缺项；资产档回报六仓提交和 Blender 版本。",
    },
    "heat_legend": {
        "file": "heat_legend.py", "runner": "python", "digest": ("LEGEND ",),
        "doc": "1003",
        "what": "位移热力图色标条（图例），直接 import core/heat_palette，确保与 bind_views 热力同源",
        "purpose": "位移热力图色标条（图例）：与 core/heat_palette 同源"},


    "skirt_densify_hem": {"file": "skirt/skirt_densify_hem.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "skirt_densify_hem.py — 裙摆区域按 z 带做均匀加密（对照实验，复用 densify_core）"},
    "skirt_depth_frames": {"file": "skirt/skirt_depth_frames.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "逐帧穿深与超阈点数（与求解器同口径），用于跨版本全帧回归。"},





    "skirt_edge_heat": {"file": "skirt/skirt_edge_heat.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "skirt_edge_heat.py — 把异常边（边长比 >THR）标回模型上，出热力图"},




    "skirt_merge_best": {"file": "skirt/skirt_merge_best.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "两套解按切点融合：f<=CUT 用源版本，f>CUT 用当前文件。"},




    "skirt_weight_smooth": {"file": "skirt/skirt_weight_smooth.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "skirt_weight_smooth.py — 对裙摆区域做权重拉普拉斯平滑（改变应变场的唯一便宜杠杆）"},
    "skirt_wpattern": {"file": "skirt/skirt_wpattern.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "链内纵向权重图案重设计（低维乘性因子，不跨链、不新增骨骼）。"},
    "skirt_zero_cross": {"file": "skirt/skirt_zero_cross.py", "runner": "blender_file", "digest": ("ZERO|", "Traceback"),
        "purpose": "穿零检查：面被压穿过零面积且与 1 环邻面反目（相对自法线过 90° 不够，整片一起转会假阳）"},
    "mutation": {"file": "mutation.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "注入式反证守卫：证明「注入真的发生过」——防止改错位置后测试仍绿，把空转读成反证通过"},
    "import_smoke": {"file": "import_smoke.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "导入可达性：逐个 import 族包，区分 OK / SKIP(needs bpy) / FAIL（AST 证明不了装没装上）"},
    "evidence_summary": {"file": "evidence_summary.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "证据摘要五态（EXECUTED/UNPROVEN/SKIPPED/FAILED/NOT_INTEGRATED），状态由探测得出，棘轮防新增未接入"},
    "term_lint": {"file": "term_lint.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "术语歧义 lint：裸「岛」/裸「canonical」/旧别名「指针件」只拦新增行（017/1069）；全量按文件计数棘轮，超基线退 1"},
    "doc_scale": {"file": "doc_scale.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "文档规模预算：docs+skills 总行数/现役行数只减不增棘轮，超基线退 1；--write-baseline 重冻"},
    "skip_audit": {"file": "skip_audit.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "skip 债四分类（environmental/temporary/obsolete/unclassified）+ skip-until 期限 + 伪 skip 检出"},
    "hook_integrity_check": {"file": "hook_integrity_check.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "门禁真的在 Git 执行路径里：resolved/installed/executable/invoked 四级，抓「装了但没被调用」"},
    "cleanroom_audit": {"file": "cleanroom_audit.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "干净检出三判据：第三方 import 须 requirements 声明 / 测试裸名 import 须自举 / 依赖件须入库；--check 供 CI，--write 下调基线"},
    "shot_report": {"file": "shot/shot_report.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "渲染帧→报告图：自动裁主体、metrics 角标、缺陷热区投影点、部位框标注"},
    "skeleton_link": {"file": "skeleton_link.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Tripo 扁平骨架缝回语义父骨（10 条边，保世界矩阵），导出 GLB；--groups legs|arms 归因"},
    "batch_link_probe": {"file": "batch_link_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "15 件批量缝合+前后三项读数（转根脚/转腿脚/转脊柱手）对比"},
    "pose_probe": {"file": "pose/pose_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按槽位转一根骨，量骨尾/下游/顶点位移，判 NOT_FOUND/NO_WEIGHT/NO_FOLLOW/ROOT_NO_LEG/PASS"},
    "rename_apply": {"file": "rename_apply.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按槽位表把骨与顶点组改成 vrm1/mmd 命名导出 GLB，用于换名驱动实测"},
    "rig_name_map": {
        "file": "rig/rig_name_map.py", "runner": "py", "digest": None, "entry": "raw",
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
        "file": "mesh/mesh_health.py", "runner": "blender_script", "digest": ["HEALTH"], "entry": "health",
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
    "nonmanifold_vertex": {
        "file": "nonmanifold_vertex.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "L0-06 非流形顶点（真 bowtie vertex）：判据在 core.topo.vertex_link_stats（link 连通 + 邻居 degree≤2）。"
                   "边诱发的分叉与 ≥3 面共边是同一事实，去重归 s3gate 的 MANIFOLD 行，不重复计缺陷；"
                   "碰非流形边的面判 UNVERIFIED。退出码不表 pass/fail",
    },
    "quad_orient": {
        "file": "quad_orient.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "3A 有向 scaled Jacobian 基线（ADR-017）：参考方向取自该面之外的角点法向，不再用本面的 Newell；"
                   "旧口径沿用 quadq.sj_min 作 legacy 对照；绕向修正与几何倒置分开报；双层面（薄片正反两层焊接）单列；"
                   "参考不可信按 no_neighbour/cancelled/on_nonmanifold_edge 分因报 UNVERIFIED。verdict 恒 MEASURED_ONLY，不接门禁",
    },
    "s3_pick": {
        "file": "s3_pick.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "S3 选版指标卡：硬裁 H1 身体完整(最大件同时覆盖膝带与胸带)/H2 脚鞋独立/H3 手与躯干同件 → 八条软指标做支配分析（不用加权总分）→ 环状时按返工代价 tiebreak(自卷>深穿>蝶形>翻转>奇异>面积比>quad)。按高度带统计件号，不做定点取最近顶点（会采到体外衣层，误判断腰）；SI 两列读 si_split 的 json，缺就 NA 不猜 0；退出码不表 pass/fail",
    },
    "si_split": {
        "file": "si_split.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "自交按责任拆两列：同件自卷(self)/跨件层叠(inter)，按法向深度 depth_rel 分档，出 TOP 件对；不改 s3gate 判定、退出码不表 pass/fail。起因：单一 0 容忍门禁把同一条生成线 4/4 全 BLOCKED（7,724/6,731/7,358/8,301），失去区分力",
    },
    "orient_audit": {
        "file": "orient_audit.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "面级朝向审计（3A）：把「翻转」从边级候选拆成 ORIENTED_VALID / INVERTED_FACE / FLIP_AT_JUNCTION / FLIP_UNRESOLVED 四类，另单列闭合壳里朝外与四边面 Jacobian 折面，并给 coverage_ratio 防「靠排除降数」；分类只认拓扑关联不认距离。起因：同一 v3 有 46 边 / 76 面 / 11 面三套翻转数，且 46 条翻转边 100% 落在非流形顶点 0.1mm 内",
    },
    "clearance_apply": {
        "file": "clearance_apply.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "按件做 clearance 位移：取一个连通壳按 away/radial±/translate 整体移动顶点，"
                   "只改坐标不改拓扑（面表、件数、UV 状态写回后自验）；单次上限 15mm，"
                   "批 D 禁区的深穿须 --force；对应 S3d 卡第 0 步「方向筛选」",
    },
    "si_cluster": {
        "file": "si_cluster.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "跨件层叠按「高度带 × 件对 × 空间连通簇」聚类：原始对与去重簇两个数一起给（相邻三角形重复命中不许当独立缺陷）；按 0.5×/1×/2× 边长的 5mm 起修线走；附带按壳聚合（身体主件之外的维修单位），裁决 A 局部/B 分批/C 扩散；只读不改模，退出码不表 pass/fail",
    },
    "selfint_true_depth": {
        "file": "selfint_true_depth.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "自交对的真穿透深度重测（升格自 2026-12-16 .work 探针）：默认 --candidates all_cross 取 si 全部跨件候选（old_gt_line 可复现旧过滤口径），每个采样点（默认 6 顶点，--samples full 加面心/边中点）对对方壳面测最近距离并用广义绕数判内外（奇偶/法线两列对照）；输出逐对 CSV、逐采样点 CSV、summary（含 buried_w 去重埋点、shell_audit 水密账、指纹）；0=只是擦过；附 --audit 绕数阈值敏感性；只读，不改模",
    },
    "clearance_screen": {
        "file": "clearance_screen.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "壳×方向 clearance 试件统一筛选驱动器（合并批 A screen / 批 B true_depth_trials / eval_true_depth_p2）：调 clearance_apply 生成试件并读其 --json、位移向量账（moved/幅度/dx·dy·dz/平均方向/最近伙伴法线点积）、全量重跑 si 重新分类含新增对与消失对、真深度复测（默认 all_cross 候选 + buried_gt/buried_delta_gt 去重埋点）、落 screen.csv+screen.json；不表 pass/fail",
    },
    "selfint_visibility": {
        "file": "selfint_visibility.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "自交簇代表面「看不看得见」（升格自 .work/visibility_check）：读 cluster_evidence.json 的 cluster_rows，球面均布方向射线第一命中判外露面，R 从 bbox 对角线导出，随机 800 面标定可给 --calib-ref 判标定容差；输出 visibility.json（calibration/clusters/pairs 聚合）；不改模",
    },
    "hand_closeup": {
        "file": "hand_closeup.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "白模手部特写取景（无骨可跑）：手臂轴极值带∩身高66-84%带定中心，p1-p99 bbox，俯视 up 用 +X（沿-Z时 up=+Y 会退化），画幅 0.17×臂展≈13cm，打 HC 行带 ortho/mm-per-px；不判指头数（那是 finger_count/hand_views 的活）",
    },
    "backface_probe": {
        "file": "backface_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "可见性判外露面朝向（唯一不依赖邻域/角点的判据）：8 方向射线，第一个命中面=外露面，dot(n,-d)>0 记「外露却背面」按面积加权；--render 出开/关背面剔除四视图做像素对比；--pair 沿±法向找最近面判双层配对（只证「贴着东西」，不证是什么）；机位按包围盒定轴（最长=身高/次长=臂展/最短=厚度，面朝+厚度轴）+显式上方向矩阵，alpha 当剪影",
    },
    "normal_path_probe": {
        "file": "normal_path_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "T21-b 法线路径归因：A原/Ap对照组(钉自己法线)/B翻绕序+重算法线/Bp翻绕序+钉旧法线 四个体，量顶点法线夹角 p50/p95/max 与平滑着色像素差；--cull 切双面/单面口径（双面会把背面法线翻回来，只测单口径会误判「翻不翻都行」）",
    },
    "ao_face_sample": {
        "file": "ao_face_sample.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "AO 条件扫描：UV 展开一次后换 AO 距离/面组重烘，逐面在 UV 三角形内取 3 内点采 AO（不栅格化）；AO 距离必须走 AO 节点 Distance（world.light_settings.distance 对 Cycles 烘焙无效，实测 md5 相同）；--flip 给翻面副本出前后对照",
    },
    "uv_fill_audit": {
        "file": "uv_fill_audit.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "UV 口径审计：解析 fill（Σ逐面UV三角形面积）＋UV bbox＋岛数（共享边且两侧UV对得上才并）＋塌陷面＋uv/3d 畸变，并用全白 EMIT 烘焙数实占 texel 与 fill 互校（texel/fill≈1 才说明面积算法与 UV 应用都对）；用来判「低填充率是 bug 还是岛太多」",
    },
    "bake_probe": {
        "file": "bake_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "T23 烘焙口径：Smart UV（诊断用）同构到 A/B/M 三体，Cycles 烘 AO 对比翻面前后；掩膜用 EMIT 烘（自写栅格化在亚像素三角上只剩 1/15 面积）；记录 UV 填充率与翻面区 AO 绝对值，回答「翻面会不会毁贴图」",
    },
    "orient_components": {
        "file": "orient_components.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "3B 证据融合层：绕向块（调 orient_audit._audit_subshell 的 face_codes，不重写分类）\u00d7双层面\u00d7Jacobian 交叉，按块出 face_count/area/bbox/闭合性/非流形/镜像配对/置信；verdict 恒 MEASURED_ONLY；--flip-probe 只反绕序写副本做 T21（拓扑指纹必须不变）",
    },
    "face_probe": {
        "file": "face_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按面号出局部补丁证据图（红=靶面/浅灰=1环/深灰=2环，沿法向正视+偏40°斜视，WORKBENCH 材质色）：自己解析 OBJ 保面号逐位一致（导入器会重排），只出图不判 pass/fail；clip_start 必须压到 1e-5 否则毫米级补丁被裁掉",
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
        "file": "mesh/mesh_si.py", "runner": "blender_script", "digest": None, "entry": "raw",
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
        "file": "weight/weight_cross.py", "runner": "blender_script", "digest": None, "entry": "raw",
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
        "file": "uv/uv_from_2kpbr.py", "runner": "blender_file", "digest": ("RESULT ", "Traceback"),
        "entry": "raw", "purpose": "把资源区 2Kpbr 原件的 UV 与单材质搬上已绑定件（按面内三点位置匹配，"
                                 "不改骨架/权重；103 材质 → 1 材质）",
    },
    "torso_densify": {
        "file": "torso_densify.py", "runner": "blender_file", "digest": ("RESULT ", "Traceback"),
        "entry": "raw", "purpose": "按躯干权重阶跃定向细分网格：只在两端权重比例差超阈的边上细分（两轮），"
                                  "给 hips/spine/chest 的过渡留出顶点；权重/骨架/UV/材质零改动",
    },
    "skirt_densify": {
        "file": "skirt/skirt_densify.py", "runner": "blender_file", "digest": ("RESULT ", "Traceback"),
        "entry": "raw", "purpose": "裙骨换手处两段定向细分：P1 裙腰 hips↔SKIRT-* 换手、P2 裙内跨层 L1 判据；"
                                  "权重/骨架/UV 零改动。替代已证伪的 4cm 权重过渡带",
    },
    "glb_gate": {
        "file": "glb/glb_gate.py", "runner": "py", "digest": None, "entry": "gate",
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
        "file": "glb/glb_probe.py", "runner": "blender_script", "digest": None, "entry": "deliver",
        "purpose": "GLB 侧权威探针：deliver 链 deform/anim 环最终读数源（AGENTS 硬规矩「只认 GLB」）",
    },
    "glb_export": {
        "file": "glb/glb_export.py", "runner": "blender_file", "digest": ("PACK|", "EXPORT|", "DONE|"),
        "entry": "glb_export",
        "purpose": "blend→glb 轻导出（12-04 新政策）：云端拿到 blend 后重建 glb 跑探针，不重跑 deliver、不洗 known_limits",
    },
    "anim_probe": {
        "file": "anim/anim_probe.py", "runner": "blender_file", "digest": ("ASSET ", "  ACTION ", "report →"),
        "entry": "deliver", "purpose": "自带动作逐帧形变探针（deliver 第 4 步）",
    },
    "glb_to_obj": {
        "file": "glb/glb_to_obj.py", "runner": "blender_script", "digest": None, "entry": None,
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
        "file": "weight/weight_audit.py", "runner": "blender_file", "digest": ("MESH ", "influences_per_vertex", "单骨100%", "world_bbox"),
        "entry": "audit", "purpose": "权重分布体检：硬分段还是平滑",
    },
    "misbind_audit": {
        "file": "misbind_audit.py", "runner": "blender_file", "digest": ("MISBOUND", "max_dist"),
        "entry": "audit", "purpose": "错绑体检：顶点离主导骨超阈",
    },
    "hair_follow_sweep": {
        "file": "hair/hair_follow_sweep.py", "runner": "blender_file", "digest": None,
        "entry": None,
        "purpose": "头发跟头条件穷举：7 变体 × 7 姿势，LBS 读数 follow/lag50/str/seam（docs/1113）",
    },
    "hair_lock": {
        "file": "hair/hair_lock.py", "runner": "blender_file", "digest": ("束：", "HEAD 兜底", "SEAT", "SEAT_SKIP", "SAVED"),
        "entry": None,
        "purpose": "按束建发骨链：连通块分束(前垂发/后马尾) + 脊线弧长参数分权重，替代按 z 平面横切（505 边 → 10 边）",
    },
    "hair_pen_shot": {
        "file": "hair/hair_pen_shot.py", "runner": "blender_file",
        "digest": ("PENSHOT", "PENSHOT_FAIL", "SHOT", "SHEET_RC"),
        "entry": None,
        "purpose": "穿插取证图：穿透顶点放红球（越大越深）+ 最深点标尺，实体图与标记图两遍渲染后 X 光叠加；拼表交 make_pen_sheet.py（系统 python3，Blender 无 PIL）",
    },
    "hair_cross": {
        "file": "hair/hair_cross.py", "runner": "blender_file", "digest": ("CROSS", "CROSS_POSE", "CROSS_BANDS", "CROSS_FAIL"),
        "entry": None,
        "purpose": "发束穿插测量：内外测试（+X 射线奇偶）判 A 组顶点是否落进 B 组壳内，贴面单列；--pose 走 evaluated mesh 量摆姿后",
    },
    "spring_penetrate": {
        "file": "spring_node/penetrate.mjs", "runner": "node", "digest": ("MESH", "REST", "HEAD", "FATAL"),
        "entry": None,
        "purpose": "网格级穿插：蒙皮后头发顶点 vs 躯干壳（射线奇偶），含弹簧模拟；collider 只推骨，这一层才能证明顶点脱出",
    },
    "hair_spring": {
        "file": "hair/hair_spring.py", "runner": "blender_file", "digest": ("HUMANOID", "HUMANOID_MISSING", "COLLIDERS", "SKIRT_COLLIDERS", "SPRINGS", "ARGS", "EXPORT", "NECK_ADDED", "SKIRT_CHAINS"),
        "entry": None,
        "purpose": "发骨链接 VRM SpringBone 并导出 .vrm（joint.node.bone_name 才是导出读的字段；非人形骨架要放行）",
    },
    "weight_inventory": {
        "file": "weight/weight_inventory.py", "runner": "blender_file", "digest": None,
        "entry": None,
        "purpose": "任意骨架命名的配骨盘点：每件有权率/权重和/影响骨数/主导骨分布/总权重 top 骨，不认骨名（docs/1108）",
    },
    "leak_preview": {
        "file": "leak_preview.py", "runner": "blender_file", "digest": ("LEAK tol=", "PREVIEW", "ISLANDS", "ONLY", "SAVED"),
        "entry": None,
        "purpose": "修权重前的可视化预览：红=将被收走的越区顶点，绿=收回最近躯干/颈骨后（只读不写盘，docs/1106）",
    },
    "shell_method_assign": {
        "file": "shell/shell_method_assign.py", "runner": "py", "digest": ("MERGE", "REPACK_UV"),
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
        "file": "part/part_gap.py", "runner": "blender_file", "digest": ("PART_GAP", "FAIL"),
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
        "file": "anim/anim_playback.py", "runner": "blender_file",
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
    "purpose": "骨到底被皮包住了没有：骨轴周围按方位分桶，数「有皮的方向占几成」"},
    # ---- 001 手册在用的错绑定位/改权重五件（2026-12-06 从「存量未收编」转正）----
    "bone_extent": {
        "file": "bone_extent.py", "runner": "blender_file", "digest": ("MESH ", "far>"),
        "doc": "001", "what": "每根骨实际占了哪块空间（顶点数 / 离骨轴距离 / 包围盒），改判权重前先看它",
    "purpose": "每根骨「实际占了哪块空间」：顶点数 + 包围盒(mm) + 离骨轴均值"},
    "binding_sanity": {
        "file": "binding_sanity.py", "runner": "blender_file", "digest": ("主导骨 == 最近骨: ", "BONES (head"),
        "doc": "001", "what": "权重到底是不是「就近分骨」：主导骨 vs 空间最近骨对照表",
    "purpose": "权重到底是不是「就近分骨」：骨架几何 + 主导骨 vs 最近骨的对照表"},
    "component_audit": {
        "file": "component_audit.py", "runner": "blender_file", "digest": ("坏点骨", "块内骨"),
        "doc": "001", "what": "连通块拆分：错绑的点是成片的还是散点",
    "purpose": "把网格拆成连通块，看「错绑的顶点」到底是哪些片"},
    "geodesic_bind": {
        "file": "geodesic_bind.py", "runner": "blender_file", "digest": ("islands=", "孤岛 n="),
        "doc": "001", "what": "测地线分骨：沿表面距离重分骨 + 孤岛归属 + 接缝平滑（改权重，试验中）",
    "purpose": "用「沿表面的距离」重新分骨，替代「空间直线距离」"},
    "add_island_bones": {
        "file": "add_island_bones.py", "runner": "blender_file", "digest": ("ISLANDS(>= ", "DRY_RUN", "SAVED"),
        "doc": "001",
        "what": "给「与身体不相连的孤岛」补自己的骨链（默认 4 段，沿主轴），补硬分段给不出的沿岛权重梯度（P1 未试路线）",
        "purpose": "孤岛要有自己的骨才能整片跟着动而不与躯干分裂（reports/200 结论）",
    },
    "add_sphere": {
        "file": "add_sphere.py", "runner": "blender_file", "digest": None, "entry": None,
        "doc": "218",
        "what": "给指定骨补一颗球碰撞体（默认髋褶：L/R_Thigh 骨头上方 OFF 米处，半径 R）；VRM collider 引用按 uuid 回填两趟",
        "purpose": "胶囊只沿骨轴向覆盖，髋褶落在骨轴起点之外，只能单独补一颗球",
    },
    "waist_follow": {
        "file": "waist_follow.py", "runner": "blender_file", "digest": None, "entry": None,
        "doc": "218",
        "what": "把裙腰口下沿一圈顶点按权重 W 分给更近侧大腿骨（默认 z 0.49–0.54、W=0.6）",
        "purpose": "残余穿透全落在紧贴腰口那一圈，而碰撞体只推骨、推不动绑在骨盆上的布",
    },
    "skirt_chain5": {
        "file": "skirt/skirt_chain5.py", "runner": "blender_file", "digest": None, "entry": None,
        "doc": "218",
        "what": "把裙链 3 节改 N 节：重建骨骼 + 按弧长重叠分配权重 + 保留 spring 对象（collider uuid 不重建）",
        "purpose": "重建 spring 会丢 uuid 引用，只清 joints 再按新骨重填即可保留 center 与原引用",
    },
    "fix_weights": {
        "file": "fix_weights.py", "runner": "blender_file", "digest": ("PAIRS ", "CONFLICT_EDGES"),
        "doc": "001", "what": "定点修硬分段绑定的交界权重（过渡带，--pairs/--alpha）",
    "purpose": "定点修硬分段绑定的交界权重（P1，需 Blender 无头运行）"},
    "smoke_start": {
        "file": "smoke_start.py", "runner": "python", "digest": ("SMOKESTART", "启动冒烟"),
        "doc": "1203",
        "what": "启动冒烟：每个登记脚本空参跑一次，只判「起不起来」。"
                "testrun 按文件 import 测不到 CLI 启动路径，这条补的是导入期错误"
                "（ModuleNotFoundError / ImportError / SyntaxError）。",
    "purpose": "启动冒烟：每个登记脚本空参跑一次，只判「起不起来」。"},
    "testrun": {
        "file": "testrun.py", "runner": "python", "digest": ("TESTRUN ", "PASS_INLINE", "NOTEST "),
        "doc": "1203",
        "what": "全仓测试统一入口：unittest / pytest 裸 assert / 无守卫脚本式三种跑法；"
                "--fast 跳慢测、--known-fails 只红新增",
    "purpose": "全仓测试统一入口：unittest 与 pytest 裸 assert 两种风格都能跑。"},
    "tex_probe": {
        "file": "tex_probe.py",
        "runner": "blender_file",
        "digest": ("TEX ", "TEX_SUMMARY"),
        "doc": "808",
        "what": "blend 里的贴图还在不在（packed 或 size>0）；重导 GLB 前的门禁",
        "entry": "texprobe",
    "purpose": "blend 里的贴图还在不在（不判断好不好，只判断「有没有」）"},
    "tex_link": {
        "file": "tex_link.py",
        "runner": "blender_file",
        "digest": ("TEXLINK ", "save →"),
        "doc": "809",
        "what": "按 tripo「贴图生成*」包给材质补 PBR 四通道并打包（默认另存）",
        "entry": "texlink",
    "purpose": "把 tripo 原生 PBR 四通道接回 blend 材质，并打包（避免再次失联）"},
    "tex_audit": {
        "file": "tex_audit.py", "runner": "python", "digest": ("= 服装", "→ "),
        "doc": "docs/016",
        "what": "贴图库存审计：每套服装几个包、哪个版本、多少分辨率、四通道齐不齐；"
                "只认字节（mtl + 图像头 + GLB material→texture→image）",
        "entry": "texaudit",
    "purpose": "把目录名从贴图判据里删掉：原生贴图、GLB 内嵌、标注撒谎三类都能数到"},
    "part_peek": {
        "file": "part/part_peek.py", "runner": "python", "digest": ("可疑件", "v="),
        "doc": "docs/751", "what": "OBJ/GLB 逐件结构：件数/材质/岛/UV（技能包 s3 检查在直调）",
    "purpose": "生成件焊后逐件体检（part = 焊 0.1mm 后的连通块，对应 Blender「P 键 By Loose Parts"},
    "weight_spatial": {
        "file": "weight/weight_spatial.py", "runner": "blender_file", "digest": ("SPATIAL", "grad "),
        "entry": None,
        "purpose": "整件按空间半径平滑指定骨权重（治 top-4 截断台阶）；cloth_top 用 40mm×3",
    },
    "mesh_sweep": {
        "file": "mesh/mesh_sweep.py", "runner": "blender_file", "digest": ("SWEEP cells", "seconds="),
        "entry": None,
        "purpose": "全骨×角度×件大扫描：1080 格分布特征（p99.9/尖刺/位移）+ 自动疑点清单",
    },
    "mesh_stats": {
        "file": "mesh/mesh_stats.py", "runner": "blender_file", "digest": ("STAT DEF", "p99="),
        "entry": None,
        "purpose": "网格级大统计：探针姿态下逐边拉伸/权重跳变分布（p50–p99.9、>2x 占比、>10mm 尖刺）",
    },
    "tear_pred": {
        "file": "tear_pred.py", "runner": "blender_file", "digest": ("TEAR verdict", "worst="),
        "entry": None,
        "purpose": "撕裂预判：探针骨逐边拉伸 + 权重跳变 + 近重合缝，动画前给 TEAR_RISK/CLEAN",
    },
    "skirt_waist_profile": {
        "file": "skirt/skirt_waist_profile.py", "runner": "blender",
        "digest": ("腰", "分界", "WAIST_PROFILE", "WAIST_CREASE", "WAIST_FLIP", "WAIST_ROW"),
        "purpose": "上装/裙分界的结构信号剖面（半径拐点 / 折痕峰 / UV 缝占比 / 主导骨换手），判「裙从哪开始」有没有网格依据；--draw 用系统 python3 出图（ADR 二十.193）",
    },
    "skirt_shape_probe": {
        "file": "skirt/skirt_shape_probe.py", "runner": "blender",
        "digest": ("裙", "改模型", "SHAPE_SAVED"),
        "purpose": "试「改模型要多少」：FLARE/LEN/FLARE_MM+MODE(taper|uniform|top) 直接改裙面几何，改完必须重跑 skirt_rig（ADR 二十.197）",
    },
    "skirt_follow_measure": {
        "file": "skirt/skirt_follow_measure.py", "runner": "blender",
        "digest": ("裙", "follow", "FOLLOW_READ", "POKE_DBG"),
        "purpose": "一个 blend 一个角度量三件事：位移 / 边长伸长 / 髋部穿模方位格数（半径对比，不做内外判定）；用来扫 follow（ADR 二十.194）",
    },
    "spring_add_thigh_colliders": {"file": "spring_add_thigh_colliders.py", "runner": "blender", "digest": None, "entry": None,
        "purpose": "给 VRM 弹簧补/改大腿 capsule 碰撞体（对照实验用）；必须两趟——group 引用按 uuid 在加载时解析。"},
    "pen_preflight": {
        "file": "pen_preflight.py", "runner": "blender",
        "digest": ("PREFLIGHT ", "PREFLIGHT_HINT"), "entry": None,
        "purpose": "穿透测量前置体检：复用 quad-retopology 的 retopo_core 判 components/boundary_loops/"
                   "duplicate_verts/nonmanifold；不过则 exit 1，probe 不许出 SKIRT_PEN（假读数的根因是壳坏了）",
    },
    "pen_exact": {
        "file": "pen_exact.py", "runner": "blender",
        "digest": ("EXACT ", "EXACT_SEG", "EXACT_PEAK"), "entry": None,
        "purpose": "离线精确量穿深：读 probe 的 DUMP_GEOM 落盘几何，在这里重做闭合化+全量穿深，"
                   "与弹簧模拟状态解耦（测量中回跳旧帧会拿到废状态，REFINE 因此曾全 0）",
    },
    "skirt_lateral": {
        "file": "skirt/skirt_lateral.py", "runner": "blender",
        "digest": ("LATERAL ",), "entry": None,
        "purpose": "用蒙皮权重伪造 PMX 横向关节：裙顶点按方位角高斯摊给邻近链（同层）；"
                   "实测五种 σ 全部无效，因为漏点在锁骨盆的腰口圈（台账 I22）",
    },
    "skirt_rigid": {
        "file": "skirt/skirt_rigid.py", "runner": "blender",
        "digest": ("RIGID ",), "entry": None,
        "purpose": "把裙面退化成刚体薄板（dom=只留最大权重链 / ring=层内可混跨层禁止），"
                   "对照 PMX 箱刚体；实测对 90° 峰值无影响（台账 I22）",
    },
    "skirt_cut": {
        "file": "skirt/skirt_cut.py", "runner": "blender",
        "digest": ("CUT ",), "entry": None,
        "purpose": "程序化裁短下摆/开衩：ZCUT 以下全删，或 VENT_LO–VENT_HI 方位扇区删到 VZHI；"
                   "用来验证「让裙子让开」是否能把 90° 穿过门（台账 I21）",
    },
    "hip_flare": {
        "file": "hip_flare.py", "runner": "blender",
        "digest": ("HIP_FLARE ",), "entry": None,
        "purpose": "把 z 带内裙顶点沿「离开腿轴的水平方向」径向外扩 D(FLAT=1 无衰减平推)；量几何换深度的兑换率"
                   "（实测 0.09 mm/mm，台账 I15）",
    },
    "skirt_leg_follow": {
        "file": "skirt/skirt_leg_follow.py", "runner": "blender",
        "digest": ("FOLLOW ",), "entry": None,
        "purpose": "按「静止时到最近腿面距离 < DIST」把裙带顶点权重按 W 挪给同侧 L_Thigh/R_Thigh（对照实验用）；"
                   "60°/90° 的扫掠区在静止时离腿远，选不到，读数几乎不动（台账 I5）",
    },
    "skirt_spring_probe": {
        "file": "skirt/skirt_spring_probe.py", "runner": "blender",
        "digest": ("裙", "弹簧", "SKIRT_TIMING", "SKIRT_AXIS", "SKIRT_ANG", "SKIRT_SEG", "REFINE ", "GEOM_DUMP", "PEN_VALIDATE", "SKIRT_READ", "SKIRT_PEN", "POKE_AT_HOLD", "SKIRT_PART", "SKIRT_SHOTS", "SKIRT_SPRING", "SKIRT_SPRING_FAIL", "SKIRT_TIPS", "SKIRT_PREFLIGHT", "PFIELD", "PFIELD_DOTS", "TIPSJSON"),
        "purpose": "裙骨接 VRM SpringBone 后的动态读数（下垂/峰值滞后/顶点位移）与三条轨取证图；PART= 可加外裙所在的上衣件（ADR 二十.190–191）",
    },
    "skirt_strain": {
        "file": "skirt/skirt_strain.py", "runner": "blender",
        "digest": ("SKIRT_STRAIN", "SKIRT_STRAIN_E"), "entry": None,
        "purpose": "布面应变：逐帧边长拉伸比 + 下摆位移 + 超 1.5×/2× 的边数；用来区分「局部折叠」与「把布撕开」"
                   "（跟腿类方案 393–893 条边被拉长，胶囊只有 9–10 条，台账 I34）",
    },
    "skirt_leg_gradient": {
        "file": "skirt/skirt_leg_gradient.py", "runner": "blender",
        "digest": ("GRAD ",), "entry": None,
        "purpose": "按「方位 × 高度」宽渐变把裙权重过渡给同侧大腿骨（FMAX=0.6/0.75/0.9）："
                   "深度一律卡在 27.9mm 且撕 54–893 条边，证明跟随不足不是靠加权重能解的（台账 I34）",
    },
    "skirt_strain_field": {
        "file": "skirt/skirt_strain_field.py", "runner": "blender+python",
        "digest": ("RESULT ", "Traceback"), "entry": "gate",
        "purpose": "裙受力场：逐顶点最大边长增量(mm) + Workbench 顶点色三视染色 + gate 判词；"
                   "`--compose` 走系统 python3 拼带色标的成图。相对% 只报不判",
    },
    "skirt_verdict": {
        "file": "skirt/skirt_verdict.py", "runner": "blender+python",
        "digest": ("裙", "判词", "VERDICT", "VERDICT_TURN", "VERDICT_PAGE",
                   "VERDICT_DRIVE", "VERDICT_LEGPEN", "VERDICT_NO_SPRING"),
        "purpose": "一页判词：静止违背热图 / 拖僵撕穿四个失效签名 / 极限角度表 / 重影叠图；先 blender 跑数再 `python3 --draw` 出页（ADR 二十.208）",
    },
    # ── 裙穿模逐帧修正四件套（2026-12-13，兄弟会话落地：先扫翻折、再逐帧补、
    #    另一版多指标对照，验收与共用库各一件）。────────
    "skirt_fix_fold": {
        "file": "skirt/skirt_fix_fold.py", "runner": "blender",
        "digest": ("FOLD front_chains", "FOLD "), "entry": None,
        "purpose": "前片扇区整体翻折扫描：绕髋轴 −Y 旋 θ 逐档打穿深/点数/撕边，"
                   "测「一次 1-DOF 整体翻折」能把穿透压到多少（不做逐点修补）",
    },
    "skirt_fix_verify": {
        "file": "skirt/skirt_fix_verify.py", "runner": "blender",
        "digest": ("VERIFY ", "VERIFY_TOTAL", "VERIFY_JSON"), "entry": None,
        "purpose": "修正后验收：逐帧最大穿深/峰值帧点数/边拉伸，出 VERIFY_TOTAL 与 JSON，"
                   "用来判「这一版修完到底合不合 ≤10mm/≤20 点」",
    },
    "skirt_pen_fix": {
        "file": "skirt/skirt_pen_fix.py", "runner": "blender",
        "digest": ("FIXMEAS", "FIX f", "FIX_SAVED"), "entry": None,
        "purpose": "逐帧定点穿模修补（第一版）：按帧量 max/点数，推完再量，落 FIX_SAVED 的 .blend",
    },
    "skirt_pen_fix2": {
        "file": "skirt/skirt_pen_fix2.py", "runner": "blender",
        "digest": ("FIX2 f", "FIX2_SAVED"), "entry": None,
        "purpose": "逐帧修补第二版：同一帧上 max/点数/拉伸比三指标 before→after 并排，"
                   "避免「压了穿透却把布拉开」的自欺",
    },
    "skirt_pen_fix_lib": {
        "file": "skirt/skirt_pen_fix_lib.py", "runner": "blender",
        "digest": (), "entry": None,
        "purpose": "上面两版修补的共用库：闭壳 BVH、逐帧量测与超阈计数（THRESH 默认 10mm）",
    },
    "calib_metrics": {
        "file": "calib_metrics.py", "runner": "python",
        "digest": ("SUMMARY ", "Traceback"), "entry": None,
        "purpose": "度量族校准台：edge_delta_mm/stretch_stats/disp_stats/per_vertex_max/verdict_of "
                   "共 30 个解析用例（含短边豁免边界、disp 单位是米、verdict 13.5/13.51 分界）",
    },
    "calib_pen": {
        "file": "calib_pen.py", "runner": "python",
        "digest": ("SUMMARY ", "Traceback"), "entry": None,  # 校准台不是 run.py 子命令（entry 只收真子命令或 None）
        "purpose": "穿透检测器校准台：10 个解析真值场景（内侧 20/5/2、容差 0.5、外侧 0.2/2/10、"
                   "双层遮挡、多层取最深、空集），`--strict` 失败退出 1。"
                   "防「先出假数再改阈值」，钉死 inner/outer 容差与多层取舍语义",
    },
    "skirt_stress_pose": {
        "file": "skirt/skirt_stress_pose.py", "runner": "blender",
        "digest": ("RESULT ", "Traceback"), "entry": "gate",
        "purpose": "复合姿势应力：rest/arms_up/torso_twist/deep_squat/stride/skirt_45 六姿势，"
                   "BVH 体内射线量穿透并给骨段归因 + 裙边 maxΔ + 正/侧渲染。"
                   "补 probe_deform 单骨驱动测不到的跨骨冲突（裙随 hips 刚转 -> 边长恒 0 假绿）",
    },
    "weights_trim": {
        "file": "weights_trim.py", "runner": "blender",
        "digest": ("WEIGHTS_TRIM ", "Traceback"), "entry": None,
        "purpose": "骨权重影响数裁剪：每顶点最多 4 影响。STRATEGY=priority（非裙骨优先，默认）/top/column；"
                   "EPS 默认 0（不要照搬参考项目 0.004，会在裙-腿过渡区引入真实形变）；RELAX=N 可加 Gauss-Seidel 松弛。"
                   "v23 实测：priority 把 9775 顶点降到 0 且 6 姿势逐字不变，但级联摆角仍超 gate（见 skirt_cascade_probe）",
    },
    "skirt_cascade_probe": {
        "file": "skirt/skirt_cascade_probe.py", "runner": "blender",
        "digest": ("RESULT ", "CASE ", "Traceback"), "entry": "gate",
        "purpose": "裙骨级联摆角：ROOT+8列x3层 同向/反向/交错 + 单骨 root60，可跑 blend 或 glb。"
                   "补现有 6 姿势的盲区——skirt_45 只让整裙绕一个点转，层间无相对位移，看不出权重分配。"
                   "v23.blend 3.02mm 而 v23.glb 11.76mm（导出截断到 4），--strict 超 gate 退出 1",
    },
    "skirt_route": {
        "file": "skirt/skirt_route.py", "runner": "python",
        "digest": ("ROUTE ", "Traceback"), "entry": "route",
        "purpose": "裙骨级联读数诊断器：读 skirt_cascade_probe 的 JSON → failure_class → 推荐/禁走路线。"
                   "路由数据在 skirt_routes.json（8 条实验路线 + 4 类 failure）。rc=2 表示必须升级、别再改权重。"
                   "负控用例 green（v23 基线 3.02）必须 0 class——root60 的 11.43 是单骨 60° 噪声，不是接缝断裂。",
    },
    "skirt_lod": {
        "file": "skirt/skirt_lod.py", "runner": "blender",
        "digest": ("SKIRT_LOD ", "Traceback"), "entry": None,
        "purpose": "裙骨降级重建：删旧骨→按裙面几何重建 N 层→按 z/方位重分配权重（层插值×列插值，≤4 影响）。"
                   "LAYERS/COL_MODE(soft|hard)/LAYER_KERNEL/HIPS_TOP 可调。"
                   "实测：2 层 19.81 / 硬列 38.9——减层让每层骨变长、同角度撕更狠，列硬归属在列边界绕不同 head，均失败（ADR 二十.244）",
    },
    "pose_canonical": {
        "file": "pose/pose_canonical.py", "runner": "blender_script",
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
        "file": "hair/hair_wind_test.py", "runner": "py", "digest": ("风", "HAIRWIND", "gust"),
        # entry 合法值只有「专用子命令名 / raw / None」。它有自己的 argparse（必填 blend），
        # run.py 不调它 —— 是 raw，不是 "main"（subcommands.check 明确把 "main" 判非法）。
        "entry": "raw",
        "purpose": "头发风测试：重力方向扫 40°（VRM 弹簧唯一力入口）跑物理，按「束」给 sag/gust 读数——均值会掩盖单片 50mm 离群",
    },
    "mesh_hygiene": {
        "file": "mesh/mesh_hygiene.py", "runner": "py", "digest": ("法线", "HYGIENE", "朝内"),
        "entry": "raw",
        "purpose": "发件法线卫生：量「整片翻面/壳内打架」的面积占比并一键修；33.7% 朝内就是渲染里那片方块暗斑",
    },
    "hair_weight_field": {
        "file": "hair/hair_weight_field.py", "runner": "py", "digest": ("权重场", "WEGFIELD", "连续"),
        "entry": "raw",
        "purpose": "发件权重改按 z 连续过渡（hairF/B_01..03 + Head 锚）：0/1 硬权重会让相邻卡撕开 30mm 的缝",
    },
    "hair_seam": {
        "file": "hair/hair_seam.py", "runner": "py", "digest": ("张缝", "pairs", "SEAM"),
        "entry": "raw",
        "purpose": "量「邻壳张缝」：bind 时相邻 ≤2.5mm 的不同壳顶点对，开弹簧后张开多少（交付件 p99 30mm / 权重场 0.05mm）",
    },
    "seam_budget": {
        "file": "seam_budget.py", "runner": "py", "digest": ("缝预算", "SEAMBUDGET", "budget"),
        "entry": "raw",
        "purpose": "静态算邻壳张缝：|Σ Δw_b·dv_b|，不摆姿势不跑碰撞；给出哪根骨超预算、超多少（交付 1575 对 / 权重场 4 对）",
    },
    "anim_freq": {
        "file": "anim/anim_freq.py", "runner": "py", "digest": ("ANIMFREQ", "角度分布", "频率"),
        "entry": "raw",   # 没有 run.py 子命令调它（entry="main" 是非法值，subcommands.check 会拒）
        "purpose": "读 clip JSON 出角度分布（阈值帧占比）：C12 的「拐点」要变成「多少帧会撞」，缺 clips 时自检退出码 4",
    },
    "anim_cycle_test": {
        "file": "anim/anim_cycle_test.py", "runner": "blender", "digest": ("ANIMCYCLE", "循环", "滞留", "RESTPUSH"),
        "entry": "main",
        "purpose": "合成髋屈循环（余弦抬/放）逐帧量裙穿透：给静态给不出的滞留长度与物理加重量",
    },
    "pmx_roundtrip": {
        "file": "pmx/pmx_roundtrip.py", "runner": "blender", "digest": ("IMPORT 骨=", "OURS_IN", "EXPORT_"),
        "entry": "raw",
        "purpose": "用 mmd_tools 验 PMX 链路：对照件 import→export→import 数刚体/关节是否无损；我们的资产能否导出",
    },
    "pmx_skirt_probe": {
        "file": "pmx/pmx_skirt_probe.py", "runner": "py", "digest": ("PMX_SKIRT", "对照", "刚体", "PARSE_FAIL"),
        # 可直跑（main(argv) + __main__），没有 run.py 子命令 ⇒ raw；原写 "main" 是非法值
        # （2026-12-11 被 test_subcommands 报出，与 anim_freq 同一个错法）。
        "entry": "raw",
        "purpose": "读 PMX 裙刚体/关节参数（形状半径、质量、阻尼、限位、碰撞组）与他人裙物理做对照",
    },
    "skirt_ray_pen": {
        "file": "skirt/skirt_ray_pen.py", "runner": "blender", "digest": ("RAYPEN", "面-面", "射线"),
        # blender 探针由 `run.py raw` 通用通道起，没有专用子命令 ⇒ raw；写 "main" 是非法值
        # （2026-12-12 test_subcommands 报出，pmx_skirt_probe 同一个错法）
        "entry": "raw",
        "purpose": "裙穿透双口径：径向射线（外部锚 14mm/3.5%）+ 面-面交叠对数，短裙摆上两者结论相反",
    },
    "cloth_bake_ssd": {
        "file": "cloth_bake_ssd.py", "runner": "blender", "digest": ("iter", "GAP", "SIM"),
        "entry": "raw", "experimental": True,
        "purpose": "负向记录：SSD 交替最小二乘（旋转+平移+权重）解不出可用结果，45° 重建 190-220mm",
    },
    "cloth_bake": {
        "file": "cloth_bake.py", "runner": "blender", "digest": ("SHAPE", "BAKED", "SIM", "SET"),
        "entry": "raw",
        "purpose": "布料解算当求解器，Kabsch 旋转拟合回裙骨，产普通骨骼动画（输入 blend+outdir ang=45 fit=kabsch_rot）",
    },
    "cloth_sim": {
        "file": "cloth_sim.py", "runner": "blender", "digest": ("CLOTH f=", "CLOTH_JSON", "SHOT "),
        "entry": "raw",
        "purpose": "离线布料仿真：裙自由下垂+腿做碰撞体，量「陷进腿里的布顶点」；对照关碰撞为 256 点，开碰撞恒 0",
    },
    "skirt_vol": {
        "file": "skirt/skirt_vol.py", "runner": "blender", "digest": ("VOL ", "VOL_JSON", "PHANTOM d="),
        "entry": "raw",
        "purpose": "闭合体奇偶口径：裙件焊成闭合体后判腿顶点在体内/体外；phantom 自检已通过（-2/0/2/5/10mm → 0/0/63/105/147），真件仍受开摆边界污染",
    },
    "skirt_vis": {
        "file": "skirt/skirt_vis.py", "runner": "blender", "digest": ("VIS ", "露在外侧", "穿出深度", "腿顶点在外"),
        "entry": "raw",
        "purpose": "面-面相交再细分「腿在裙面外侧（露）」与「在内侧（贴死）」：三角级+顶点级，按件拆算",
    },
    "poke_split": {
        "file": "poke_split.py", "runner": "blender", "digest": ("SPLIT ", "SPLIT7 ", "SPLIT_MERGED"),
        "entry": "raw",
        "purpose": "可见穿透按裙件拆开（外裙 part_7 / 内衬 part_4）+ 写 asset.json measured.overlap_vis；加总会被两层反向抵消",
    },
    "render_poke": {
        "file": "render_poke.py", "runner": "blender", "digest": ("POKE ", "POKE_OBJ", "SHOT "),
        "entry": "raw",
        "purpose": "把判为「露在外侧」的裙三角涂红渲染：红块藏在大腿后 ⇒ 那批三角正是被腿盖住的布，肉眼可核口径",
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
        "file": "skirt/skirt_metrics.py", "runner": "lib",
        "digest": ("裙", "度量"),
        "purpose": "裙绑定共用度量（骨局部系穿透 / 边长伸长 / 位移），被 clearance_probe 与 verdict 共用，避免两套实现漂移",
    },
    "units_contract": {
        "file": "units_contract.py", "runner": "blender", "digest": ("HEIGHT ", "MATH", "JSON"),
        "entry": "raw",
        "purpose": "单位/身高契约：骨锚点量 Head-脚身高（避开撑盒占位体），audit 出各骨 frac 表；1 单位/厘米制判死而非静默算错",
    },
    "minwarp_glb": {
        "file": "minwarp_glb.py", "runner": "blender", "digest": ("MWG|out", "MWG|"),
        "entry": "raw",
        "purpose": "obj→glb 前用 MIN_WARP 定死四边面对角线（导出器 calc_loop_triangles 近半选差），拆边后写回原顶点法线保住着色",
    },
    "weld_part4": {
        "file": "weld_part4.py", "runner": "blender", "digest": ("WELD ", "WELDED"),
        "entry": "raw",
        "purpose": "焊连衣裙本体 split seams：part_4 3577 点碎成 437 个连通体→0.2mm 焊后 1587 点/1 体，蒙皮才撕不出细丝",
    },
    "cloth_bake_layers": {
        "file": "cloth_bake_layers.py", "runner": "blender", "digest": ("LAYER ", "INNER", "SIM ", "STRETCH", "LAYER0 重建", "BAKED"),
        "entry": "raw",
        "purpose": "双层顺序烘焙：内层裙身先烤成骨并接管为碰撞体，外层荷叶边再烤；pass=inner|outer",
    },
    "skirt_panel_bones": {
        "file": "skirt/skirt_panel_bones.py", "runner": "blender", "digest": ("有效片=", "UNIT ", "掩码", "按板配骨", "PANEL_DONE"),
        "entry": "raw",
        "purpose": "给没进解算的裙身补粗扇区骨：方位角×层各片 Kabsch 拟合荷叶边运动，part_4 裙段按板配骨+腰口羽化",
    },
    "skirt_weight_transfer": {
        "file": "skirt/skirt_weight_transfer.py", "runner": "blender", "digest": ("借骨顶点", "UNIT ", "TRANSFERED"),
        "entry": "raw",
        "purpose": "把已烘簇骨权重按距离投到另一层裙布（含平滑/羽化参数）；已被 skirt_panel_bones 取代，留作对照",
    },
    "skirt_clearance_probe": {
        "file": "skirt/skirt_clearance_probe.py", "runner": "blender",
        "digest": ("裙", "穿透", "CLEAR", "CLEAR_LEG", "CLEAR_TOP"),
        "purpose": "在**大腿骨局部系**里量裙面陷进腿肉的深度（随腿动，不受世界 z 变化干扰）；旧 POKE 的 z 带×方位格口径会被 collider 推裙「骗过」（ADR 二十.198）",
    },
    "skirt_pose_shot": {
        "file": "skirt/skirt_pose_shot.py", "runner": "blender",
        "digest": ("裙", "取证图", "SHOT_DONE"),
        "purpose": "固定抬腿角 + 弹簧跑到稳态后出 正面/侧面/斜前 三视图，判「露腿」是下摆露还是腰线内穿（ADR 二十.198）",
    },
    "skirt_cloth_ref": {
        "file": "skirt/skirt_cloth_ref.py", "runner": "blender",
        "digest": ("裙", "布料", "CLOTH_READ", "CLOTH_REF", "CLOTH_VIS"),
        "purpose": "裙摆布料参考轨（焊连续皮 + 腰口 pin + 腿碰撞）；莲这件实测锥面塌成筒，只作诊断用（ADR 二十.192）",
    },
    "skirt_schematic": {
        "file": "skirt/skirt_schematic.py", "runner": "blender+python", "digest": ("裙", "示意", "SKIRT_SCHEMA", "SKIRT_SCHEMA_DUMP"),
        "purpose": "裙骨三视图（正视/侧视/俯视）：环向几条链、每条几节、各节点半径，并叠裙件顶点投影，判骨在不在裙面里（ADR 二十.189）",
    },
    "skirt_rig": {
        "file": "skirt/skirt_rig.py", "runner": "blender_file", "digest": ("SKIRT chains", "bones="),
        "entry": None,
        "purpose": "长裙裙骨环 8 链×3 节 + 腰口锁根骨 + 扇区权重（无碰撞/无解算，ADR-009 L0）",
    },
    "glb_unpack": {
        "file": "glb/glb_unpack.py", "runner": "blender_file", "digest": ("UNPACK OK", "bytes="),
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
        "file": "rig/rig_from_joints.py", "runner": "blender_file", "digest": ("RIGU",),
        "entry": None,
        "purpose": "按外部关节坐标（参照件/扫描件）建 DEF-* 骨架并挂网格，不猜比例",
    },
    "part_split": {
        "file": "part/part_split.py", "runner": "blender_file", "digest": ("SPLIT parts", "→"),
        "doc": "docs/1003", "what": "按连通壳拆部件件（保权重/UV/材质/父子）+ 长壳刚性回头（长壳绑骨前置）",
    "purpose": "按连通壳把整模拆成部件件，保留权重/UV/材质/骨架父子"},
    "weight_rebind": {
        "file": "weight/weight_rebind.py", "runner": "blender_file",
        "digest": ("白名单重绑", "→", "BREADTH", "AUTOBREADTH", "SNAP", "PROBE"),
        "doc": "docs/1003", "what": "件级骨白名单重绑（逐点按主导骨定侧）+ 归一 + 平滑；报告越区权重",
    "purpose": "件级骨白名单重绑：把 heat 焊到隔壁肢体的权重赶出去"},
    "bind_flow": {
        "file": "bind/bind_flow.py", "runner": "blender_file", "digest": ("FLOW ", "FLOW verdict"),
        "doc": "docs/1003", "what": "一条命令跑完整条绑定链（拆件→按件 reheat→判词），产物带 sha256 清单；输入已拆过则拒跑",
    "purpose": "一条命令跑完整条绑定链，并留下可追溯的清单（docs/1003 §十四）"},
    "bind_audit": {
        "file": "bind/bind_audit.py", "runner": "blender_file", "digest": ("AUDIT ", "VERDICT "),
        "doc": "docs/1003", "what": "一条命令跑完绑定体检（权重和/串扰/拉伸/头发/归类余量）+ 判词，--shots 只给越线姿态出热力图",
    "purpose": "一条命令跑完绑定体检，给判词而不是给一堆数（docs/1003 §十二）"},
    "pose_shot": {
        "file": "pose/pose_shot.py", "runner": "blender_file", "digest": ("SHEET", "→", "STAMP_ERROR"),
        "doc": "docs/1003", "what": "任意骨姿态→正交多视图→一张拼图（行=视角列=状态，首列 rest；无 action 的姿态也看得到）",
    "purpose": "任意骨姿态 → 正交多视图 → 一张拼图（＂数字看不出好不好看＂的出口）"},
    "head_follow": {
        "file": "head_follow.py", "runner": "blender_file", "digest": ("BEFORE", "⇒"),
        "doc": "docs/1003", "what": "头到底跟不跟颈：读生成器开关 torso[head_follow] 并实测三向判据（颈吃旋转=NECK_EATEN）",
    "purpose": "头到底跟不跟颈：读/改生成器留的开关并实测判据"},
    "obj_peek": {
        "file": "obj_peek.py", "runner": "python", "digest": ("OBJ", "焊"),
        "doc": "docs/714", "what": "OBJ 焊接三数：顶点/边/碎块（技能包 s3 检查在直调）",
    "purpose": "不开 Blender 读 OBJ：面数/四边形占比/连通块/边界边/UV/材质"},
    "glb_uv_peek": {
        "file": "glb/glb_uv_peek.py", "runner": "python", "digest": ("UV", "岛"),
        "doc": "docs/751", "what": "GLB UV 岛/重叠/缩放（技能包在直调）",
    "purpose": "GLB 侧 UV/贴图检查（uv_peek 的 GLB 分身, 2026-11-29）."},
    "uv_peek": {
        "file": "uv/uv_peek.py", "runner": "python", "digest": ("UV", "岛"),
        "doc": "docs/727", "what": "UV 岛统计：岛数/面积占比/密度（技能包在直调）",
    "purpose": "S5 侧进门检查（对应 obj_peek 的精神, 2026-11-28）."},
    "uv_regen": {
        "file": "uv/uv_regen.py", "runner": "python", "digest": ("UV", "重出", "UVREGEN"),
        "purpose": "一条命令重出 UV：清点孤立点/退化面 → optcuts|xatlas|smart → pack → 当场出读数；--protect \"y0:y1[:front]\" 写 OptCuts 的 _weights sidecar（-s 权重上限）做缝规避带（ADR 二十.109/118）",
    },
    "uv_chart_shape": {
        "file": "uv/uv_chart_shape.py", "runner": "python", "digest": ("UV", "形状", "UVSHAPE"),
        "purpose": "量岛的胖瘦：紧凑度 4πA/P²、包围盒填充率、PCA 细长比、图集利用率——片少不等于好打包",
    },
    "uv_seam_metrics": {
        "file": "uv/uv_seam_metrics.py", "runner": "python", "digest": ("UV", "缝", "UVSEAM", "PNG"),
        "purpose": "缝/UV 质量读数：岛数（走 uv_peek 唯一口径）、面积畸变分位、缝长密度、缝压折边比例、可见缝（正交 z-buffer，只算两侧都露的）；--xatlas 可现场对照一轮（ADR 二十.107/114）",
    },
    "uv_swap": {
        "file": "uv/uv_swap.py", "runner": "python", "digest": ("UV", "装回"),
        "purpose": "把重出的 UV 装回原 .blend（只改 UV 层，权重/形态键零改动），并按面把旧贴图重采样到新 UV；--verify 装完复核岛数缝长（ADR 二十.113，茉子八件全 0 失配）",
    },
    "seam_zones": {
        "file": "seam_zones.py", "runner": "python", "digest": ("UV", "分区", "SEAMZONES"),
        "purpose": "把缝按分区记账并出图（含浓缩比＝可见缝占比÷可见面积占比）：head 档走器官语义（眼/眉/鼻/嘴/发际/耳侧，测地最近锚点，锚点按人像比例估）；limb 档走长轴三段×前后六带；body 档走领口/胸/腹/髋摆/下缘五段×前后；回答「这条缝糊在哪儿」（ADR 二十.118）",
    },
    "uv_shot": {
        "file": "uv/uv_shot.py", "runner": "python", "digest": ("UV", "出图", "UVSHOT"),
        "purpose": "UV 变体出图（可复现）：checker = 把 UV 当棋盘渲染读「有没有切缝线/方格被拉歪」（Blender 正交，--view front|side|back），heat = 逐面面积畸变热图（口径直接调 uv_seam_metrics.measure，--json 存分位）；多 --obj 自动并排成一张对照图（ADR 二十.118）",
    },
    "shell_weld_probe": {
        "file": "shell/shell_weld_probe.py", "runner": "blender", "digest": ("头发", "焊接", "SHELLS", "PAIR", "WELD"),
        "purpose": "判「碎壳是同一张皮被切开、还是本来独立的片」：边界顶点到别的壳的最近距离分位 + 逐阈值实焊后的壳数/边界边数/非流形边；莲发件 98.5% 为 0.0000mm 精确配点（ADR 二十.184）",
    },
    "hair_weld": {
        "file": "hair/hair_weld.py", "runner": "blender", "digest": ("头发", "焊接", "HAIRWELD", "HAIRWELD_SAVED", "HAIRWELD_SHARP", "HAIRWELD_WEIGHTS"),
        "purpose": "把按片切开后复制顶点的发件焊回连续皮（绑骨前第一步）；SHARP_DEG 按二面角补回硬边，否则切口法线并成一体会「化掉」。莲实测 813 壳→1、边界边 7707→221、静止外观不变（ADR 二十.184）",
    },
    "uv_seam_atlas": {
        "file": "uv/uv_seam_atlas.py", "runner": "python", "digest": ("UV", "缝位", "UVSEAM_ATLAS"),
        "purpose": "把「缝切在头发的哪一处」画到 3D 背面：出 UV 空间两图（逐片上色 charts / 缝线 seams，黑=压在折边、红=落在平面），再用 uv_shot.py tex 贴回身上看。发件碎壳露缝的根因判读用它（ADR 二十.183）",
    },
    "uv_tex_check": {
        "file": "uv/uv_tex_check.py", "runner": "python", "digest": ("UV", "保真", "UVTEX"),
        "purpose": "真实贴图搬迁的逐面保真度：同三角在旧 UV 从源图取色、新 UV 从烘后图取色，报 Δ 分位与超阈面占比；恒等对照钉下限（p50≈0.001）。棋盘替身验不出角错配，搬迁一律用它复算（ADR 二十.118 十四）",
    },
    "uv_topology": {
        "file": "uv/uv_topology.py", "runner": "python", "digest": ("UV", "拓扑", "TOPO"),
        "purpose": "拓扑底账：按面连通块分壳，报边界环数/环长/环围面积占壳面积比/非流形边/蝴蝶结顶点，判 OPEN|MIXED|PINHOLE。判开口只用「围面积÷壳面积」，不数边界边（二十.118 曾把 234 条边界边当脖口，翻成「主壳是圆盘」）",
    },
    "uv_verdict": {
        "file": "uv/uv_verdict.py", "runner": "python", "digest": ("UV", "判决", "UVDEC", "UVDENS"),
        "purpose": "UV 缝/畸变轨的共享判决：一条命令出八件一张表（片数/缝与可见缝除√A/p95/p99/逐面纹素密度/翻面），码 SEAM_CLEAN|OK|KNOWN|WARN|FAIL_GEOM|INVALID_SCALE；闸门值一律取 mesh_guard，--base 加回归轨（二十.118 十五）",
    },
    "leg_ledger": {
        "file": "leg_ledger.py", "runner": "blender", "digest": ("腿长对账", "LEG"),
        "purpose": "网格腿长与骨骼腿长对账：主判据 髋−裆 / H（生理 0.04–0.08H，股骨头 0.53H − 会阴高 0.47H）。"
                   "先判腿部是否被衣件包住（裙摆围长是腿段的 ≥2.5 倍 → LEG_COVERED，裆膝都不可测，只出踝→地面），"
                   "因为裙装件上任何「切片找双腿分叉」都会把裙摆下缘当裆线，量出 0.1mm 精度的假读数。"
                   "--ref 吃未绑定源网格（用户口径：参考件不碰绑定），只出网格侧比例。"},
    "body_meter": {
        "file": "body/body_meter.py", "runner": "blender", "digest": ("体量", "METER"),
        "purpose": "体量测量：上游源件与交付分件同尺子量（z 分带稳健宽深、尺度自检 mm/m、最宽水平轴拧到 x、--norm 身高归一），逐带对照出 DIVERGED；另报分件 bbox、跨件权重组、head 壳归属（到其它对象表面 p50 距离）。内核在 body_meter_core.py（纯 numpy，可 CI 单测），页面渲染在 body_meter_page.py",
    },
    "body_meter_page": {
        "file": "body/body_meter_page.py", "runner": "python", "digest": ("体量", "PAGE"),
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
        "file": "uv/uv_overlap.py", "runner": "python", "digest": ("UV", "重叠", "UVOVL"),
        "purpose": "GLB 的 UV 壳重叠读数（uv_verdict 缺的那一条）：逐 primitive 取 TEXCOORD_0，同材质内才判重叠，网格桶 + AABB 预筛 + SAT/半平面裁剪算真实重叠面积，尘埃阈 1e-6（@4096² 约 17px²）；另报镜像复制壳与利用率。判码 NO_UV|TOO_BIG|NO_OVERLAP|DUST|OVERLAP。原在绑定区 uv_overlap_probe.py，随绑定区清理迁入，算法未改，只加 CLI 与两道闸门（无 UV / 超 --max-tris 直接拒，不静默报干净）",
    },
    "uv_transfer": {
        "file": "uv/uv_transfer.py", "runner": "blender", "digest": ("UV", "搬UV", "UVT"),
        "purpose": "按顶点坐标把 UV 从 A 件搬到 B 件，**允许目标面数是源的子集**（uv_swap 是同拓扑装回，删过面/拆过壳会失配）。命中率 < --min-hit(0.98) 判 FAIL 不写文件。本件 head 8508→8292 面命中 1.0000，装完 uv_verdict 回 charts=1/缝0",
    },
    "weight_move": {
        "file": "weight/weight_move.py", "runner": "blender", "digest": ("权重", "WMOVE"),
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
    "quad_paint": {
        "file": "quad_paint.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按面顶点数逐面上色（四边绿/三角红/n-gon蓝）：material_index 直上，不渗色（preview_parts --faceset 走顶点色，三角件会整车染红）；打 QP 行带三色计数/quad_pct/tri_eq，与 topo_flow 同判据可对拍",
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
        "file": "uv/uv_atlas_match.py", "runner": "python", "digest": ("UVATLAS",),
        "purpose": "判「这份 UV 和这张图集是不是一对」——uv_verdict 只看缝长/畸变/翻面，UV 可以在几何上满分却和图集完全不对应（贴上去满身黑斑错色，渲一张才知道）。把 UV 三角形栅格化得 U，图集非纯黑像素得 P，报 cover=|U∩P|/|U|（腐蚀 --erode 像素后算，避抗锯齿虚高）与 fill=|U∩P|/|P|，判码 MATCH|MISMATCH|NO_UV，另出洋红/绿/白三色叠图。局限：footprint 吻合但内容错位（例如同一团岛形、逐面偏移）时 cover 仍可能 >0.95，只靠 cover 判不出——要坐实得配镜像一致性（对称件上镜像顶点采到的色应相近，实测交付 head ΔR 0.225 vs 随机 0.272）。桩用 --selftest（自洽对 / 平移失配 / 纯黑图）",
    },
    "uv_area_budget": {        "file": "uv/uv_area_budget.py", "runner": "python", "digest": ("UV", "预算"),
        "doc": "docs/727", "what": "UV 面积预算：部件面积占比 vs 配额（技能包 s4a 在直调）",
    "purpose": "UV 面积预算表 + 连通件渲染图（给用户选版时看的那张图）。"},
    "glb_texture_peek": {
        "file": "glb/glb_texture_peek.py", "runner": "python", "digest": ("贴图尺寸", "总 texel="),
        "doc": "docs/751", "what": "GLB 贴图槽位/尺寸/外链（技能包在直调）",
    "purpose": "GLB 侧贴图/材质结构检查（贴图审核第一刀，2026-12-01）."},
    "ref_audit": {
        "file": "ref_audit.py", "runner": "python", "digest": ("REF", "参考"),
        "doc": "docs/775", "what": "参考图审计：分辨率/主体占比/可用性（技能包在直调）",
    "purpose": "参考图（立绘/三视图）分区体检，只读、不动盘（2026-12-03）。"},
    "long_shell_chain": {
        "file": "long_shell_chain.py", "runner": "blender_file", "digest": ("[long_shell]", "[chain "),
        "doc": "docs/173", "what": "下垂长壳自动手术：找壳 + 建 2 级 DEF- 链骨（技能包 u2 在用）",
    "purpose": "下垂长壳自动手术（docs/173/174 方法的工具化，2026-12-01 某资产裙摆验证）"},
    "fbx_to_obj": {
        "file": "fbx_to_obj.py", "runner": "blender_file", "digest": ("OBJ", "焊", "IMPORT"),
        "doc": "docs/714", "what": "FBX → 焊后 OBJ（工具链输入，技能包 s2 在用）",
    "purpose": "FBX（四边面默认导出）→ 焊后 OBJ，供工具链消费（docs/714）"},
    "view_compare": {
        "file": "view_compare.py", "runner": "blender_file", "digest": ("VIEW", "grid", "FACING", "RENDER", "STAMP_ERROR", "VIEWCOMPARE_GRID"),
        "doc": "docs/1022", "what": "多版对比拼图：参考图顶行 + 每版一行（run.py viewcompare）",
    "purpose": "多版 / 参考图并排对照渲染（只渲不判）"},
    "split_gate": {
        "file": "split/split_gate.py", "runner": "blender_file", "digest": ("件数", "判词"),
        "doc": "docs/793", "what": "拆件门禁：六条判据任一 ERROR 即非零退出（G1–G6）",
    "purpose": "拆分形态门禁：绑定件（.blend）与成品（.glb）必须是「部件拆分」形态"},
    "skill_cmd_check": {
        "file": "skill_cmd_check.py", "runner": "python", "digest": ("C1", "C2", "判词", "SKILLCMDS_FAIL"),
        "doc": "docs/1022", "what": "技能包命令对账：skill 里写的 run.py 子命令与 *.py 是否真的存在",
    "purpose": "技能包说的命令真的存在吗（纯 stdlib，不开 Blender，几秒）"},
    "ikfk_wire": {
        "file": "ikfk_wire.py", "runner": "blender_file", "digest": ("WIRE", "VERIFY", "判词", "USAGE"),
        "doc": "docs/1022", "what": "修控制层空转：FK/IK 成对拷贝去重（FK=1、IK=0）并双模验证",
    "purpose": "修 Rigify 式骨架「控制层空转」：成对 FK/IK 拷贝去重（FK=1、IK=0），并当场验证"},
    "test_limb_geom": {
        "file": "tests/test_limb_geom.py", "runner": "python", "digest": ("判词",),
        "doc": "docs/1022", "what": "部位探针纯函数判据：侧别/词干/色带/投影/取景（裸 python，9 例）",
    "purpose": "部位探针的纯函数判据（裸 python，不开 Blender）"},
    "mesh_topo": {
        "file": "mesh/mesh_topo.py", "runner": "none", "digest": (),
        "doc": "docs/1022", "what": "并查集唯一实现（union_find / component_labels），三处内联收口",
    "purpose": "网格拓扑的并查集（纯函数，不开 Blender）"},
    "test_mesh_topo": {
        "file": "tests/test_mesh_topo.py", "runner": "python", "digest": ("判词",),
        "doc": "docs/1022", "what": "并查集判据 5 条（同边同根/跨块不并/孤立点/union 返回值）",
    "purpose": "并查集判据（纯 python）"},
    "weight_util": {
        "file": "weight/weight_util.py", "runner": "none", "digest": (),
        "doc": "docs/1022", "what": "逐顶点权重的唯一读法（主导组 / 链权重和），八处循环收口（dupe_audit 一簇）",
    "purpose": "逐顶点权重的唯一读法（纯函数，不开 Blender）"},
    "test_weight_util": {
        "file": "tests/test_weight_util.py", "runner": "python", "digest": ("判词",),
        "doc": "docs/1022", "what": "权重读法判据：并列取先出现 / 0 权不算主导 / allow 排除选区组",
    "purpose": "逐顶点权重读法的判据（纯 python，不开 Blender）"},
    "test_bone_name_scope": {
        "file": "tests/test_bone_name_scope.py", "runner": "python", "digest": ("判词",),
        "what": "骨名归属判据：MMD 数字后缀指骨（人指１/親指０/手捩3）算本链、跨侧不算、足先EX 归脚",
    "purpose": "骨名归属判据（is_local / side_of / basename，纯 python）"},
    "dupe_audit": {
        "file": "dupe_audit.py", "runner": "python", "digest": (),
        "doc": "docs/1022", "what": "重复窗口扫描：找出同一段逻辑抄了几份（按 长度×份数 排序，只报候选）",
    "purpose": "找「同一段逻辑抄了多份」的窗口（纯 python，不开 Blender）"},
    "mesh_tint": {
        "file": "mesh/mesh_tint.py", "runner": "none", "digest": (),
        "doc": "docs/1022", "what": "把可疑顶点直接染到网格上（顶点色，sRGB→线性），供各涂色脚本共用",
    "purpose": "把「哪块可疑」直接染到网格上（顶点色），不再按材质/贴图硬塞"},
    "test_mesh_tint": {
        "file": "tests/test_mesh_tint.py", "runner": "python", "digest": ("判词",),
        "doc": "docs/1022", "what": "顶点色公共件纯函数判据（7 例）",
    "purpose": "顶点色公共件的纯函数判据（裸 python）"},
    "limb_geom": {
        "file": "limb_geom.py", "runner": "none", "digest": (),
        "doc": "docs/1022", "what": "部位探针纯函数唯一实现（不 import bpy，可单测）",
    "purpose": "部位探针的纯几何/纯命名函数（不依赖 bpy，可裸 python 单测）"},
    "limb_probe": {
        "file": "limb_probe.py", "runner": "blender_file", "digest": ("DISP", "MODE", "CONTAM", "判词", "FACING", "NO_EFFECT", "NO_REGION_VERTEX", "USAGE"),
        "doc": "docs/1022", "what": "肢体件特写探针：只动一根骨、只框这段、出静息/摆后/差异三联图",
    "purpose": "单个肢体件特写探针：只动这根骨、只框这条腿、出「静息 | 摆后 | 差异」三联图"},
    "export_assert": {
        "file": "export_assert.py", "runner": "blender_file", "digest": ("A1", "A2", "A3", "A4", "VERDICT"),
        "doc": "docs/1003", "what": "导出前断言：影响数≤4/无PreserveVolume/手单骨刚性/肢体链骨长≤0.35H（glTF=LBS）",
    "purpose": "导出前断言：glTF 只带 LBS + JOINTS_0/WEIGHTS_0(VEC4)，所以「视口好看」不等于「引擎达"},
    "chain_resolve": {
        "file": "chain/chain_resolve.py", "runner": "lib", "digest": None, "entry": None,
        "doc": "218",
        "what": "骨链解析（BoneChainResolver）：给根骨名，自动收齐同根全部段、按 head→tail 排序成链并给每段权重覆盖",
        "purpose": "不再硬编码 DEF-shin.{side}；CHAIN_BROKEN 的前置判定要有「链到底由哪几段构成」的单一答案",
    },
    "chain_gap": {
        "file": "chain/chain_gap.py", "runner": "blender_file", "digest": ("CHAIN", "VERDICT", "GATE"),
        "doc": "docs/1003", "what": "骨链覆盖闸：肢体长件跨了几段骨就必须有对应顶点组，缺链即 FAIL",
    "purpose": "骨链覆盖闸：网格件在空间上跨了几段骨，就必须有对应顶点组。"},
    "split_audit": {
        "file": "split/split_audit.py", "runner": "blender_file", "digest": ("SPLIT ",),
        "doc": "docs/793", "what": "拆没拆件：对象数/材质数/最大连通壳占比",
    "purpose": "`splitgate` 的读数视图（薄封装，不再自带判据）"},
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
        "file": "weight/weight_probe.py", "runner": "blender_file", "digest": ("CHAIN ", "PROBE "),
        "entry": "weights",
        "purpose": "动态权重探针：转控制骨量差分位移，purity 判权重是否被布/腿抢走（docs/774）",
    },
    "anim_fkwalk": {
        "file": "anim/anim_fkwalk.py", "runner": "blender_file",
        "digest": ("FKWALK ", "status"),
        "entry": "fkwalk", "purpose": "非 Rigify 骨架的 FK 走循环：骨名族自动映射 + 逐骨实测摆动轴 + 落地读数（2026-12-09）",
    },
    "anim_limits": {
        "file": "anim/anim_limits.py", "runner": "blender_file", "digest": ("CLIP ",),
        "entry": "limits", "purpose": "动作可用性体检：关节超限/左右同相/骨长拉伸（docs/765）",
    },
    "anim_walkgen": {
        "file": "anim/anim_walkgen.py", "runner": "blender_file",
        "digest": ("KNEE_SIGN", "GEN ", "DROP_STILLS", "WROTE"),
        "entry": "walkgen", "purpose": "程序化步态：轨迹+数值IK+脚掌压平（docs/766）",
    },
    "worst_edges": {
        "file": "worst_edges.py", "runner": "blender_file", "digest": ("BONE ", "EDGES ", "d=", "OVER_LIMIT", " | "),
        "entry": "where", "purpose": "指定骨/轴/角度定位最坏的边",
    },
    # ── 验收出图 / 控制台 ────────────────────────────────────────────────
    "shot_turnaround": {
        "file": "shot/shot_turnaround.py", "runner": "blender_script", "digest": None, "entry": "shots",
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
        "file": "batch_shots_backfill.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "批量补 UV 热区底图 front/side/back/grid + facing sidecar（dry-run 默认，--apply 真渲）",
    },
    "hot_sidecar_backfill": {
        "file": "hot_sidecar_backfill.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "已有三视图但缺 _facing.json 的存量热区件补 sidecar（调 facing.py --json，不重渲）",
    },
    # ── 遗留 DIGEST（run.py 不直接调用，保留原摘要表以免行为变化）──────────────
    "frame_worst": {
        "file": "frame_worst.py", "runner": "blender_script", "digest": ("ACTION ", "WORST", "d=", "loc="),
        "entry": None, "purpose": "（遗留）逐帧最坏边摘要关键词",
    },
    "pose_check": {
        "file": "pose/pose_check.py", "runner": None, "digest": ("REST", "POSE ", "head="),
        "entry": None, "purpose": "（遗留）姿态检查摘要关键词",
    },
    # ---- 2026-12-11 自动草稿入账：purpose 取自各脚本 docstring 首句（run.py tools --draft 生成）
    # 生成判据见 test_tool_draft.py；缺 docstring 的 8 个未入账，补一句再跑同一命令。
    "add_toe_bones": {"file": "add_toe_bones.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "给单刚体脚加 toe 骨（DEF-toe.L/R）并按＂脚骨局部前向比例＂拆前掌权重。"},
    "align_rig": {"file": "align_rig.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "骨架朝向拟合：在 4 个 Z 旋 × 2 个镜像里按远端手链 A0 总和选最优（§二十.134）。"},
    "anim_check": {"file": "anim/anim_check.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "blend 动画干扰体检（§二十.152）。"},
    "anim_clip_suite": {"file": "anim/anim_clip_suite.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Phase 2 动作能力：解析 IK 生成 walk / run / idle，逐帧量＂能不能用＂"},
    "anim_matrix": {"file": "anim/anim_matrix.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "动作测试矩阵执行器：把 anim/test_matrix.json 的声明跑成可复算的表。"},
    "ankle_rim_smooth": {"file": "ankle_rim_smooth.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把靴口那一圈「短边但权重硬切」的边权重拉平。"},
    "arm_lab": {"file": "arm_lab.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "手臂环节批量驱动（§二十.165）。"},
    "atlas_class": {"file": "atlas_class.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "全库体检定级 + 出图（§二十.159）。"},
    "atlas_summary": {"file": "atlas_summary.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "全库体检汇总（§二十.158）：读 atlas_batch 的 jsonl，出分类表 + 一张图。"},
    "bind_cov": {"file": "bind/bind_cov.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "绑定覆盖体检（任意 blend）：每骨 wsum/wmax + 未加权率 + BIND_RISK 判词"},
    "bind_sweep": {"file": "bind/bind_sweep.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "一批候选件过同一副骨架、同一套 heat，产出「绑定是否真生效」的分布"},
    "body_xray": {"file": "body/body_xray.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "去掉衣裙 + x 光透视，把骨柱画进体块里看位置。"},
    "bone_ledger": {"file": "bone_ledger.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "P1 跨件一致性（骨长台账 + 污染嫌疑骨分诊）。"},
    "chain_prune": {"file": "chain/chain_prune.py", "runner": "blender_script", "digest": None, "entry": "raw",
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
    "glb_motion_probe": {"file": "glb/glb_motion_probe.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "glb 动作/蒙皮探针（§二十.160）：只读 JSON chunk，不起 Blender。"},
    "hair_motion_shot": {"file": "hair/hair_motion_shot.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把＂真的会动＂渲染成一段视频（逐帧 workbench + ffmpeg）"},
    "hair_spring_sweep": {"file": "hair/hair_spring_sweep.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "发链弹簧参数可行域扫描（纯 python，不需要 Blender）"},
    "hair_weld_diag": {"file": "hair/hair_weld_diag.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "焊接到底「动了什么」：位移 / 法线夹角 / 主导骨分歧"},
    "hand_gate": {"file": "hand_gate.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "手区五条门禁（§二十.129 冻结 + §二十.129.2 实施口径）。"},
    "hip_anchor_probe": {"file": "hip_anchor_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "大腿顶骨有没有锚到臀部曲线：髋屈逐档量「髋褶间隙 + 膝高 + 转轴高」"},
    "hip_pivot": {"file": "hip_pivot.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 DEF-thigh.L/R 的骨头（髋关节）上下移到指定 z，尾端（膝）不动。"},
    "hip_shift": {"file": "hip_shift.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 DEF-thigh.L/R 的骨头沿 X（前后）平移，尾端（膝）不动。"},
    "ik_shot": {"file": "ik/ik_shot.py", "runner": "blender_script", "digest": None, "entry": "raw",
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
    "part_audit": {"file": "part/part_audit.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "拆分件体检——按 `part` 属性与 Tripo 材质两种口径，看＂一件里混了多少东西＂。"},
    "pmx_fit": {"file": "pmx/pmx_fit.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "拿 PMX 骨架当**参照模板**，量它落到别的网格上还差多少"},
    "pose_metrics": {"file": "pose/pose_metrics.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "一个姿态一张表：位移分布 + 边长伸长分布 + 最差点落在哪根骨"},
    "pose_scan": {"file": "pose/pose_scan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "全库姿态扫描 + A-pose 隔离清单（§二十.149）。"},
    "probe_b15_helpers": {"file": "probes/probe_b15_helpers.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批15 四组「同名同体」合并的等价性。"},
    "probe_b16_split": {"file": "probes/probe_b16_split.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "批16：iris_mask / pick_by_side / script_argv 三簇旧体 vs 新实现。"},
    "probe_b17_dead": {"file": "probes/probe_b17_dead.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批17：两处 `return` 之后的死代码删掉，行为必须一字不变。"},
    "probe_b20_girth": {"file": "probes/probe_b20_girth.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批20：把 body_metrics 的围长数学搬进 core.proportions 后逐位对数。"},
    "probe_b21_metrics": {"file": "probes/probe_b21_metrics.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "批21：边长/应变度量收进 core.metrics 后逐位对数。"},
    "probe_b22_pose": {"file": "probes/probe_b22_pose.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批22：底姿铺开 / 叠角原语收进 core.pose 后逐位对数（需 Blender）。"},
    "probe_b23_parts": {"file": "probes/probe_b23_parts.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "批23：件分类 / 扫掠判词 / 区间解析收进 core 后逐位对数（纯 python）。"},
    "probe_b24_bind_audit_ab": {"file": "probes/probe_b24_bind_audit_ab.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批24：bind_audit 的件分类改走 core.partclass 之后，真件前后对照（需 Blender）。"},
    "probe_b26_foreign_rig": {"file": "probes/probe_b26_foreign_rig.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批26：姿态空转（no-op pose）——门禁的 6 个姿态里，有几根真的动了肉？"},
    "probe_b28_xside_effect": {"file": "probes/probe_b28_xside_effect.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批28：跨侧串权——不是＂权重有没有超 0.30＂，是＂对侧骨一动，这边跟着走多远＂。"},
    "probe_b29_xside_sweep": {"file": "probes/probe_b29_xside_sweep.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "批29：跨侧串权的全库普查（效果口径 = 顺带把权重口径一起出）。"},
    "probe_batch7_equiv": {"file": "probe_batch7_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "第七批五个助手搬家的对账（需 Blender，用真件顶点）。"},
    "probe_bvh_equiv": {"file": "probes/probe_bvh_equiv.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "9 处 `def tr` 合并到 core.skirt_bvh.bvh_tris 的等价性。"},
    "probe_cap_equiv": {"file": "probes/probe_cap_equiv.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "cap_hair / hair_cap 合并到 shell_key.cap_top 的等价性。"},
    "probe_collide_equiv": {"file": "probes/probe_collide_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "四个「evaluated 世界坐标 + 两组面集求交」函数合并到 core.skirt_bvh.collide。"},
    "probe_eval_copies_equiv": {"file": "probes/probe_eval_copies_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "三处「evaluated 世界坐标数组」合并到 core.eval.vert_array。"},
    "probe_hair_arc_equiv": {"file": "probes/probe_hair_arc_equiv.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "hair_arc 合并的等价性（4 份旧实现 → 1 份）。"},
    "probe_helpers_equiv": {"file": "probes/probe_helpers_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "第六批三个＂搬进 core＂的助手，逐项对账（需 Blender）。"},
    "probe_pose_equiv": {"file": "probes/probe_pose_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "setpose / hinge 收敛的等价性证据（Blender 内跑）"},
    "probe_selfoverlap_equiv": {"file": "probes/probe_selfoverlap_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "三份 `self_pairs` 合并到 core.skirt_bvh.self_overlap。"},
    "probe_snap_equiv": {"file": "probes/probe_snap_equiv.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "`snap` 家族收敛的等价性证据（Blender 内跑）"},
    "probe_testkit_equiv": {"file": "probe_testkit_equiv.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "把 25 个 test_*.py 的 runner 换成 testkit 之后，逐字节对账。"},
    "probe_verdict_batch2": {"file": "probe_verdict_batch2.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "B4 第二批的等价性探针：14 个工具接上 `RESULT` 末行。"},
    "probe_verdict_batch3": {"file": "probe_verdict_batch3.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "证明＂只补出口、没动判据＂，把 B4 第三批全部 101 个文件过一遍。"},
    "probe_verdict_equiv": {"file": "probe_verdict_equiv.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "B4 第一步的等价性探针：`core/verdict.py` 的出口与词表。"},
    "rig_arm_build": {"file": "rig/rig_arm_build.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "【已停用 §二十.149】A-pose 基座禁止使用。"},
    "rig_structure": {"file": "rig/rig_structure.py", "runner": "blender_script", "digest": None, "entry": "raw",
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
    "skirt_drag_probe": {"file": "skirt/skirt_drag_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "「抬腿把裙子拖走多少」的逐顶点读数（blend 侧，不分 GBL）"},
    "skirt_flare_probe": {"file": "skirt/skirt_flare_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "「外扩（flare）」校正量的可行性探针（ADR 二十.211）。"},
    "skirt_gt_merged": {"file": "skirt/skirt_gt_merged.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "多物体合并后的 GT 复量：MMD 是多物体（裙常单独成模），只取最大 mesh 会截断 GT。"},
    "skirt_iso": {"file": "skirt/skirt_iso.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "只留裙层 + 画出裙骨，逐角度看裙子自己的变形（无身体遮挡）。"},
    "skirt_mode_qa": {"file": "skirt/skirt_mode_qa.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "同一裙岛、同一 60° 姿态，多种权重方案的并排渲染 QA。"},
    "skirt_phys_probe": {"file": "skirt/skirt_phys_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "裙摆物理探针：把裙岛挂成布料、身体做碰撞体，跑 60 帧，逐帧量穿透。"},
    "skirt_push_panel": {"file": "skirt/skirt_push_panel.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "裙后片外扩（最小建模修补试验）：只推「后侧下摆」，不动其他区域。"},
    "skirt_rim_spine": {"file": "skirt/skirt_rim_spine.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "只给裙口一圈（z 窗口 + hips 主导）少量 spine 份额，缓解弯腰时衣身沉进裙子。"},
    "skirt_rule_eval": {"file": "skirt/skirt_rule_eval.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "四条裙判据的跨资产批量评估：同一次 blender 进程里循环跑，逐件输出 JSON 行。"},
    "skirt_swing_sim": {"file": "skirt/skirt_swing_sim.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "裙摆「弹簧链」探针（顶点级，不做骨）——回答＂裙物理到底有没有量级＂。"},
    "skirt_thighbind": {"file": "skirt/skirt_thighbind.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "裙片选点 + 整片绑 thigh + 穿模读数 + 渲染 QA（一步到位，不建骨）。"},
    "split_atlas": {"file": "split/split_atlas.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "拆法图谱：把现有全部分件手段并排量一遍（§二十.157）。"},
    "split_atlas_plot": {"file": "split/split_atlas_plot.py", "runner": "lib", "digest": None, "entry": None,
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
}

# 台账尾部追加区（578 行）搬进 ledger_appended.py：新条目写那边，字面量区不再被追加语句牵动。
from ledger_appended import DELIVER_CHAIN, apply as _apply_appended  # noqa: F401  DELIVER_CHAIN 由 run.py 从这里取

_apply_appended(TOOLS)
del _apply_appended


# 公共层登记表搬进 ledger_appended.py（与 TOOLS 追加区同处）：任务区不再被登记数据牵动。
from ledger_appended import PUBLIC_LAYER  # noqa: F401  规则 36 的唯一人工输入
