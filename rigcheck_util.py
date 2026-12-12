# AI生成
"""rigcheck_util.py — 纯 Python 侧的共用小工具（不 import bpy，任何脚本都能用）。

为什么存在：`run.py` 与 `status_scan.py` 各有一份 `_pad()`，注释写着「反向 import 会成环，
故复制」。复制就是两处会漂移的口径——抽到这里，两边 import 同一份。
"""
from __future__ import annotations

import slots

import numpy as _np

import contextlib
import hashlib
import re
import os
import time
from functools import lru_cache
from pathlib import Path

# 仓库根（本文件在 _rigcheck/ 下；AGENTS：_rigcheck 是 clone 到本目录的独立仓库）
REPO_ROOT = Path(__file__).resolve().parent.parent


def repo_rel(p) -> str:
    """读数里的件路径：仓库内一律存 POSIX 相对路径，仓库外才保留绝对路径。

    AGENTS「路径只写仓库相对路径」（绝对路径换机即废；2026-12-02 实测 reports/ 读数里
    路径型引用 48.4% 含盘符）。**消费侧必须兼容老读数的绝对形式**——
    见 status_scan 的 seam source 归属解析；只改写侧会让旧读数当场失去归属。
    """
    if not p:
        return ""
    q = Path(str(p))
    # 相对输入按 CWD 解析（与旧写法 os.path.abspath 同语义）：探针多由 run.py 在
    # _rigcheck/ 或仓库根起 blender，按根拼会把 reports/ 这类相对路径接错地方。
    q = (q if q.is_absolute() else Path.cwd() / q).resolve()
    try:
        return q.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return q.as_posix()

def resolve(p):
    """读数里的件路径 → 绝对 Path（`repo_rel` 的读侧对偶）。

    相对写法先按 CWD、再按仓库根找第一个存在的（探针既可能由 run.py 在仓库根起，
    也可能在 `_rigcheck/` 下起）；历史读数的绝对写法原样返回。
    都不存在时返回仓库根拼的那条，让调用方自己判 `exists()` 并报「件丢失」，
    而不是在这里静默返回一个指向 CWD 的假路径。
    """
    if not p:
        return None
    q = Path(str(p))
    if q.is_absolute():
        return q
    for base in (Path.cwd(), REPO_ROOT):
        c = base / q
        if c.exists():
            return c
    return REPO_ROOT / q


def _path_candidates(p, root):
    """读数里的件路径 → 候选绝对路径：绝对原样；相对同时按仓根与 `rigcheck-dist` 展开。

    两条相对基准都真实存在：`asset.json` 的 `files.blend` 相对 `rigcheck-dist` 写，
    `bindgate --register` 的 `blend` 相对仓根写（run.py 的落账校验也是这两个候选）。
    只做路径归一化，不 `exists()`——缺件由调用方自己报。
    """
    q = Path(str(p))
    if q.is_absolute():
        return {q.resolve()}
    base = Path(root or REPO_ROOT)
    return {(base / q).resolve(), (base / "rigcheck-dist" / q).resolve()}


def same_asset_file(a, b, root=None):
    """两条路径写法不同（仓根相对 / rigcheck-dist 相对 / 绝对 / 带 `./`）但指向同一份文件。

    返回 True/False；任一侧为空 → None（无从比对，口径交给调用方）。
    **不要**直接比字符串：账里主件与学生证据大概率一个仓根相对、一个绝对，
    直接 `!=` 会把本来一致的账全判成陈旧（docs/1108 的 8 件历史资产就是这么被误伤的）。
    """
    if not a or not b:
        return None
    return bool(_path_candidates(a, root) & _path_candidates(b, root))


def is_reports_under(rel, sub=None):
    """读数相对路径是否落在工具仓 `reports/<sub>/` 下（`_rigcheck/reports/...` 也认）。

    为什么收紧：`--register` 只拒「仓外」，仓库内散落在 docs/、assets/ 下的 json
    照样会被收进账——路径合法但证据不在统一落点，下一轮没人知道去哪儿复核。
    """
    parts = Path(str(rel or "")).parts
    if parts[:1] == ("_rigcheck",):
        parts = parts[1:]
    if not parts or parts[0] != "reports":
        return False
    if sub is not None and (len(parts) < 3 or parts[1] != sub):
        return False
    return True


def reports_root(tool_root=None):
    """探针读数与渲染的权威落点根 = **工具仓**的 `_rigcheck/reports/`。

    六仓分治踩坑（2026-12-04）：`scan_asset` 曾把调用方传进来的**资产根**当工具根，
    拼出 `rigcheck-assets/_rigcheck/reports/uv/<资产>`，磁盘上 146 份 UV 读数全数成 0，
    viewer 的 UV / 贴图页据此静默置灰。资产根由 `scan_tree` 的资产组决定，可能是主仓根、
    rigcheck-assets 或 rigcheck-dist；而 reports 只住工具仓，跟资产根在哪个仓无关。

    `tool_root` 仅供测试注入临时工具仓；生产一律不传，取本文件解析出的 REPO_ROOT。
    所有 reports 路径都从本函数出发，别再写 `<任意根> / "_rigcheck" / "reports"`——
    这正是"单一事实源定义了却没被这条路径消费"的坑。
    """
    return Path(tool_root or REPO_ROOT) / "_rigcheck" / "reports"


def effective_tool_root(asset_root, tool_root=None):
    """本轮的工具仓根：显式给 > 单仓布局探测 > REPO_ROOT。

    六仓分治后资产根可能是 rigcheck-assets/ 或 rigcheck-dist/，而工具仓（reports/docs 所在）
    另在一处；但老调用与临时树仍是「资产根自己就是工具根」的单仓布局。若只在 scan_asset
    里写 if/else 判断，这张「哪个根管哪类文件」的地图又散了一份——放这里跟
    `reports_root` / `ledger_path` / `auto_bind_root` 并列，调用方不自己挑。
    """
    if tool_root is not None:
        return Path(tool_root)
    a = Path(asset_root)
    return a if (a / "_rigcheck" / "reports").is_dir() else REPO_ROOT


def ledger_path(d, bind_root=None):
    """账本 asset.json 的真实落点（2026-12-03 分层定稿：单一权威账本在成品区）。

    不变量仓（rigcheck-assets）按用户裁定不收状态文件——asset.json 是状态台账，
    权威版住成品区（rigcheck-dist）。扫资产树时资产根读不到账本就回落到
    bind_root/<资产名>/asset.json，与交付指针跨根解析（status_scan._resolve_ptr）同一套思路。

    回落只在 bind_root 给了且那边真有文件时发生；否则仍返回资产根那个（不存在=无账本
    分支，行为与旧版逐位一致，别让「没传 bind_root」的老调用突然读到别处的账）。
    放这里（不是 status_scan）：全仓 ~10 个纯 Python 工具都 import 本文件，别各自再挑一次。
    """
    d = Path(d)
    own = d / "asset.json"
    if own.exists() or bind_root is None:
        return own
    alt = Path(bind_root) / d.name / "asset.json"
    return alt if alt.exists() else own


TEXTURE_VERDICT_FILE = "S5贴图观感.json"
# 旧名（S3.5 时代的贴图观感表）。读侧双认，写侧只用新名；磁盘迁移见 2026-12-06 批次。
TEXTURE_VERDICT_LEGACY = ("S3.5检查.json",)


def texture_verdict_path(base):
    """资产根下的贴图观感表：新名优先，旧名回落；都没有返回 None。"""
    for n in (TEXTURE_VERDICT_FILE, *TEXTURE_VERDICT_LEGACY):
        p = Path(base) / n
        if p.is_file():
            return p
    return None


def auto_bind_root(root):
    """没显式给成品区根时按布局推断：环境变量 RIGCHECK_BINDING > 兄弟目录 rigcheck-dist。

    2026-12-03 成品区定稿后，`status rigcheck-assets` 不带参数也要能跨根认账本与交付件；
    只在推断目标真存在时返回，推断不出就 None（旧行为不变）。
    """
    env = os.environ.get("RIGCHECK_BINDING", "")
    if env and Path(env).is_dir():
        return Path(env).resolve()
    # 两种布局都认：root=rigcheck-assets 时 dist 是**兄弟**；root=主仓根时 dist 是**子目录**。
    for sib in (Path(root).parent / "rigcheck-dist", Path(root) / "rigcheck-dist"):
        if sib.is_dir():
            return sib
    return None


def default_asset_root() -> Path:
    """新角色/生成件的默认落点 = 资源区仓 rigcheck-assets（12-04 六仓口径）。

    此前 new_asset 与 run.py genintake 各有一份：前者 12-04 已改为探测资源区，
    后者还写死主仓 ROOT，导致「new-asset 建进资源区 → genintake 还得手动传 --root」。
    抽到 util 让两个入口共用单一实现，防第三处脚手架再漂（docs/740 六仓落点表）。

    嵌套 B（REPO_ROOT/rigcheck-assets）优先，平级 A（REPO_ROOT.parent/...）次之；
    两者都不在时仍指嵌套位，让调用方的落点自检报「不在 git 仓内」而非静默建歪。
    """
    # RIGCHECK_ASSET_ROOT：显式覆盖（12-05 加）。两处需要它：
    # ① 测试——子进程（new_asset / genintake）认的是这个函数，不认调用方的 cwd，
    #    没有覆盖就只能往真资源区建目录，端点的成功路径根本没法验；
    # ② 资产放在别的仓/别的盘时，此前只能给每条命令手传 --root，漏一条就建歪。
    _env = os.environ.get("RIGCHECK_ASSET_ROOT", "").strip()
    if _env:
        return Path(_env)
    for cand in (REPO_ROOT / "rigcheck-assets", REPO_ROOT.parent / "rigcheck-assets"):
        if cand.is_dir():
            return cand
    return REPO_ROOT / "rigcheck-assets"


def asset_dir_candidates(root):
    """从任意一个仓根出发，列出「可能住着资产目录」的根（2026-12-03 账本搬家）。

    账本权威在 dist、说明/不变量在 assets，主仓根下 `*/asset.json` 式扫描两头都够不着。
    返回 [root 本身] + 兄弟 rigcheck-assets + 兄弟 rigcheck-dist（真存在才算，按 resolve 去重），
    调用方拿它当「资产目录在哪些根下冒出来」的枚举域，逐个再走 ledger_path。
    """
    root = Path(root)
    out, seen = [], set()
    # 主仓根下两仓是**子目录**（rigcheck-assets/、rigcheck-dist/）；以仓根为 root 时
    # dist 是**兄弟**——auto_bind_root 管那种情形。三种形态都收，按 resolve 去重。
    for cand in [root, root / "rigcheck-assets", root / "rigcheck-dist", auto_bind_root(root)]:
        if cand is None or not Path(cand).is_dir():
            continue
        k = str(Path(cand).resolve())
        if k in seen:
            continue
        seen.add(k)
        out.append(Path(cand))
    return out

# 闸门口径唯一来源：AGENTS「四条闸门」＝ 身高 × 0.9%（边长绝对增量，mm）。
# 2026-11-29 锐评 R9-F6 实测前有三种写法（0.009 / 0.9/100 / 带 max(1.0)），口径唯一而实现三份。
GATE_HEIGHT_RATIO = 0.009

# UV 岛数闸门（AGENTS「贴图阶段入口」）：>200 → 不做岛选拆件、不做反投烘贴图。
# 此前阈值 200 散在 uv_peek / glb_uv_peek / intake_watch / e1_gate 四处。
UV_ISLAND_GATE = 200

# UV 密度分档（REV 2026-12-01b 起唯一来源；此前 500/2000 硬写在 glb_uv_peek 三处 print 里）。
# **锚点是屏幕像素需求，不是贴图分辨率**：角色在屏上占 H 像素高、身高 h 米 → 需要 ≈H/h px/m，
# 贴图给得比这少就肉眼可辨地糊。常见场景：VRChat/桌面半身特写 800px/1.5m≈533、
# 全身竖屏 1080px/1.7m≈635、Quest 缩略 512px/1.6m≈320。取 500 = 「多数实拍视角的下限」，
# 2000 = 4× 余量（特写与缩略图都不吃亏）。注意：这把尺子只在 REV 2026-12-01a（JPEG 尺寸修正）
# 之后才有意义——旧读数整体低 2.31~3.26×，同一阈值会把好件误判成会糊（docs/139 §四轮）。
UV_BLUR_PX_PER_M = 500
UV_AMPLE_PX_PER_M = 2000
# 过密档起点（岛分色图的「绿」、热区的第 4 档）。2026-12-01 从 glb_uv_peek 的 `* 5` 常量收上来：
# 前端不再手抄——本文件是单源，`toollint --write-viewer-contract` 把 UV_*/FLAG_SPEC 生成
# defect_viewer/js/readout_contract.js，configs.js 只 import 它。改这里后重跑该命令刷新生成件即可，
# doctor/toollint 的 uv-mirror 硬检「生成件是否过期 + configs.js 有无再抄一份」。
UV_OVER_PX_PER_M = UV_AMPLE_PX_PER_M * 5

# 面骨比定性档（run.py cmd_budget / rigfit / 变体页预算卡共用）。此前 500/2000/10000
# 在 _ratio_band 与前端 app.js renderVariantBudget 各硬写一份，无镜像闸；2026-12-01
# 刷新审计收成单源：本文件 → toollint --write-viewer-contract → readout_contract.js → 前端 import。
RATIO_BAND_SMOOTH = 500
RATIO_BAND_DOABLE = 2000
RATIO_BAND_HARD_SPLIT = 10000

# 身高带分档（Y-up，0=脚 1=头顶）。2026-12-01 职责审计收敛：此前 part_peek.band_label
# 与查看器 app.js bandSpan 各写一份阈值，UV 热区标签还按 k*20 等分排布——真实档宽是
# 20/25/25/15/16%，标签与档位错位。真源放这里，经生成件 → configs.js → app.js 单向下发。
# 注意上界 1.01 是「含头顶」的哨兵，不是归一化坐标上限。
BAND_EDGES = (0.0, 0.20, 0.45, 0.70, 0.85, 1.01)
BAND_NAMES = ("脚", "腿/臀", "胸/腰", "颈/肩", "头/顶")

# 「会糊」必须带面积：莲 113 个低密度岛若合计只占表面 1%，与裙摆整片糊不是一回事。
# 大岛判据 = 该岛世界面积 ≥ 全网格表面积的 0.5%（1.5m 角色上约 ≥10cm²，肉眼可看清单块）。
UV_MAJOR_ISLAND_AREA_PCT = 0.5
# p90/p10 极差 >3× → 同一张图上「局部糊 + 局部过密」并存，反投/投影都不可用（139 §一轮实测口径）。
UV_SPREAD_X_WARN = 3.0
# 材质数分档：每材质一张 baseColor ≈ 一个 draw call。单图集才是引擎友好形态。
UV_DRAWCALL_WARN = 20
UV_DRAWCALL_BAD = 50

# 可疑件判据类别（161/162）：part_peek 的 suspect 串 → 类别码 / 处置动作。
# 单源在这里；`toollint --write-viewer-contract` 生成 readout_contract.js，configs.js 只 import 它并按
# code 合并显示色（FLAG_STYLE 在 configs.js，判据值不在）。改这里后重跑该命令，别在前端再抄一份表。
# 码值沿用 161：0 健康 / 1 薄壳 / 2 负体积 / 3 碎 / 4 开壳 / 5 非流形 / 6 未识别。
# **主类别 = 最需处置项，不是「第一个 token」**：part_peek 会把多个 flag 拼成一个串
# （如「负体积 碎97%」），取首项会让 3D 分色（蓝=负体积）与表格处置（回生成端补面）判成两类。
# 2026-12-01 存量 41 份 parts.json / 2381 件实测分叉 363 件（15.2%），全来自这个口径差。
# 6 = 非空但一条都不命中：必须显式可见，别静默算健康——新类别字符串会当场变成深绿「健康」，
# 那是最坏的假阴性（看着全过，实际没识别）。tokens 用「包含」匹配，容忍前后缀与百分数。
FLAG_SPEC = (
    {"code": 3, "name": "碎裂", "tokens": ("碎", "破口", "破面"), "action": "回生成端补面", "rank": 0},
    {"code": 4, "name": "开壳", "tokens": ("开壳", "开口", "破洞"), "action": "回生成端补面", "rank": 0},
    {"code": 2, "name": "负体积", "tokens": ("负体积", "负法线", "反法线"), "action": "本地翻法线", "rank": 1},
    {"code": 5, "name": "非流形", "tokens": ("非流形", "nonmanifold", "non-manifold", "n-manifold"),
     "action": "本地修边", "rank": 2},
    {"code": 1, "name": "薄壳", "tokens": ("薄壳", "sheet"), "action": "正常薄壳", "rank": 3},
)
FLAG_CODE_HEALTHY = 0
FLAG_CODE_UNKNOWN = 6


# ── S3 白模体检判据（2026-12-02 收口，瓶颈分析 P2）────────────────────────
# 此前这些阈值逐字散写在 part_peek / obj_peek / rigfit 三处：同一判据改一处漏两处，
# 且「suspect 文案」成为事实契约（FLAG_SPEC 按子串反推类别码）。数值一律与旧内联版
# 逐字相同——本轮只收口不改判据；改任何一条 = 判据变更，须带 docs 证据并 TOOL_REV+1。
WELD_TOL_DIGITS = 4            # 0.1mm 网格量化：round(coord, 4)（米制下即 0.1mm）
S3_ZERO_VOL_EPS = 1e-8         # 旧口径「对原点的签名体积≈0」；只留给历史读数对照，判据已换
SHEET_THICK_EPS = 1e-4         # 无厚度片阈值：顶点最小主轴展布 < 0.1mm（与原点/朝向/绕向无关）
S3_HOLE_RATIO = 0.5            # multi 件破口占比红线（docs/712：只有 multi 才走此判据）
S3_NM_RATIO = 0.02             # 逐件非流形边/顶点占比红线（docs/119 按比例判的校准产物）
S3_SPLIT_VERTS = 30            # 碎/开壳分界：≥30 顶点叫「碎」，以下叫「开壳」（part_peek）
# 分级阈值（part_peek.severity_of 单一实现；2026-12-09 从 v1/v4 八份读数校准）
S3_SEV_NM_EDGES = 5            # WARN：单件非流形边绝对条数（比例法对小件畸形惩罚，改绝对数）
S3_SEV_NM_VERTS = 3            # WARN：同时要求至少 3 个蝴蝶结顶点，避免 1 条脏边定罪
S3_SEV_FLIP = 8            # WARN：单件翻转边（绕向不连续）条数
S3_SEV_NEGVOL_SMALL = 1e-3  # 闭合件 |体积|<1e-3 判 WARN（极小件多为镜像翻面，翻法线可修）
S3_SEV_STRUCT_NM = 20      # WARN 细分 STRUCTURAL：非流形边 ≥20 且 nm_verts ≥10（高密度，绑骨会炸）
S3_SEV_STRUCT_NMV = 10
S3_COMPONENT_GATE = 100        # 未焊连通块红线（rigfit ③；docs/400 存量 929–1,073 块）
S3_WELDED_OK_GATE = 100        # 焊后仍 >100 块 = 焊救不动，回生成端降件数（rigfit ③）


def weld_key(x: float, y: float, z: float) -> tuple[int, int, int]:
    """焊接量化键（唯一实现）。改 WELD_TOL_DIGITS 只改这里，别在调用方各写 round()。"""
    return (round(x, WELD_TOL_DIGITS), round(y, WELD_TOL_DIGITS), round(z, WELD_TOL_DIGITS))


def uf_find(parent: list, a: int) -> int:
    """委托 `core.topo.uf_find`（并查集唯一实现在那边）。"""
    from core.topo import uf_find as f
    return f(parent, a)


def uf_union(parent: list, a: int, b: int) -> None:
    """委托 `core.topo.uf_union`。"""
    from core.topo import uf_union as f
    f(parent, a, b)


def components_from_faces(faces, capacity: int):
    """面共享顶点 → 连通块分组。并查集表按 capacity 开（调用方传 nv+1，覆盖 remap 值域与
    未被面引用的孤立顶点）。返回 (parent, {root: 顶点集合})；调用方用 uf_find(parent, v) 取根。"""
    parent = list(range(capacity))
    for idx in faces:
        for v in idx:
            uf_union(parent, idx[0], v)
    groups: dict[int, set] = {}
    for idx in faces:
        for v in idx:
            groups.setdefault(uf_find(parent, v), set()).add(v)
    return parent, groups


def flag_of(suspect: str) -> int:
    """suspect 串 → 类别码（0 空 / 6 未识别）。按 FLAG_SPEC 顺序取首个命中 = 处置优先级最高者。"""
    s = (suspect or "").strip().lower()
    if not s:
        return FLAG_CODE_HEALTHY
    for spec in FLAG_SPEC:
        if any(t in s for t in spec["tokens"]):
            return spec["code"]
    return FLAG_CODE_UNKNOWN


# 入场预算分档（AGENTS「入场预算」）。原在 run.py，rigfit 反向 `from run import` 取用 →
# run.py↔rigfit 软循环（R15-F4）。下沉到此（纯 Python、无 bpy），run 与 rigfit 都从这取。
# 三角面口径来自 VRChat 官方分档与手游二次元行业口径；骨数是工程取值（自定，非外标）。
# 判据版本：改 BUDGET_TIERS 或 RATIO_BAND_* 必须 +1（docs/738 方案 A：读数随判据版本冻结）。
BUDGET_REV = 2
BUDGET_TIERS = {
    "quest":     {"tri": 7500,  "bones": 75},
    "vrchat-pc": {"tri": 32000, "bones": 75},
    "mobile":    {"tri": 35000, "bones": 90},
    "pc":        {"tri": 80000, "bones": 150},
    # 道具档（2026-11-28 加，口径来源 docs/013「性能四维」）：道具不含形变，只卡面数。
    # 实战链：混元 AI 拓扑最小 5,000 面 → 几何抽象成硬边 + 按法线方向减面 → 1,300 面，
    # 目标 ≤1,500。bones=0 表示不查骨数（道具通常无骨）。
    "prop":      {"tri": 1500,  "bones": 0},
}

# 绑定意图面数三档（2026-12-06）。目的：防呆——超量件在进门与 S3 出口就说清「哪条路关了、哪条还开着」，
# 不许只报「超档回生成端控面」把人往错路上推（静态高模本来就不该走生成端控面）。
#   ≤ tier 预算        OK
#   ≤ BIND_WARN_TRI    WARN  引擎压力 + 热权重开始不稳（拆件后逐件仍要看）
#   ≤ BIND_BLOCK_TRI   WARN  可绑但代价高，建议先出静态版验收
#   > BIND_BLOCK_TRI   BLOCKED（仅绑定路线）  静态高模路线仍开放，bind=na
BIND_WARN_TRI = 300_000
BIND_BLOCK_TRI = 1_000_000


def face_pressure(tri: int, intent: str = "bind", tier: str = "pc"):
    """面数压力三分支。返回 (level, detail, action)。

    intent="static"：静态高模，不进绑定链路（bind=na），不判绑定死线。
    intent="bind"：要绑的件，超过 BIND_BLOCK_TRI 直接关绑定路线并给出仍开放的那条路。
    阈值改动必须同步 BUDGET_REV（本文件头规矩）。
    """
    lim = BUDGET_TIERS[tier]["tri"]
    if intent == "static":
        if tri > BIND_BLOCK_TRI:
            return ("OK", f"静态高模 三角 {tri:,}",
                    "不进绑定链路（bind=na）；渲染/引擎压力按渲染预算另行核算")
        return ("OK", "", "")
    if tri > BIND_BLOCK_TRI:
        return ("BLOCKED",
                f"三角 {tri:,} > 绑定上限 {BIND_BLOCK_TRI:,}",
                "绑定路线关闭：热权重与拆件都不可行。静态高模路线仍开放（bind=na，只入库/预览/渲染）；"
                "要绑则回生成端控面（--face-count）")
    if tri > BIND_WARN_TRI:
        return ("WARN",
                f"三角 {tri:,}（可绑上限 {BIND_BLOCK_TRI:,}，{tier} 交付预算 {lim:,}）",
                "可绑但代价高：拆件后每件仍可能超档、形变探针会大面积超线；建议先出静态版验收再定是否绑")
    if tri > lim:
        return ("WARN",
                f"三角 {tri:,}（{tier} 档 {lim:,}）",
                "引擎压力上升：拆件后逐件核算，热权重开始不稳；先确认这件要不要绑")
    return ("OK", "", "")

# 骨数合规下限（AGENTS「入场预算」：≥60 且含手指链）。与 tier 的**目标骨数**是两回事——
# pc 档目标 150，未达只报 BONES_LOW（提示该网格该补骨），不等于不合格；60 以下才是合规红线。
# 2026-12-01 收口：此前 60 散在 run.py 提示文案、rigfit 预测档与 viewer 前端三处手抄。
BONES_MIN = 60

# 迁移快照夹（2026-11-30，docs/148）：docs/148 存储改造把旧布局整树搬来备份、按 v3 命名迁回根后，
# 物理保留在盘上当快照，**整夹退出版本控制**（.gitignore 已排除，3.7 GB 模型也不该进 git）。
# 快照不是交付件、不参与 STALE_FREEZE 判定（判据只认 绑定成品/ 指针），对它做全量哈希 /
# 全树扫描 / 重复文档比对全是纯浪费（实测备份夹占 backup_manifest 的 350/718 行、doctor ~9s）。
# 全名带全角逗号，三处 SKIP 名单（backup_manifest / toollint / docdup）都引用本常量，
# 防「资产区结构设计」这种长中文名多处手写漂移（R19-F6 单一事实源同款规矩）。
SNAPSHOT_BACKUP_DIR = "资产工作台改造第二环，重构资产区结构设计，模型备份"


def _ratio_band(ratio: float) -> str:
    """面骨比的定性档（run.py budget / rigfit 共用同一口径）。"""
    if ratio <= RATIO_BAND_SMOOTH:
        return "顺"
    if ratio <= RATIO_BAND_DOABLE:
        return "可做"
    if ratio <= RATIO_BAND_HARD_SPLIT:
        return "硬分段必现"
    return "绑不动"


def variant_readout_stem(md_dir: str, rel: str, duplicate: bool = False,
                         inner_duplicate: bool = False) -> str:
    """变体读数文件名 stem（docs/714 多服饰 / docs/715 B4 同源子目录重名）。

    存量契约是 `<件名>_parts.json`；只在**重名**时加前缀，存量文件名不变：
    - 跨生成源重名（两套服饰都有 `xx-v1.glb`）：`<源目录 slug>__<件名>`（docs/714）；
    - 同一生成源内不同子目录重名（如 `v1/x.obj` 与 `v2/x.obj`）：把相对路径一起写进
      stem，即 `<源目录 slug>__<子目录>__<件名>`（仅源内重名时 `<子目录>__<件名>`），
      否则两版读数仍会互相覆盖（docs/715 B4）。
    """
    rel_norm = str(rel).replace("\\", "/").strip("/")
    stem = os.path.splitext(os.path.basename(rel_norm))[0]
    if not duplicate and not inner_duplicate:
        return stem
    if inner_duplicate:
        stem = os.path.splitext(rel_norm)[0].replace("/", "__")
    if not duplicate:
        return stem
    slug = str(md_dir).replace("\\", "/").strip("/").replace("/", "__")
    return f"{slug}__{stem}"


PAIR_NAME_BUDGET = 200      # Δ 文件名单段预算（字节）；ext4 NAME_MAX=255，留后缀与余量


def _cut_bytes(s: str, max_bytes: int, from_end: bool = False) -> str:
    """按 UTF-8 字节截断，不切坏多字节字符（文件名预算是字节，不是字数）。"""
    raw = s.encode("utf-8")
    if len(raw) <= max_bytes:
        return s
    raw = raw[-max_bytes:] if from_end else raw[:max_bytes]
    while raw:
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            raw = raw[1:] if from_end else raw[:-1]
    return ""


def pair_readout_name(sa: str, sb: str, budget: int = PAIR_NAME_BUDGET) -> str:
    """Δ 读数文件名 `_diff_<A>__<B>.json`，超预算时首尾保留 + sha1 短哈希（docs/1097）。

    为什么：两套服装/两版变体的 stem 各自带「资产__服装__生成源__子目录」前缀，拼成一对
    后单段可到 290+ 字节，ext4 NAME_MAX=255 → 该文件在 Linux 上根本落不了盘，`git pull`
    直接 ENAMETOOLONG（2026-12-07 小春甜品店服实测 273/289 字节两个）。
    截断只发生在拼对之后：单件读数（parts/uv）的 stem 不动，存量长名一处也不改；
    两条 stem 同前缀时头部会被截成一样，所以尾部保留 + 全串哈希保唯一、保可读。
    """
    name = f"_diff_{sa}__{sb}.json"
    if len(name.encode("utf-8")) <= budget:
        return name

    import hashlib

    def _short(s: str) -> str:
        h = hashlib.sha1(s.encode("utf-8")).hexdigest()[:8]
        return f"{_cut_bytes(s, 24)}~{_cut_bytes(s, 40, from_end=True)}~{h}"

    return f"_diff_{_short(sa)}__{_short(sb)}.json"


def duplicate_variant_scope(rec: dict) -> tuple[set[str], dict[str, set[str]]]:
    """返回 `(跨源重名 stem 集合, {源目录: 源内子目录重名 stem 集合})`。

    跨源重名走 docs/714 的源前缀；源内子目录重名（docs/715 B4）只有 `inner` 能看见——
    全局计数会把同一源里的 `v1/x.obj`/`v2/x.obj` 也算成重名，但仅加源前缀仍会让两者撞名。

    R38-F61：重名按 `(stem, 扩展名)` 计数，不再只按 stem。同一变体的 `v1.obj` 与 `v1.glb`
    原被互判成重名 → 两件写进**同一个** `<stem>_parts.json`，先写的被后扫的覆盖（实测
    `_iter_source_variants` 把 objs+glbs 混流，同一 stem 落同一路径）。obj 与 glb 是
    同一变体的两种格式、各读各的，不算重名；只有「同名同扩展名」（真正的两版变体）才加前缀。
    """
    counts: dict[tuple[str, str], int] = {}
    per_dir: dict[str, dict[tuple[str, str], int]] = {}
    for md in rec.get("model_dirs") or []:
        d = str(md.get("dir") or "")
        per = per_dir.setdefault(d, {})
        for n in (md.get("objs") or []) + (md.get("glbs") or []):
            n = str(n).replace("\\", "/")
            stem = os.path.splitext(os.path.basename(n))[0]
            ext = os.path.splitext(n)[1].lower()
            counts[(stem, ext)] = counts.get((stem, ext), 0) + 1
            per[(stem, ext)] = per.get((stem, ext), 0) + 1
    cross = {s for (s, _e), n in counts.items() if n > 1}
    inner = {d: {s for (s, _e), n in per.items() if n > 1}
             for d, per in per_dir.items() if any(n > 1 for n in per.values())}
    return cross, inner


def duplicate_variant_stems(rec: dict) -> set[str]:
    """返回该资产 `model_dirs` 中跨源重名的件 stem 集合（多服饰同名生成件的判据）。"""
    return duplicate_variant_scope(rec)[0]


def implicit_main_outfit(refs: dict, asset_dir: str = "") -> str:
    """多服饰：顶层 character_art 指向的「主服装」目录名（docs/716）。

    顶层 refs.character_art 是主服装指针（docs/138 §五），但主服装常常**不登记**在
    refs.outfits 里（芳乃：校服在顶层，outfits 只有私服）。UI 若只按 outfits 出 tab/过滤，
    主服装目录里的图在推测层只是 `outfit=None`，会漏进旁套 tab（串素材事故）。
    这里从顶层路径首段取主服装名；只有首段是资产下的真实目录、且不是参考图槽位名时才认，
    否则返回 ""（单服装存量/顶层直接指参考图的形状）。
    """
    rel = (refs or {}).get("character_art") or ""
    parts = str(rel).replace("\\", "/").strip("/").split("/")
    if len(parts) < 2:
        return ""
    name = parts[0]
    if name in slots.REF_MARKERS + slots.DELIVER:
        return ""
    if asset_dir and not os.path.isdir(os.path.join(asset_dir, name)):
        return ""
    return name


def sha256_of(path, full: bool = False, short: int | None = None, chunk_size: int = 1 << 20) -> str | None:
    """文件 sha256（分块读，防大文件爆内存）。失败返回 None（调用方自行降级）。

    收敛此前三份：run._sha16（截 16 位）、status_scan._sha256（全 hex）、
    backup_manifest（读全文件版——大 .glb/.blend 会整块进内存，统一改分块）。
    full=False 与 full=True 数值一致，只有内存曲线差别；short=N 截断 hexdigest。
    """
    import hashlib

    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            if full:
                h.update(f.read())
            else:
                for chunk in iter(lambda: f.read(chunk_size), b""):
                    h.update(chunk)
        d = h.hexdigest()
        return d[:short] if short else d
    except OSError:
        return None


# ── 判据版本指纹（docs/738 方案 A / R39-F1）────────────────────────────────
# 为什么不用 import 读常量：判据文件里有一批要 import bpy 的（probe_deform / anim_probe），
# status_scan / toollint 都不开 Blender，import 即炸 ⇒ 用 AST 读源码里的字面量。
#
# 为什么要 rev：同一份字节在「判据改了」之后会拿到 PASS 与 FAIL 两个结论，而冻结读数
# 里没有规则版本 ⇒ 谁也查不出（实测：鞍马小春同一 sha，asset.json 记 PASS，今日 gate 记 FAIL）。
# 修法不是新造 hash 机制，是把各判据文件**已经有的** rev 常量抄进冻结副本。
RULE_SOURCES = {
    "bind_gate": ("bind_gate.py", "GATE_REV"),
    "split_gate": ("split_gate.py", "SPLIT_GATE_REV"),
    "glb_gate": ("glb_gate.py", "GLB_GATE_REV"),
    "rig_families": ("rig_families.py", "RIG_FAMILIES_REV"),
    "probe_deform": ("probe_deform.py", "PROBE_DEFORM_REV"),
    "anim_probe": ("anim_probe.py", "ANIM_PROBE_REV"),
    "glb_probe": ("glb_probe.py", "GLB_PROBE_REV"),
    # S3 白模总判定（S4 入口证据）：R41-F2 前 s3gate 的 verdict 只进 stdout/--json，
    # 固化侧没人消费——S4 开绑没有机器证据「S3 已过」。
    "s3gate": ("s3gate.py", "S3GATE_REV"),
    # CLI 机读出口（R41-F2）：budget/rigfit 的 --json 也是共享判词，
    # 阈值一改旧 JSON 的结论同样会悄悄过期，故一并登记版本。
    "budget": ("rigcheck_util.py", "BUDGET_REV"),
    "rigfit": ("rigfit.py", "RIGFIT_REV"),
}


def tools_dir():
    """工具仓自身目录（判据文件都在这儿；不要用 REPO_ROOT——那是主仓根）。"""
    return Path(__file__).resolve().parent


def read_const(path, name):
    """读模块级常量字面量（**不 import**）。找不到 / 不是字面量 / 语法错 ⇒ None。

    用 AST 而不是正则：正则会被注释里和字符串里的同名文本骗到。
    """
    import ast

    try:
        src = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for tgt in node.targets:
            if isinstance(tgt, ast.Name) and tgt.id == name:
                try:
                    return ast.literal_eval(node.value)
                except (ValueError, TypeError, SyntaxError, MemoryError):
                    return None
    return None


@lru_cache(maxsize=None)
def _read_const_by_stat(path_str, name, mtime_ns, size):
    """按 (路径, mtime, size) 缓存 AST 读值：判据文件被改，键就变，缓存自动失效。"""
    return read_const(path_str, name)


def rule_rev(key):
    """当前判据版本号；读不到返回 None（调用方降级成 UNKNOWN，不当成「一致」）。

    缓存键带 mtime+size：`task --all` 一件问两次，AST 解析 5ms/次要省；但测试里
    「改判据文件 → 再断言」必须能看到新值，不能靠调用方记得 `cache_clear()`。
    stat 一次是微秒级，省的是解析。
    """
    src = RULE_SOURCES.get(key)
    if not src:
        return None
    p = tools_dir() / src[0]
    try:
        st = p.stat()
    except OSError:
        return read_const(p, src[1])
    return _read_const_by_stat(str(p), src[1], st.st_mtime_ns, st.st_size)


def ensure_utf8_stdio() -> None:
    """把 stdout/stderr 切到 UTF-8（errors="replace"），防「GBK 控制台 + 管道重定向」下崩溃。

    2026-11-30 分发测试实测：`python -I glb_uv_peek.py x.glb | tail` 在默认 GBK 编码下抛
    `UnicodeEncodeError: 'gbk' codec can't encode character '\\u2713'`——脚本 print 的 ✓/✅/→
    等字符不在 GBK 字符集里。本机因为设了 PYTHONUTF8=1/PYTHONIOENCODING=utf-8 才没暴露，
    换台没设的机器 / 被 `-I` 隔离 / CI 重定向日志时就会栽。公开分发前必须自己兜底，别依赖环境变量。

    - 真实控制台：Windows 走 WriteConsoleW，encoding 无关，reconfigure 多为空操作；
    - 重定向/管道：切成 UTF-8，下游拿到的也是合法 UTF-8；
    - 已是 UTF-8 或流不支持（已分离 / StringIO）：空操作。幂等，可重复调用。
    """
    import sys
    for name in ("stdout", "stderr"):
        s = getattr(sys, name, None)
        rc = getattr(s, "reconfigure", None)
        if rc is None:
            continue
        try:
            rc(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001  某些流不可重配，忽略即可
            pass


def pad(s: str, width: int) -> str:
    """按显示宽度补空格：中文算 2 列，否则表格会歪。"""
    w = sum(2 if ord(c) > 127 else 1 for c in s)
    return s + " " * max(0, width - w)


def gate_mm(height_m: float, floor_mm: float = 1.0, ratio: float | None = None) -> float:
    """形变闸门（mm）：身高 × 0.9%（可用 ratio 覆盖，如探针的 --height-pct），不低于 floor_mm。

    与 defect_export / anim_defect_export / seam_slip 原写法数值等价；
    改口径只改 GATE_HEIGHT_RATIO 这一处。
    """
    r = GATE_HEIGHT_RATIO if ratio is None else float(ratio)
    return max(float(floor_mm), float(height_m) * 1000.0 * r)


def deform_verdict(max_mm, p99_mm, gate_mm, max_mult: float = 2.0):
    """形变判词（候选口径 B）：尾部过线或最坏边超 gate 的 max_mult 倍才算红。

    为什么不是「任一超线」（现口径）：读数里 98% 的边是好的，判词由 1~2% 的尾巴决定，
    结果理想权重也会红——纯数学正控（1.6m 两骨圆柱、平滑权重）在 20mm 边长、45° 下
    仍有 46/15424 条超 gate（gate=14.4mm），而同样姿态 p99 只有 12.0mm。
    为什么不是只看 p99：刚体权重（明显坏绑）的 p99=0，只有接缝那一圈撕到 113mm，
    p99 会把最该抓的「局部撕裂」整个放过去。

    两条一起看：p99 管「大面积均匀拉伸」，max 管「局部尖峰」。理想 20mm 正控 max=17.3
    < 2×14.4 通过；刚体 113mm 判红；实库按此口径从 47~80% 姿态红降到 12~65%，
    且每条红都能归因到「尖峰」或「尾部」而不是混成一个数。

    → (verdict, reason)  verdict ∈ {"PASS","FAIL"}，reason ∈ {None,"p99","spike","p99+spike"}。
    """
    g = float(gate_mm)
    reasons = []
    if p99_mm is not None and float(p99_mm) > g:
        reasons.append("p99")
    if max_mm is not None and float(max_mm) > g * float(max_mult):
        reasons.append("spike")
    return ("FAIL" if reasons else "PASS"), ("+".join(reasons) or None)


def probe_failed_poses(probe):
    """探针读数 → 「坏姿态数」，读侧唯一实现。

    新报告带 `deform_verdict.failed_poses`（p99>gate 或 max>2×gate），优先用它；
    存量报告没有这段，回落到旧的 `failed_poses`（任一条边超 gate 即算坏）。
    回落是有意的：老读数没有 p99 全量可重算，不能凭空按新口径重判。
    """
    if not probe:
        return 0
    dv = probe.get("deform_verdict")
    if isinstance(dv, dict) and dv.get("failed_poses") is not None:
        return int(dv["failed_poses"])
    # asset.json 落盘的是扁平列（manifest 从探针的 deform_verdict 摊平写入）
    if probe.get("verdict_failed_poses") is not None:
        return int(probe["verdict_failed_poses"])
    return int(probe.get("failed_poses") or 0)


def probe_caliber(probe):
    """读数用的哪套口径：新报告自述，老报告按 any_edge 认。"""
    dv = (probe or {}).get("deform_verdict")
    if isinstance(dv, dict) and dv.get("caliber"):
        return str(dv["caliber"])
    if (probe or {}).get("verdict_caliber"):
        return str(probe["verdict_caliber"])
    return "any_edge"


STRAIN_FLOOR_MM = 5.0


def strain_stats(delta_mm, rest_mm):
    """边长应变（|ΔL|/max(L, 5mm)）的 (max, p99)，返回浮点二元组。

    为什么要有：毫米口径随网格密度漂——同一套理想权重，40mm 边长能"超线"30mm，
    5mm 边长只动 4.7mm。应变在均匀缩放下不变（实测理想权重 max 0.76~0.93 / 各密度），
    是判「权重质量」的干净量；毫米保留给「可见缝隙」（绝对量），两者分工。
    5mm 下限：更短的边（睫毛/饰片）应变是噪声，不参与。
    """
    import numpy as np
    d = np.abs(np.asarray(delta_mm, dtype=np.float64))
    r = np.maximum(np.asarray(rest_mm, dtype=np.float64), STRAIN_FLOOR_MM)
    if d.size == 0:
        return 0.0, 0.0
    s = d / r
    return float(s.max()), float(np.quantile(s, 0.99))


def weighted_quantile(values, weights, q):
    """面积加权分位数：weights 为样本覆盖的面积（任意非负权等同处理）。

    为什么要加权：按边计数时 54,050 条边等权，蕾丝/发丝这类碎拓扑天然贡献更多边，
    p99 会被它们带偏；改成"每条边代表多少面积"后，p99 回答的是"多大比例的表面被拉过头"。
    空样本返回 0.0（与本文件 strain_stats 口径一致，不抛）。
    """
    import numpy as np
    v = np.asarray(values, dtype=np.float64).ravel()
    w = np.asarray(weights, dtype=np.float64).ravel()
    if v.size == 0 or v.shape != w.shape:
        return 0.0
    keep = w > 0
    v, w = v[keep], w[keep]
    if v.size == 0:
        return 0.0
    order = np.argsort(v, kind="stable")
    v, w = v[order], w[order]
    cw = np.cumsum(w)
    cw /= cw[-1]
    i = int(np.searchsorted(cw, q))
    return float(v[min(i, v.size - 1)])


def keep_posed_positions(poses_out, limit, build):
    """给「最坏前 limit 条」挂变形位置快照，其余剥掉；返回实际挂上的条数（R38-F52）。

    build(rec) → 该帧的 (nv,3) 坐标 list，拿不到就返回 None（**宁可不挂，也不挂空壳**：
    半张快照会让 viewer 画错顶点序，比置灰更坏）。poses_out 必须已按 max_mm 降序排好。
    """
    n = 0
    for rec in poses_out[:max(0, limit)]:
        pp = build(rec)
        if pp is not None:
            rec["posed_positions"] = pp
            n += 1
    for rec in poses_out[max(0, limit):]:
        rec.pop("posed_positions", None)   # 形态快照只留最坏前 N 帧（体积控制）
    return n


REV_NAMED_KEYS = ("tool_rev", "defect_rev", "s3gate_rev")
SRC_SHA_PREFIXES = ("src_sha", "glb_sha256")


def judge_readout_fingerprint(d):
    """读数最小指纹判定：返回 `(code, detail)`，`code` 为 `ok` 时才算过（R38-F8）。

    契约（`docs/720`）：`src_sha*`（源件指纹）+ `*rev*`（**判据版本**）双键。病根是
    「判据升级前落盘的旧读数永不重算」——可这个契约只有在 rev **说得清是谁算的**时才有用。

    原实现把裸 `rev` 当 `tool_rev` 的同义词（`"rev" in d` 即放行），于是两种病都进来了：
    ① **假绿**：随手写个 `rev: 7` 就算「有判据版本」，值是什么从不追问；
    ② **无从追责**：`reports/uv/` 里 46 份读数靠裸 `rev` 过闸，值至少三种语义
    （`"2026-12-01b"` = `glb_uv_peek.REV`、整数 1/2 = 各一次性脚本自己的 rev），
    没有一处能答「这份读数是哪版判据算的」。

    现在的判据：裸 `rev` 必须**成对**出现才能归属——`tool`（自报生产者脚本名，一次性
    脚本的通行写法）或 `glb_sha256`（`glb_uv_peek` 的源指纹键，它及后继都写这个键名）。
    只有 `src_sha` + 裸 `rev` 的读数判 `rev_unattributed`：要它补具名 `tool_rev`，不再
    拿一个无主的数字换绿。具名键（`tool_rev`/`defect_rev`/`s3gate_rev`）本身即归属，照旧放行。
    """
    if not isinstance(d, dict):
        return "no_dict", ""
    if any(k in d for k in REV_NAMED_KEYS):
        has_src = any(k.startswith(SRC_SHA_PREFIXES) for k in d)
        return ("ok" if has_src else "no_sha"), ""
    if "rev" not in d:
        return "no_rev", ""
    has_src = any(k.startswith(SRC_SHA_PREFIXES) for k in d)
    if not has_src:
        return "no_sha", ""
    if "tool" in d:
        return "ok", str(d.get("tool"))[:60]
    if "glb_sha256" in d:
        return "ok", "glb_uv_peek"
    return "rev_unattributed", repr(d.get("rev"))[:40]


def edge_delta_mm(ln, rest):
    """边长**绝对**增量（mm）——拉伸与压缩都算正，形变/动作探针的唯一口径（R38-F15）。

    病根：`frame_worst` / `anim_probe` / `worst_edges` / `anim_defect_export` 各自抄了一遍
    `(ln - rest) * 1000`，带符号 ⇒ 压缩型撕裂（边被压短）delta<0，永不超过 gate：
    裙摆夹腿、发丝压缩、手指握拳这类**以压缩为主**的形变整类漏报（实测 rest=100mm→85mm，
    gate 8.91mm：`probe_deform` 报 over=1/max=15.00，四支报 over=0/max=-15.00）。
    AGENTS 主指标写的是「边长绝对增量(mm)」，`probe_deform` / `defect_export` 也是 `np.abs`。
    数值口径收在这一条：以后改口径只改这里，别再让四支各漂一次。

    numpy 延迟 import：本模块被 `run.py` 等纯 python 侧 import，不能因为缺 numpy 就打不开
    （探针侧本来就跑在 Blender 的 numpy 里）。
    """
    import numpy as np
    return np.abs(np.asarray(ln, dtype=np.float64) - np.asarray(rest, dtype=np.float64)) * 1000.0


def refused_empty_deform(mode: str, n_selected: int, n_poses: int) -> bool:
    """形变模式「选定姿态却全部 skip」= 拒出件（R26 假干净守卫；R40 补回归）。

    典型：拿旧骨架 probe 喂新骨架指针 GLB → 零姿态读数写出的 `seam_worst_mm`
    「在场但恒 0」，前端会把它读成「全量真值·干净」。判据单源在这里，
    defect_export 只负责打印原因并回 2——**别在调用点重写这个合取式**。
    """
    return mode == "deform" and int(n_selected) > 0 and int(n_poses) == 0


def parse_kv_argv(argv=None) -> dict:
    """解析 Blender 侧命令行：`blender -b x.blend --python x.py -- k v k v --flag`。

    返回 dict，纯开关记 "1"。下一个 token 以 `--` 开头才算开关，
    所以 `--deg -45` 里的 `-45` 仍当值（原 13 行变体按单个 `-` 判断，会把负数吃掉）。
    2026-11-29 锐评 R9-F2：此前 _rigcheck 有 18 处手写实现、3 个变体，收敛到这里。
    """
    import sys

    a = list(sys.argv if argv is None else argv)
    args = a[a.index("--") + 1:] if "--" in a else []
    kv = {}
    i = 0
    while i < len(args):
        tok = args[i]
        if not tok.startswith("-"):
            i += 1
            continue
        key = tok.lstrip("-")
        if i + 1 < len(args) and not args[i + 1].startswith("--"):
            kv[key] = args[i + 1]
            i += 2
        else:
            kv[key] = "1"
            i += 1
    return kv


def argv_after_ddash(argv=None) -> list:
    """`blender -b ... --python x.py --` 之后的原始参数（喂 argparse 的那半截）。

    要 key/value dict 就用 parse_kv_argv——两者是同一段切分的两种消费方式。
    2026-12-01：此前 8 份脚本各抄一行同样的切分。
    """
    import sys

    a = list(sys.argv if argv is None else argv)
    return a[a.index("--") + 1:] if "--" in a else []


_UNSET = object()


def read_json(path, default=_UNSET):
    """读数读回唯一写法（2026-12-12）：显式 UTF-8 + 上下文管理器，取代 `json.load(open(p))`。

    `json.load(open(p))` 两个毛病：①文件句柄靠 GC 回收，CPython 之外不保证；②open 用 locale
    默认编码，换台机器（非 UTF-8 locale）读中文读数就炸。坏 JSON 照旧抛 JSONDecodeError——
    半截读数应该炸，不该静默返回 default（要容错就显式传 default）。
    """
    import json
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        if default is _UNSET:
            raise
        return default


def cliop(argv, name, default=None, eq=True):
    """`--name=v` / `name=v` / `--name v` 取值（2026-12-12 收编）。

    起因：15 个 skirt/cloth 脚本的 `arg(name, default)` 一律 `return _cliop(argv, ...)`，
    而 `_cliop` **全仓无定义**——只要走到 `arg()` 就 NameError（Blender 专跑，pytest 看不见）。
    这里补一个唯一实现：先找 `--name=v` / `name=v`（eq=True），再找 `--name v`；都没有给 default。
    返回值：命中返回字符串，未命中原样返回 default（调用方自己 float()/split()）。
    """
    if argv is None:
        return default
    keys = (f"--{name}", name) if not str(name).startswith("-") else (name,)
    if eq:
        for tok in argv:
            for k in keys:
                if tok.startswith(k + "="):
                    return tok.split("=", 1)[1]
    for i, tok in enumerate(argv[:-1]):
        if tok in keys:
            nxt = argv[i + 1]
            if not nxt.startswith("--"):
                return nxt
    return default


def write_json(path, obj, atomic: bool = True, indent: int = 0) -> str:
    """读数落盘唯一写法：UTF-8 + 紧凑分隔符（docs/183：读数体积直接进工具仓 pack）。

    默认先写 `.tmp` 再 `os.replace`——viewer 的并发读侧不会读到半截 json（R13-F1 惯例）。
    2026-12-11：补 flush + fsync(文件) + 目录 fsync（尽力），并把「原子 ≠ 持久」写进 docstring
    ——此前只保证「读者看不到半截」，掉电后内容是否落盘没人管（census §十七）。
    `indent>0` 出人读版（9 份脚本原来各写一遍 `json.dumps(..., indent=1)` + mkdir + print）。
    """
    import json
    import os
    import uuid

    p = os.fspath(path)
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)

    def _dump(target):
        with open(target, "w", encoding="utf-8") as f:
            if indent:
                json.dump(obj, f, ensure_ascii=False, indent=indent)
            else:
                json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass

    if not atomic:
        _dump(p)
    else:
        # R38-F1：临时名必须唯一——固定 ".tmp" 让并发写同一路径的两方抢同一个临时文件
        # （Windows PermissionError；4 线程 × 150 次实测 397 次失败）。viewer_serve 是
        # ThreadingHTTPServer ⇒ 光带 pid 不够，必须带 uuid 才达到线程级唯一。
        tmp = f"{p}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}"
        try:
            _dump(tmp)
            os.replace(tmp, p)
            _fsync_dir(d)
        finally:
            if os.path.exists(tmp):      # _dump/替换失败都不留半截临时件
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
    return p


# ── 跨进程锁 / 原子文本写（R43-F3：共享状态件「读-改-写」防多会话丢更新）────────────
def _lock_acquire(fh) -> bool:
    """对已打开的锁文件 fh 加**非阻塞**排他锁；成功 True，被别人占用 False。"""
    fh.seek(0)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _lock_release(fh) -> None:
    fh.seek(0)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


@contextlib.contextmanager
def file_lock(target, timeout: float = 10.0, poll: float = 0.05):
    """跨进程排他锁（建议锁，旁路文件 `<target>.lock`）。

    用途：共享状态件的「读-改-写」事务（锐评 ledger、asset.json），防 AGENTS 明确警告的
    「同工作区多会话并行」互相丢更新（最后写者覆盖）。**只保护走本锁的写者**——绕过它直接
    write_text 的代码不在保护内，所以共享件写路径要「本锁 + 原子写」一起用。
    Windows 用 msvcrt.locking（按字节区间加锁，故锁文件先写满 1 字节），POSIX 用 fcntl.flock。
    拿不到锁按 poll 重试，超 timeout 秒抛 TimeoutError（不无限挂）。
    """
    target = os.fspath(target)
    lock_path = target + ".lock"
    d = os.path.dirname(lock_path)
    if d:
        os.makedirs(d, exist_ok=True)
    fh = open(lock_path, "a+b")
    try:
        if os.name == "nt":
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:           # 锁区域需有 1 字节可锁
                fh.write(b"\0"); fh.flush()
        deadline = time.monotonic() + timeout
        while not _lock_acquire(fh):
            if time.monotonic() >= deadline:
                raise TimeoutError(f"拿不到文件锁：{lock_path}（{timeout}s 超时）")
            time.sleep(poll)
        try:
            yield fh
        finally:
            _lock_release(fh)
    finally:
        fh.close()


def _fsync_dir(path_dir: str) -> None:
    """尽力把「目录项变更」刷下去（POSIX 才有；Windows 无此概念，直接跳过）。

    `os.replace` 保证的是**命名原子性**（读者要么看到旧件、要么看到新件），
    不保证内容已经落盘。掉电后是否还在，取决于「文件 fsync + 目录 fsync」两步。
    """
    if not path_dir or os.name != "posix":
        return
    try:
        fd = os.open(path_dir, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write_text(path, text: str, newline: str | None = None) -> str:
    """原子写文本：唯一临时名 → flush+fsync → os.replace（并发读侧永远读不到半截件）。

    newline 传 None 用默认翻译；传 "" 则不做行尾翻译（manifest 的 CRLF 保真靠这个）。
    与 write_json 同款「唯一临时名 + replace」纪律（R38-F1 并发写同一路径抢临时文件）。

    边界（2026-12-11 census §十七 校准）：这里给的是**命名原子性**，
      ① 并发读者看不到半截件 —— 有；
      ② 进程被杀后不留半截目标件 —— 有（临时件在 finally 里清）；
      ③ **掉电后仍在新内容** —— 靠 flush + fsync(文件) 争取，目录项再 fsync 一次尽力而为
         （`_fsync_dir`，Windows 无此概念）。② 与 ③ 不是一回事，别把「原子写」当「持久化」。
    """
    import uuid
    p = os.fspath(path)
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = f"{p}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}"
    try:
        with open(tmp, "w", encoding="utf-8", newline=newline) as f:
            f.write(text)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, p)
        _fsync_dir(d)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return p


def load_obj_faces(path, with_meta=False):
    """读 OBJ 的 v/f 两类行，返回 (nv, (xs, ys, zs), faces)；顶点 1-based。

    with_meta=True 时多返回 (nvt, nvn, mtllib)，来自同一遍文本扫描；供 mesh_topology
    建拓扑时顺手取 vt/vn/mtllib，避免为三个计数再开一次文件（2026-12-06）。

    焊 0.1mm 映射（round4 量化 + qmap/remap）也在这里：weld_remap[i] = i 或更小的代表序号。
    R16-F6：obj_peek.peek 与 part_peek.load_obj 两份逐字实现（含焊接映射）收敛到此；
    uv_peek 不走这里——它读 vt 坐标本体与 v/vt 双索引，字段不同不算同一段逻辑。
    """
    nv = 0
    nvt = nvn = 0
    mtllib = None
    xs, ys, zs = [], [], []
    faces = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                nv += 1
                p = line.split()
                xs.append(float(p[1]))
                ys.append(float(p[2]))
                zs.append(float(p[3]))
            elif line.startswith("f "):
                # R38-F45：OBJ 负索引是「相对当前顶点数」的引用（-1 = 最后写入的 v），
                # 原样透传会得到 ≤0 的下标 → 下游按 v-1 取坐标直接 IndexError 或读错件。
                # 出现即归一成 1-based 正索引（nv 即当前已读顶点数）。
                idx = []
                for t in line.split()[1:]:
                    v = int(t.split("/")[0])
                    idx.append(v if v > 0 else nv + v + 1)
                faces.append(idx)
            elif with_meta:
                if line.startswith("vt "):
                    nvt += 1
                elif line.startswith("vn "):
                    nvn += 1
                elif line.startswith("mtllib"):
                    mtllib = line.split(None, 1)[1].strip() if " " in line else ""
    qmap, remap = {}, {}
    for i, (x, y, z) in enumerate(zip(xs, ys, zs), 1):
        key = weld_key(x, y, z)
        if key in qmap:
            remap[i] = qmap[key]
        else:
            qmap[key] = i
            remap[i] = i
    if with_meta:
        return nv, (xs, ys, zs), faces, remap, len(qmap), (nvt, nvn, mtllib)
    return nv, (xs, ys, zs), faces, remap, len(qmap)


def load_obj_vt(path):
    """读 OBJ 的 v / vt / f 三类行，返回 (verts, vts, faces)。

    verts=[(x,y,z)...]（0-based 列表，按出现顺序）；vts=[(u,v)...]；
    faces=[(vi, ti)]，vi/ti 均为 **1-based 正索引**（负索引在读该行时按当前元素数归一，见
    R38-F45；事后再归一已拿不到当时的 nv/nvt），ti 缺 vt 的位置为 None。

    为什么单独一个、不复用 load_obj_faces：这里需要 vt 坐标本体与 v/vt 双索引，和
    load_obj_faces 的「v/f + 焊接映射」是不同契约（uv_peek 同理不走 load_obj_faces）。
    R43-F6：uv_area_budget.parse_obj 与 face_crop.parse 两份逐字实现收敛到此。
    """
    verts, vts, faces = [], [], []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("vt "):
                p = line.split()
                vts.append((float(p[1]), float(p[2])))
            elif line.startswith("f "):
                vi, ti = [], []
                nv_now, nvt_now = len(verts), len(vts)
                for tok in line.split()[1:]:
                    parts = tok.split("/")
                    v = int(parts[0])
                    vi.append(v if v > 0 else nv_now + v + 1)
                    if len(parts) > 1 and parts[1]:
                        t = int(parts[1])
                        ti.append(t if t > 0 else nvt_now + t + 1)
                    else:
                        ti.append(None)
                faces.append((vi, ti))
    return verts, vts, faces


def components(nv: int, edges):
    """顶点连通块 id（并查集）。返回 (ids: int32 数组, 块数)。

    碎块诊断用：生成 OBJ 未焊时这个数就是 obj_peek 的连通块数。
    2026-11-29 锐评 R9-F3：defect_export 与 anim_defect_export 曾逐字复制 22 行，收敛到这里。
    """
    import numpy as np

    parent = list(range(nv))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e0, e1 in edges:
        ra, rb = find(int(e0)), find(int(e1))
        if ra != rb:
            parent[ra] = rb
    ids = {}
    out = np.empty(nv, dtype=np.int32)
    for i in range(nv):
        r = find(i)
        if r not in ids:
            ids[r] = len(ids)
        out[i] = ids[r]
    return out, len(ids)


def to_gltf(w):
    """Blender Z-up 世界坐标 → glTF 口径：(x, y, z) → (x, z, -y)。

    读数与 viewer 都按 Y-up 存，凡写进 defect JSON 的位置数组一律走这里（别手抄一遍置换）。
    """
    return w[:, [0, 2, 1]] * [1.0, 1.0, -1.0]


def stitch(rest, tris=None):
    """逐件静息快照 → 全局索引空间（顶点/边/三角拼接 + Z-up→Y-up）。

    `rest` = `{name: (co Nx3, edges Mx2)}`（riglib.sample_world 的输出）。
    返回 names/voff/eoff/nv/ne/pos/edges/owner/height；给了 `tris` 就再带拼接好的全局三角。
    坐标一律转成 glTF 口径：引擎和 defect_viewer 读的都是 Y-up。
    2026-12-01：defect_export 与 anim_defect_export 此前各写一遍同款 20 行。
    """
    import numpy as np

    names = list(rest.keys())
    voff, eoff = {}, {}
    nv = ne = 0
    for n in names:
        w, ev = rest[n]
        voff[n] = nv
        nv += len(w)
        eoff[n] = ne
        ne += len(ev)
    owner = np.empty(nv, dtype=np.int64)
    pos = np.empty((nv, 3))
    edges_g = np.empty((ne, 2), dtype=np.int64)
    lo = np.array([1e9] * 3)
    hi = np.array([-1e9] * 3)
    for k, n in enumerate(names):
        w, ev = rest[n]
        owner[voff[n]:voff[n] + len(w)] = k
        pos[voff[n]:voff[n] + len(w)] = to_gltf(w)
        edges_g[eoff[n]:eoff[n] + len(ev)] = ev + voff[n]
        lo = np.minimum(lo, w.min(axis=0))
        hi = np.maximum(hi, w.max(axis=0))
    out = {
        "names": names, "voff": voff, "eoff": eoff, "nv": nv, "ne": ne,
        "pos": pos, "edges": edges_g, "owner": owner,
        "height": float(hi[2] - lo[2]),   # Blender 场景 Z 向上，身高取 Z 跨度
    }
    if tris is not None:
        g = [t + voff[n] for n, t in ((n, tris.get(n)) for n in names) if t is not None]
        out["tris"] = np.concatenate(g) if g else np.empty((0, 3), dtype=np.int64)
    return out

def weld_remap(xs, ys, zs):
    """焊接模拟的量化重映射：0.1mm 网格量化坐标 → {1-based 顶点号: 合并后代表顶点号}。

    R17-F5（R16-F6 的正确收敛物）：obj_peek 与 part_peek 的 qmap/remap 段逐字重复；
    `components()` 是边列表并查集，与「按量化键合并重复坐标」不是一件事，别混用。
    两消费方拿到 remap 后各自重建面拓扑（消费形态不同，不强并）。
    量化键单源 weld_key（2026-12-02 P2 收口，round(x,4) 不再逐处硬写）。
    """
    qmap, remap = {}, {}
    for i, (x, y, z) in enumerate(zip(xs, ys, zs), 1):
        key = weld_key(x, y, z)
        if key in qmap:
            remap[i] = qmap[key]
        else:
            qmap[key] = i
            remap[i] = i
    return remap


def emit_json(obj, path=None, echo=True):
    """检查脚本的标准出口：stdout 一份给人看，给了 `--json` 再落一份给机器读。

    为什么要统一（docs/760 §四 第三步）：这批检查脚本此前只往 stdout 打 JSON，
    人点得开、机器读不了——想拿它当证据，要么 parse 终端输出，要么手抄。
    落盘之后 reports/ 里就有一份可以被账本/回归直接引用的读数。
    """
    import json as _json
    text = _json.dumps(obj, ensure_ascii=False, indent=2)
    if echo:
        print(text)
    if path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
    return obj

# ── 绑定阶段单源（docs/817）─────────────────────────────────────────────────
# 为什么要有：阶段名此前在 SKILL.md、docs/792、rig_task.py 各写一份，改一处其余不跟，
# 几轮之后同一阶段出现三四种说法（12-06 实测：11 个文件各写一段）。
# 这里是**唯一**的阶段定义；展示、任务卡、校验都从这里取，不再各自手抄。
# 每个阶段的 `cmds` 只放「本阶段归它管」的命令；别的阶段的命令要进来，必须在 entry 里
# 写清「借谁的证据」，不许把归属挪过来。
BIND_STAGES = (
    {
        "id": "S1", "name": "S1 素材",
        "entry": "生成侧的素材阶段：有生成件或立绘，还没进绑定线",
        "cmds": ["where", "genintake", "intake"],
        "verdict": "有无 asset.json",
        "exit": "生成侧接手（S0–S6）",
    },
    {
        "id": "U1", "name": "U1 绑定前检查",
        "entry": "已有 asset.json，准备进绑定",
        "cmds": ["s3gate", "rigfit", "splitgate", "texprobe"],
        "verdict": "s3gate PASS/PASS_WITH_LIMITS；splitgate SPLIT_PASS；texprobe OK",
        "exit": "s3gate BLOCKED → 回生成端；SPLIT_FAIL_REGEN（拆不开/破洞/粘连/缺面）→ 回生成端重出、别硬拆；其余 FAIL → 按 docs/1003 重拆；贴图 MISSING → 先补贴图",
    },
    {
        "id": "U2a", "name": "U2 绑骨",
        "entry": "U1 通过（含 checks.s3gate 已登记）",
        "cmds": ["skelbuild", "cover", "solid", "limbprobe"],
        "verdict": "隔离后 n>0、cover 达标、solid 包住",
        "exit": "骨偏 → 重排骨；真缺件 → 回生成端（不借件）",
    },
    {
        "id": "U2b", "name": "U2 绑权",
        "entry": "U2 绑骨完成",
        "cmds": ["weights", "normals", "controls", "bindgate"],
        "verdict": "LEAK 低、法线朝外；bind_gate OK（最大件≤40%、覆盖≥99%、探针骨都动、动作烟测已跑且 G6 p99.9 不超 ACCEPT_STRETCH_*、G8 真实 clip 无 DEAD、hair 类穿透 ≤3 对）",
        "exit": "串权 → 查拆件（回 U1）再刷权重；gate FAIL → 先修前提，别调权重",
    },
    {
        "id": "U3/U4", "name": "U3/U4 动作",
        "entry": "U2 绑权通过，且动作烟测已跑、证据指纹与当前 blend 一致（checks.bindgate.motion_smoke.ran + blend_sha）",
        "cmds": ["walkgen", "playback", "limits"],
        "verdict": "膝/肘在限位内、落盘误差达标",
        "exit": "骨长改过就必须重做落地",
    },
    {
        "id": "S6", "name": "S6 交付",
        "entry": "U3/U4 通过",
        "cmds": ["deliver", "shots", "views", "status"],
        "verdict": "glb_gate PASS + 图能看（docs/791）；对照表每格带读数（docs/1003 §十六之十七之五）",
        "exit": "图不过 → 回 U2 绑权 / U3-U4 动作",
    },
)

def motion_smoke_ok(checks, root=None, primary=None):
    """U2 动作烟测是否已跑、没判 FAIL，且**跑的就是现在这份 blend**（同件比对）。

    证据唯一来源：`checks.bindgate`（bind_gate `--json` 落账，`run.py bindgate
    --register <asset.json>` 写入）。判词顺序：ran → G6/G8 → **整闸 verdict** →
    **GATE_REV** → 件指纹。后两条是 2026-12-08 补的：只看 `motion_smoke` 两项等于把
    「U2b 绑权通过」偷换成「动作两项没红」（芳乃账上 verdict=FAIL、g6/g8=OK）；
    判据升版后旧 PASS 也会顺着 `rev` 缺口混进新闸（docs/738）。

    指纹：`--register` 落账时同写 `blend`（相对仓路径）与 `blend_sha`（bytes sha256 前
    12 位）。这里按**证据自己记的那条路径**复算，不猜「第一份 blend」（一件资产可能 9 份
    blend，docs/1109 §二）。不一致 = 重刷过权重 / 重存过工程，旧 `ran` 不得给 U3 准入。
    旧登记没写 `blend`/`blend_sha` 的，按陈旧处理——证不出对应哪一版，就不放行。

    口径边界：bytes 指纹最保守，同一工程仅重存也会换 sha（Blender 写会话 UUID，
    docs/1099 实测）——代价是多跑一次烟测；宁可重跑，不可拿旧读数放行。

    `root`：证据里相对路径的解析根（生产传仓根 REPO_ROOT）。不传时按 CWD/仓根兜底。
    `primary`：`files.blend`（账主件）。传了就先比对「证据记的件 == 账主件」——
    重绑输出到**新文件**时旧件字节不变、sha 依旧相等，只查 sha 拦不住。任一侧为空
    （老账没写 files.blend）→ 跳过这条，保持原有口径，别把无证据的老账一锅端。
    """
    b = (checks or {}).get("bindgate") or {}
    m = b.get("motion_smoke") or {}
    if not m.get("ran"):
        return False, "动作烟测未跑"
    bad = [k for k in ("g6", "g8") if str(m.get(k, "")).upper().startswith("FAIL")]
    if bad:
        return False, "动作烟测 FAIL " + "/".join(bad)
    # 整闸判词：U3 的前提是「U2b 绑权通过」，不是「动作两项没红」。G1/G2/G3/G7 任一 FAIL
    # 时 smoke 仍可能全绿（芳乃账上就是这样：verdict=FAIL、g6/g8=OK），只查动作会放行。
    verdict = b.get("verdict")
    if verdict and str(verdict).upper().startswith("FAIL"):
        raw = b.get("failed")
        if isinstance(raw, (list, tuple)):
            codes = [str(x) for x in raw if x]
        else:
            # 老账没有 failed；万一有人手写成字符串 "G6"，也不能按字符拆成 "G/6"
            codes = [str(raw)] if raw else []
        return False, ("绑权门禁 FAIL%s（非动作项未过，U3 放行前提是 U2b 整闸 OK）"
                       % (("（未过项 %s）" % "/".join(codes)) if codes else ""))
    # 判据版本：GATE_REV 升过（2→3→4）而旧证据照用 = 拿旧尺子的 PASS 过新闸（docs/738）
    cur_rev = rule_rev("bind_gate")
    if cur_rev is not None:
        rev = b.get("rev")
        if rev is None:
            return False, "烟测证据没记 GATE_REV（旧登记），证不出按哪版判据跑的"
        try:
            if int(rev) < int(cur_rev):
                return False, ("烟测证据是 GATE_REV %s 的旧口径（当前 %s），须重跑 bindgate"
                               % (rev, cur_rev))
        except (TypeError, ValueError):
            return False, "烟测证据的 GATE_REV 不可读（%r）" % (rev,)
    rel, sha = b.get("blend"), b.get("blend_sha")
    if not rel:
        return False, "烟测证据未记 blend 路径（旧登记），无法证明对应当前件"
    if not sha:
        return False, "烟测证据未记 blend 指纹（旧登记），重刷权重后无从比对"
    if primary and same_asset_file(rel, primary, root) is False:
        # 重绑到新件时旧文件字节没变、sha 仍相等，只查 sha 会漏（docs/1108 §二）
        return False, ("烟测证据记的是 %s，账主件是 %s（归一化后仍不是同一份），"
                       "换件/重绑后旧 ran 不得放行" % (rel, primary))
    p = Path(str(rel))
    if not p.is_absolute():
        p = (Path(root) / p) if root else resolve(rel)
    if not p.exists():
        return False, "烟测证据指向的 blend 已不在原路径（%s）" % rel
    cur = sha256_of(p, short=12)
    if cur != str(sha):
        return False, ("烟测证据指纹 %s 与当前 blend %s 不一致（重刷/重存过工程），"
                       "须重跑 bindgate --register" % (str(sha)[:12], cur))
    return True, "G6 %s / G8 %s / clip %s / sha %s" % (
        m.get("g6"), m.get("g8"), m.get("clip", 0), cur)


BIND_STAGE_NAMES = tuple(s["name"] for s in BIND_STAGES)


import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.geom import seg_dist as seg_dist  # noqa: E402,F401  （唯一实现在 core/geom.py；此处保留旧导入面）


_SIDE_RE = r"[._](L|R)(?:[._]|$)"


def side_of(name: str, default=None):
    """名字里的左右（**唯一实现在 core/side.py**，此处只保留旧导入面）。

    语义：`[._]L[._]` / `[._]R[._]` 命中中段或结尾；不认 `LeftArm` 这类英文单词。
    认不出返回 `default`（绑定侧默认传 "L"，因为资产本身常非解剖对称）。
    """
    from core.side import side_of_name
    return side_of_name(name, default)


def side_or_x(name: str, x_mean: float, l_sign: int = -1) -> str:
    """先认名字，认不出才用重心 x 符号（`part_split` 的绑前口径；中线件 x≈0 → R）。

    `l_sign` 说明该骨架的 `.L` 在 +x（+1）还是 −x（−1）。**不能写死**：MMD/PMX 与
    Rigify 来源的骨架两边都见过，凌波实测 `DEF-upper_arm.L` 头 x=+0.090，而旧口径
    按 `x<0 → L` 兜底，把 42 件 `arm_L_*` 判到了右侧（件名 L、主导骨 `DEF-forearm.R`）。
    默认 −1 保持历史行为，只有调用方显式传入才改变。
    """
    s = side_of(name)
    if s:
        return s
    if x_mean == 0:
        return "R"
    return "L" if (x_mean * (1 if l_sign >= 0 else -1)) > 0 else "R"


def lr_sign_from_rig(arm) -> int:
    """从骨架自身判定 `.L` 在 +x(+1) 还是 −x(−1)；找不到带侧骨就回 −1（历史默认）。"""
    import bpy  # noqa: F401  （只为了与同模块其他 blender 辅助保持一致）

    for b in arm.data.bones:
        n = side_of(b.name)
        if n != "L":
            continue
        x = float(b.head_local.x)
        if abs(x) > 0.01:
            return 1 if x > 0 else -1
    return -1


IK_P99_GATE = 1.20
IK_MAX_GATE = 2.00


def dual_worst(left: dict, right: dict, p99_gate: float = IK_P99_GATE,
               max_gate: float = IK_MAX_GATE, ratio_tol: float = 0.10,
               close_mm: float = 2.0, sym_tol: float = 0.05) -> dict:
    """两侧 IK 读数 → 双侧口径结论（台账 `P0 链弯台账` L/M/N 列的唯一实现）。

    **为什么有它**：`ik_accept.py` 逐侧各量一遍，但汇总台账原来只抄了 `res["L"]`，
    右腿更差的读数没进表——实测 25 件里 11 件右腿越线，其中 5 件在台账里还是「合格」。
    根因不是探针，是汇总侧没有「双侧取最差」这一步，所以把它收成一处纯函数。

    口径是台账 A17 的四条（两侧都要测，取更差那侧判）：
      跟手度 |ratio-1| <= 0.10；局部拉伸 p99 <= 1.20、max <= 2.00
      （1.2~2.0 要单列，>2 基本是 STRETCH_TO 没关）；闭合 <= 2mm；对称 |ratio_L-ratio_R| <= 0.05。
    worst 侧按 `(max, p99)` 逐项比，取更差那侧的整组值（不跨侧拼值——
    拼出来的数在图上找不到对应那一条边，人说不出话）。两侧完全打平时取 L。

    任一侧缺 `stretch_p99`（无脚部顶点）→ `NA`，不当 0 也不当通过。
    返回里 `reasons` 列出每一条越线项（含具体侧与数值），判词要能一句话说出为什么红。
    """
    ls, rs = (left or {}).get("stretch_p99"), (right or {}).get("stretch_p99")
    if ls is None or rs is None:
        return {"verdict": "NA", "worst_side": None, "worst_p99": None, "worst_max": None,
                "reasons": ["无脚部顶点，两侧都无读数"]}
    lk = (float(left.get("stretch_max") or 0), float(ls))
    rk = (float(right.get("stretch_max") or 0), float(rs))
    win, side = (lk, "L") if lk > rk else (rk, "R")
    reasons = []
    for tag, d in (("L", left), ("R", right)):
        r, cl = d.get("ratio"), d.get("closure_mm")
        if r is not None and abs(float(r) - 1) > ratio_tol:
            reasons.append(f"跟手度 {tag}={float(r):.3f}（|Δ|>{ratio_tol:.2f}）")
        if cl is not None and float(cl) > close_mm:
            reasons.append(f"闭合 {tag}={float(cl):.2f}mm>{close_mm}mm")
    for tag, mx, p in (("L", lk[0], lk[1]), ("R", rk[0], rk[1])):
        if p > p99_gate:
            reasons.append(f"p99 {tag}={p:.3f}>{p99_gate}")
        if mx > max_gate:
            reasons.append(f"max {tag}={mx:.3f}>{max_gate}（STRETCH_TO 未关）")
    lr, rr = left.get("ratio"), right.get("ratio")
    if lr is not None and rr is not None and abs(float(lr) - float(rr)) > sym_tol:
        reasons.append(f"左右不对称 |{float(lr):.3f}-{float(rr):.3f}|>{sym_tol:.2f}")
    return {"verdict": "FAIL" if reasons else "PASS", "worst_side": side,
            "worst_p99": round(win[1], 3), "worst_max": round(win[0], 3),
            "reasons": reasons}


def stretch_stats(l0, l1, min_edge_mm: float = 4.0, rel: float = 0.15) -> dict:
    """边长比读数的唯一算法层：短边排除 + p99/max 同集合 + 绝对毫米兜底。

    **为什么不是直接 quantile**（`edge_metrics.py` 已写过的同一件事）：比例会骗人——
    袖口 4mm 的边拉 2mm 就是 50%，1mm 的边拉 6mm 是 700%。实测 `matsuri_tripo_animated`
    L 侧 p99 1.175 / max 7.328（6.24 倍），极值全来自 1–3mm 的短边。

    **为什么 p99 与 max 必须同集合**：有人只过滤 p99、max 仍用全量，两列不同分布，
    「p99 干净但 max 爆」会变成永久性噪声；判词说不清红在哪。

    **为什么阈值不是写死 4mm**：这批资产身高 1.0m 与 1.6m 混着，4mm 在后者只相当于 2.5mm。
    取 `max(4mm, rel×中位边长)`，让阈值随尺度走（`bone_inside` 的 length×0.05 同为相对式）。

    **被排除的短边要报数**：`edges_lt_thr` 与 `abs_max_lt_thr`——只给「排除了」而不给
    「排除掉的最大绝对增量」，就看不出被刷掉的是噪声还是真撕裂（真撕裂要去看绝对毫米）。

    全短边（keep 为空）时回退全量并置 `fell_back`，不静默 NaN。
    """
    l0 = _np.asarray(l0, dtype=float)
    l1 = _np.asarray(l1, dtype=float)
    if l0.size == 0:
        return {"stretch_p99": float("nan"), "stretch_max": float("nan"),
                "short_edge_mm": 0.0, "edges_ge_thr": 0, "edges_lt_thr": 0,
                "abs_max_lt_thr": 0.0, "abs_p99_mm": float("nan"),
                "abs_max_mm": float("nan"), "fell_back": True}
    thr = max(min_edge_mm / 1000.0, rel * float(_np.median(l0)))
    keep = l0 >= thr
    fell_back = not bool(keep.any())
    if fell_back:
        keep = _np.ones_like(l0, dtype=bool)
    ratio = l1 / _np.maximum(l0, 1e-9)
    dmm = (l1 - l0) * 1000.0
    drop = ~keep
    return {
        "stretch_p99": float(_np.quantile(ratio[keep], 0.99)),
        "stretch_max": float(ratio[keep].max()),
        "short_edge_mm": round(thr * 1000, 2),
        "edges_ge_thr": int(keep.sum()),
        "edges_lt_thr": 0 if fell_back else int(drop.sum()),
        "abs_max_lt_thr": 0.0 if (fell_back or not drop.any()) else float(dmm[drop].max()),
        "abs_p99_mm": float(_np.quantile(dmm[keep], 0.99)),
        "abs_max_mm": float(dmm.max()),
        "fell_back": fell_back,
    }


# ── 「按名字选件」的静默空集护栏（2026-12-10 三十六轮） ──────────────────────
class EmptyMatch(SystemExit):
    """按前缀/名字筛件，筛出 0 个 → 直接失败，不许"报告照写已生效"。"""


def require_hits(what: str, hits, where: str = "", *, allow_empty: bool = False) -> list:
    """把「筛到的对象」包成带断言的列表。

    为什么要：同一类 bug 在凌波身上犯了三次，每次都不报错、报告照写「已生效」——
      1. `torso_only.py` 用 `pfx="Gisou"` 去匹配已经改名的 `cloth_top_Gis_01` → for 循环
         跑了 0 次，主衣 1,369 顶点一直随臂走，上一轮却写"主衣已限躯干"。
      2. `island_skin.py` 半径 R=0.05 让腕环两片岛取不到皮肤代理 → 权重被清空，
         `袖子↔Metal` 375mm，脚本只打印了"changed=15"。
      3. `part_split` 的 zone 规则改名前同理（历史）。
    三个都是"选择器与数据对不上"，而不是算法错。凡按名字选东西，必须显式断言命中数。
    """
    got = list(hits)
    if not got and not allow_empty:
        raise EmptyMatch("EMPTY-MATCH %s%s：筛到 0 个对象/顶点，后续循环会静默跑空"
                         % (what, (" @ " + where) if where else ""))
    return got

TWIST_RE = re.compile(r"(twist\d*|ねじり|捩)(り)?(骨|ぼね)?([._](l|r))?([._]\d+)?$", re.I)


def is_twist_bone(name: str) -> bool:
    """扭骨（Twist/ねじり/捩）：职责是绕自身轴扭转，由自动扭骨约束驱动。

    **不许当权重改派的目标**：扭骨只该沿轴转，任何把顶点挂上去的做法在摆 X/Z 时必然撕
    （2026-12-11 实测：头发改派到 NeckTwist01 后 over_long 3695 → 3991、发件 0 → 1564；
    只给 Head 则归零）。
    """
    return bool(TWIST_RE.search(name or ""))


def filter_targets(names, allow_twist=False):
    """→ (可用目标, 被剔除的扭骨)。`allow_twist` 只给「就是要挂到扭骨」的实验用。"""
    if allow_twist:
        return list(names), []
    kept = [n for n in names if not is_twist_bone(n)]
    dropped = [n for n in names if is_twist_bone(n)]
    return kept, dropped

def basename(name: str) -> str:
    """去掉骨名前缀与多段后缀，得到"家族名"（`DEF-shin.L.001` → `shin`）。

    与 `side_of` 配套使用：`side_of` 判左右，`basename` 判部位。两者的判据都只认**名字**，
    不碰坐标——名字说右就以名字为准（见 docs §二十.130 的口径）。
    """
    n = name or ""
    for pre in ("DEF-", "ORG-", "MCH-", "VIS-", "WGT-"):
        if n.startswith(pre):
            n = n[len(pre):]
            break
    p = n.split(".")
    if len(p) >= 3 and p[-1].isdigit():
        return p[0]
    if len(p) >= 3 and p[-1] in ("L", "R") and p[-2].isdigit():
        return ".".join(p[:-2])
    return p[0]


LOCAL = {
    "foot": ("shin", "foot", "toe", "calf", "足", "足首", "足先EX", "つま先", "かかと"),
    "hand": ("hand", "palm", "forearm", "手首", "手捩", "掌", "人指", "中指",
             "薬指", "小指", "親指", "f_index", "f_middle", "f_ring", "f_pinky",
             "thumb", "index", "middle", "ring", "pinky"),
}


def is_local(name: str, side, region: str) -> bool:
    """这个骨名是否属于 `region`（foot/hand）且与 `side` 同侧。

    跨侧权重（右脚骨吃到左腿权重）在绑定检查里是最常见的一类脏，判据只有名字。
    """
    s = side_of(name)
    if s is not None and s != side:
        return False
    b = basename(name)
    for f in LOCAL[region]:
        if b == f or b.startswith(f + "."):
            return True
        # MMD 的指/扭转骨是「家族名 + 数字」没有点：人指１ / 親指０ / 手捩3。
        # 只认纯数字尾巴，避免「足先EX」这类靠词缀命名的骨被 足 前缀顺带吞掉。
        if b.startswith(f) and b[len(f):].strip("0123456789０１２３４５６７８９") == "":
            return True
    return False


def pct(vals, p):
    """线性插值百分位，两位小数；空表返回 None（不是 0.0——0.0 会被当成"量到了零"）。

    与 numpy 的 percentile 口径不同：这里 k=(n-1)*p/100 落在相邻两点之间做线性插值，
    且结果 `round(…, 2)`。读数表的阈值按这个口径标定过。
    """
    vals = sorted(vals)
    if not vals:
        return None
    k = (len(vals) - 1) * p / 100
    f, c = int(k), min(int(k) + 1, len(vals) - 1)
    return round(vals[f] + (vals[c] - vals[f]) * (k - f), 2)



def script_argv(argv=None):
    """`--` 之后的脚本参数；没有 `--` 就退回 `argv[1:]`（普通 python 调用）。

    与 `riglib.argv_after_dashdash()` 的差别是**有没有退回**：那个函数没有 `--` 就返回空表
    （它服务的都是必须从 Blender 起的脚本）；本函数给"既能 blender -P 也能 python 直跑"的脚本用。
    两者是不同语义，故并存，不互相替代。
    """
    import sys
    a = list(sys.argv if argv is None else argv)
    if "--" in a:
        return a[a.index("--") + 1:]
    return a[1:]


def side_suffixes(sd, depth=3):
    """带侧别后缀的骨名/网格名写法：`.L` / `.L.001` / `.L.002`（depth 控制要不要 .00x）。"""
    return tuple(".%s" % sd if i == 0 else ".%s.%03d" % (sd, i) for i in range(depth))


def pick_by_side(names, cands, sd, depth=3):
    """按候选骨名 + 侧别后缀取第一个存在的名字；取不到返回 None。

    `cands` 是候选基名（按优先顺序），`depth` 见 `side_suffixes`。
    原三处副本把 depth 写死成 3 / 2，这里显式化。
    """
    for c in cands:
        for suf in side_suffixes(sd, depth):
            if c + suf in names:
                return c + suf
    return None


def fixture_snapshot(p):
    """`.work` 快照路径 → 入库夹具兜底（**唯一实现**，批32 从 5 个测试里收上来的）。

    2026-12-11：`.work` 已随工作区清仓（归档在 `_archive/`，不入库）。快照入库到
    `fixtures/snapshots/`（6 个 json，100KB）。顺序：先 `.work`，再夹具——
    有真件时用真件，没有时用夹具，测试不再因为「本机没清仓/已清仓」而红或静默跳过。
    """
    import os
    if os.path.exists(p):
        return p
    tail = p.split(os.sep + ".work" + os.sep, 1)[-1]
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "snapshots", tail)


def rebind_snapshots(ns):
    """把命名空间里所有指向 `.work` 的字符串常量换成夹具路径；返回换掉的个数。"""
    import os
    n = 0
    for k, v in list(ns.items()):
        if isinstance(v, str) and os.sep + ".work" + os.sep in v:
            ns[k] = fixture_snapshot(v)
            n += 1
    return n


# ── 全仓遍历的唯一入口 ──────────────────────────────────────────────
# `HERE.rglob("*.py")` 在 _rigcheck/ 上要 20 秒：1295 个 py 里有 2 个在 reports/，
# 而 reports/ 占 846M。rglob 进目录前不知道里面没有目标文件，只能整棵走完。
# os.walk + 剪枝实测 6.5s；扫全仓的件（dupfunc_scan / importability_audit /
# test_side 等）一律走这里，别再各写一份 rglob。
PRUNE_DIRS = frozenset({
    "reports", ".work", "archive", "upstream", "__pycache__", ".git",
    "node_modules", "shots", "rigcheck-assets", "rigcheck-dist", "legacy",
})


def iter_files(root, pattern="*.py", prune=None, digest=False):
    """按 pattern 遍历 root，跳过 PRUNE_DIRS（可用 prune 覆盖/追加）。

    digest=True 时边遍历边算 sha1（避免调用方再开一次文件）。
    返回 [(path, sha1 or None)]，按路径排序——顺序稳定，判据可复现。
    """
    import fnmatch
    skip = PRUNE_DIRS if prune is None else frozenset(prune)
    root = Path(root).resolve()
    out = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip)
        for fn in sorted(files):
            if not fnmatch.fnmatch(fn, pattern):
                continue
            p = Path(base) / fn
            h = None
            if digest:
                h = hashlib.sha1(p.read_bytes()).hexdigest()
            out.append((p, h))
    return out
