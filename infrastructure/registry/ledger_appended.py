# -*- coding: utf-8 -*-
"""台账尾部追加区（2026-12-11 从 `rigcheck_tools.py` 搬出）。

**为什么是单个模块而不是 `ledger/` 包**：本仓已有 `ledger.py`（台账与盘上文件的比对），
包目录会把它整个遮住——`import ledger` 拿到的是包，`ledger.scan()` 当场 AttributeError。
第一次就踩了：测试红的是 `test_ledger.py`，不是搬过去的那些代码。同名遮蔽是静默的，
所以这里刻意选一个不会与任何现有模块重名的文件名。

搬出原因：新脚本登记几乎全是 `TOOLS["x"] = {...}` 这种**追加语句**，永远落在文件末尾——
于是每加一个脚本都要动同一个文件、同一个位置（该文件一天被改 50 次就是这么来的）。

分两层：
- 模块级：`DELIVER_CHAIN` / `_BUCKET_CLI_12_05` / `_B_PROBES` / `tool_file()` —— 它们是**被别处
  import 的名字**（`run.py` 直接 `from rigcheck_tools import DELIVER_CHAIN`），不能埋进函数，
  否则名字消失、import 报 ImportError（第一次搬就踩了：等价校验只比 TOOLS，漏了模块级导出）。
- `apply(T)`：只做 `TOOLS[...]` 的写入，按原顺序执行，后写覆盖前写。

`rigcheck_tools.TOOLS` 仍是唯一出口；新增条目写进 `apply()`，不要回填字面量区。
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import json
import os

_TOOL_ROOT = str(TOOL_REPO_ROOT)


_BUCKET_CLI_12_05 = {
    "dimension_check": "验证资产次级维度选择器（docs/159）：服装/生成源从 status 派生、切服装联动封",
    "e1_gate": "e1_gate.py — E1 闸门聚合：跑完生成端一条命令出全部判据（docs/603 E",
    "e1_synthetic_test": "tools/rig/e1_synthetic_test.py — 合成极端案例轰炸 part_peek：已知缺陷",
    "head_split_scan": "head_split_scan.py — 头身分离可行性扫描（连通域口径）。",
    "hy31_bind_lab": "Run and compare candidate bindings for one Hua",
    "normalize_asset_paths": "normalize_asset_paths.py — 把存量 asset.json 的绝对路",
    "parts_tab_check": "验证「分件预期」收敛为变体页第五 tab（docs/161）：阶段轴无独立分件入口、",
    "redraw_candidates": "局部重绘候选 JSON 的只读体检（docs/119 §五.3 登记规范的机器校验）。",
    "render_registry_check": "验证渲染落点单一事实源（docs/158）：封面主图=3D 分色、设计基准降角标、清单字段完",
    "smart_joints": "tools/rig/rig_smart_joints.py — ARP AI 关节反解（smart_metarig 流程",
    "tab_insights_check": "验证 167 三项「补进现有 tab」的运行时行为：预算汇总 / 跨关节跨度预警 / 边界边",
    "variant_redesign_check": "验证变体页重做（C 白模面板 / A 四版同看 / B 全版矩阵）。",
    "variant_selection_check": "验证「选版线索图表」在真浏览器里渲染的是落盘读数，不是前端现算。",
    "vtabs_config_check": "验证变体页五 tab 的配置驱动与能力门控（164）。",
}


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


DELIVER_CHAIN = [
    # 拆件闸排第一：`skillxref` ④ 点过名——deliver 链原来不含拆件闸，U1 第 3 步 FAIL 也照交。
    {"role": "split",  "probe": "split_gate",   "report": "split",  "manifest_flag": "--split"},
    {"role": "gate",   "probe": "glb_gate",     "report": "gate",   "manifest_flag": "--gate"},
    {"role": "deform", "probe": "probe_deform", "report": "deform", "manifest_flag": "--probe"},
    # R21-F2：anim 环权威读数源 = glb_probe --probe anim（交付件是 GLB，blend 侧动作集
    # 与导出后的 GLB 动作集不重合——test_anim_side.py 实测 14/40 覆盖 + 4 幻影名）。
    {"role": "anim",   "probe": "glb_probe",    "report": "anim",   "manifest_flag": "--anim"},
]


def _script_rel(stem: str) -> str:
    """`_BUCKET_CLI_12_05` 这类「只有名字」的旧桶，file 字段按盘上真实位置补。

    2026-12-12 分层后脚本可能在族目录里（head_split_scan → head/head_split_scan.py），
    默认写 `f"{stem}.py"` 会让 `toollint/tools-registry` 判「台账里的脚本不在盘上」。
    不用 registry.script_file：本模块被 rigcheck_tools import，registry 又反向依赖，易成环。
    """
    here = _TOOL_ROOT
    rel = _STEM_INDEX.get((here, stem))
    return rel if rel else f"{stem}.py"


_STEM_INDEX: dict = {}


def _build_stem_index(here: str) -> None:
    """一次 listdir 建「stem → 盘上相对路径」索引。

    2026-12-15 实测：旧实现每查一个 stem 就 `listdir` + 逐族 `isdir`，`_normalize_files`
    在 400+ 条台账上跑一遍 = 2.4 万次 stat、3.3s，占 `toollint --fast` 的四分之一。
    索引口径与旧实现等价：先根级，再按族目录字典序找第一个命中。
    """
    try:
        names = sorted(os.listdir(here))
    except OSError:
        return
    for d in names:
        sub = os.path.join(here, d)
        if not os.path.isdir(sub):
            continue
        for f in sorted(os.listdir(sub)):
            if f.endswith(".py"):
                _STEM_INDEX.setdefault((here, f[:-3]), f"{d}/{f}")
    # architecture.json 声明的分层目录（infrastructure/、diagnostics/ 等）按整棵子树纳入；
    # 否则新迁入的二层脚本会被 _normalize_files 回退成根级裸名。
    try:
        with open(os.path.join(here, "architecture.json"), encoding="utf-8") as _f:
            _layers = json.load(_f).get("layers", {})
    except (OSError, ValueError):
        _layers = {}
    if isinstance(_layers, dict):
        for _layer, _spec in sorted(_layers.items()):
            if not isinstance(_spec, dict) or not _spec.get("scripts", True):
                continue
            _base = os.path.join(here, _layer)
            if not os.path.isdir(_base):
                continue
            for _dirpath, _dirnames, _files in os.walk(_base):
                _dirnames[:] = sorted(d for d in _dirnames if not d.startswith(".") and d != "__pycache__")
                for f in sorted(_files):
                    if f.endswith(".py") and f != "__init__.py":
                        _rel = os.path.relpath(os.path.join(_dirpath, f), here).replace(os.sep, "/")
                        _STEM_INDEX.setdefault((here, f[:-3]), _rel)
    for f in names:                      # 根级优先：覆盖族目录里的同名件
        if f.endswith(".py"):
            _STEM_INDEX[(here, f[:-3])] = f


def _normalize_files(T) -> None:
    """`file` 一律归一成「盘上真实相对路径」（2026-12-12 分层收口）。

    族目录化后字面量区/追加区里还留着裸名（`bone_trim.py`），`toollint/tools-registry`
    判「台账里的脚本不在盘上」。逐条改是每次迁族都要重来一遍的苦工，所以放在唯一出口：
    `apply()` 里归一一次，重放（fresh={} → apply）与线上 TOOLS 完全一致。
    """
    for _m in T.values():
        f = _m.get("file")
        if f and "/" not in f:
            _m["file"] = _script_rel(f[:-3] if f.endswith(".py") else f)


def apply(T):
    _build_stem_index(_TOOL_ROOT)

    T["texgen_plan"] = {
        "file": "texgen/texgen_plan.py", "runner": "python", "digest": ("贴图生成统筹", "路线:"),
        "doc": "docs/2026-12-19-texgen-hub",
        "what": "贴图生成统筹：读 OBJ/GLB（.blend 给路由）→ 选路线 A/B/C/D/E → 列门禁/产出/验收命令",
        "purpose": "一个文件夹统筹贴图生成：路线 A–D 沿用 G2 贴图卡，路线 E 接入外部 AI 上色（先分析确认再上色，默认 7.5 成/2K）",
    }

    T["texgen_brief"] = {
        "file": "texgen/texgen_brief.py", "runner": "python", "digest": ("贴图生成任务书", "阶段 0"),
        "doc": "docs/2026-12-19-texgen-hub",
        "what": "生成给外部 AI 桌面代理的《贴图生成任务书》：四阶段，阶段 0 先分析结构/UV/材质球并等确认",
        "purpose": "把小红书/小黑盒那套「工程+参考图扔给 AI 上色」固化成可复用的交接提示词",
    }

    T["texgen_check"] = {
        "file": "texgen/texgen_check.py", "runner": "python", "digest": ("贴图生成验收", "RESULT "),
        "doc": "docs/2026-12-19-texgen-hub",
        "what": "上色/贴图生成后的机器验收闸：BaseColor/PBR 槽位/POT/尺寸/外链/材质数（GLB/OBJ）",
        "purpose": "AI 上色落盘后先跑机器读数，观感仍交用户四视图勾选；末行 RESULT 统一判决",
    }


    # —— lena 真实权重修复闭环（2026-12-19）——
    T["bind_weight_candidate"] = {
        "file": "bind/bind_weight_candidate.py", "runner": "blender_file",
        "digest": ("CANDIDATE_REPORT ",), "entry": "raw",
        "purpose": "在真实 lena blend 上按缺陷簇 repair_region 生成 W0-W4 权重候选并记录指纹/修改范围",
    }
    T["bind_weight_select"] = {
        "file": "bind/bind_weight_select.py", "runner": "python",
        "digest": ("WEIGHT_SELECT ",), "entry": "raw",
        "purpose": "消费真实 clip_suite 多动作结果与候选报告，按目标改善/保留动作非回归/非目标网格约束选择或保留原资产",
    }

    # —— 纯几何合同（2026-12-15，docs/909 第二轮 level 1）——
    T["geom_contract"] = {
        "file": "tools/gate/geom_contract.py", "runner": "python", "digest": ("7/7", "夹具 "),
        "doc": "docs/909",
        "what": "纯几何合同：非流形/退化面/超阈折边/拉伸 p95/包围盒合同，含 7 个已知缺陷夹具",
        "purpose": "把几何判据本身钉住（不依赖 bpy、不读真实资产），先证明判得对再谈判资产",
    }
    # —— 输入来源指纹（2026-12-15，共享索引假绿治本）——
    T["input_provenance"] = {
        "file": "infrastructure/registry/input_provenance.py", "runner": "python", "digest": ("10/10", "单测 "),
        "doc": "docs/918",
        "what": "给一次判定的输入打指纹：HEAD + 每个输入的 sha256 + 实际读模式（worktree/index/committed）；复核时 HEAD 变或读不到即 UNJUDGED",
        "purpose": "两次假绿同一根因是「本机读的树与 CI 不同」；把输入身份写进结论，才谈得上可复核",
    }
    # —— 锐评台账路径修复（2026-12-15，918 P0）——
    T["critique_path_fix"] = {
        "file": "infrastructure/reports/critique_path_fix.py", "runner": "python", "digest": ("10/10", "单测 "),
        "doc": "docs/918",
        "what": "台账证据路径的批量修复：脚本进族目录 / 文档归档两类规则，只改路径不改证据含义，写盘前查结构不变量与 landed 可逆性",
        "purpose": "把 131 条路径漂移从人工逐条改成可机械复核，并留下可逆的映射记录",
    }
    # —— 读数旁挂元数据协议（2026-12-14，Expand 期）——
    T["dep_contract"] = {
        "file": "tools/gate/dep_contract.py", "runner": "python", "digest": ("LEGACY 5", "读数 "),
        "doc": "docs/909",
        "what": "读数契约闸：dep_*.json 必须带同指纹 meta（data_sha256 + rest/edge + stat/unit/sample）",
        "purpose": "让「两次读数同一口径」可机器证明；历史件走精确白名单，脱钩/伪造/中断一律判红",
    }

    # —— 主分支执行权核验（2026-12-14，P1）——
    T["gate_audit"] = {
        "file": "tools/gate/gate_audit.py", "runner": "python", "digest": None,
        "doc": "docs/1204",
        "what": "平台侧执行权：branch protection + rulesets 九项判据（受保护/要求PR/必需gate/最新/禁force/禁删/管理员不豁免/无绕过名单）",
        "purpose": "本地留痕只到「能发现」，这一步才回答「违规进不进得了 master」；未授权返回 2，绝不把未核验说成达标",
    }
    # —— 并发提交归属（2026-12-14，GIT-ISOLATION-001）——
    T["attrib_scope"] = {
        "file": "tools/uv/attrib_scope.py", "runner": "python", "digest": None,
        "doc": "docs/decisions/ADR-015",
        "what": "归属作用域：claim（一人一份清单）/ check（staged 越界与「已被别人提交」）/ commit（只提交认领路径并核 HEAD）/ drift（base..HEAD 里我方文件落在无标记提交）",
        "purpose": "precommit_paths 只拦下一个提交，救不了正在发生的那次；这一步让「内容在、归属丢」变成可查记录，而不是靠人记得",
    }
    T["dep_meta"] = {
        "file": "diagnostics/probes/dep_meta.py", "runner": "python", "digest": ("v2", "meta "),
        "doc": "docs/909",
        "what": "旁挂 meta 的写与判：原子写主文件→算 sha→写 meta；inspect_pair 判 PASS/LEGACY/FAIL",
        "purpose": "不改主文件形状与四个读者，先把口径身份落到盘上；删 meta 即回滚",
    }

    # —— GSD 阶段一~三的 4 件 part_*（2026-12-14 搬出字面量区：1370 → 1342）——
    T["part_manifest"] = {
        "file": "tools/part/part_manifest.py", "runner": "python", "digest": ("G1 PASS", "壳 "),
        "doc": "docs/903",
        "what": "面级资产基线：原始面 →(weld_remap)→ 焊接壳 → manifest，附 G1 六项断言（只读）",
        "purpose": "GSD 第一阶段：证明每个原始面去了哪里、记录属于哪个版本；不做语义推断（初始全 unknown）",
        "entry": "partmanifest",
    }
    T["part_review"] = {
        "file": "tools/part/part_review.py", "runner": "python", "digest": ("P0 PASS", "面 "),
        "doc": "docs/906",
        "what": "审核工作台 P0/P1：原始文本↔加载器↔proxy↔region 四处逐面对齐 + 只读 proxy（face_id=原始面号）",
        "purpose": "证明人看到的每个面就是资产里的那个面；proxy 不焊接/不重排/不三角化，绝不写回资产",
        "entry": "partreview",
    }
    T["part_region"] = {
        "file": "tools/part/part_region.py", "runner": "python", "digest": ("G3 PASS", "region "),
        "doc": "docs/905",
        "what": "语义区域层：人工/视觉裁决 → region 面集（多对多壳关系），未认领面自动进 region_unknown",
        "purpose": "G3：证明单壳可切多语义、多壳可归一语义，且面索引/SHA/覆盖率/冲突都可查",
        "entry": "partregion",
    }
    T["part_classify"] = {
        "file": "tools/part/part_classify.py", "runner": "python", "digest": ("G2 PASS", "候选 "),
        "doc": "docs/904",
        "what": "几何候选规则：结构读数（环状/薄/贴合度/有向体积）→ 候选语义 + 置信度 + 证据，独立 candidates.json",
        "purpose": "GSD 阶段二：方向性语义（前后/左右/内外）禁止几何下结论；宁可 unknown 也不冒充",
        "entry": "partclassify",
    }

    # —— 7f744c0 texnormalize（2026-12-14 搬出字面量区：TOOLS 区 7 行撞 1350）——
    T["tex_normalize"] = {"file": "tex/tex_normalize.py", "runner": "python",
        "digest": ("计划：", "→ 改名账"), "doc": "docs/016", "entry": "texnormalize",
        "what": "贴图存放/命名收敛：22 套服装的贴图目录与文件名收敛到唯一规则；"
                "plan 只出账、apply 落改名账、check 只判违规（幂等，可反复跑）",
        "purpose": "让「贴图在哪、叫什么」不再靠记性：目录名只描述来源与分辨率，文件名只描述件与通道（规则见 docs/901）"}

    # —— 同为备用 entry=raw 的 3 件（1357 → 目标 ≤1350，按最新追加优先搬）——
    T["skirt_audit_chain"] = {"file": "skirt/skirt_audit_chain.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "逐帧形变连续性审计：速度 / 加速度 / 法线角变化（世界空间，裙件）。"}
    T["skirt_hit_audit"] = {"file": "skirt/skirt_hit_audit.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "碰撞目标审计：按连通岛/权重骨/射线判定命中的目标面属于碎片、皮肤还是裙褶，导出只留命中岛的可选调试图。"}
    T["skirt_audit_props"] = {"file": "skirt/skirt_audit_props.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "属性完整性快照：几何 / 权重 / 修改器 / 骨骼 / 弹簧参数，输出 JSON 供跨版本 diff。"}
    T["skirt_edge_attr"] = {"file": "skirt/skirt_edge_attr.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "skirt_edge_attr.py — 异常边归因（哪层 / 哪骨 / 权重边界 / 是否连续 / 哪帧）"}

    # —— 897b6e3 的 17 件 skirt 登记（2026-12-14 从字面量区搬出：TOOLS 区撞 1350 行）——
    T["skirt_calib_matrix"] = {"file": "skirt/skirt_calib_matrix.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "标定采样矩阵编排：按 plan 逐格调 skirt_pose_frames（测量口径单一），汇总 rest/peak/Δ/点数与两条曲线；只出观测值，不产生阈值"}
    T["skirt_protocol"] = {"file": "skirt/skirt_protocol.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "采样协议指纹：family（尺子+骨架）/ protocol（family+姿势+网格），classify_pair 区分 IDENTICAL/SAME_FAMILY_DIFFERENT_POSE/INCOMPARABLE"}
    T["skirt_asset_fingerprint"] = {"file": "skirt/skirt_asset_fingerprint.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "资产几何指纹：排序坐标+面数+面积和+包围盒哈希，区分同文件/同几何/派生/独立，供五件资产覆盖率判重"}
    T["skirt_hip_dof"] = {"file": "skirt/skirt_hip_dof.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "髋自由度实测：按 rest 骨架定义屈曲/外展/内旋三轴，量实际动画用过多少度，定采样范围"}
    T["skirt_pen_cause"] = {"file": "skirt/skirt_pen_cause.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "穿透原因探针：structure（权重份额/裙骨列几何）、frozen（不吃腿带位移）、sweep（角度扫描）、attrib（深点权重与拉伸）"}
    T["skirt_follow"] = {"file": "skirt/skirt_follow.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "确定性裙骨跟随层：按「列径向 vs 腿末端位移」cos² 分发腿旋转到 8 列裙骨，层增益 0.20/0.35/0.45，参数进 follow_config_id"}
    T["skirt_follow_experiment"] = {"file": "skirt/skirt_follow_experiment.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "static vs bone_follow 对照实验：同 36 格动作只换跟随层，逐格出降幅与点数变化；只做对照，不产生阈值"}
    T["skirt_column_gap"] = {"file": "skirt/skirt_column_gap.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "穿透点方位归桶：落在裙骨列上、中间带还是列间缝（8 列 45° 等分），验证残余穿透是否集中在缝"}
    T["skirt_side_fix"] = {"file": "skirt/skirt_side_fix.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "B08 侧映射修复：按权重质量数据驱动交换肢体网格 L/R 顶点组 + 清除跨侧残留 + 单骨隔离验证；中线骨与包裹件显式跳过"}
    T["skirt_weight_trim"] = {"file": "skirt/skirt_weight_trim.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "B06 四影响裁剪：naive / protect_thigh 两策略，逐姿态量几何位移差、主导组变化、thigh 质量保留；只解兼容性不谈穿透"}
    T["skirt_round8_assemble"] = {"file": "skirt/skirt_round8_assemble.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "第八轮证据装订：修复前后两份 BindingGate 判定 + 侧映射记录 + 裁剪对照 + 新绑定身份冻结哈希"}
    T["skirt_reachability"] = {"file": "skirt/skirt_reachability.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "声明可达域（P0.1）：冻结姿态包络内扫掠体素并集 + 边界不确定圈 + 留出姿态覆盖率自检；与观测占据域严格分离"}
    T["skirt_reachability_audit"] = {"file": "skirt/skirt_reachability_audit.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "负样本资格按可达域重分配（P0.2）：REACHABLE_CONFIRMED_NEGATIVE / REACHABILITY_UNKNOWN / UNREACHABLE 三态，只改分母不改几何"}
    T["skirt_negatives_v2"] = {"file": "skirt/skirt_negatives_v2.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "负样本资格集合（P0.1/P0.2）：只用人体系几何（depth + 到表面距离）分四类，20mm 栅格去重与顶点面积权重，规则先于代理结果冻结"}
    T["skirt_negative_scope_eval"] = {"file": "skirt/skirt_negative_scope_eval.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "负样本误覆盖重放（P0.3）：三家族同一分母，微平均/宏平均/面积加权 + 分区域分侧别，全部标 DIAGNOSTIC_ONLY"}
    T["skirt_event_eligibility"] = {"file": "skirt/skirt_event_eligibility.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "事件资格分类（P1.2）：只看事件位置与姿态关节；膝带轴向偏移 ±60mm 内为 ELIGIBLE，超出 OUT_OF_SCOPE，缺关节 UNCLASSIFIED；规则冻结在 configs"}
    T["skirt_event_metrics"] = {"file": "skirt/skirt_event_metrics.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "膝部有效事件 Recall 重算（P1.3）：分母只含 ELIGIBLE，范围外/未分类单列，全场景仅参考，Precision 固定 NOT_ESTABLISHED"}
    T["skirt_event_cluster_audit"] = {"file": "skirt/skirt_event_cluster_audit.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "聚类与身份审计（P1.4）：成员映射、纯函数复算 event_id、面上距离；压缩率不当正确性证明"}
    T["skirt_event_identity"] = {"file": "skirt/skirt_event_identity.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "事件身份与算法 revision 的纯函数口（无 bpy）：event_id / algorithm_revision 可脱离 Blender 复算"}
    T["skirt_event_truth"] = {"file": "skirt/skirt_event_truth.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "表面穿越事件提取（只读）：裙布边与人体三角面的真实交点作事件位置，去重、关联深埋样本、记录面上距离与侧别区域"}
    T["skirt_event_eval"] = {"file": "skirt/skirt_event_eval.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "事件级三家族对照：event_recall / miss / 分区 FP / precision（分母无效返回 None）/ 容差敏感性；deep 仍 UNSUPPORTED_CAPABILITY"}
    T["skirt_truth_protocol"] = {"file": "skirt/skirt_truth_protocol.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "真值分类协议冻结读取口：只从 configs/skirt_truth_classification.json 取值，缺键抛错，不写代码默认值"}
    T["skirt_mesh_proxy_research"] = {"file": "skirt/skirt_mesh_proxy_research.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "局部网格代理候选（RESEARCH ONLY）：膝带原始补片 + 8mm 栅格确定性简化；带 geometry/topology digest，声明 MESH_SURFACE_PROXIMITY、不声明体积能力"}
    T["skirt_mesh_proxy_eval"] = {"file": "skirt/skirt_mesh_proxy_eval.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "网格代理离线评估：逐点距离/命中、分区域 FP、查询成本；deep 能力返回 UNSUPPORTED_CAPABILITY，不接生产"}
    T["skirt_truth_semantics_audit"] = {"file": "skirt/skirt_truth_semantics_audit.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "真值语义逐点审计（只读）：复用 core.depth 同源体内判定，给最近表面点/法线、裙布跨越边证据、局部拓扑质量，不重采样不改 depth"}
    T["skirt_truth_semantics_report"] = {"file": "skirt/skirt_truth_semantics_report.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "真值语义分类报告：surface/deep/both/unclassified 分母对照、双轨 Recall（deep 返回 UNSUPPORTED_CAPABILITY）、DEEP_MM 敏感性；不改正式口径"}
    T["skirt_truth_tags"] = {"file": "skirt/skirt_truth_tags.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "真值双标签规则：surface_crossing / deep_interior 各自 True/False/None，UNCLASSIFIED 不进任何已确认分母"}
    T["skirt_knee_proxy_research"] = {"file": "skirt/skirt_knee_proxy_research.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "膝部代理候选（RESEARCH ONLY）：从当前帧膝带顶点沿关节角平分线轴构造单胶囊/双胶囊链，同时给 P50 半径诊断变体；不写 baselines、不接求解器"}
    T["skirt_knee_research_eval"] = {"file": "skirt/skirt_knee_research_eval.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "膝部候选离线对照：膝 Recall / 膝以外误覆盖 / 体积变化 / 跨侧命中四项分列，并量出覆盖膝点所需半径"}
    T["skirt_proxy_pose_capsules"] = {"file": "skirt/skirt_proxy_pose_capsules.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "代理几何姿态身份：从当前帧求值后的 pose_bone.head/tail 重算胶囊端点（世界坐标），半径冻结，输出 pose_transform_digest / proxy_geometry_digest / proxy_radius_revision"}
    T["skirt_proxy_remeasure"] = {"file": "skirt/skirt_proxy_remeasure.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "姿态身份修正后的重算装配：姿态/半径硬校验（POSE_IDENTITY_MISMATCH、RADIUS_CHANGED）、旧结果标 INVALID_POSE_MISMATCH、按代理作用域报告 Precision（waist 单列）、膝部缺口复核"}
    T["skirt_proxy_radius_audit"] = {"file": "skirt/skirt_proxy_radius_audit.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "半径审计（只读）：逐代理重算参与顶点到骨轴的径向距离分布 P50/P75/P90/P95 与基线半径对照，标出最远顶点，用于判定 P90 是否被髋部顶点抬高"}
    T["skirt_proxy_audit"] = {"file": "skirt/skirt_proxy_audit.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "ProxyShapeAudit（只读）：miss_audit（未覆盖点到各胶囊轴/端点/表面距离与代理侧别）+ radius_audit 透传 + negative_audit（负样本区域分布与 FP 身份）；不含 candidate_radius、不改 spec"}
    T["skirt_miss_leg_probe"] = {"file": "skirt/skirt_miss_leg_probe.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "未覆盖点归属诊断：逐腿重算体内深度与最近表面距离，并把胶囊端点按当前姿态驱动骨重算做对照，用于区分『代理形状不对』与『代理没跟着姿态走』"}
    T["skirt_anatomical_side"] = {"file": "skirt/skirt_anatomical_side.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "解剖侧身份协议：direction_id（实验标签）与 anatomical_side（静置几何 x 符号审计）分离，两者都进身份块；driver_bone 与解剖侧交叉校验，UNKNOWN 不得进正式身份，交换侧别必须被拒"}
    T["skirt_anatomical_side_probe"] = {"file": "skirt/skirt_anatomical_side_probe.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "静置姿态解剖侧审计：量骨 head x 与腿/裙网格质心 x（frame 1、无驱动），连同配置 directions 交由 build() 生成侧别表；不改场景、不驱动、不量穿透"}
    T["skirt_negatives"] = {"file": "skirt/skirt_negatives.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "负样本集合生成：裙表面 depth==0 顶点，排除腿表面容差带(<15mm)、真值邻域(<20mm)与非 scope 区域；全量确定性、按 sample_id 去重；0<depth<=TH 的擦边点单独计数不进负样本"}
    T["skirt_ground_truth"] = {"file": "skirt/skirt_ground_truth.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "GroundTruthSet 导出：逐顶点精确穿深超阈点带稳定 sample_id（mesh|topology|v|region），区域按静置姿态解剖带固定，角度按驱动曲线 KEYS 插值（不手摆角度，否则同名姿态实为不同姿态）"}
    T["skirt_proxy_spec"] = {"file": "skirt/skirt_proxy_spec.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "ProxyGeometry 规格推导：按网格上累计权重最大的 thigh/shin 组反查驱动骨生成解析胶囊（半径=P90 径向，provenance 记录推导式），无 pelvis-glute 碰撞网格时如实报 GEOMETRY_ABSENT_IN_ASSET 而不拿肢体胶囊顶替"}
    T["skirt_proxy_coverage"] = {"file": "skirt/skirt_proxy_coverage.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "ProxyCoverageEvaluator：对每个真值点做确定性几何查询（胶囊点-线段距离 vs 半径+容差），输出 区域×代理 的 HIT/MISS/UNQUERYABLE 矩阵与 Recall；无独立负样本集时 Precision 返回 None，不拿代理体积冒充"}
    T["skirt_experiment_identity"] = {"file": "skirt/skirt_experiment_identity.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "实验身份门禁：11 个必需身份字段的严格校验（缺/null/格式/值不符分别出码），static⇔follow_config_id 语义自洽检查，hip_abduction 用 world_y 直接拒；配合实验脚本的 --require-identity 把不符实验标 IDENTITY_REJECTED"}
    T["skirt_proxy_metrics"] = {"file": "skirt/skirt_proxy_metrics.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "代理指标口径：真值/代理的 TP/FP/FN 与 Recall/Precision（分母=真值点数/代理命中数），跨角度一致率用稳定 sample_id 匹配（mesh+topology+顶点或面+重心+区域），UNMATCHED 不硬配、INVALID 不算 miss，汇总用合并分母"}
    T["skirt_motion_validity"] = {"file": "skirt/skirt_motion_validity.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "旧工况退场标记：在单条工况记录上加 validity/superseded_by/historical_evidence（world_y 外展族=轴语义变更、组合族=继承轴与侧别错误），只写带注释副本并核对源文件 sha 未变"}
    T["skirt_binding_identity"] = {"file": "skirt/skirt_binding_identity.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "三身份分离：skeleton（骨名/层级/签名）/ geometry（网格+拓扑）/ weight（逐顶点组权重）各自哈希，合成 binding_revision；支持 --check 与 lock 冻结比对，不符即非零退出"}
    T["skirt_round9_assemble"] = {"file": "skirt/skirt_round9_assemble.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "第九轮证据装订：四态侧别+可逆审计报告、三项 thigh 指标对照、三身份与 binding_revision、identity_lock_v3 与 freeze_v3，装订期逐项断言"}
    T["skirt_residual_audit"] = {"file": "skirt/skirt_residual_audit.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "残余穿透点归属审计：R1 最近列 / R2 主导权重 / R3 方位扇区三规则并列，显式报分歧；附深度分布与逐帧持续性"}
    T["skirt_abduction_diag"] = {"file": "skirt/skirt_abduction_diag.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "外展方向响应诊断：腿末端 travel 方向 vs 各列径向点积、施加角、逐列残余点，用于分辨方向错/覆盖空/几何硬顶"}
    # 双模件：`--probe` 在 Blender 内跑（函数内延迟 import bpy），`--report` 纯 python。
    # 台账只有一个 runner 槽，按「需要 Blender 的那一侧」声明——反向（说 python 却碰 bpy）
    # 会让 check_blender_dep 判分叉，而「要开 Blender」这个保守答案永远不会骗人。
    T["skirt_binding_gate"] = {"file": "skirt/skirt_binding_gate.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "BindingGate v1：绑定结构门禁（对象/骨链/顶点组/权重和/影响数/跟随身份/侧映射），四态 PASS-FAIL-SKIP-UNVERIFIED，不含 mm 阈值"}
    T["skirt_physics_lock"] = {"file": "skirt/skirt_physics_lock.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "P3 物理参数锁定 schema：必需声明块校验 + 参数指纹；null 必须显式声明且不得当默认值，出现阈值字段即非法"}
    T["skirt_round7_assemble"] = {"file": "skirt/skirt_round7_assemble.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "第七轮证据装订：把审计/外展诊断/BindingGate 原始输出装成 baselines 并生成冻结哈希清单，装订期做计数自洽断言"}
    T["skirt_calib_audit"] = {"file": "skirt/skirt_calib_audit.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "标定资格审计：独立性六态、姿势覆盖、单元标签校验、左右不对称诊断（DIAGNOSTIC_ONLY）、四态状态机"}
    T["skirt_action_util"] = {"file": "skirt/skirt_action_util.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "分层 action（5.x）的 fcurve 展平唯一实现：blend_actions / bridge_edges 共用"}
    T["skirt_audit_normals"] = {"file": "skirt/skirt_audit_normals.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "法线异常定位：区分「几何真的翻了」与「法线计算不稳定」"}
    T["skirt_blend_actions"] = {"file": "skirt/skirt_blend_actions.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "两套裙修正 action 逐帧四元数插值混合（姿势连续，非逐点拷贝）"}
    T["skirt_bridge_edges"] = {"file": "skirt/skirt_bridge_edges.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "穿透修复桥接：把修正量按渐变摊到相邻帧，避免帧间硬跳"}
    T["skirt_budget_sweep"] = {"file": "skirt/skirt_budget_sweep.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "预算投影：无约束解按位移预算逐帧缩回，产出 (Δdisp, 穿透) Pareto"}
    T["skirt_copy_keys"] = {"file": "skirt/skirt_copy_keys.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "跨帧搬运裙骨键值（诊断用）：src 帧的 q/l 拷到 dst 帧"}
    T["skirt_disp_delta"] = {"file": "skirt/skirt_disp_delta.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "跨版本局部位移：候选件 vs 基线件的裙顶点位移（相对基线）"}
    T["skirt_disp_heat"] = {"file": "skirt/skirt_disp_heat.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "位移热力渲染：按相对基线件的位移着色，看布面被推出多少、推在哪"}
    T["skirt_dump_coords"] = {"file": "skirt/skirt_dump_coords.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "导出指定帧裙件世界坐标（npz），供跨版本比对"}
    T["skirt_dump_keys"] = {"file": "skirt/skirt_dump_keys.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "导出裙骨动画键值到 JSON，供跨版本逐帧插值 / 预算投影"}
    T["skirt_flip_detail"] = {"file": "skirt/skirt_flip_detail.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "翻转面细节：定位相邻帧间方向反转的面，输出面积/位置/邻域一致性"}
    T["skirt_flip_visible"] = {"file": "skirt/skirt_flip_visible.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "翻转面可见性判定：双向射线判断该面是否被其他几何包住"}
    T["skirt_key_shift"] = {"file": "skirt/skirt_key_shift.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "裙键前移（anticipation）：键值整体提前 k 帧，让裙比腿先抬到位"}
    T["skirt_leg_timing"] = {"file": "skirt/skirt_leg_timing.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "抬腿时序 A/B：只改大腿屈曲角速度曲线，几何/权重/裙键全不动"}
    T["skirt_pose_sweep"] = {"file": "skirt/skirt_pose_sweep.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "独立指标姿态扫描（第二探测器）：不复用 pen 口径，防两份求解器互相掩盖"}
    T["skirt_render_silh"] = {"file": "skirt/skirt_render_silh.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "正交轮廓渲染（透明底、只留裙件），跨版本轮廓叠图"}
    T["skirt_render_zoom"] = {"file": "skirt/skirt_render_zoom.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "局部特写渲染：正交相机对准指定点，Workbench 实体着色（法线异常显暗斑）"}
    T["skirt_temporal_reconcile"] = {"file": "skirt/skirt_temporal_reconcile.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "时序协调原型：边界窗口姿态平滑 + 逐帧坐标下降压穿透，约束「不得比原帧更深」"}

    # —— 裙族四件 + 名字归一（2026-12-13 补前缀改名后登记；写法与字面量区一致，
    #    但不再回填 rigcheck_tools.py——test_ledger_split 卡 1350 行）——
    T["skirt_thresholds"] = {"file": "skirt/skirt_thresholds.py", "runner": "lib",
        "digest": ("裙", "阈值"), "entry": None,
        "purpose": "裙几何质量门的唯一阈值来源（THR.*），穿深/邻面/时序判据共读，避免多点写死"}
    T["skirt_geometry_metrics"] = {"file": "skirt/skirt_geometry_metrics.py", "runner": "lib",
        "digest": ("裙", "几何量"), "entry": None,
        "purpose": "面几何量（面积/边长/1 环邻面一致性）逐帧计算，零 bpy 纯 numpy"}
    T["skirt_temporal_analysis"] = {"file": "skirt/skirt_temporal_analysis.py", "runner": "lib",
        "digest": ("裙", "时序"), "entry": None,
        "purpose": "判档 + 时间维度聚合（峰值/持续帧数/抖动），把逐帧读数收成一句判词"}
    T["skirt_report"] = {"file": "skirt/skirt_report.py", "runner": "lib",
        "digest": ("裙", "报告"), "entry": None,
        "purpose": "裙读数的报告装配与渲染（Markdown/JSON），零 bpy"}
    T["skirt_name_override"] = {"file": "skirt/skirt_name_override.py", "runner": "lib",
        "digest": ("裙", "名字"), "entry": None,
        "purpose": "按显式对象/骨名重建候选集（SKIRT_OBJS/LEG_OBJS/LEGNAMES/GRP/CAND），边界层名字归一化的第一步"}
    for _stem, _purpose in _BUCKET_CLI_12_05.items():
        T.setdefault(_stem, {"file": _script_rel(_stem), "runner": "py",
                                "digest": None, "entry": None, "purpose": _purpose})
    T["smart_joints"] = {"file": "tools/rig/rig_smart_joints.py", "runner": "py",
                         "digest": None, "entry": None,
                         "purpose": _BUCKET_CLI_12_05["smart_joints"]}

    T["json_atomic_baseline"] = {"file": "infrastructure/lint/json_atomic_baseline.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "规则 27 的冻结清单：json.dump 内联裸 open（按文件计数，只拦增量）"}

    T["skip_audit"] = {"file": "tools/gate/skip_audit.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "测试生命周期审计：skip 分 environmental/temporary/obsolete，"
                   "temporary 必须带 skip-until；伪 skip（print+return）单列；基线只拦新增"}

    T["self_intersect"] = {"file": "tools/geometry/self_intersect.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "通用网格自交检测：空间哈希粗筛 + 边-三角精判；件内与件间分报；"
                   "穿模(TRANSVERSE)才 FAIL，重叠/扎边/接触归 WARN，退化面单列 DEGENERATE_GEOMETRY；"
                   "证据带 bary/line_len/via；报告候选总数/已测/未处理与穿透深度分位"}

    T["dir_hygiene"] = {"file": "infrastructure/ci/dir_hygiene.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "目录健康读数：平铺/目录数、单复数命名分裂、根目录 .py 三档存活"
                   "（import / 带引号引用 / 仅裸文本或完全无引用）——只给读数不动文件"}

    T["mutation"] = {"file": "tools/geometry/mutation.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "注入式反证的守卫：目标必须存在、替换后 sha 必须变、退出必须复原原 sha。"
                   "防止「str.replace 静默无操作 + 测试仍绿」被当成反证成立（2026-12-13 真实事故）"}

    T["gate_mutation_probe"] = {"file": "tools/gate/gate_mutation_probe.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "判据变异探针：每条判据喂一个确定违规的最小坏例，断言必须叫。"
                   "回答「判据是不是活的」，不是「覆盖够不够」；不跑的显式 SKIP 不计通过"}

    T["fuzz_census"] = {"file": "diagnostics/probes/fuzz_census.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "动态攻击：畸形参数喂非 bpy CLI，数 traceback；基线 22/167，只拦新增"}

    T["head_anchor_core"] = {"file": "head_anchor_core.py", "runner": "lib", "digest": None,
        "entry": None,
        "purpose": "头/脸锚点唯一实现：apply 与 viz 两份 anchors 合并（判得出的图逐字段一致，判不出的一并拒判）"}

    T["head_anchor_hostile"] = {"file": "head_anchor_hostile.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "头/脸锚点的对抗输入攻击矩阵（11 条，按 P0/P1/P2 排；红=找到漏洞）"}

    T["part_features_probe"] = {"file": "tools/part/part_features_probe.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "PART 特征语义量对拍：11 条带真值攻击（尺度/侧别/退化输入），红=找到漏洞"}

    T["link_check"] = {"file": "tools/gate/link_check.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "族目录搬迁后'会真执行但路径已失效'的调用点清单（只读；判据三条，排除同目录/已走 find_script/夹具字符串）"}

    T["head_cx_probe"] = {"file": "head/head_cx_probe.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "面中线 cx 真值对拍：单侧发把 body 中心拉偏 ±32px（≈1 个脸宽），skin 口径 0px"}

    T["head_anchor_probe"] = {"file": "head_anchor_probe.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "下巴判据的真值误差普查（4 头型族 × 2 肤色世界，只读）"}

    T["style_census"] = {"file": "infrastructure/lint/style_census.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "优雅度普查（只读，不出判词）：文件/函数尺寸分布、嵌套与参数、近重复函数体、同名簇、import 期 I/O、魔数散布；--tree 可量外来仓"}

    T["probe_syntax"] = {"file": "probe_syntax.py", "runner": "py", "digest": None,
        "entry": None,
        "purpose": "第四轮摸牌：语法层「跑到就炸」十类（双仓同尺，基线不设闸）"}

    T["except_pass_baseline"] = {"file": "infrastructure/ci/except_pass_baseline.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "规则 28 的冻结清单：except …: pass（按文件计数，只拦增量）"}

    T["open_encoding_baseline"] = {"file": "infrastructure/lint/open_encoding_baseline.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "规则 30 的冻结清单：文本 open 无 encoding（按文件计数，只拦增量）"}

    T["mixed_return_baseline"] = {"file": "infrastructure/ci/mixed_return_baseline.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "规则 31 的冻结清单：裸 return 与返回值混用（按文件计数，只拦增量）"}

    T["exit_library_baseline"] = {"file": "infrastructure/ci/exit_library_baseline.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "规则 32 的冻结清单：被 import 的模块里 sys.exit/input（按文件计数）"}

    T["open_ww_baseline"] = {"file": "infrastructure/ci/open_ww_baseline.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "规则 26 的冻结清单：`open()` 不在 with 里，按文件计数（只拦增量，降下来提示收紧）"}

    T["probe_catalog"] = {"file": "probe_catalog.py", "runner": "py", "digest": None, "entry": None,
        "purpose": "摸牌用的六种通用气味（可变默认值/裸 except/断言当校验/shell=True/eval-exec/重复字典键）；横向对照别人的仓，不拦提交"}

    T["rulebench"] = {"file": "infrastructure/ci/rulebench.py", "runner": "py", "digest": None, "entry": None,
        "purpose": "判据的尺子：28 条 lint 规则各自有没有负控（造违规必须报红），以及每张 baseline 净增多少条豁免"}

    T["weight_ops"] = {"file": "tools/weight/weight_ops.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "权重链共享算子：读/写顶点组、邻接与分岛、件内/岛内平滑、薄带混权、按前缀选件（空前缀即 EMPTY-MATCH）"}

    T["pose_transfer"] = {"file": "pose/pose_transfer.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "姿态传递：dump 参照解算后的骨姿态增量 -> apply 到 DEF 骨，解决「转某根骨量不到形变」（IK/约束/平行链驱动）"}

    for _k, _v in _B_PROBES.items():
        T[_k] = {"file": "diagnostics/probes/" + _k + ".py", "runner": "blender_script", "digest": None, "entry": "raw",
                     "purpose": _v}

    T["prebind_check"] = {"file": "bind/bind_prebind_check.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "绑前闸门：臂下垂角 + 手骨→腿骨距 → OK/WARN/FAIL（只读骨架，不看权重/网格；串权件上量网皮会被污染）"}

    T["prebind_selftest"] = {"file": "bind/bind_prebind_selftest.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "绑前闸门的闸：合成骨架造 T 姿 5°/A 姿 80°，钉住 prebind_guard 的 OK/FAIL（零资产，CI bpy-bind 跑）"}

    T["rig_snapshot"] = {"file": "tools/rig/rig_snapshot.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "骨架/权重快照与差分：按(骨名→权重)字典比、骨表只增不改，加骨前钉住非目标件逐位不变"}

    T["weight_influence_audit"] = {"file": "tools/weight/weight_influence_audit.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "逐顶点权重数审计：VRM 只解析 4 个，>max 即退出码 1（离线绿/运行态不一致的入口）"}

    T["weight_prune4"] = {"file": "tools/weight/weight_prune4.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "裁到每顶点 <=N 权重（默认 4）后重新归一：导出前置，不进拟合环节"}

    T["ref_static_check"] = {"file": "ref_static_check.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "参照快照静态区自检：量「该姿态下不该动的部位」在参照快照里的位移，POLLUTED 时先修参照再归因"}

    T["back_panel_fix"] = {"file": "tools/uv/back_panel_fix.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "背板错主骨修复：整岛单骨+主骨属臂链+岛心在背面 -> 改绑躯干骨（G01-G05 挂件链缺口的窄口径补法）"}

    T["arm_sweep"] = {"file": "pose/pose_arm_sweep.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "肩/肘参数扫掠：逐档跑 rig_parts2（SH_T/SPAN/LOOPN/ARMPIT/SHW），收 DISP/STRETCH，自动拼对比图 + summary.json"}

    T["body_proportion"] = {"file": "tools/body/body_proportion.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "体型比例标尺：头宽(全宽/颅骨带)/身体肩宽/臂切片，全部折成头宽倍数；--render 出头三视图"}

    T["armpit_constraint_probe"] = {"file": "tools/rig/rig_armpit_constraint_probe.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "腋下推离约束证伪：拆 P(parity raycast+推离) 与 S(袖壳 BVH 自交)，判「约束有没有作用面」；--paint 染自交面"}

    T["anim_min"] = {"file": "anim/anim_min.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "动作层最小验证：建 walk_cycle/idle + 逐帧几何断言（裙×腿 0 对、裙骨不动）+ 导出 + 重载校验"}

    T["anim_idle_control"] = {"file": "anim/anim_idle_control.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "idle 零抬腿负控：逐帧比裙×腿/裙×躯干/袖壳自交/裙骨相对骨盆/形变，判「恒等」而非「好看」"}

    T["anim_ik_walk"] = {"file": "anim/anim_ik_walk.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "真踩地步态：CCD 两骨 IK + 实测脚掌 z 闭环压髋 + 脚掌 basis 旋转压平；含裙×腿/裙×躯干逐帧断言"}

    T["anim_diag_suite"] = {"file": "anim/anim_diag_suite.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "部位归因套件：一档一 DOF（髋屈/外展/膝/踝/肩下放/肩前屈/肘/脊柱扭转前屈/骨盆/颈转），"
                   "逐档读裙×腿/腰口/袖自交/腋下/发丝/腿顶，AXIS_CHECK 自校准，自动 DIFF 归因，可渲染姿态"}

    T["proportion_rings"] = {"file": "tools/body/proportion_rings.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "三围光环：按主导骨剔裙/发后量腰围/臀围/腿长，画光环标量点，--apply 按目标围长做径向平滑缩放并复量"}

    T["probe_glb"] = {"file": "diagnostics/probes/probe_glb.py", "runner": "python", "digest": None, "entry": None,
        "purpose": "纯 Python 解析 GLB：不经 Blender 直接查动画轨道/节点真相（轨道数、逐帧是否真动）"}

    T["measure_joints"] = {"file": "bone/bone_measure_joints.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "焊接导入后从顶点分布反推关节位置（髋/膝/踝/肩/肘/腕），只打印读数不写文件"}

    T["side_audit"] = {"file": "tools/gate/side_audit.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "左右标注审计：每根 DEF 骨的命名侧 vs 顶点实际所在侧，抓 L/R 写反"}

    T["isl_report"] = {"file": "mesh/mesh_isl_report.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "连通块画像：每岛顶点数/bbox/优势骨分布，判断哪些岛是没有骨链的裸壳"}

    T["edge_weights"] = {"file": "tools/weight/weight_edge_weights.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "超线边两端权重构成：区分硬跳变与梯度（拉伸边缘是哪种）"}

    T["anim_probe_nonla"] = {"file": "anim/anim_probe_nonla.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "旧版兼容入口，委托 anim_probe（真实动作逐帧形变标准实现）"}

    T["anim_defect_protocol"] = {"file": "anim/anim_defect_protocol.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "缺陷注入协议、独立物理 Oracle 与检测灵敏度分析（纯 Python；被 tools/gate/anim_defect_sweep 与 tests/anim_oracle 消费）"}

    T["shell_render_blender"] = {"file": "shell/shell_render_blender.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "按连通壳染色渲染并出逐壳高度/面积表——无 UV 白模也能看结构，专治不封闭壳资产"}

    T["tex_render_blender"] = {"file": "tex/tex_render_blender.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "贴图正交全身 + 头部特写渲染，目视判定贴图挂载与 UV 对齐"}

    T["export_obj_solid"] = {"file": "mesh/mesh_export_obj_solid.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "开放壳实心化：补洞 → 统一法线 → 体素重网格，导出可做布尔/体素流程的实心件"}

    T["fix_obj_yup"] = {"file": "tools/rig/fix_obj_yup.py", "runner": "python", "digest": None, "entry": None,
        "purpose": "OBJ 轴向归一：Blender Z-up ↔ 仓库约定 Y-up（height 在 ±Y）"}

    T["measure_arm"] = {"file": "diagnostics/probes/measure_arm.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "手臂剖面测量：沿 +X 看 y 厚度剖面，定位肩/肘/腕的 x —— 关节位置的几何依据"}

    T["decimate_mobile"] = {"file": "mesh/mesh_decimate_mobile.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "移动档减面：quad decimate 到目标三角数，交付前的档位换算"}

    T["bone_liveness"] = {"file": "bone_liveness.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "骨活性检验：转一根 DEF 骨，统计被驱动顶点的位置——骨在不在肢体里，一眼看穿"}

    T["detach_hand"] = {"file": "tools/weight/weight_detach_hand.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "把手掌/手指骨权重从裙摆·胯区摘下来，改判给最近的腿/髋骨（--apply 落盘）"}

    T["handskirt"] = {"file": "tools/weight/weight_handskirt.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "量手掌/手指骨权重落在裙摆·胯区的顶点数与占比（判据是「谁带动它」不是几何重叠）"}

    T["leg_halo"] = {"file": "tools/rig/rig_leg_halo.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "腿链关节高度光环渲染，出 3/4 正背两视图，作台账视觉凭证（只读）"}

    T["peak_band"] = {"file": "tools/weight/peak_band.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "40mm 抬脚的峰值边打「分带 + 左右」标签，定位拉伸落点（先验，零成本）"}

    T["pose_pair_delta"] = {"file": "pose/pose_pair_delta.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "两个 blend 同姿态逐顶点位移差；--deg 0 是正对照，不为 0 说明拓扑不同读数无效"}

    T["ik_edge_field"] = {"file": "ik/ik_edge_field.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "IK抬脚40mm后全边排序：--band 复刻 ik_mode_probe 踝带，定位 abs_max 落在哪条边及两端权重"}

    T["ankle_endpoints"] = {"file": "tools/rig/rig_ankle_endpoints.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "踝带内 d>3.69 边的两端顶点坐标与权重（判「错绑」还是「缺过渡带」）"}

    T["ankle_reclaim"] = {"file": "tools/rig/rig_ankle_reclaim.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "踝区错绑纠正：z<zmax 且 shin 占优的顶点改判同侧 DEF-foot（只改权重）"}

    T["ankle_blend"] = {"file": "tools/weight/weight_ankle_blend.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "踝区 foot/shin 权重按 z 渐变（扩 N 环；副作用是 foot_verts 下降，仅作对照）"}

    T["ik_cross_audit"] = {"file": "ik/ik_cross_audit.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "跨侧/胯混合边全量审计：z带、|x|、d 分布，反推所需 pelvis 权重下界"}

    T["thigh_release"] = {"file": "tools/weight/weight_thigh_release.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "按 z 渐变把 thigh 权重让给 pelvis（cz/hw 扫描；已验证对 abs_max 无效，留作对照）"}

    T["lbs_field"] = {"file": "tools/weight/weight_lbs_field.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "手工 LBS 位移场（不依赖 pose 求值），定位 pose.bones.matrix 被约束覆盖时的替代量具"}

    T["topo_gate"] = {"file": "mesh/mesh_topo_gate.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "白模拓扑准入：臂-裙同壳边密度阈值（全库 14 件分布定阈，不搬单件）"}

    T["topo_probe"] = {"file": "mesh/mesh_topo_probe.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "拓扑探针：臂-裙同壳边计数与分布原始读数（供 topo_gate 定阈）"}

    T["vis_strain"] = {"file": "pose/pose_vis_strain.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "形变拉伸取证：给指定姿态/模式的顶点应变量打标签出图"}

    T["weight_xside_legs"] = {"file": "tools/weight/weight_xside_legs.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "跨侧对打修正：站在左侧却带右腿骨权重的顶点改判回同侧同名骨（--apply 落盘）"}

    T["body_sheet"] = {"file": "tools/body/body_sheet.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "三围量具出处六格图（穿衣/剥衣 × 正/侧/45°）：橙=参与计算顶点、环=周长多边形"}

    T["ref_proportions"] = {"file": "tools/body/ref_proportions.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "同类参考件「可见比例」对照：未绑定源网格的臀/腰周长比，不涉及权重与动作"}

    T["body_metrics"] = {"file": "tools/body/body_metrics.py", "runner": "blender_script",
                              "digest": None, "entry": "raw",
        "purpose": "三围/腿长唯一量具：本体掩码+该 z 切片 XY 凸包周长+五点中位；--selftest 合成椭圆与 0.937/1.05 缩放负控（误差 0.00%）；无权重时拒量并 WARN"}

    T["body_adjust"] = {"file": "tools/body/body_adjust.py", "runner": "blender_script",
                            "digest": None, "entry": "raw",
        "purpose": "比例调整器：--leg 做分段 z-warp（总高恒 1.0，躯干反向压缩）改腿长，--waist/--hip 用单一 k(z) 曲线闭环改围长（裙整件按腰口 k 缩放）；输出含给生成器的 --hip-prior"}

    T["anim_shots"] = {"file": "anim/anim_shots.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "动画逐帧出图：按 action:frames 规格渲染 front ortho 序列，供拼对比带"}

    T["skirt_constraint_probe"] = {"file": "skirt/skirt_constraint_probe.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "裙摆推离约束适用性：裙×腿 / 裙×躯干分开数（含腰口嵌合），六档姿态 + 推离清零率/间隙/撕裂Δ"}

    T["gen3d_drive"] = {"file": "tools/rig/gen3d_drive.py", "runner": "blender_script",
                            "digest": None, "entry": None,
                            "purpose": "通用 3D 生成驱动：本地参考图 -> WorkBuddy 内置 3D 接口（混元）"}

    _BUCKET_CLI_12_05.pop("gen3d_drive", None)

    T["ik_accept"] = {"file": "ik/ik_accept.py", "runner": "blender_script",
                          "digest": ("IK_ACCEPT", "IK_SKIP"), "entry": None,
                          "what": "IK 交付验收四条（跟手/拉伸/闭合/对称），输出双侧结论 res[both]","purpose": "按「IK 交付验收目标」四条量一次临时 2 骨 IK（不写回文件）。"}

    T["discrim_power"] = {"file": "tools/gate/discrim_power.py", "runner": "py", "digest": None,
                              "entry": "raw",
                              "purpose": "判据判别力：命中率/饱和/结构死字段（哪条判据真能分辨两件资产）"}

    T["verdict_audit"] = {"file": "tools/gate/verdict_audit.py", "runner": "py", "digest": None,
                              "entry": "raw",
                              "purpose": "首屏判定出口体检：每条 return 有没有真读数/网格反例，同标签几条来路"}

    T["part_scan"] = {"file": "tools/part/part_scan.py", "runner": "blender_script", "digest": None,
                          "entry": "raw",
                          "purpose": "易混部位统一摸排：跨类权重/薄片/裙域逐件扫描（2026-12-09 文档）"}

    T["criterion_probe"] = {"file": "diagnostics/probes/criterion_probe.py", "runner": "py", "digest": None,
                                "entry": "raw",
                                "purpose": "判据方向/灵敏度受控扰动标定：已知坏扰动下 worse 该不该亮、剂量是否单调"}

    T["comment_audit"] = {"file": "infrastructure/lint/comment_audit.py", "runner": "py", "digest": None,
                              "entry": "raw",
                              "purpose": "查看器注释体量体检：按文件量注释字数/均长/编号引用，给文本预算一个可复算的口径"}

    T["comment_prune_py"] = {"file": "infrastructure/lint/comment_prune_py.py", "runner": "py", "digest": None,
                                "entry": "raw",
                                "purpose": "Python 注释预算：docstring 只留第一句、整行 # 删掉（指令行保留），只动文本不动代码"}

    T["comment_prune"] = {"file": "infrastructure/lint/comment_prune.py", "runner": "py", "digest": None,
                              "entry": "raw",
                              "purpose": "注释压成「一节一句」：只动文本不动代码，按 spec 保留分节导读与少数硬约束"}

    T["mesh_view"] = {"file": "mesh/mesh_view.py", "runner": "py", "digest": None,
                          "entry": "raw",
                          "purpose": "纯 Python 正交着色渲染：无 Blender 时把边界边/非流形边画出来（读数与 obj_peek 同源）"}

    T["bind_views"] = {"file": "bind/bind_views.py", "runner": "blender_file",
                           "digest": ("TILE", "INDEX", "VIEWS"), "entry": "views",
                           "purpose": "姿态矩阵×视角×热力 → 一格一标题的对照表（数字只看被问到那格，没问到的靠这张）"}

    T["repose"] = {"file": "bind/bind_repose.py", "runner": "blender_script",
                       "digest": ("AUDIT after", "EXPORTED", "MANIFEST", "MATERIALS", "SKELETON"), "entry": "repose",
                       "purpose": "姿态重生：A 类只拉直骨架（网格/权重哈希断言不变）+ B 类拿无动作 OBJ 重绑"}

    T["section_compare"] = {"file": "section/section_compare.py", "runner": "blender_file",
                                "digest": ("SECTION ", "section 找不到"),
                                "entry": "section",
                                "purpose": "横切面对比：沿水平面切开布料、从上往下拍切口，撕裂处会飞出一圈尖刺（ADR §二十.15）"}

    T["section_matrix"] = {"file": "section/section_matrix.py", "runner": "blender_file",
                               "digest": ("MATRIX ", "matrix 找不到"),
                               "entry": None,
                               "purpose": "多骨×多角度切片矩阵：一次跑完 18 格切片+读数，供一眼扫全（ADR §二十.20）"}

    T["weight_heat"] = {"file": "tools/weight/weight_heat.py", "runner": "blender_file",
                            "digest": ("HEAT ", "weight_heat"),
                            "entry": None,
                            "purpose": "权重/拉伸热力图：固定正交机位出图，证明宽混合是设计、拉伸落在哪（ADR §二十.27）"}

    T["heat_dump"] = {"file": "workflows/binding/heat_dump.py", "runner": "blender_file",
                          "digest": ("DUMP ", "heat_dump"),
                          "entry": None,
                          "purpose": "取权重四元组 + 角度阶梯读数，供 heat_figs 出图（ADR §二十.27）"}

    T["weight_diff"] = {"file": "tools/weight/weight_diff.py", "runner": "blender_file",
                            "digest": ("dispHot", "weight_diff", "TOPO_MISMATCH"),
                            "entry": None,
                            "purpose": "四同对照：两版权重同姿势顶点位移差/热边/翻面，抓「和=1 但已塌」（ADR §二十.29）"}

    T["weight_group_audit"] = {"file": "tools/weight/weight_group_audit.py", "runner": "blender_file",
                                   "digest": ("WEIGHT_AUDIT|", "DROP_ORPHANS|"),
                                   "entry": None,
                                   "purpose": "顶点组↔骨对账 + 孤儿组清理 + 形变骨口径影响数/权重和复检（XF_Tools merge 后清场，2026-12-09）"}

    T["script_inventory"] = {"file": "infrastructure/inventory/script_inventory.py", "runner": "py",
                                 "digest": ("INVENTORY|", "JSON|"),
                                 "entry": None,
                                 "purpose": "脚本治理三源对账：盘/registry/docs016 差集与状态分类，只读出 JSON/Markdown（2026-12-09）"}

    T["ruler_compare"] = {"file": "tools/viewer/ruler_compare.py", "runner": "blender_file",
                             "digest": ("RULER ", "JSON|"), "entry": None,
                             "purpose": "多参数判尺对比：min_edge × 量尺 × bbone × 姿势，出敏感度表（ADR §二十.45）"}

    T["glb_ruler"] = {"file": "tools/glb/glb_ruler.py", "runner": "blender_file",
                          "digest": ("GLB ", "JSON|"), "entry": None,
                          "purpose": "交付口径探针：导出 glb → 重导入 → 同姿势并列 blend/glb 读数（ADR §二十.45 方案 A）"}

    T["weight_bind_probe"] = {"file": "tools/weight/weight_bind_probe.py", "runner": "blender_file",
                                  "digest": ("WBPROBE ", "JSON|"), "entry": None,
                                  "purpose": "权重绑定诊断：影响数/权重和体检 + 跨骨对 p99.9 + L1 分桶 + 最坏长边（ADR §二十.48）"}

    T["weight_fix_probe"] = {"file": "tools/weight/weight_fix_probe.py", "runner": "blender_file",
                                 "digest": ("WBFIX ", "JSON|"), "entry": None,
                                 "purpose": "权重修复可用性实验：归一化 / 拉普拉斯平滑，量在 glb 交付口径（ADR §二十.48）"}

    T["long_edge_probe"] = {"file": "diagnostics/probes/long_edge_probe.py", "runner": "blender_file",
                                "digest": ("LONGE ", "JSON|"), "entry": None,
                                "purpose": "跨关节长边定位：按件边长分布 + 长边两端主导骨 + 跨件同坐标重复顶点（ADR §二十.49）"}

    T["long_edge_cut"] = {"file": "mesh/mesh_long_edge_cut.py", "runner": "blender_file",
                              "digest": ("CUT ", "JSON|"), "entry": None,
                              "purpose": "拓扑侧实验：切 >阈值 长边后量 glb 形变与面数代价（ADR §二十.49）"}

    T["procedural_weight_probe"] = {"file": "tools/weight/weight_procedural_probe.py", "runner": "blender_file",
                                        "digest": ("PROC ", "JSON|"), "entry": None,
                                        "purpose": "算法权重对照：按顶点到骨段距离 exp(-(d/σ)²) 重算权重，验「换权重能否救」（ADR §二十.49）"}

    T["spine_split_probe"] = {"file": "tools/rig/rig_spine_split_probe.py", "runner": "blender_file",
                                 "digest": ("SPLIT ", "JSON|"), "entry": None,
                                 "purpose": "整链摊派实验：总角均摊到 N 节脊柱后量 glb 形变（回答「要不要整条骨架」）（ADR §二十.50）"}

    T["chain_gate"] = {"file": "chain/chain_gate.py", "runner": "blender_file",
                           "digest": ("CHAIN ", "JSON|"), "entry": None,
                           "purpose": "整链摊派口径读数：总角均摊到 6 节脊柱，glb 上出 p999/ELS/abs + 判词（ADR §二十.51）"}

    T["seam_bone_audit"] = {"file": "seam_bone_audit.py", "runner": "blender_file",
                                 "digest": ("SEAMBONE ", "JSON|"), "entry": None,
                                 "purpose": "切缝 vs 骨位：缝点最近骨、两侧主导骨、是否与最近骨一致——判「谁没跟上」（ADR §二十.59）"}

    T["seam_audit"] = {"file": "seam_audit.py", "runner": "blender_file",
                            "digest": ("SEAM ", "JSON|"), "entry": None,
                            "purpose": "切缝体检：按件对统计贴合点权重 L1 与摆后间隙，定位白牙落在哪两件（ADR §二十.58）"}

    T["seam_weight_lock"] = {"file": "seam_weight_lock.py", "runner": "blender_file",
                                  "digest": ("SEAMLOCK", "Saved|"), "entry": None,
                                  "purpose": "拆件切缝权重锁定实验：贴合点权重取平均(+外圈平滑)，压白牙（ADR §二十.54）"}

    T["weight_format_check"] = {"file": "tools/weight/weight_format_check.py", "runner": "blender_file",
                                     "digest": ("WFC ", "JSON|"), "entry": None,
                                     "purpose": "权重格式化体检：≤4 影响 / Σ=1 / 无 0 权 / 已绑 / 组名对骨（blend 与 glb 双尺）（ADR §二十.56）"}

    T["bone_skeleton_chain_check"] = {"file": "bone/bone_skeleton_chain_check.py", "runner": "blender_file",
                                      "digest": ("SKCHK", "JSON|"), "entry": None,
                                      "purpose": "骨架摊派体检：带权重的骨必须挂在带权重骨下，否则引擎转脊柱时臂腿胸冻结（ADR §二十.65）"}

    T["weight_fix_apply"] = {"file": "tools/weight/weight_fix_apply.py", "runner": "blender_file",
                                 "digest": ("WFIX ", "Saved|"), "entry": None,
                                 "purpose": "权重修复落盘：归一化+拉普拉斯平滑（保 top4），写新 blend（ADR §二十.51）"}

    T["stretch_view"] = {"file": "tools/viewer/stretch_view.py", "runner": "blender_file",
                              "digest": ("FOCUS", "Saved"),
                              "entry": None,
                              "purpose": "按判定格出拉伸图（只动一根骨、顶点按最大边比上色），让图与判词对齐（ADR §二十.38）"}

    T["zone_split"] = {"file": "tools/part/zone_split.py", "runner": "blender_file",
                           "digest": ("ZONE ", "PART ", "→ ", "ARM ", "SKIP "),
                           "entry": None,
                           "purpose": "单壳全身件按主导骨族+高度带切成可测件，破 G1 单件 100%（ADR §二十.33）"}

    T["bind_gate"] = {"file": "bind/bind_gate.py", "runner": "blender_file",
                          "digest": ("G1 ", "G2 ", "G3 ", "G4 ", "GATE", "SECTION"), "entry": "bindgate",
                          "purpose": "绑定存在性闸门：G1 最大件占比/G2 heat 覆盖/G3 死骨/G4 单骨占比（抓假绿）"}

    T["asset_profile"] = {"file": "tools/asset/asset_profile.py", "runner": "blender_file",
                              "digest": None, "entry": None,
                              "purpose": "一件资产的形态档案：壳数/壳大小/T姿/UV 岛/texel 密度/超长骨 → sidecar JSON"}

    T["quad_seam"] = {"file": "mesh/mesh_quad_seam.py", "runner": "blender_script", "digest": None,
                          "entry": "raw",
                          "purpose": "四边面 OBJ 重展：焊接 → 可见性缝 → 逐岛圆盘补缝 → 密度归一（占用 76.3%）"}

    T["xatlas_quad"] = {"file": "tools/uv/xatlas_quad.py", "runner": "py", "digest": None,
                            "entry": "raw",
                            "purpose": "四边面 OBJ 三角化后跑 xatlas，量占用/自重叠/密度（对照线，占用 56.7%）"}

    T["gate_snap"] = {"file": "tools/gate/gate_snap.py", "runner": "py", "digest": None, "entry": None,
                          "purpose": "闸门对拍：拍输出快照 / 改完逐字比（耗时与绝对路径归一化，判据文本一字不动）"}

    T["ledger"] = {"file": "infrastructure/reports/ledger.py", "runner": "py", "digest": ("ledger",),
                       "entry": "ledger",
                       "purpose": "账仓健康读数：脏件分类 / 已跟踪却不在盘的件 / RED·YELLOW 判词（D11）"}

    T["freeze"] = {"file": "infrastructure/lint/freeze_prune.py", "runner": "py", "digest": ("freeze_prune",),
                       "entry": "freeze",
                       "purpose": "三份冻结名单的体检与裁剪：缺项率判失真 / --prune 逐行删已失效条目（D12）"}

    T["gate_cache"] = {"file": "infrastructure/ci/gate_cache.py", "runner": "module", "digest": None, "entry": None,
                           "purpose": "判词缓存：六仓 (HEAD,status) 指纹一致就复用上次输出（按闸门收窄到它真读的仓）"}

    T["fsmemo"] = {"file": "infrastructure/registry/fsmemo.py", "runner": "module", "digest": None, "entry": None,
                       "purpose": "进程内目录快照：一次体检里目录只 scandir 一遍，写/删/改名即整表失效（doctor 专用）"}

    T["fastast"] = {"file": "tools/animation/fastast.py", "runner": "module", "digest": None, "entry": None,
                        "purpose": "AST 复用：按内容 sha 一只文件只 parse 一次、一棵树只 walk 一次（6 条 AST 规则共用）"}

    T["skel_readout"] = {"file": "bone/bone_skeleton_readout.py", "runner": "blender_script",
                             "digest": ("SKEL ",), "entry": "skel",
                             "purpose": "骨骼读数：蒙皮骨 rest/逐件权重/镜像基线 → 可 diff 的 sidecar（改骨、挪权重在 JSON 里看得见）"}

    T["joints_from_skeleton"] = {"file": "tools/rig/rig_joints_from_skeleton.py", "runner": "blender_script",
                                     "digest": ("joints_from_skeleton",), "entry": None,
                                     "purpose": "从现成骨架(Tripo FBX/GLB)反解 smart_metarig 的 joints.json——替代 smart_joints 里调 ARP AI exe 那一步；42 骨 GLB 系谱走 --yaw/--swap 逃生舱（docs/2026-12-08-joints_from_skeleton）"}

    T["verdict_map"] = {"file": "tools/gate/verdict_map.py", "runner": None, "digest": None,
                             "entry": None,
                             "purpose": "六档 QA 结论归一（docs/1157）：把 contract/view/gate/suite/W0 的散装判词映射成 pass/conditional pass/untested/na/fail/input_error，只读不改 rc"}

    T["postbind_suite"] = {"file": "tools/uv/postbind_suite.py", "runner": "py", "digest": None,
                               "entry": None,
                               "purpose": "绑定后「无脑跑一轮」总编排：9 阶段顺序与判词归属写死一次，致命 FAIL 退 1，出 suite.json/suite.md"}

    T["shotlib"] = {"file": "tools/viewer/shotlib.py", "runner": None, "digest": None, "entry": None,
                        "purpose": "Blender 侧出图公共底座（相机/清 basis/取景并集/剪影/拼图唯一实现 + 出图清单 manifest），papers 三脚本共用"}

    T["shot_audit"] = {"file": "shot/shot_audit.py", "runner": "py", "digest": ("SHOT_AUDIT",),
                           "entry": None,
                           "purpose": "出图清单体检/两轮比对：png↔manifest 覆盖、像素指纹、blend 血缘、机位；--compare 分「几何变/换 blend/机位变」"}

    T["bind_priority"] = {"file": "bind/bind_priority.py", "runner": "blender_file",
                              "digest": ("PRIORITY ", "PRIORITY_OUT"), "entry": None,
                              "purpose": "绑定对象优先级：S0 骨架对齐 + P0 皮肤/P1 内层/P2 外层/P3 饰品/P4 装饰的分级与违规（同壳跨中线判 SHELL_MIXED）"}

    T["seam_core"] = {"file": "seam_core.py", "runner": None, "digest": None, "entry": None,
                          "purpose": "切袖缝三条几何口径 + 缝长统计的唯一实现（纯 numpy），sleeve_seam_probe/cut 共用"}

    T["align_workbench"] = {"file": "tools/part/align_workbench.py", "runner": "py", "digest": None, "entry": None,
                               "purpose": "生成「分件对位工牌·图版」单文件 HTML（免 OBJ 兜底）。"}

    T["baseline_readings"] = {"file": "diagnostics/experiment/baseline_readings.py", "runner": "py", "digest": None, "entry": None,
                                 "purpose": "同一批次取健康基线 + 待验证资产的 C6 读数（跑表当场落盘，不吃旧数据）。"}

    T["check_path_literals"] = {"file": "tools/gate/check_path_literals.py", "runner": "py", "digest": None, "entry": None,
                                   "purpose": "源码路径字面量告警：reports/shots、reports/visual_proof、reports/vrt。"}

    T["compact_glb"] = {"file": "tools/glb/compact_glb.py", "runner": "py", "digest": None, "entry": None,
                           "purpose": "把 GLB 里没被引用的 bufferView/accessor/image 剥掉，重建 BIN。"}

    T["dual_evidence_audit"] = {"file": "tools/gate/dual_evidence_audit.py", "runner": "py", "digest": None, "entry": None,
                                   "purpose": "双写并行验证：旧读法 vs view_evidence 新读法。"}

    T["enrich_shot_manifest"] = {"file": "shot/shot_enrich_manifest.py", "runner": "py", "digest": None, "entry": None,
                                    "purpose": "给已有 shot_manifest 加法补 view_evidence/check_meta。"}

    T["hair_attr"] = {"file": "hair/hair_attr.py", "runner": "py", "digest": None, "entry": None,
                         "purpose": "hair 归属规则（ANG 可配置，默认 50°）。语义见 docs/1128。"}

    T["head_align_apply"] = {"file": "head_align_apply.py", "runner": "py", "digest": None, "entry": None,
                                "purpose": "U1c 头件对位的通用入口：前置检测 → 反推 → 报告（平均倍数/位移/是否非等比）"}

    T["head_align_report"] = {"file": "head_align_report.py", "runner": "py", "digest": None, "entry": None,
                                 "purpose": "头件对位「审计单」：图上带数值/标尺/坐标轴/图例，不只靠颜色"}

    T["head_align_search"] = {"file": "head_align_search.py", "runner": "py", "digest": None, "entry": None,
                                 "purpose": "U1c 头件对位海选：先量立绘头部框，再量模型头部框，再反推缩放/位移"}

    T["head_align_viz"] = {"file": "head_align_viz.py", "runner": "py", "digest": None, "entry": None,
                              "purpose": "U1c 对位：锚点检测 + 把怎么算的画出图"}

    T["loc_budget"] = {"file": "tools/viewer/loc_budget.py", "runner": "py", "digest": None, "entry": None,
                          "purpose": "截图簇行数预算账本（T0 的一部分，纯 python，不开 Blender）"}

    T["manifest_check"] = {"file": "tools/asset/manifest_check.py", "runner": "py", "digest": None, "entry": None,
                              "purpose": "breadth_manifest/1 闭环检查（ADR §十八.5）：切换 klass_for 前必须全绿。"}

    T["proof_marks"] = {"file": "tools/part/proof_marks.py", "runner": "blender_file", "digest": None, "entry": None,
                           "purpose": "把超线边打成红点再出图（取证：同一机位、同一姿势）"}

    T["repack_export"] = {"file": "tools/glb/repack_export.py", "runner": "py", "digest": None, "entry": None,
                             "purpose": "把重打包结果落成文件：新 UV + 重烘焙贴图，导出到独立目录，绝不动原件。"}

    T["rig_gate"] = {"file": "tools/rig/rig_gate.py", "runner": "py", "digest": None, "entry": None,
                        "purpose": "判据聚合器：读各层 --out 的 json，合成一份带「层:原因」的 report。"}

    T["shell_list_audit"] = {"file": "shell/shell_list_audit.py", "runner": "py", "digest": None, "entry": None,
                                "purpose": "核「壳清单」与源 OBJ 是否同源，并复核 P1/P2/P5。"}

    T["apply_align_card"] = {"file": "tools/viewer/apply_align_card.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                "purpose": "把 align-workbench 导出的卡落到 Blender（通用版）。"}

    T["arm_mirror_fix"] = {"file": "tools/rig/arm_mirror_fix.py", "runner": "blender_file", "digest": None, "entry": None,
                              "purpose": "用左臂镜像修复右臂 DEF 骨（Rigify DEF 层）"}

    T["bone_align_audit"] = {"file": "bone_align_audit.py", "runner": "blender_file", "digest": None, "entry": None,
                                "purpose": "骨-网格对齐度体检（骨在不在肉里）"}

    T["bone_geom_audit"] = {"file": "bone_geom_audit.py", "runner": "blender_file", "digest": None, "entry": None,
                               "purpose": "骨架几何体检：左右骨长不对称 + 骨链断开"}

    T["deform_extreme_probe"] = {"file": "pose/pose_deform_extreme_probe.py", "runner": "blender_script", "digest": None, "entry": None,
                                    "purpose": "极限姿态下的形变体检（Blender 入口，只读）。"}

    T["head_hair_fit"] = {"file": "head_hair_fit.py", "runner": "py", "digest": None, "entry": None,
                             "purpose": "头件与 T-pose 原图的头发轮廓拟合（通用工具）。"}

    T["neck_ramp"] = {"file": "tools/rig/rig_neck_ramp.py", "runner": "blender_file", "digest": None, "entry": None,
                         "purpose": "颈部过渡带重建：把 head 件里「跨整条脊柱」的宽混合换成 004→005→006 的单链斜坡。"}

    T["pis_probe"] = {"file": "diagnostics/probes/pis_probe.py", "runner": "blender_file", "digest": None, "entry": None,
                         "purpose": "姿态插值平滑度（PIS）探针：中点姿态形变 vs 两端形变的线性平均。"}

    T["seam_band_probe"] = {"file": "seam_band_probe.py", "runner": "blender_file", "digest": None, "entry": None,
                               "purpose": "切缝权重台阶的量化 + 「窄带重分配」离线试算（不改文件）"}

    T["section_snapshot"] = {"file": "section/section_snapshot.py", "runner": "blender_file", "digest": None, "entry": None,
                                "purpose": "切面出图的现状快照（改口径前先钉一张基线）"}

    T["shot_compare"] = {"file": "shot/shot_compare.py", "runner": "blender_script", "digest": None, "entry": None,
                            "purpose": "固定相机对比报告（基准版 vs 重绑版）"}

    T["side_sanitize"] = {"file": "tools/weight/weight_side_sanitize.py", "runner": "blender_file", "digest": None, "entry": None,
                             "purpose": "清掉「分侧件」里的对侧骨权重（跨侧串权）"}

    T["sleeve_isolate"] = {"file": "tools/weight/weight_sleeve_isolate.py", "runner": "blender_file", "digest": None, "entry": None,
                              "purpose": "袖口壳隔离试验：整壳只跟臂链，消除跨躯干撕扯"}

    T["uv_pack_groups"] = {"file": "tools/uv/uv_pack_groups.py", "runner": "blender_script", "digest": None, "entry": None,
                              "purpose": "把切好的组 OBJ 逐组重打包到 0–1，不重展 UV。"}

    T["uv_weld_pack"] = {"file": "tools/uv/uv_weld_pack.py", "runner": "blender_script", "digest": None, "entry": None,
                            "purpose": "先按 0.1mm 量化焊重合顶点，再把组 UV pack 到 0–1（不重展）。"}

    T["weight_slot_fix"] = {"file": "tools/weight/weight_slot_fix.py", "runner": "blender_file", "digest": None, "entry": None,
                               "purpose": "热区带权重平滑（「错骨小格」重分配）"}

    T["deliver_snapshot"] = {"file": "deliver/deliver_snapshot.py", "runner": "py", "digest": ("SNAPSHOT",), "entry": None,
                                "purpose": "deliver 四环读数现状快照：改 deliver 前钉基线，改完 --check 判零漂移"}

    T["sheet_usage"] = {"file": "tools/viewer/sheet_usage.py", "runner": "py", "digest": ("台账",), "entry": None,
                             "purpose": "拼图版式用量台账汇总：按 caller 数 tools/viewer/sheet.py 出了多少张（频率不再靠数文件）"}

    T["deliver_shots_audit"] = {"file": "deliver/deliver_shots_audit.py", "runner": "py", "digest": ("交付现状图",), "entry": None,
                                   "purpose": "交付现状图体检：contact sha / 账 / asset.json 三方对得上（补 shot_audit 扫不到的那块）"}

    T["deliver_whitelist"] = {"file": "deliver/deliver_whitelist.py", "runner": "py", "digest": ("交付现状图",), "entry": None,
                                    "purpose": "老件重交付白名单：每件今天过不过拆件闸（GLB + 源 blend 都实测），决定补图分母"}

    T["frame_heat"] = {"file": "pose/pose_frame_heat.py", "runner": "blender_file", "digest": None, "entry": None,
                          "purpose": "指定动作帧的「边长伸长」热力证据图（逐顶点色 = 相邻边最大伸长 mm）"}

    T["group_color"] = {"file": "mesh/mesh_group_color.py", "runner": "blender_script", "digest": None, "entry": None,
                           "purpose": "把按壳清单切出的组 OBJ 逐组涂纯色，渲四视图（P6 目检件）。"}

    T["leg_probe"] = {"file": "tools/rig/rig_leg_probe.py", "runner": "blender_file", "digest": None, "entry": None,
                         "purpose": "腿姿可靠性探针：摆单骨（可多根）→ 全 62 件边长伸长扫描 + 热力/素模各一张。"}

    T["mirror_band"] = {"file": "tools/weight/weight_mirror_band.py", "runner": "blender_file", "digest": None, "entry": None,
                           "purpose": "把髋部带的权重按 X=0 镜像（近邻匹配）+ 归一，验左右对称性有没有回到一条线。"}

    T["param_sweep"] = {"file": "diagnostics/experiment/param_sweep.py", "runner": "blender_file", "digest": None, "entry": None,
                           "purpose": "单进程内批量扫「空间平滑」参数，按客观读数选最佳档"}

    T["part_zone_rebind"] = {"file": "tools/part/part_zone_rebind.py", "runner": "blender_file", "digest": None, "entry": None,
                                "purpose": "只对指定件按白名单重算距离权重（历史件 A/B 取证用）"}

    T["shell_map"] = {"file": "shell/shell_map.py", "runner": "blender_script", "digest": None, "entry": None,
                         "purpose": "连通壳着色渲染（分件图实证）"}

    T["asset_index"] = {"file": "tools/asset/asset_index.py", "runner": "py", "digest": None, "entry": None,
                           "purpose": "资产素材索引 / 槽位审计 / 分件图专属检查 / 重复几何检测"}

    T["breadth_ab"] = {"file": "tools/body/breadth_ab.py", "runner": "blender_file", "digest": None, "entry": None,
                           "purpose": "件级宽/窄白名单 A/B：用判据同款探针给每个布件测两档真实读数（ADR §十八 §4/§5）"}

    T["cache_drift"] = {"file": "tools/part/cache_drift.py", "runner": "py", "digest": None, "entry": None,
                           "purpose": "整链复核 vs A/B 缓存：逐件漂移 + 突发保护（ADR §十八.6）"}

    T["fit_probe"] = {"file": "diagnostics/probes/fit_probe.py", "runner": "blender_file", "digest": None, "entry": None,
                         "purpose": "骨-网格兼容性体检（预警器，不是裁判）"}

    T["heat_figs"] = {"file": "workflows/binding/heat_figs.py", "runner": "py", "digest": None, "entry": None,
                         "purpose": "读 heat_data.json 出热力图（PIL，系统 python 直跑）"}

    T["part_join"] = {"file": "tools/part/part_join.py", "runner": "blender_file", "digest": None, "entry": None,
                         "purpose": "U1d 分件装配通用工具：开口环配对→桥接→复测→审计单"}

    T["part_sheet"] = {"file": "tools/part/part_sheet.py", "runner": "py", "digest": None, "entry": None,
                          "purpose": "part_suite 的图册：图+数据卡，按难度/空间关系排序（系统 python，要 PIL）"}

    T["part_suite"] = {"file": "tools/part/part_suite.py", "runner": "blender_file", "digest": None, "entry": None,
                          "purpose": "按部位跑标准测试动作：固定顺序、自动隔离、出读数+出图素材"}

    T["plot_sweep"] = {"file": "diagnostics/experiment/plot_sweep.py", "runner": "py", "digest": None, "entry": None,
                           "purpose": "读 sweep_full.json 画 p99.9 拉伸/尖峰扫描图（matplotlib Agg，系统 python）"}

    T["pose_evidence"] = {"file": "pose/pose_evidence.py", "runner": "blender_file", "digest": None, "entry": None,
                           "purpose": "同机位摆一根骨：出图+逐件分布读数（历史推演取证用）"}

    T["preflight"] = {"file": "tools/viewer/preflight.py", "runner": "py", "digest": None, "entry": None,
                          "purpose": "跑表前硬前置：截图判据链回归全绿才算可跑表"}

    T["preview_parts"] = {"file": "preview_parts.py", "runner": "blender_file", "digest": None, "entry": None,
                            "purpose": "分件/拆除预览：对象/壳/面集三模式+三视图原生拼图（--shell-def face|v…）"}

    T["region_rebind"] = {"file": "tools/weight/weight_region_rebind.py", "runner": "blender_file", "digest": None, "entry": None,
                             "purpose": "按肢体分区重绑整模权重（不依赖件名白名单）"}

    T["split_risk"] = {"file": "split/split_risk.py", "runner": "blender_file", "digest": None, "entry": None,
                          "purpose": "拆件前的结构风险体检（只报数，不判语义）"}

    T["stress_shot"] = {"file": "pose/pose_stress_shot.py", "runner": "blender_file", "digest": None, "entry": None,
                           "purpose": "极限姿态特写：把 walk 循环换不出来的破绽用深折姿态逼出来"}

    T["suspect_render"] = {"file": "tools/viewer/suspect_render.py", "runner": "py", "digest": None, "entry": None,
                              "purpose": "可疑件定位渲染：把拓扑缺陷投影成图，供人目检/圈选局部重试"}

    T["skirt_collide"] = {"file": "skirt/skirt_collide.py", "runner": "blender_script", "digest": None, "entry": "raw",
                              "purpose": "裙-腿 BVH 穿模探针：island 裙面 + legs= 腿面缓存 + rest/pose 双测出 delta"}

    T["skirt_weight_clip"] = {"file": "skirt/skirt_weight_clip.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                  "purpose": "把自动裙骨权重裁回裙片岛；--takeover 清旧硬绑（PROTECT 腿部链不动）"}

    T["skirt_autobone"] = {"file": "skirt/skirt_autobone.py", "runner": "blender_script", "digest": None, "entry": "raw",
                               "purpose": "无头跑 ColeHu 裙骨插件：岛筛裙片→8 链×4 节，导出带 AutoSkirt 的 GLB"}

    T["semantic_bind_audit"] = {"file": "tools/gate/semantic_bind_audit.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                    "purpose": "岛级语义体检：裙摆绑手骨（SKIRT_ON_ARM）/头绑腿（HEAD_ON_LEG），一次扫全库"}

    T["stride_probe"] = {"file": "tools/weight/weight_stride_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
                             "purpose": "分腿探针：±0.6D 分腿 + 单挪本侧足 IK，逐顶点对本侧足骨 pose∘rest⁻¹ 残差（比站立口径灵敏约 3×）"}

    T["foot_scale_probe"] = {"file": "tools/weight/weight_foot_scale_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                 "purpose": "足区对角线归一口径：分腿 ±0.6D 抬脚 0.15D，输出 p99/D 供跨尺寸比较"}

    T["foot_dual_probe"] = {"file": "tools/rig/rig_foot_dual_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                "purpose": "足部双口径：shipped（B-Bone 生效）与 lbs（关段纯 LBS）同件对照，附 e_full 量化 B-Bone 干扰"}

    T["bbone_strip_test"] = {"file": "workflows/binding/bbone_strip_test.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                 "purpose": "B-Bone 剥离单侧实验：原状 vs bbone_segments=1 的 e_own/e_full 对照，验证关段后 e_full→0"}

    T["cross_contrib_probe"] = {"file": "tools/weight/weight_cross_contrib_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                    "purpose": "足区跨侧贡献 D_cross=|p_all−p_same|：纯权重项，干净件恒 0，与足骨段数/B-Bone 无关"}

    T["foot_cross_repair"] = {"file": "tools/weight/weight_foot_cross_repair.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                  "purpose": "足区跨侧权重定点修复：关段量 D_cross→移对侧组→本侧归一→限 4 影响，APPLY=1 落盘"}

    T["foreign_weight_probe"] = {"file": "tools/weight/weight_foreign_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                     "purpose": "肢体异链权重探针 REGION=foot|hand：D_foreign=|p_all−p_local| + 三桶质量（对侧/他肢/躯干），"
                                                "run_probe() 返 dict 供 run.py wforeign 与参照回归共用"}

    T["hand_dead_probe"] = {"file": "hand_dead_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
                                "purpose": "手区响应归因 SIDE/DISP：走 rigify 控制骨平移，量盒内顶点位移，反查不动顶点的实际绑定；"
                                           "用于区分「本链赋权少」与「本链零权重、几何被别人接管」"}

    T["foreign_clean"] = {"file": "tools/weight/weight_foreign_clean.py", "runner": "blender_script", "digest": None, "entry": "raw",
                              "purpose": "异链权重定点清理 REGION/SIDE/APPLY：按质量（非残差）移对侧+他肢→归一→空则回填锚骨，"
                                         "与探针共用 local 定义，专治「修完不绿」的个位数漏点"}

    T["src_vs_bind"] = {"file": "bind/bind_src_vs_bind.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "源件/绑定件同口径形状差：裆高、可见腿长拉长比、臂高、逐层宽度差（顶点不配对，只走形状）"}

    T["anthropometry"] = {"file": "tools/body/body_anthropometry.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "未绑定源网格人体测量：头高/肩宽/裆高/膝/踝/臀腰围，对参考带只做 sanity 不入闸"}

    T["script_audit"] = {"file": "infrastructure/inventory/script_audit.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "工具仓现状盘点：脚本数/LOC、函数体哈希副本组、入口方言、台账覆盖；出 reports/script_unify.json"}

    T["script_snapshot"] = {"file": "infrastructure/inventory/script_snapshot.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "重构安全绳：7452 个函数体哈希 + 关键读数快照，--check 报 CHANGED/MISSING/READOUT 漂移"}

    T["hand_fit"] = {"file": "hand_fit.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "手部骨-顶点错配：hand 骨 head 到权重质心距离 + >0.5/>0.2 覆盖计数"}

    T["mesh_struct"] = {"file": "mesh/mesh_struct.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "网格结构统计：壳/开口/非流形 + 每带环距与可容纳带宽(need=ring×disp/target) + 权重硬切边分带"}

    T["spine_probe"] = {"file": "tools/weight/weight_spine_probe.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "躯干骨对硬切的只读定位：骨对/左右/壳/z 跨度/边长/worst 明细（先不动权重）"}

    T["weight_spine_blend"] = {"file": "tools/weight/weight_spine_blend.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "脊柱相邻两段建单带渐变（只改权重，走 add REPLACE）"}

    T["weight_spine_chain"] = {"file": "tools/weight/weight_spine_chain.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "脊柱链每处骨交界 ±band 线性重分配，--only 可只对指定交界建带（只改权重，段内不动）"}

    T["lbs_bend"] = {"file": "tools/weight/weight_lbs_bend.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "手工 LBS 位移场量具：上半身绕枢轴旋 X，出 d_p99/d_max/over_3.69 与最差边两端权重"}

    T["arm_torso_probe"] = {"file": "tools/rig/rig_arm_torso_probe.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "臂×躯干硬切边只读定位：骨对/左右/壳/跨度/判 ring|strip，可导 npz"}

    T["head_reclaim"] = {"file": "head_reclaim.py", "runner": "blender_script", "digest": None, "entry": None,
        "purpose": "头部高程却被绑在 shoulder/upper_arm 的顶点改判回颈/头骨（只改权重，按 0.859H 分 spine.005/006）"}

    T["rig_build_tpose"] = {"file": "tools/rig/rig_build_tpose.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "[INTERNAL prebind 阶段] T-pose 分件基座 → 手臂骨位；非零骨架公共入口，见 tools/rig/STANDARD.md"}

    T["rig_build_lian"] = {"file": "tools/rig/rig_build_lian.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "[DEPRECATED 2026-12-11] 与 rig_from_obj + joints_from_skeleton 重复；仅留作对照，不得作为建骨入口"}

    T["rig_from_obj"] = {"file": "tools/rig/rig_from_obj.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "单件手臂链兜底（网格侧）：剖面定肩/腕（厚度≤0.085H、段内最薄）+ 回归臂轴；肘按比例注入并标注"}

    T["joint_prior"] = {"file": "joint_prior.py", "runner": "lib",
        "digest": None, "entry": None,
        "purpose": "关节落点口径模块：肘 0.560 / 膝 0.499（按肢体内部比例，不按 z 高度），容差 ±0.10"}

    T["pose_render"] = {"file": "pose/pose_render.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "指定姿态/帧出多视图（u2-bind-core 第 2 步取证）；出图口径归 shotlib"}

    T["rig_stub"] = {"file": "tools/rig/rig_stub.py", "runner": "blender_script",
        "digest": None, "entry": "raw",
        "purpose": "凭空立骨：biped 19 骨 / chain n 段，关节全部由网格测量派生（docs/1073）；stub:true 不宣称 humanoid 合规"}

    T["importability_audit"] = {"file": "tools/gate/importability_audit.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "全仓脚本可 import 性审计：GUARDED/BARE_MAIN/RUNNER/LIBRARY/NOMAIN + 顶层裸取 argv 标记，只读"}

    T["glb_rig_probe"] = {"file": "tools/glb/glb_rig_probe.py", "runner": "py",
        "digest": None, "entry": "raw",
        "purpose": "同源带骨件关节实测（只解析 glb JSON，不起 Blender）：肩/肘/腕的 d 与上下臂占比，网格侧兜底的真值源"}

    T["part_retarget"] = {"file": "tools/part/part_retarget.py", "runner": "blender_script",
        "digest": None, "entry": "retarget",
        "purpose": "权重改派：把被外链骨吃掉的权重按距离场收回指定骨链，质量守恒；扭骨默认不作目标（§二十.168）"}

    T["dupfunc_scan"] = {"file": "infrastructure/lint/dupfunc_scan.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "函数体级重复实现现算扫描（同名+归一化体哈希），对 core/riglib 已有同名函数标 HOISTED，只读"}

    T["samename_scan"] = {"file": "infrastructure/lint/samename_scan.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "同名函数分叉扫描：体近似但不同 → SPLIT，按改动行数分 LOGIC/COSMETIC/ENTRY，抓「一份修了另一份没跟上」，只读"}

    T["capability_scan"] = {"file": "diagnostics/probes/capability_scan.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "能力画像扫描：按 core.*/bpy.ops/modifier/产出/量纲的原子集合成簇，抓「同能力不同实现」；另出能力族分布与共享层接入率（裸脚本 246 件）"}

    T["hair_arc"] = {"file": "hair/hair_arc.py", "runner": "lib",
        "digest": None, "entry": None,
        "purpose": "发束脊线参数化唯一实现：pos_at(折线, 归一参数) 取点（标量/数组）、arc_param(折线, 顶点) 投影取弧长；原 hair_bind/hair_bind2/hair_lock 各写一遍"}
    # deform_ledger：另一会话 2026-12-11 新增，码是它写的，条目按 `run.py tools --draft` 生成后核过——
    # entry="raw" 是「哪个 cmd_* 提到这个文件」推出来的，不是它自己 become 子命令。
    T["deform_ledger"] = {"file": "pose/pose_deform_ledger.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "把 probe_deform 的 JSON 读数按「骨族」分桶后写进 asset.json。"}
    # anim_cycle_test：另一会话 2026-12-11 新增（合成髋屈循环测裙穿透）。碰 bpy、无 run.py 子命令 →
    # blender_script / entry None（与同类 blender 脚本一致），不是 raw：它只能进 Blender 跑。
    T["anim_cycle_test"] = {"file": "anim/anim_cycle_test.py", "runner": "blender_script", "digest": ("ANIMCYCLE", "RESTPUSH"), "entry": None,
        "purpose": "合成髋屈循环下的裙穿透（连续摆动里是擦过还是滞留），静态扫描答不了的那部分。"}
    # bpy_piece：2026-12-11 由 `_bpy_piece.py` 改名（原名被判「临时脚本」，实为 piece_texture 的
    # Blender 侧内核）。三子命令 probe/pack/render 都在 Blender 里跑 —— blender_script / entry None。
    T["bpy_piece"] = {"file": "tools/part/bpy_piece.py", "runner": "blender_script", "digest": ("BPYPIECE", "PACK", "AXES"), "entry": None,
        "purpose": "拆件流水线的 Blender 侧内核：量单件包围盒（probe）、带 margin 打包（pack）、出正交对照图（render）。"}

    # ---- 判定/修复闭环三件（2026-12-12 本会话新增）----
    # 全部纯 Python（不碰 bpy），无 run.py 子命令：lib 层，由判据/执行器直接 import。
    T["repair_router"] = {"file": "tools/weight/repair_router.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "判据签名 → 下一步动作：route 表、按族拉黑、learned 优先、轮数封顶；只决策不执行"}
    T["repair_run"] = {"file": "tools/gate/repair_run.py", "runner": "py", "digest": None, "entry": None,
        "purpose": "修复执行器：跑一轮→重判→记 lessons；bpy_executor 按 {blend} 开档跑脚本，rc≠0 记 fail"}
    T["judge_tiers"] = {"file": "tools/weight/judge_tiers.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "判词成本分级：轻判常态/重判按需/证据 JSON 指纹缓存；UNKNOWN 不算绿"}
    T["judge_sources"] = {"file": "tools/weight/judge_sources.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "工具产物→判词：fix_weights 报告有冲突边→FAIL，没测拖拽→UNKNOWN（不冒充绿）"}
    T["goal_ledger"] = {"file": "infrastructure/reports/goal_ledger.py", "runner": "py", "digest": None, "entry": None,
        "purpose": "目标交接账：切目标前验「文件收口了没/证据提交还在不在/测试还过不过」，不过就拦"}
    T["weight_report"] = {"file": "tools/weight/weight_report.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "fix_weights 诊断报告载荷（纯函数）：nothing_to_fix 也落盘——报告是证据不是副作用"}

# ── 2026-12-12 字面量区第 3 次瘦身：尾部 48 条从 rigcheck_tools.py 搬来（行数闸 1350）──
    T["pmx_band_run"] = {"file": "pmx/pmx_band_run.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "20 样本 PMX→GLB→glb_probe 一键跑批（商用基线带，docs/100 待办 3）"}
    T["pmx_band_summary"] = {"file": "pmx/pmx_band_summary.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "把 pmx_baseline_band/ 的 manifest 聚成「商用基线带」表"}
    T["pmx_joint_band_summary"] = {"file": "pmx/pmx_joint_band_summary.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "关节交接带：PMX 带 vs 自家件 同位对照（docs/1085 §九）"}
    T["pmx_uv_inventory"] = {"file": "pmx/pmx_uv_inventory.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "PMX 参考样本盘点与换机校验：统计全身/材质内面数与 UV 岛，按 selected.json 核对文件哈希和主贴图可达性"}
    T["pose_edge_by_obj"] = {"file": "pose/pose_edge_by_obj.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "摆一根骨，按物体报“边长绝对增量”最坏值"}
    T["redo_idlewalk"] = {"file": "anim/anim_redo_idlewalk.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "同构链 idle/walk 打键公共版（docs/120 第 4 步）"}
    T["redo_weld"] = {"file": "mesh/mesh_redo_weld.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "生成件焊接清理公共版（docs/120 同构链第 1 步）"}
    T["rig_anatomy"] = {"file": "tools/rig/rig_anatomy.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "权重解剖：每根骨背多少权重，主骨是不是空的。"}
    T["rig_fixup"] = {"file": "tools/rig/rig_fixup.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "公共绑定修复工具（从 某资产 .work/stageA|stageB 提取, 2026-11-28）."}
    T["rtt_tripo"] = {"file": "anim/anim_rtt_tripo.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Tripo 41 骨 FBX 库存动画 → 自家骨架重定向（docs/115，芦花试点泛化）"}
    T["samecheck"] = {"file": "tools/weight/samecheck.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "「同件检测」：新 OBJ 生成源 vs 主指针 GLB 是否同一网格。"}
    T["show_island"] = {"file": "tools/geometry/show_island.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "只把「某个连通块」涂红，其余灰色，四视图渲染"}
    T["smart_metarig"] = {"file": "tools/rig/rig_smart_metarig.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "ARP AI 关节 → Rigify metarig 自动摆位（smart_metarig 流程第 3 步）"}
    T["split_head_body"] = {"file": "split/split_head_body.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "本地头身分离（Blender bisect + 补洞），产出可单独上传 Tripo 的头件。"}
    T["tripo_finale"] = {"file": "tripo/tripo_finale.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Tripo 重做线 finale 通用管线（2026-11-29 收拢）"}
    T["uv_layout_png"] = {"file": "tools/uv/uv_layout_png.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "OBJ 的 UV 布局图导出（Blender 5.2 uv.export_layout）。"}
    T["xfer_weights"] = {"file": "tools/weight/weight_xfer.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "零重绑「搬权重」：新网格 ← 旧 blend 已绑网格（莲 2026-12-02 实测的通用化）。"}
    # ---- 2026-12-11 第二批：docstring 缺失、从文件头注释取到用途的件
    T["bl_pose"] = {"file": "tools/animation/bl_pose.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Blender 侧同一姿态的形变读数（按三角形边长，规避 GLB 顶点分裂导致的边集差异）"}
    T["chain_cov"] = {"file": "chain/chain_cov.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "骨链覆盖与段间过渡扫描：找出最容易＂铁板一块＂的件"}
    T["shell_scan"] = {"file": "shell/shell_scan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "碎片度扫描：连通壳数量 / 最大壳占比 / 中位壳尺寸 —— 判断＂铁板＂是拓扑必然还是权重失误"}
    T["strain_scan"] = {"file": "pose/pose_strain_scan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "全网格撕裂扫描：不设 band、不设门槛，直接用抬脚 40mm 的形变找最差边"}
    # ---- 2026-12-11 人工补一句（无 docstring 的 4 件：用途读了代码才写，不让机器猜）
    T["ik_ref_mmd"] = {"file": "ik/ik_ref_mmd.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "IK 解算参考量采集（mm 档）：逐侧取参考姿态下的读数并打 REF JSON。"}
    T["ik_zprofile"] = {"file": "ik/ik_zprofile.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "IK 抬腿的 z 剖面：按 mm 档量各高度段的最差边与权重构成（ZPJSON）。"}
    T["neighbor_scan"] = {"file": "diagnostics/probes/neighbor_scan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "邻骨剖面扫描：逐骨 z 剖面同时算两侧，只打印本侧主导骨 + 邻骨（PROFILE）。"}
    T["xside_scan"] = {"file": "tools/rig/rig_xside_scan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "跨侧串扰扫描：以两脚质心中点为中轴，量一侧权重落进另一侧的量（朝向不假设）。"}
    # ---- 2026-12-12 收编：并行会话新写的 13 件未登记，主线 toollint 曾红「新增未收编 14」
    #      （phantom_calib.py 工作区已删，不进台账；其余按 docstring 一句职责登记）
    T["cloth_bake_cluster"] = {"file": "cloth/cloth_bake_cluster.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "布料解算→骨骼：先按运动聚类配骨，再在每簇上解刚体变换（SSD 多骨混合不可用的替代路线）。"}
    T["hair_bind"] = {"file": "hair/hair_bind.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "给 join 过的单网格按束建发骨链（hair_lock 的可移植版：不写死骨名，按束归属）。"}
    T["hair_bind2"] = {"file": "hair/hair_bind2.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "每束独立发骨链（hair_bind 的继任者：改掉 L/R/C 三簇共用一条链导致簇内 ridge 取均值）。"}
    T["hair_cloth_ref"] = {"file": "hair/hair_cloth_ref.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "发梢参考轨：同一低头动作下刚性 / VRM 弹簧 / Cloth 三条轨迹并排，选驱动方式。"}
    T["rig_from_component"] = {"file": "tools/rig/rig_from_component.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "[EXPERIMENT 手臂分件分支] 按连通块分件后只在手臂件上建骨并量 reach；非通用建骨入口，见 tools/rig/STANDARD.md"}
    T["rig_min_full"] = {"file": "tools/rig/rig_min_full.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "[EXPERIMENT v8 专用演示] 13 组最小全身骨 + 四张正视图；非通用建骨入口，见 tools/rig/STANDARD.md"}
    T["rig_parts"] = {"file": "tools/rig/rig_parts.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "[DEPRECATED 2026-12-21 → rig_parts2] 旧 part-first 绑骨；仅留作对照，不得作为入口"}
    T["skirt_ab_qa"] = {"file": "skirt/skirt_ab_qa.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "A/B 渲染 QA：同一选点同一姿态只换权重，穿透面染红 2x2 出图（左原件右 BLEND / 上侧下前 3/4）。"}
    T["skirt_pushout"] = {"file": "skirt/skirt_pushout.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "裙片径向推出：把埋在腿里的裙面顶点沿腿面法线推出（静息态实测千级裙×腿相交对）。"}
    T["skirt_rig_min"] = {"file": "skirt/skirt_rig_min.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "给新生成源做最小承载骨 + 裙层权重：只建 pelvis/thigh 四根骨，定位全部从网格自量不继承旧骨架。"}
    T["skirt_ring_bind"] = {"file": "skirt/skirt_ring_bind.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "裙片选点四道闸 + 同选点下「原件权重 vs 整片绑 thigh」A/B：修前修后必须同一选点才可比。"}
    T["skirt_topo_pipeline"] = {"file": "skirt/skirt_topo_pipeline.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "同进程裙骨流水线：载入→选岛→解手骨→插件建骨→内存接管→权重新增→穿模复测，不落中间 .glb。"}
    T["verify_delivery"] = {"file": "tools/gate/verify_delivery.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "交付件复检：重新载入导出的 GLB 独立验权重/骨数/穿模/渲染，抓导出丢权重、拓扑或骨名被改。"}
    T["render_matrix"] = {"file": "tools/viewer/render_matrix.py", "runner": "blender_script",
        "digest": ("TILE ", "LEGC", "UNIT ", "MATRIX_DONE"), "entry": "raw",
        "purpose": "批量出图矩阵：清单里每套机位/灯光/分辨率统一，逐格报「荷叶边+裙身」两套陷腿数与深度，"
                   "红点单独渲一层再叠（腿里看不见的点也能读）；机位 front/left/right/q34/q34l/back，"
                   "裙区上限按身高比例取（换件不失效）。"}
    T["proc_io"] = {"file": "proc_io.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "进程/文件 IO 最底层原语（零内部依赖）：UTF-8 stdio、参数切分、json 原子读写；"
                   "从 rigcheck_util 下沉，rigcheck_util 仍 re-export 保持兼容。"}
    T["img_probe"] = {"file": "diagnostics/probes/img_probe.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "出图判读的图像原语（纯 numpy）：读像素、覆盖率、外接框、空帧/裁边断言；"
                   "从 shotlib 下沉以断开 render_common↔shotlib 循环。"}
    T["exit_library_baseline"] = {"file": "infrastructure/ci/exit_library_baseline.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "规则 32 冻结清单：被 import 的模块里 sys.exit / input 的存量计数（只减不增）。"}
    T["check_thresholds"] = {"file": "infrastructure/lint/check_thresholds.py", "runner": "py", "digest": None, "entry": None,
        "purpose": "阈值散落扫描：同一批数字在几处各写一遍，列出字面量出现位置防判据分叉到两条。"}
    T["pen_ruler"] = {"file": "pen/pen_ruler.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "裙穿透唯一尺子（裙侧）：腿件沿大腿骨轴切骨盆桩+补洞 → 三方向射线奇偶判体内、"
                   "最近面取深度；render_matrix 与 pen_over_anim 共用，改一处两边同步。"}
    T["pen_over_anim"] = {"file": "pen/pen_over_anim.py", "runner": "blender_file", "digest": None, "entry": None,
        "purpose": "在文件自己的烘焙动画上扫裙穿透峰值（帧号 + 点数 + 最大深度）；skirt_verdict 会清动画，"
                   "所以穿透必须在这里量，否则得到「腿转了裙没转」的假数。"}
    T["paths_hash"] = {"file": "paths_hash.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "仓库路径语义与文件哈希（repo_rel/resolve/reports_root/账本落点/sha256）："
                   "REPO_ROOT 唯一来源，从 rigcheck_util 下沉。"}
    T["pose_prims"] = {"file": "pose/pose_prims.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "姿态操作原语（清姿/刷视图/取世界坐标/二轴摆骨/T 底姿）：pose_sweep 与 riglib 共读，"
                   "避免 riglib 反向 import 扫描器。"}
    T["stage_docs"] = {"file": "infrastructure/docs/stage_docs.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "阶段→该读文档表 + 资产分段表（纯数据）：run 与 docs_lint 共读，"
                   "避免 docs_lint 反向 import 编排器 run。"}
    T["view_io"] = {"file": "view_io.py", "runner": "lib", "digest": None, "entry": None,
        "purpose": "视角识别（截图目录→视角→路径）：唯一候选直认、side 让位 right、多候选不猜；"
                   "从 view_selfcheck 下沉以断开 baseline_store↔view_selfcheck↔edge_diff 循环。"}
    T["docs_pointer_fix"] = {"file": "infrastructure/docs/docs_pointer_fix.py", "runner": "py", "digest": None, "entry": None,
        "purpose": "docs 指针修复：按文件表把 `_rigcheck/foo.py` 改到族目录真源；--check 报数、--write 落盘"}
    T["ledger_paths"] = {"file": "tools/asset/ledger_paths.py", "runner": "py", "digest": None, "entry": None,
        "purpose": "台账 file 字段必须指向真实文件：--check 报几条、--write 按同名唯一位置改"}

# ── 2026-12-12 第 4 次瘦身：尾部 15 条搬来（行数闸 1350）──
    T["action_probe"] = {"file": "diagnostics/probes/action_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "看清动作到底有几个、各自改了什么"}
    T["anim_prep"] = {"file": "anim/anim_prep.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Tripo 线 blend 的动画前置清理（装 clip 之前跑）"}
    T["anim_rot_probe"] = {"file": "anim/anim_rot_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "量动作里每个骨的实际峰值旋转角（相对 rest）"}
    T["animlib_apply"] = {"file": "anim/anim_lib_apply.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 animlib 的 clip JSON 装到任意自家骨架上（动画库第二步）"}
    T["animlib_export"] = {"file": "anim/anim_lib_export.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "从 .blend 导交付 GLB（装完 clip 之后的最后一步）"}
    T["arp_graft"] = {"file": "tools/weight/weight_arp_graft.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 ARP 的自动权重「接回」自建 24 骨骨架。"}
    T["arp_trial"] = {"file": "workflows/binding/arp_trial.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "ARP（Auto-Rig Pro）对照实验：把 ARP 生成的整套人形骨架套到已交付的同一份网格上。"}
    T["attach_mat"] = {"file": "workflows/binding/attach_mat.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 Tripo 打包 MTL 的 PBR 材质接到已绑网格上，出带贴图 GLB。"}
    T["attribute_deform"] = {"file": "bind/bind_attribute_deform.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "形变归因（绑定 vs 动作）：输出临界角 θ_crit / 峰值角 / 比值"}
    T["bend_probe"] = {"file": "diagnostics/probes/bend_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "形变的第二读数：折角突变与三角塌陷（需 Blender 无头运行）"}
    T["fbx_rig_dump"] = {"file": "tools/rig/rig_fbx_dump.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Blender 无头导入 FBX，把「骨架/权重/动画/静止姿」四件事一次读全。"}
    T["animlib_extract"] = {"file": "anim/anim_lib_extract.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 Tripo 库存动画抽成资产无关的 clip JSON（动画库第一步）"}
    T["tripo_anim_apply"] = {"file": "tripo/tripo_anim_apply.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "Tripo 线 idle+walk 打键→NLA→导 GLB 公共实现"}
    T["tripo_move_to_sym"] = {"file": "tripo/tripo_move_to_sym.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 Tripo 线动作搬到对称骨架并导 GLB 公共实现"}
    T["fix_anim_modes"] = {"file": "anim/anim_fix_modes.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把骨架的 rotation_mode 归一为 QUATERNION，保姿态"}
    T["gen3d_fetch"] = {"file": "tools/rig/gen3d_fetch.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "把 gen3d_drive.py 的 JSON 结果落成规范命名的资产件。"}
    T["nla_diag"] = {"file": "anim/anim_nla_diag.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "诊断 NLA 驱动结构（afraid/angry 全零根因排查）"}
    T["paint_by_bone"] = {"file": "tools/rig/paint_by_bone.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按主导骨给整个网格上色，正交渲染四视图"}
    T["skirt_panel_split"] = {"file": "skirt/skirt_panel_split.py", "runner": "blender_file", "digest": ("SKIRT", "SPLIT", "PANEL", "PANEL_TOTAL"),
        "entry": "raw",
        "what": "把裙前一片拆成独立网格对象并让它单独跟随同侧大腿（A0/A1 角度窗、F 权重比、ZLO/ZHI 高度带）",
        "purpose": "任何「部分权重」都会把相邻边拉长（27–893 条）——拆片让缝两侧各归各的骨"}
    T["skirt_texshot"] = {"file": "skirt/skirt_texshot.py", "runner": "blender_file", "digest": ("TEXSHOT",),
        "entry": "raw",
        "what": "不做对象白名单的整件渲染，便于看见新拆出来的独立片",
        "purpose": "带白名单的取证渲染会把刚拆出的件挡在外面，看不到它跟不跟得动"}


        # 2026-12-16：判据出图（纯 PIL 区域特写 + 任意平面截面）——无 Blender 的云主机上把 S3/S3d 数字核对画出来
    T["mesh_figure"] = {"file": "mesh/mesh_figure.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "纯 PIL 判据出图（无 Blender）：区域特写（任意视角/放大/按件涂色/面高亮/标点/线框）"
                   "＋任意平面截面（交线按件分色、点/线段标注、比例尺）。只读 OBJ，只写 --out PNG"}

        # 2026-12-16：给 AI 的只读 MCP 入口（stdio）：工具检索 / clearance 证据查询 / mesh_figure 转调 / GUI Blender 桥
    T["mcp_serve"] = {"file": "tools/rig/mcp_serve.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "AI 接入层的 MCP 传输壳（stdio，fastmcp，8 工具+3 资源+1 提示）：只做注册与转发，实现在 agent/agent_api.py。不承载门禁判词，判据全转调既有模块"}
    T["agent_api"] = {"file": "agent/agent_api.py", "runner": "none", "digest": None, "entry": None,
        "purpose": "AI 接入层纯函数（无 fastmcp 依赖）：台账检索/clearance 证据查询/出图转调/si_split/si_cluster/run.py 只读白名单/GUI 桥/evidence 索引；判据全转调既有模块"}
    T["agent_cli"] = {"file": "agent/agent_cli.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "AI 接入层命令行镜像（与 mcp_serve 共用 agent_api.py）：search 搜工具台账 / docs 搜文档正文（行号+摘录+主张，scope=active|all|archive）/ pairs 查 clearance 真深度证据 / evidence 列证据目录 / specs 列工具注解；不启 MCP 客户端也能按同一套接口查"}

    # —— 2026-12-17：12-15/12-16 写进字面量区的条目搬回追加区（字面量区 1444 → 1349；判据不变，仅换落点）——
    T["ao_face_sample"] = {
        "file": "diagnostics/probes/ao_face_sample.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "AO 条件扫描：UV 展开一次后换 AO 距离/面组重烘，逐面在 UV 三角形内取 3 内点采 AO（不栅格化）；AO 距离必须走 AO 节点 Distance（world.light_settings.distance 对 Cycles 烘焙无效，实测 md5 相同）；--flip 给翻面副本出前后对照",
    }
    T["backface_probe"] = {
        "file": "mesh/mesh_backface_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "可见性判外露面朝向（唯一不依赖邻域/角点的判据）：8 方向射线，第一个命中面=外露面，dot(n,-d)>0 记「外露却背面」按面积加权；--render 出开/关背面剔除四视图做像素对比；--pair 沿±法向找最近面判双层配对（只证「贴着东西」，不证是什么）；机位按包围盒定轴（最长=身高/次长=臂展/最短=厚度，面朝+厚度轴）+显式上方向矩阵，alpha 当剪影",
    }
    T["bake_probe"] = {
        "file": "diagnostics/probes/bake_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "T23 烘焙口径：Smart UV（诊断用）同构到 A/B/M 三体，Cycles 烘 AO 对比翻面前后；掩膜用 EMIT 烘（自写栅格化在亚像素三角上只剩 1/15 面积）；记录 UV 填充率与翻面区 AO 绝对值，回答「翻面会不会毁贴图」",
    }
    T["clearance_apply"] = {
        "file": "tools/weight/clearance_apply.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "按件做 clearance 位移：取一个连通壳按 away/radial±/translate 整体移动顶点，"
                   "只改坐标不改拓扑（面表、件数、UV 状态写回后自验）；单次上限 15mm，"
                   "批 D 禁区的深穿须 --force；对应 S3d 卡第 0 步「方向筛选」",
    }
    T["clearance_screen"] = {
        "file": "diagnostics/experiment/clearance_screen.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "壳×方向 clearance 试件统一筛选驱动器（合并批 A screen / 批 B true_depth_trials / eval_true_depth_p2）：调 clearance_apply 生成试件并读其 --json、位移向量账（moved/幅度/dx·dy·dz/平均方向/最近伙伴法线点积）、全量重跑 si 重新分类含新增对与消失对、真深度复测（默认 all_cross 候选 + buried_gt/buried_delta_gt 去重埋点）、落 screen.csv+screen.json；不表 pass/fail",
    }
    T["devcheck"] = {
        "file": "infrastructure/ci/devcheck.py", "runner": "python", "entry": "raw", "digest": None,
        "purpose": "开发环境只读预检：按试用、工具开发、全资产列出缺项；资产档回报六仓提交和 Blender 版本。",
    }
    T["doc_scale"] = {"file": "infrastructure/docs/doc_scale.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "文档规模预算：docs+skills 总行数/现役行数只减不增棘轮，超基线退 1；--write-baseline 重冻"}
    T["face_probe"] = {
        "file": "diagnostics/probes/face_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按面号出局部补丁证据图（红=靶面/浅灰=1环/深灰=2环，沿法向正视+偏40°斜视，WORKBENCH 材质色）：自己解析 OBJ 保面号逐位一致（导入器会重排），只出图不判 pass/fail；clip_start 必须压到 1e-5 否则毫米级补丁被裁掉",
    }
    T["hand_closeup"] = {
        "file": "hand/hand_closeup.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "白模手部特写取景（无骨可跑）：手臂轴极值带∩身高66-84%带定中心，p1-p99 bbox，俯视 up 用 +X（沿-Z时 up=+Y 会退化），画幅 0.17×臂展≈13cm，打 HC 行带 ortho/mm-per-px；不判指头数（那是 finger_count/hand_views 的活）",
    }
    T["heat_legend"] = {
        "file": "workflows/binding/heat_legend.py", "runner": "python", "digest": ("LEGEND ",),
        "doc": "1003",
        "what": "位移热力图色标条（图例），直接 import core/heat_palette，确保与 bind_views 热力同源",
        "purpose": "位移热力图色标条（图例）：与 core/heat_palette 同源"}
    T["nonmanifold_vertex"] = {
        "file": "mesh/mesh_nonmanifold_vertex.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "L0-06 非流形顶点（真 bowtie vertex）：判据在 core.topo.vertex_link_stats（link 连通 + 邻居 degree≤2）。"
                   "边诱发的分叉与 ≥3 面共边是同一事实，去重归 g1gate 的 MANIFOLD 行，不重复计缺陷；"
                   "碰非流形边的面判 UNVERIFIED。退出码不表 pass/fail",
    }
    T["normal_path_probe"] = {
        "file": "mesh/mesh_normal_path_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "T21-b 法线路径归因：A原/Ap对照组(钉自己法线)/B翻绕序+重算法线/Bp翻绕序+钉旧法线 四个体，量顶点法线夹角 p50/p95/max 与平滑着色像素差；--cull 切双面/单面口径（双面会把背面法线翻回来，只测单口径会误判「翻不翻都行」）",
    }
    T["orient_audit"] = {
        "file": "tools/geometry/orient_audit.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "面级朝向审计（3A）：把「翻转」从边级候选拆成 ORIENTED_VALID / INVERTED_FACE / FLIP_AT_JUNCTION / FLIP_UNRESOLVED 四类，另单列闭合壳里朝外与四边面 Jacobian 折面，并给 coverage_ratio 防「靠排除降数」；分类只认拓扑关联不认距离。起因：同一 v3 有 46 边 / 76 面 / 11 面三套翻转数，且 46 条翻转边 100% 落在非流形顶点 0.1mm 内",
    }
    T["orient_components"] = {
        "file": "tools/part/orient_components.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "3B 证据融合层：绕向块（调 orient_audit._audit_subshell 的 face_codes，不重写分类）\u00d7双层面\u00d7Jacobian 交叉，按块出 face_count/area/bbox/闭合性/非流形/镜像配对/置信；verdict 恒 MEASURED_ONLY；--flip-probe 只反绕序写副本做 T21（拓扑指纹必须不变）",
    }
    T["quad_orient"] = {
        "file": "mesh/mesh_quad_orient.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "3A 有向 scaled Jacobian 基线（ADR-017）：参考方向取自该面之外的角点法向，不再用本面的 Newell；"
                   "旧口径沿用 quadq.sj_min 作 legacy 对照；绕向修正与几何倒置分开报；双层面（薄片正反两层焊接）单列；"
                   "参考不可信按 no_neighbour/cancelled/on_nonmanifold_edge 分因报 UNVERIFIED。verdict 恒 MEASURED_ONLY，不接门禁",
    }
    T["quad_paint"] = {
        "file": "mesh/mesh_quad_paint.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按面顶点数逐面上色（四边绿/三角红/n-gon蓝）：material_index 直上，不渗色（preview_parts --faceset 走顶点色，三角件会整车染红）；打 QP 行带三色计数/quad_pct/tri_eq，与 topo_flow 同判据可对拍",
    }
    T["g1_pick"] = {
        "file": "tools/gate/g1_pick.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "S3 选版指标卡：硬裁 H1 身体完整(最大件同时覆盖膝带与胸带)/H2 脚鞋独立/H3 手与躯干同件 → 八条软指标做支配分析（不用加权总分）→ 环状时按返工代价 tiebreak(自卷>深穿>蝶形>翻转>奇异>面积比>quad)。按高度带统计件号，不做定点取最近顶点（会采到体外衣层，误判断腰）；SI 两列读 si_split 的 json，缺就 NA 不猜 0；退出码不表 pass/fail",
    }
    T["selfint_true_depth"] = {
        "file": "mesh/mesh_selfint_true_depth.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "自交对的真穿透深度重测（升格自 2026-12-16 .work 探针）：默认 --candidates all_cross 取 si 全部跨件候选（old_gt_line 可复现旧过滤口径），每个采样点（默认 6 顶点，--samples full 加面心/边中点）对对方壳面测最近距离并用广义绕数判内外（奇偶/法线两列对照）；输出逐对 CSV、逐采样点 CSV、summary（含 buried_w 去重埋点、shell_audit 水密账、指纹）；无深度读数不等于无埋入；--check-buried-sheets 对照 S3 埋入面积；--buried-sheet-depth-fallback 独立补采深度下界；0=只是擦过；附 --audit 绕数阈值敏感性；只读，不改模",
    }
    T["selfint_visibility"] = {
        "file": "mesh/mesh_selfint_visibility.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "自交簇代表面「看不看得见」（升格自 .work/visibility_check）：读 cluster_evidence.json 的 cluster_rows，球面均布方向射线第一命中判外露面，R 从 bbox 对角线导出，随机 800 面标定可给 --calib-ref 判标定容差；输出 visibility.json（calibration/clusters/pairs 聚合）；不改模",
    }
    T["si_cluster"] = {
        "file": "si_cluster.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "跨件层叠按「高度带 × 件对 × 空间连通簇」聚类：原始对与去重簇两个数一起给（相邻三角形重复命中不许当独立缺陷）；按 0.5×/1×/2× 边长的 5mm 起修线走；附带按壳聚合（身体主件之外的维修单位），裁决 A 局部/B 分批/C 扩散；只读不改模，退出码不表 pass/fail",
    }
    T["si_split"] = {
        "file": "si_split.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "自交按责任拆两列：同件自卷(self)/跨件层叠(inter)，按法向深度 depth_rel 分档，出 TOP 件对；不改 g1gate 判定、退出码不表 pass/fail。起因：单一 0 容忍门禁把同一条生成线 4/4 全 BLOCKED（7,724/6,731/7,358/8,301），失去区分力",
    }
    T["term_lint"] = {"file": "infrastructure/lint/term_lint.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "术语歧义 lint：裸「岛」/裸「canonical」/旧别名「指针件」只拦新增行（017/1069）；全量按文件计数棘轮，超基线退 1"}
    T["uv_fill_audit"] = {
        "file": "tools/uv/uv_fill_audit.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "UV 口径审计：解析 fill（Σ逐面UV三角形面积）＋UV bbox＋岛数（共享边且两侧UV对得上才并）＋塌陷面＋uv/3d 畸变，并用全白 EMIT 烘焙数实占 texel 与 fill 互校（texel/fill≈1 才说明面积算法与 UV 应用都对）；用来判「低填充率是 bug 还是岛太多」",
    }

    T["selection_atlas"] = {
        "file": "diagnostics/experiment/selection_atlas.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "多版白模选版冲突维度空间定位图集（升格自 2026-12-18 春琉 .work 冲突定位图集）：P1 自穿模深度逐多边形热图 + 深穿簇空间聚类与射线可见性、P2 quadq 逐面拓扑缺陷、P3 连通件随机着色 + H1–H3/裙独立硬裁（复用 g1_pick._structure）与四条硬裁高度带叠加、G2 smart66 逐面 UV 岛密度、atlas_06 高度带×版本载荷矩阵、atlas_07 相对 --ref 基准版的深穿面空间差异（面心最近邻匹配）→ 正交 front/back 出 atlas_00..07.png + atlas_summary.json + atlas_ranking.json（排名/帕累托）+ atlas_faces.json（每版 ≥线深穿多边形索引 [poly, depth_mm] + 簇清单，供 Blender 按索引选中复核）+ atlas_ranking.json 的 recommendation（前沿内 无≥20mm阻断→硬裁→严格支配数 自动初筛倾向版本 + 理由 + 残留可见深穿簇 Top8 清理优先级，报告 §0.2）+ atlas_faces.json 的 visible_deep 可见深穿子集与簇 y_norm/seen_ratio/polys/visible_polys（簇级多边形索引可直接按簇选区清理，报告 §0.2 带可见面号样例） + atlas_report.md（文字摘要，--title 资产名前缀；§2c 外部对拍）+ 可选 --xcheck pml（已装 pymeshlab 时机械对拍自相交面选择 → atlas_crosscheck.json：recall/IoU/深度构成/贴面面号，不改读数）；只读诊断，不改闸门阈值/正式读数，退出码不表 pass/fail",
    }

    # 2026-12-21：埋入复采候选下沿标定实验入口（只读，改生产同一条路径的常量后恢复）
    T["buried_band_calib"] = {
        "file": "diagnostics/experiment/buried_band_calib.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "埋入复采候选下沿 BURIED_RECHECK_MIN_FRAC 标定实验（只读）：每个白模解析一次几何，逐候选下沿临时改生产常量并调 g1gate._shell_rows(..., buried_area_recheck=True)，记录候选/复采对数、各状态计数、绕数工作量、耗时与跨种子/高密度参考组一致性；下沿≥5%为空带如实标记；precision/recall 需真值标注故输出 null；不改生产常量与 reports/ 读数，退出码不表 pass/fail",
    }

    # 2026-12-21：埋入复采两段区间覆盖率审计（合成几何真值）
    T["buried_recheck_coverage"] = {
        "file": "diagnostics/experiment/buried_recheck_coverage.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "埋入复采两段抽样区间覆盖率审计（只读、合成几何）：闭合立方盒+穿盒开放片解析真值 p 网格 × 多随机种子，调用生产 core.buried_recheck.recheck，统计 above/below/uncertain 频率、第一段 Wilson 区间覆盖率、最终采用区间覆盖率、进入第二段子集的条件覆盖率（查选择机制偏差），并用同量 7200 点单段估计作不提前停对照；不改生产常量、不写 reports/，退出码不表 pass/fail",
    }

    # 2026-12-21：白模判据可控缺陷挑战集（真实资产副本，只读）
    T["whitebox_challenge"] = {
        "file": "diagnostics/experiment/whitebox_challenge.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "白模判据可控缺陷挑战集（只读）：对 rigcheck-reports/gate 引用的真实 OBJ 临时副本追加几十面可控几何或重复 2 片真实面，成对运行 g1gate 检查 DUP_SHELL / BURIED_SHEET（盒内片、4%/6% 阈值跨面片）/ INNER_SHELL / SELF_INTERSECT 的阳性检出与阴性对照增量；不改原资产、生产常量与 reports/ 读数，退出码不表 pass/fail",
    }

    # 2026-12-21：白模逐候选证据标注表与精确率计分（只读）
    T["whitebox_label_sheet"] = {
        "file": "diagnostics/experiment/whitebox_label_sheet.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "白模候选证据标注表（只读）：读取 rigcheck-reports/gate 引用资产，重跑 part_peek + buried_sheet_rows，展开 PART_WARN/PART_SUSPECT 逐件与 BURIED_SHEET 逐对候选（稳定 id、分件号、面数、读数、包围盒中心），并每资产等距抽取至多 5 个未提醒分件作漏检抽查对照（CONTROL，记抽样比例），生成 T/A/? 标注表；--labels 计算各提醒规则精确率 T/(T+A)（未标与?不计）并统计对照漏检数，不伪造加权召回；不改资产/reports/生产常量，退出码不表 pass/fail",
    }

    # 2026-12-21：历史白模报告刷新与新旧判词对照（只读旧报告）
    T["whitebox_baseline_refresh"] = {
        "file": "diagnostics/experiment/whitebox_baseline_refresh.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "白模历史报告刷新与新旧判词对照（只读旧报告）：读取 rigcheck-reports/gate 的旧 *_g1gate.json，用当前 g1gate.gate（--require-structure 严格模式）重跑并写入独立新目录，保留旧报告；记录当前检测器版本（G1GATE_REV/git commit/关键源码 SHA256）与资产完整 SHA256，逐资产对比总判词及 SELF_INTERSECT/WELD_STUCK 的 level/exec/detail，标记漂移原因；不改生产规则与旧报告，退出码不表 pass/fail",
    }

    # 2026-12-21：候选级局部几何截图与人工标注模板（只读资产）
    T["whitebox_candidate_shots"] = {
        "file": "diagnostics/experiment/whitebox_candidate_shots.py", "runner": "python", "digest": None, "entry": "raw",
        "purpose": "白模候选局部几何截图（只读资产）：按 whitebox_label_sheet JSON 的候选 ID 打开对应资产，沿用 mesh_topology + self_intersect.triangulate 面号，输出局部特写与整模上下文 PNG（红/青高亮 face_a/face_b、分件或焊缝，琥珀圈锚点），并生成 manifest.json、index.md 与含 annotator/review_status/reviewed_at/evidence/basis 的 labels_template.json；不改资产/旧报告/生产规则，退出码不表 pass/fail",
    }

    # 2026-12-18：字面量区 1351 > 1350（d0f3191e 往字面量区塞了新条目），搬回追加区。
    T["part_select_apply"] = {
        "file": "tools/part/part_select_apply.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把 partmap 的角色/ID 选择写成源 blend 的 PSEL_* 顶点组（不拆件、不覆写源件）。",
    }

    # ---- 2026-12-19 chain 族收口：补齐三个 CLI 的台账登记（此前只有 resolve/gap/prune/cov/gate）----
    T["chain_scan"] = {"file": "chain/chain_scan.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "骨链覆盖速报（CHAINSCAN JSON）：逐侧逐段 resolve/coverage 判词；拆分件汇总全部网格，toe 纳入"}
    T["chain_parent_audit"] = {"file": "chain/chain_parent_audit.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "挂件链父表逐位断言 + 骨骼响应矩阵（扰动链骨验参照后代响应/兄弟不串扰）"}
    T["chain_bones"] = {"file": "chain/chain_bones.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "挂件链建骨（两阶段/参照父表/空间转换）+ 分段刚性绑定与回读校验"}
    T["weight_joint_band_probe"] = {"file": "tools/weight/weight_joint_band_probe.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "只读 GLB 量关节近远骨权重交接带（宽/硬切/梯度）；与 chain_common.joint_band 的几何选区同名不同义，属权重诊断"}

    T["rig_clavicle_lab"] = {"file": "tools/rig/rig_clavicle_lab.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "锁骨角度分配实验：中袖刚体残差、袖根缝宽、躯干位移与最大边拉伸对比"}
    T["rig_puff_lab"] = {"file": "tools/rig/rig_puff_lab.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "中袖塌陷对照实验：baseline / 保体积(DQ) / 刚性权重逐变体读数"}
    T["mesh_shape_gate"] = {"file": "mesh/mesh_shape_gate.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "形状保真门：臂包络覆盖率（该动的没动）与刚体残差（动了但剪坏）"}
    T["wcompress"] = {"file": "tools/weight/weight_compress.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按高度把「远端骨」的权重斜坡压回去（收窄毛发式的大半径过渡带）。"}
    T["wgrad_limit"] = {"file": "tools/weight/weight_grad_limit.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "按边长限幅权重的空间梯度（Lipshitz 投影）。"}
    T["wprofile"] = {"file": "tools/weight/weight_profile.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "把小腿带权重换成「纯 z 的设计剖面」再测接缝——单进程扫描，不反复载入 blend。"}
    T["wshort_avg"] = {"file": "tools/weight/weight_short_avg.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "只对「短边」两端做权重平均（Jacobi 收缩），压低短边的相对应变。"}
    T["wsmooth_worst"] = {"file": "tools/weight/weight_smooth_worst.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "只在最差接缝边的顶点环内做局部权重平滑（不改几何、不全局重投）。"}

    # —— 2026-12-20：字面量区 1352 行超 1350 上限，把两条探针登记搬回追加区 ——
    T["v8_hit_target_probe"] = {"file": "diagnostics/probes/v8_hit_target_probe.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "v8 命中目标探针：把 525 个命中的「目标面」按连通岛归类，判是裙片互穿还是插进身体。"}
    T["verdict_plan"] = {"file": "tools/rig/verdict_plan.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "B4 第三批：谁该接 `RESULT` 末行，**跑出来**再决定，不靠猜。"}

    # —— 2026-12-21：字面量区 1358 行超 1350 上限，把姿态实验入口登记搬回追加区 ——
    T["bind_pose_repair_probe"] = {"file": "bind/bind_pose_repair_probe.py", "runner": "blender_file", "digest": None, "entry": "raw",
        "purpose": "实验入口：最坏姿态证据驱动局部权重平滑候选，优化集/留出集复测后接受或回滚。"}
    T["bind_pose_sweep_bench"] = {"file": "bind/bind_pose_sweep_bench.py", "runner": "blender_file", "digest": None, "entry": "raw",
        "purpose": "实验入口：同进程交替运行 coarse/uniform/legacy/risk/sobol/direct 姿态搜索，分离阶段耗时与重复求值。"}
    T["bind_pose_coupling_probe"] = {"file": "bind/bind_pose_coupling_probe.py", "runner": "blender_file", "digest": None, "entry": "raw",
        "purpose": "实验入口：骨骼权重影响重叠筛选 + 双骨 4D 耦合姿态网格扫描，寻找单关节扫描漏检。"}
    T["bind_pose_sweep_injected_probe"] = {"file": "bind/bind_pose_sweep_injected_probe.py", "runner": "blender_file", "digest": None, "entry": "raw",
        "purpose": "实验入口：真实网格内存副本注入可控局部权重缺陷，比较粗网格与风险/Sobol/DIRECT 搜索捕获率。"}
    T["bind_pose_search_fields_bench"] = {"file": "bind/bind_pose_search_fields_bench.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "实验入口：纯 Python 合成风险场对照（粗网格/Uniform/Legacy/Risk V2/Sobol/DIRECT/消融）。"}
    T["bind_pose_asset_inventory"] = {"file": "bind/bind_pose_asset_inventory.py", "runner": "blender_script", "digest": None, "entry": "raw",
        "purpose": "真实资产姿态扫描准入、几何去重、train/dev/blind 划分与 manifest 生成。"}
    T["pose_evidence_export"] = {"file": "bind/bind_pose_evidence_export.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "把 G6 正式判词/影子观察/定位证据导出为 Viewer 三层隔离证据 JSON。"}
    T["pose_evidence_check"] = {"file": "tools/viewer/pose_evidence_check.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "校验姿态证据 JSON 的正式/影子/定位三层隔离契约（离线）。"}
    T["evidence_chain_audit"] = {"file": "tools/viewer/evidence_chain_audit.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "真实资产姿态证据覆盖（missing/partial/complete）与 asset/status/Viewer 三层读数一致性审计。"}
    # —— 2026-12-21：Viewer 缓存专项收尾，补后端/浏览器两套可复现基准 ——
    T["viewer_perf_bench"] = {"file": "tools/viewer/viewer_perf_bench.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "Viewer 舞台缓存后端基准：同一次请求内绑定分段耗时（冷/热/touch/parts 更新/并发 single-flight）"}
    T["viewer_browser_bench"] = {"file": "tools/viewer/viewer_browser_bench.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "Viewer 真实浏览器基准（CDP）：TTFB/启动/报告可见/模型首帧/可交互/失效证据提示，每轮独立无头浏览器"}
    # —— 2026-12-21：Viewer 五类真实用户任务验收（操作步数/耗时/遮挡/错误动作） ——
    T["viewer_task_acceptance"] = {"file": "tools/viewer/viewer_task_acceptance.py", "runner": "py", "digest": None, "entry": "raw",
        "purpose": "Viewer 真实用户任务验收（CDP）：打开失败报告/定位缺陷/切换资产/同资产切版本/失效证据/修复后复测/有效 G1 证据卡，输出耗时与截图"}
    # —— 2026-12-29/31：FBX→OBJ 覆盖只读扫描、四视图拼图只读清理提醒（从字面量区迁入，守 1350 行上限）——
    T["fbx_sunset"] = {"file": "tools/part/fbx_sunset.py", "runner": "python", "entry": "fbxsunset", "digest": ("FBX_SUNSET", "可移除", "待转换", "PROBE_ERROR", "PROBE_DONE"), "doc": "docs/714", "what": "FBX→OBJ 覆盖只读扫描：同 stem OBJ 校验后提示可移除 FBX（run.py fbxsunset）", "purpose": "FBX 清理前的只读审计与移除提醒（不删不转不改盘；带骨/动作件永不提示删）"}
    T["sheet_sunset"] = {"file": "tools/asset/sheet_sunset.py", "runner": "python", "entry": "sheetsunset", "digest": ("SHEET_SUNSET", "REMOVABLE", "KEEP_NEED_SINGLE", "SINGLE_IN_SLOT"), "doc": "docs/775", "what": "四视图拼图/多视图只读扫描：输入源已有可用单图时提醒删 整件三视图/ 拼图（run.py sheetsunset）", "purpose": "多视图→单视图单行路清理提醒：拼图只减不增，只提醒不删不改"}
    _normalize_files(T)      # 唯一出口归一：重放与线上 TOOLS 一致


apply_normalize = True   # 标记：apply 内部已包含 file 归一（测试里可断言）


# ── 隐式公共层登记（2026-12-13，规则 36 `public-layer` 的唯一人工输入）──────────────────
# 为什么要有这张表：根级 541 件里有 146 件「没台账、没文档、但被一堆脚本 import」。
# 它们不是工具，是**公共层**——被拆坏时没人报错，因为下一次跑的是别的入口。
# 2026-12-12 的 28 文件丢 import 事故就发生在这个盲区里（py_compile、toollint、355 测试全绿）。
#
# 登记什么：`stem -> (一句话角色, 生产扇入下界)`。
#   · 生产扇入 = 排除 tests 调用者、排除自引用后的调用方个数（见 toollint.check_public_layer）。
#   · 下界取初始测值的 ~50%，只拦「腰斩」（依赖被切断 / 被改名 / 被移走），不拦正常波动。
#   · 扇入只用于**报警**，不用于衡量「改得好不好」：Murgia 2011 对五个开源系统的实测结论是
#     单次与多次重构对 fan-in 的净影响可忽略，拿它当改善指标是错用。
# 新登记一件时：先跑盘点脚本量出生产扇入，写下界 = max(1, 值 // 2)。
PUBLIC_LAYER = {
    "core/mesh_io": ("网格读取、焊接映射与坐标转换", 3),
    "core/geom": ("点到骨段距离等几何原语", 3),
    "core/verdict": ("统一判定词表与结果出口", 3),
    "tools/part/part_commands": ("拆件命令参数适配", 1),
    "tools/viewer/viewer_checks": ("查看器自动化契约检查", 1),
    "rigcheck_util":   ("纯 stdlib 共用小工具（不开 Blender，任何脚本都能用）", 200),
    "riglib":          ("几个 Blender 探针共用的小工具", 60),
    "run":             ("一条命令跑完整条出库链路（编排层，不含判据）", 9),
    # 下界 = 实测生产扇入：编排层由 run.py 一处调用（b83fb6ee 下沉后只有 run.py 引用它）。
    # 原登记 2 是下沉当时的乐观值，实际扇入一直为 1 —— 登记值必须等于实测，否则闸永远红。
    "workflows/delivery/delivery": ("deliver 出库编排链（步骤执行/并联探针/范围重跑）", 1),
    "infrastructure/registry/run_runtime": ("run.py 公共执行/审计运行时（子进程/Blender/崩溃护栏）", 1),
    "infrastructure/registry/pipeline_spec": ("出库长链步骤的单一声明（run.py 顶层依赖，必登记）", 3),
    "registry":        ("盘上有什么脚本 / 台账登记了谁 的唯一派生视图", 10),
    "infrastructure/registry/blender_path": ("Blender 可执行文件的唯一发现逻辑", 15),
    "core/blender_path": ("Blender 可执行文件的唯一发现逻辑（core 归属；上游 addf2e23 下沉，旧路径 shim 转发）", 15),
    "infrastructure/ci/testkit": ("测试脚手架的唯一实现（扫判定函数 → 逐条跑 → 退出码）", 1),
    "toollint":        ("工具仓静态规则闸门", 5),
    "infrastructure/registry/limits": ("门限读取器：闸门代码写「越线了吗」，不写数字", 13),
    "infrastructure/registry/spec": ("判据口径的唯一出口（纯 stdlib，不开 Blender）", 13),
    "infrastructure/registry/status_scan": ("全树状态扫描（run.py status 的实现体）", 5),
    "core/status_scan": ("全树状态扫描（run.py status 的实现体；core 归属，旧路径 shim 转发）", 5),
    "tools/viewer/render_common": ("渲染口径单源（灰模 / EEVEE / 正交相机 / 像素读取）", 10),
    "tools/glb/glbchunk": ("GLB 容器的唯一解析实现（纯 stdlib）", 8),
    "rigcheck_tools":  ("run.py 编排工具的集中台账（纯数据）", 5),
    "cdp_harness":     ("CDP 无头 Edge 验证脚本的共用样板", 7),
    "tools/geometry/facing": ("判定角色正面轴与 rig 约定是否 canonical", 7),
    "measure_metrics": ("薄壳：实现在 core.metrics", 7),
    "core/slots": ("槽位名单一事实源（纯 stdlib、零依赖）", 8),
    "infrastructure/registry/slots": ("槽位名单兼容转发壳（run.py 顶层 import；实现已下沉 core/slots）", 1),
    "tools/geometry/obj_facing": ("无骨架白模 OBJ 的几何朝向判据", 6),
    # ── 环 1/2：run.py 一启动就 import 的（断供半径 1-2；扇入低，但坏了每条子命令全挂）──
    # 这批不是靠扇入抓出来的——从 run.py 的顶层 import 图 BFS 才看得见（904 件里只 17 件可达）。
    # 规则 36 第四判据自动断言「run.py 顶层 import 的仓内件必须都在本表」，新增即红。
    "paths":           ("资产/证据路径唯一解析层", 6),
    "paths_hash":      ("仓库路径语义与文件哈希（只依赖 stdlib）", 1),
    "proc_io":         ("进程 / 文件 IO 的最底层原语（零内部依赖）", 1),
    "infrastructure/ci/gate_cache": ("闸门判词缓存：工作树没动则判词不变", 1),
    "infrastructure/registry/code_index": ("代码级反查：符号在哪 / 谁引用了它", 1),
    "tools/asset/layout_scan": ("存放规范闸门的实现体", 1),
    "infrastructure/docs/stage_docs": ("阶段 → 该读文档表的唯一数据源", 1),
    "infrastructure/registry/ledger_appended": ("台账尾部追加区（新条目写这里；被 rigcheck_tools 顶层拉进启动闭包）", 1),
    # ── 2026-12-20：run.py 顶层改从 tools.viewer.shotlib 取 annotate_cells（原在 run_runtime）→ 启动闭包新增 4 件 ──
    "core/shotlib": ("Blender 侧出图公共底座：清单/像素指纹/截图标注", 8),
    "core/view_cam": ("视图/相机共享原语：按包围盒定视图轴、正交机位与正交相机创建", 8),
    "core/img_probe": ("出图判读的图像原语（纯 numpy，不 import bpy）", 1),
    "core/schema_constants": ("序列化对象的 schema 版本常量（唯一落位）", 2),
}
