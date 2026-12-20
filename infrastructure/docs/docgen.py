"""docgen — 手写文档里的「机器可导出片段」生成器 + 陈旧校验

**为什么有它**：本仓库的文档全部是手写的 markdown，但其中一部分内容
（各资产现状表、工具/脚本计数、单个资产数字）**本来就能从机读真源导出**。
手抄的后果已经发生：

- `docs/016` 标题写「92 个脚本 / 90 入库 + 2 临时」，实际 97 / 97 / 0；
- `docs/README.md` 两处写「72 工具」、根 `README.md` 写「89 个探针与工具」；
- 根 `README.md` 的「资产现状」表下面写着「下表由 run.py status 生成」——
  **它其实是手抄的**，而 `docs/900` 里还有第二份手抄的同类表。

两份手抄表 = 两个必然漂移的副本。

**本脚本的判据**：文档里凡是「值会随资产推进而变」的内容，一律标成生成块；
凡是「值是一次性事实快照」的（某次试验的面数），一律留在手写文档里不动
——那是证据，不是状态。

**三种记号**（刻意互不同形，各有各的坑）：

1. **块级**（整表重写）——必须**独占一行**：

       <!-- auto:assets-status -->
       | 资产 | 状态 | ... |
       <!-- /auto -->

2. **行内**（只替换一小段文字）——写在句子中间：

       共 <!--auto:tool-count-->97 个脚本<!--/auto -->

   块级用 `<!-- auto:x -->`（**有空格**），行内用 `<!--auto:x-->`（**无空格**）：
   记号不同形，正文里**提到**「这个块是自动生成的」那句就不会被误认成标记。
   且两种都是 HTML 注释——渲染出来看不见，正文不会多出难看的花括号。

3. **单值占位符**（一个数字）——「这个数字是活的，其余段落是历史叙述」时用：

       丛雨 <!--fact:千恋万花-丛雨::tri-->49,777<!--/fact--> 面

   渲染时把「值 + 注释」一起重写，注释保留（不可见），下次还能比对。

**校验**：`run.py table --check`（已挂进 `doctor`）比对磁盘上的块与现在重算的块，
不一致就红并打印差异；`--write` 直接重写。
**但「现算变空」不算不一致**：`block_guard()` 在真源不在盘、或数据行数掉到一半以下时
既不判过期也不写（`--allow-shrink` 才覆盖）——读数被批量删时，写下去就是拿空表洗文档（docs/720 §七）。
这让「文档漂了」从「靠人记得改」变成「提交前必然被拦」。
"""
from __future__ import annotations

import os
import re
import time
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parents[1]
for _p in (str(_ROOT), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from proc_io import write_json, read_json, run_capture, git_argv  # noqa: E402
from paths_hash import LOGICAL_REPORTS_PREFIX_SLASH, LOGICAL_TOOL_PREFIX, TOOL_REPO_ROOT, VOLUME_ASSETS, VOLUME_BINDING, VOLUME_DIST, VOLUME_OPEN, text_digest  # noqa: E402  摘要唯一实现
from infrastructure.registry import status_scan  # 机读真源：扫全树 → asset.json + 目录
from core.fswalk import walk_md_files  # noqa: E402
from core import fastast  # 形态判定（uses_bpy）与 toollint.script_kind 同一口径，勿各写各的（2026-12-20 下沉 core）
from rigcheck_util import reports_root, effective_tool_root, tool_repo_root  # UV 普查表读工具仓，不随 --path 漂（docs/753）

# 块级：`<!-- auto:NAME -->` 独占一行 … `<!-- /auto -->` 独占一行
BLOCK_RE = re.compile(
    r"(?m)^(?P<open>[ \t]*<!--\s*auto:(?P<name>[\w-]+)\s*-->)[ \t]*\n"
    r"(?P<body>.*?)"
    r"^[ \t]*<!--\s*/auto\s*-->[ \t]*$",
    re.S,
)
# 行内：`<!--auto:NAME-->…<!--/auto-->`（中/无空格都认——块级写惯了
# `<!-- auto:NAME -->`，照块级把空格带进行内块是常见手误；R38-F23：
# 旧正则只认无空格版 ⇒ 整块既不渲染、也不触发「有记号没解析」护栏，table 静默判绿。
# 块级 span 先由 BLOCK_RE 吃掉，行内遍历会跳过与块级重叠的匹配（见调用处）。
INLINE_RE = re.compile(
    r"(?P<open><!--\s*auto:(?P<name>[\w-]+)\s*-->)"
    r"(?P<body>.*?)"
    r"(?P<close><!--\s*/auto\s*-->)",
    re.S,
)
# 单值：`<!--fact:资产::字段-->值<!--/fact-->`
FACT_RE = re.compile(
    r"(?P<open><!--fact:(?P<key>[^>]+)-->)"
    r"(?P<body>.*?)"
    r"(?P<close><!--/fact-->)",
    re.S,
)
# 未渲染的裸占位符（写错了 / 漏了值）
FACT_BARE_RE = re.compile(r"<!--\s*fact:[^>]+-->")

# 行内代码 / 围栏代码块：正文里**提到**记号语法的地方不算真记号。
# 用等长空格屏蔽（保持所有下标不变），匹配在屏蔽后的文本上做，替换在原文上做。
_CODE_SPAN_RE = re.compile(r"`[^`\n]*`")
_FENCE_RE = re.compile(r"(?ms)^```.*?^```[ \t]*$")


def _mask_code(text: str) -> str:
    """把行内代码与围栏代码块替换成等长空格（保持下标/长度不变）。"""
    def _blank(m):
        return re.sub(r"[^\n]", " ", m.group(0))
    masked = _FENCE_RE.sub(_blank, text)
    masked = _CODE_SPAN_RE.sub(_blank, masked)
    return masked



# ── 真源读取 ────────────────────────────────────────────────────────────────
def _ver_rank(stem: str) -> tuple:
    """版本号排序键：文件名里最后一个 `v<N>` 越大越新（无 v 号 = 0）。"""
    nums = [int(n) for n in re.findall(r"[vV](\d+)", stem)]
    return (max(nums) if nums else 0, stem)


def _source_tri(asset_dir: Path) -> int | None:
    """未出库资产的**生成件**三角面数（还没有 asset.json，status.json 里 tri 为 null）。

    真源 = 资产目录下的原始模型件：优先 OBJ（`obj_peek` 的 tri_equiv，
    纯 Python 读文本，秒级），没有 OBJ 再退到 GLB（`glb_gate` 直读 glTF JSON）。
    数字口径与 `run.py rigfit` 完全一致（同一个 obj_peek）。

    **版本优先**：同一资产常有多个版本件（百可花 v1 / v2-多视图），
    取**版本号最高**的那个——与人工约定一致（百可花的「下一步」写明用 v2）。
    """
    from core import objfile   # tri_only 原在 diagnostics.probes.obj_peek，2026-12-20 下沉 core
    # R18-F1（继 R17-F4）：文件系统事实口径仍只扫一层——v3 三层（生成源（…）/智能网格/v1/）
    # 实测漏掉全部嵌套件，且退到 GLB 时错把 `.work`/`绑定成品` 的交付件当生成件
    # （丛雨 src_dirs=['.work','绑定成品']，读交付 GLB 49692 冒充生成件）。改调
    # status_scan._mesh_files（排除 .work/绑定成品/参考图/服装层，生成源整棵递归）。
    objs = sorted(status_scan._mesh_files(asset_dir, ".obj"))
    if objs:
        best = max(objs, key=lambda f: _ver_rank(f.stem))
        try:
            # R15：tri 真源只要 tri_equiv → obj_peek.tri_only 快路（同一 tokenize 与折算，
            # 实测 4 件未出库资产 2.8s→~0.9s；全量 peek 的拓扑/焊接在这里用不上）
            return objfile.tri_only(str(best))
        except Exception:
            pass
    glbs = sorted(status_scan._mesh_files(asset_dir, ".glb"))
    if glbs:
        best = max(glbs, key=lambda f: _ver_rank(f.stem))
        try:
            # 2026-12-20：不再调领域闸门 glb_gate（基础设施只依赖 core）；三角面口径单源 = core.glbchunk.tri_count
            from core import glbchunk
            js, _ = glbchunk.load(str(best))
            return glbchunk.tri_count(js)
        except Exception:
            return None
    return None


def _truth(root: Path) -> dict:
    """扫一次全树，返回机读真源（不开 Blender，秒级）。"""
    doc = status_scan.scan_tree(root)
    assets = []
    for a in doc["assets"]:
        files = a.get("files") or {}
        glb = files.get("glb") or {}
        raw = glb.get("raw")
        tri = a.get("tri")
        if tri is None:
            # 未出库：面数真源在原始生成件上（OBJ 优先，口径同 rigfit）。
            # 目录按 scan 的 dir_path 拼（账本搬家 2026-12-04：hub 根下资产住嵌套仓，
            # `root / a["dir"]` 那条路不存在 → 面数静默变 «未知»）。
            _dd = root / (a.get("dir_path") or a["dir"])
            if not _dd.is_dir():
                _dd = root / a["dir"]      # 叶子仓根跑时 dir_path 会多套一层仓名，退回目录名拼
            tri = _source_tri(_dd)
        assets.append({
            "dir": a["dir"],
            "status": a.get("status"),
            "asset_id": a.get("asset_id"),
            "tri": tri,
            "joints": a.get("joints"),
            "morph": a.get("morph"),
            "pointer": a.get("pointer"),
            "known_limits_n": a.get("known_limits_n"),
            "files": files,
            "glb_name": Path(raw).name if raw else None,
            "glb_stem": Path(raw).stem if raw else None,
            # 1005 §七 / §七之三 新增的机读槽位：生成块要能看见候选件、待拍板 ADR 与阶段台账，
            # 否则投影层又会退化成「只认 asset.json 一个指针」——那正是 1005 首版踩的坑。
            "flags": a.get("flags") or [],
            "candidates": a.get("candidates") or [],
            "pending_decisions": a.get("pending_decisions") or [],
            "stage_ledger": a.get("stage_ledger"),
            "outfit_stages": a.get("outfit_stages") or {},
            # A7（docs/1006 §四）：素材标记随真源透出，状态列/下一步才说得出「素材」
            "material": a.get("material"),
            # 2026-12-05：首屏判定与形变超线数（status_scan._verdict 的同一份派生）
            "verdict": a.get("verdict"),
            "deform": a.get("deform"),
        })
    return {"assets": assets, "doc": doc, "global_adrs": doc.get("global_adrs") or []}


def _tools_dir(root: Path) -> Path:
    here = tool_repo_root(root)
    return here if here.is_dir() else TOOL_REPO_ROOT


def _git_scripts(tools: Path) -> list[str] | None:
    """工具仓 **HEAD** 的脚本名单（词干，含族/分层目录）；git 不可用 → None（调用方退回盘上）。"""

    import registry
    got = registry.tracked_stems(tools)
    return None if got is None else [n + ".py" for n in got]


def _is_temp(stem: str) -> bool:
    """临时件：`_` 前缀（R21-F9 的一次性验证脚本）与点前缀（`.tmp_repro` 之类复现件）。
    旧口径只认 `_`，于是盘上未跟踪的 `.tmp_*.py` 被算进「入库」——12-02 实测文档写
    「153 入库」而工具仓 HEAD 只有 152（多的正是 `.tmp_repro.py`）。"""
    return stem.startswith("_") or stem.startswith(".")


def _root_py(names) -> list[str]:
    """根级、非 `__init__.py` 的脚本名（HEAD 名单与盘上 glob 共用同一过滤，实现在 registry）。"""
    import registry
    return registry.root_py(names)


def _disk_script_names(tools: Path) -> list[str]:
    """盘上全部规范脚本名（根级 + 族目录 + 分层）；无 git 时与 HEAD 口径一致。"""
    import registry
    return [p.name for p in registry.script_paths(tools)]


def _tool_counts(root: Path) -> tuple[int, int]:
    """(脚本总数, 其中临时件数)。入库数 = 总数 − 临时数。

    **源 = 工具仓 HEAD，不是工作区 glob**：文档里的总数是「clone 工具仓会看到几件」的声明，
    而别人正在写的 WIP（未跟踪脚本、刚删的旧件）不该让主仓文档当场变假——
    12-02 的两个反例：我的提交报红说「实际 151」，多的是对方未提交的 `xfer_weights.py`（假红）；
    对方刷完 `table --write` 文档写「153 入库」，多的是 `.tmp_repro.py`（假绿）。
    git 拿不到时退回盘上全规范脚本（2026-12-20：旧写法只 glob 根级，
    分层后只数到 10 件，与 HEAD 的 1131 件口径分叉）。
    """
    tools = _tools_dir(root)
    names = _git_scripts(tools)
    if names is None:
        names = _disk_script_names(tools)
    stems = [n[:-3] for n in _root_py(names)]
    return len(stems), sum(1 for s in stems if _is_temp(s))


def _tool_wip(root: Path) -> tuple[int, int] | None:
    """(HEAD 计数, 盘上计数)；两者相同 → None（没有 WIP 噪声，报红文案不必加口径）。"""
    tools = _tools_dir(root)
    names = _git_scripts(tools)
    if names is None:
        return None
    head = len(_root_py(names))
    disk = len(_root_py(_disk_script_names(tools)))
    return None if head == disk else (head, disk)

# ── 各生成块的渲染 ──────────────────────────────────────────────────────────
def _fmt_num(v) -> str:
    return f"{v:,}" if isinstance(v, (int, float)) else "—"


def _render_assets_status(root: Path, truth: dict) -> str:
    """根 README 的「资产现状」表：资产|状态|三角面|骨数|交付 GLB 指针。"""
    rows = ["| 资产 | 状态 | 三角面 | 骨数 | 交付 GLB 指针 |",
            "|---|---|---|---|---|"]
    for a in truth["assets"]:
        st = a["status"] or ("素材" if a.get("material") else "未出库")
        tri = _fmt_num(a["tri"])
        joints = _fmt_num(a["joints"]) if a["joints"] else "—"
        glb = f"`{a['glb_name']}`" if a["glb_name"] else "—"
        rows.append(f"| {a['dir']} | {st} | {tri} | {joints} | {glb} |")
    return "\n".join(rows)


def _next_of(rec: dict) -> str:
    """从 status 读数派生「下一步」——把 900 那列手写判断换成可重算的投影（ADR-006 / R7-F24）。

    规则一条：**台账说了什么就说什么，没说的不猜**。可用输入只有
    `files.stage`（或回退 说明.md 手写指针）、`files.outfits.*.stage`、`pending_decisions`、
    `POINTER_CANDIDATE`、`NOT_DELIVERED`。人写的「备注」（哪次 refit 补了手指）仍留在人工表里。
    """
    codes = {f["code"] for f in rec.get("flags") or []}
    bits = []
    led = rec.get("stage_ledger") or (f"S{rec['pointer']}" if rec.get("pointer") is not None else None)
    led = str(led) if led is not None else None   # str() 收口：files.stage 写成 int 时 .upper() 会崩（评审 A7-F6）
    if led:
        try:
            nxt = int(float(led.upper().lstrip("S"))) + 1
            bits.append(f"{led} → 进 S{nxt}")
        except ValueError:
            bits.append(f"{led}（阶段值非数字，人工核）")
    elif rec.get("material"):
        # A7（docs/1006 §四）：已标素材 = 有意不走验收，别说「未出库」——
        # 状态语义从「待办」翻成「已分诊」，行动只剩「想出库就摘标记」。
        bits.append("素材（不走验收；出库先 `run.py material --remove`）")
    else:
        bits.append("未出库：先过 S1 闸门（`obj_peek`/`glb_gate`）或标为素材"
                    "（`run.py material --asset <目录名>`）")
    if "POINTER_CANDIDATE" in codes:
        bits.append("候选件待翻指针")
    for x in rec.get("pending_decisions") or []:
        bits.append(f"{x['adr']} 待拍板")
    outfits = {k: v for k, v in (rec.get("outfit_stages") or {}).items() if v}
    if outfits:
        bits.append("服装层 " + "、".join(f"{k} {v}" for k, v in sorted(outfits.items())))
    return "；".join(bits)


def _render_assets_overview(root: Path, truth: dict) -> str:
    """docs/900 §四 的机器列：资产|阶段|asset_id|面/骨|交付指针|下一步（派生）。

    「下一步」列 2026-12-02 起也生成（`_next_of`，ADR-006 / 台账 R7-F24：手写必腐）；
    「备注」仍是人工列——那是人对着实物写的判断，没有机读源，留在紧跟其后的人工表。
    """
    rows = ["| 资产 | 阶段 | asset_id | 面/骨 | 交付指针 | 下一步（派生） |",
            "|---|---|---|---|---|---|"]
    for a in truth["assets"]:
        stage = f"S{a['pointer']}" if a.get("pointer") is not None else "—"
        aid = a["asset_id"] if a["asset_id"] and a["asset_id"] != "-" else "—"
        face = (f"{_fmt_num(a['tri'])}/{a['joints'] or '—'}"
                if a["tri"] else "—")
        ptr = f"`{a['glb_stem']}.*`" if a["glb_stem"] else "未绑骨，无 `asset.json`"
        rows.append(f"| {a['dir']} | {stage} | {aid} | {face} | {ptr} | {_next_of(a)} |")
    g = truth.get("global_adrs") or []
    if g:
        rows.append("")
        rows.append("> 全树级待拍板（不点名到件，任何资产的行里都不会出现）："
                    + "、".join(f"`{a['adr']}`" for a in g))
    return "\n".join(rows)


def _render_tool_count(root: Path, truth: dict) -> str:
    """「N 个脚本 / M 入库 + K 临时」。"""
    total, tmp = _tool_counts(root)
    return f"{total} 个脚本 / {total - tmp} 入库 + {tmp} 临时"


def _render_tool_count_short(root: Path, truth: dict) -> str:
    total, _ = _tool_counts(root)
    return str(total)


def _adr_meta_row(text: str, key: str) -> str:
    """ADR 元数据表里的可选行（`| 一句话 | … |` / `| 影响 | … |`）；没有 → 空串。"""
    m = re.search(r"\|\s*" + key + r"\s*\|\s*(.+?)\s*\|", text or "")
    return (m.group(1) if m else "").replace("*", "").strip()


def _render_adr_table(root: Path, truth: dict) -> str:
    """`docs/decisions/README.md` 的「现有决策」表——人工位全在 ADR 文件里，本表纯投影。

    四列来源（结 ADR-006 §待决 3）：
    - **状态**：ADR 元数据表的「状态」行——`status_scan.load_adrs` 同源，机读 `ADR_PENDING` 也只读它，
      所以这张表不可能再存在「第二处人工维护」；
    - **一句话**：ADR 的 `| 一句话 |` 行，缺则回落 H1 标题（去掉 `ADR-00N · ` 前缀）；
    - **影响**：ADR 的 `| 影响 |` 行，缺则派生——有资产点名它（status 的 `pending_decisions`）就列件名，
      待拍板又无人点名记「全树 / 治理级」，已结记「已结，看文件正文」。

    手抄副本的真实危害是**稀释**而非矛盾：改之前表里三条待拍板只剩「待拍板」三个字，
    文件里却写着挂起日期与用户倾向（ADR-001/003/005）——只看表的人不知道 ADR-005 已有明确倾向。
    """
    adrs = status_scan.load_adrs(root)
    named: dict[str, list[str]] = {}
    for a in truth["assets"]:
        for pd in a.get("pending_decisions") or []:
            named.setdefault(pd.get("adr") or "?", []).append(a["dir"])
    rows = ["| ADR | 状态（派生） | 一句话 | 影响 |", "|---|---|---|---|"]
    for a in adrs:
        adr = a.get("adr") or "?"
        fname = Path(a.get("file", adr + ".md")).name
        title = _adr_meta_row(a.get("text", ""), "一句话") or \
            re.sub(r"^" + re.escape(adr) + r"\s*·\s*", "", a.get("title") or "").strip() or "—"
        status = (a.get("status") or "").strip() or "**缺「状态」行——ADR 必须写状态**"
        impact = _adr_meta_row(a.get("text", ""), "影响")
        if not impact:
            hit = named.get(adr) or []
            if hit:
                impact = f"点名 {len(hit)} 件：{'、'.join(sorted(hit))}"
            elif a.get("pending"):
                impact = "全树 / 治理级（不点名到件）"
            else:
                impact = "已结，看文件正文"
        rows.append(f"| [`{adr}`]({fname}) | {status} | {title} | {impact} |")
    return "\n".join(rows)


# 生成块名 → (渲染函数, 期望所在文件的 glob 相对模式)
def _ledger_for(root: Path):
    """读锐评台账（不崩版）：返回 (doc, error_or_None)。见 critique_log.load 的 strict=False。"""
    from infrastructure.reports import critique_log
    doc = critique_log.load(Path(root), strict=False)
    return doc, doc.get("_error")


_LEDGER_BROKEN = ("> ⚠ **锐评台账读不了，本表未生成**：`_rigcheck/reports/critique/ledger.json` "
                  "不是合法 JSON（{err}）。\n>\n> 修好它再跑 `python _rigcheck\\run.py table --write .`；"
                  "在此之前 `table --check` 会把这块报红——**这是数据坏了，不是文档过期**。")


def _render_critique_rounds(root: Path, truth: dict) -> str:
    """锐评台账的轮次索引表：轮次|日期|覆盖域|发现数|档位分布|状态分布。"""
    from infrastructure.reports import critique_log
    ledger, err = _ledger_for(root)
    if err:
        return _LEDGER_BROKEN.format(err=err)
    rows = ["| 轮次 | 日期 | 覆盖域 | 发现 | 档位（已复核/待复核/线索） | 状态（采纳/拒绝/证伪/挂起） |",
            "|---|---|---|---|---|---|"]
    for rnd in ledger.get("rounds") or []:
        fs = rnd.get("findings") or []
        t = {k: 0 for k in critique_log.TIERS}
        s = {k: 0 for k in critique_log.STATUSES}
        for f in fs:
            if f.get("tier") in t:
                t[f["tier"]] += 1
            if f.get("status") in s:
                s[f["status"]] += 1
        cats = "、".join(rnd.get("declared_categories") or []) or "—"
        rows.append(
            f"| {rnd.get('id', '—')} | {rnd.get('date', '—')} | {cats} | {len(fs)} "
            f"| {t['已复核']}/{t['待复核']}/{t['线索']} "
            f"| {s['采纳']}/{s['拒绝']}/{s['证伪']}/{s['挂起']} |")
    if len(rows) == 2:
        rows.append("| （台账为空） | — | — | 0 | — | — |")
    return "\n".join(rows)


_ANIM_CACHE: dict[tuple, list] = {}


def _anims_of(path: Path) -> list[str] | str:
    """读 GLB 的 animation 名（纯 Python，按 路径+mtime+size 缓存）。

    段数在 GLB 里是可数的、人却靠手抄——docs/003 的「全部各含 5 段动作」
    就是这样裸奔的（2026-11-29 注入改成「2 条」，doctor 静默通过）。
    """
    try:
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        if key in _ANIM_CACHE:
            return _ANIM_CACHE[key]
        from core import glbchunk
        js, _ = glbchunk.load(path)
        names = [a.get("name") or f"anim{i}"
                 for i, a in enumerate(js.get("animations") or [])]
        _ANIM_CACHE[key] = names
        return names
    except Exception as e:
        return f"读不了（{type(e).__name__}）"


def _render_anim_summary(root: Path, truth: dict) -> str:
    """逐资产「指针 GLB 的动作段数 + 轨道名」——「N 段动作」断言的机器真源。

    2026-11-29 加（R7-F39）：这条断言原来只手写在 docs/003，没有任何机器槽位，
    改了没人管。现在段数/轨道名都由 GLB 现算，漂了 `table --check` 直接红。
    """
    rows = ["| 资产 | 指针 GLB | 段数 | 轨道 |", "|---|---|---|---|"]
    counts: list[int] = []
    for a in truth["assets"]:
        raw = ((a.get("files") or {}).get("glb") or {}).get("raw")
        if not raw:
            continue
        p = root / raw
        if not p.exists():
            rows.append(f"| {a['dir']} | — | **缺件** | — |")
            continue
        an = _anims_of(p)
        if isinstance(an, str):
            rows.append(f"| {a['dir']} | `{a['glb_name']}` | **{an}** | — |")
            continue
        counts.append(len(an))
        rows.append(f"| {a['dir']} | `{a['glb_name']}` | {len(an)} "
                    f"| {' / '.join(an) or '—'} |")
    if counts and len(set(counts)) == 1:
        rows.append(f"| **合计** | {len(counts)} 件 | **{counts[0]} 段**（全树一致） | — |")
    return "\n".join(rows)


def _lead(text: str, limit: int = 160) -> str:
    """索引展示用的截断：**人工位保留全文**，只有表里裁到一句。
    46 篇头部超 200 字（最长 1377），直接改写头部会把只在索引里写过的细节弄丢——
    所以裁展示层，头部由 `docs_lint` 出提醒让人自愿缩。
    """
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for sep in ("。", "；", ";", "，", "、", " "):
        i = cut.rfind(sep)
        if i >= 60:
            return cut[:i + (1 if sep != " " else 0)].rstrip() + "…"
    return cut.rstrip("，、;； ") + "…"


def _render_docs_index(root: Path, truth: dict) -> str:
    """docs 全量清单：从各篇头部的四行元数据生成（人工位在文件头，见 `docs_meta.py`）。

    为什么要翻方向（ADR-006 选 A）：这张表原本 185 行**手写**，每篇正文里又各有一句自述——
    同一事实维护两处，正是锐评台账 R7 一整轮手抄漂移（F2/F3/F7/F11/F12/F23/F24/F39）的温床。
    搬进各篇头部后，改哪篇只改哪篇；漏写头部由 `docs_lint` 判红，缺件的后果是**这条不上索引**，
    而「未收录」本来就有双向闸拦着——不会静默消失。
    """
    from infrastructure.docs import docs_meta
    import registry
    entries = {}
    # 默认名单与头部都读 HEAD：索引是「仓库里有哪些文档」的声明，不该被本机未提交草稿改写
    # （否则同一份 INDEX 在本机与 CI 两边都判过期——第 15 步连红三次的同因）。
    # `truth.staged=True`（提交期 `--staged`）改读 git index：新文档与 INDEX 行同一暂存状态，
    # 不拿 HEAD 的旧名单去比即将入库的 INDEX。
    staged = bool(getattr(truth, "staged", False))
    if staged:
        tracked = registry.index_files(root, "docs")
        names = [t for t in tracked if t.endswith(".md") and t.count("/") == 1] if tracked else []
        texts = registry.index_texts(root, names) if tracked is not None else None
    else:
        tracked = registry.tracked_files(root, "docs")
        texts = registry.tracked_texts(
            root, [t for t in tracked if t.endswith(".md") and t.count("/") == 1]) if tracked else None
    if texts is not None:
        src_iter = [(Path(t).name, s) for t, s in sorted(texts.items())]
    else:
        src_iter = [(p.name, t) for p, t in docs_meta.iter_docs(Path(root) / "docs")]
    for name, text in src_iter:
        if name == "README.md":
            continue
        h = docs_meta.headers_of(text)
        if not docs_meta.claim_of(h):
            continue
        entries[name] = h

    def key(item):
        m = re.match(r"(\d+)", item[0])
        return (int(m.group(1)) if m else 10 ** 9, item[0])

    rows = ["| 文档 | 主张 | 服役 | 证据 | 状态 |", "|---|---|---|---|---|"]
    n_act = n_evi = n_arc = 0
    for name, h in sorted(entries.items(), key=key):
        svc = h.get("服役") or "现役"
        n_act += svc == "现役"
        n_evi += svc == "证据"
        n_arc += svc == "归档"
        # 头部「一句话」里可能嵌着行内生成块（`016` 的「N 个工具全景索引」就是这样）。
        # 原样搬进本表 = 把别人的 auto 记号嵌进来：INDEX 的内容于是取决于那一块在**上一次**
        # 写盘时的数字，两边永远差一拍（12-11 实测：016 写 822、INDEX 还抄着 821，
        # CI 第 15 步连红两次，判词只有「同为 427 行但内容不同」）。这里只留纯文本。
        what = _lead(re.sub(r"<!--\s*auto:[^>]*-->.*?<!--\s*/auto\s*-->", "",
                            docs_meta.claim_of(h)).replace("|", "／").strip())
        rows.append(f"| [`{name}`](../{name}) | {what} | {svc} | "
                    f"{(docs_meta.evidence_of(h) or '—').replace('|', '／')} | {h.get('状态') or '—'} |")
    rows.append(f"| **合计** | {len(entries)} 篇 | 现役 {n_act} · 证据 {n_evi} · 归档 {n_arc} | 由头部生成 | "
                f"`python _rigcheck\\run.py table --write` |")
    return "\n".join(rows)


def _render_critique_open(root: Path, truth: dict) -> str:
    """未结清的锐评发现清单（挂起 / 待复核 / 线索）——**这是台账的真正用途**。"""
    from infrastructure.reports import critique_log
    ledger, err = _ledger_for(root)
    if err:
        return _LEDGER_BROKEN.format(err=err)
    rows = ["| 发现 | 分类 | 档位 | 状态 | 结论 | 落地 / 待办 |",
            "|---|---|---|---|---|---|"]
    n = 0
    for rnd in ledger.get("rounds") or []:
        for f in rnd.get("findings") or []:
            if critique_log.is_open(f):
                n += 1
                claim = (f.get("claim") or "").replace("|", "／")
                if len(claim) > 60:
                    claim = claim[:58] + "…"
                # 2026-11-29：`landed` 收窄成「只给采纳」后，未结清项的待办搬进了
                # `plan`。索引必须照旧显示出来——只渲染 landed 会让 17 条挂起项的
                # 「落地 / 待办」列退化成「—」，台账里有内容而人读索引看不到。
                tail = (f.get("landed") or "").strip()
                if not tail:
                    plan = (f.get("plan") or "").strip()
                    tail = f"计划：{plan}" if plan else "—"
                rows.append(
                    f"| {f.get('id', '—')} | {f.get('category', '—')} | {f.get('tier', '—')} "
                    f"| {f.get('status', '—')} | {claim} | {tail.replace('|', '／')} |")
    if n == 0:
        rows.append("| （无未结清项） | — | — | — | — | — |")
    return "\n".join(rows)


def _render_critique_coverage(root: Path, truth: dict) -> str:
    """分类覆盖统计：每个主题域被锐评碰过几次、还有多少未结清。"""
    from infrastructure.reports import critique_log
    ledger, err = _ledger_for(root)
    if err:
        return _LEDGER_BROKEN.format(err=err)
    cnt = {c: 0 for c in critique_log.TAXONOMY}
    open_ = {c: 0 for c in critique_log.TAXONOMY}
    for rnd in ledger.get("rounds") or []:
        for f in rnd.get("findings") or []:
            c = f.get("category")
            if c in cnt:
                cnt[c] += 1
                if critique_log.is_open(f):
                    open_[c] += 1
    rows = ["| 主题域 | 发现数 | 未结清 |", "|---|---|---|"]
    for c in critique_log.TAXONOMY:
        rows.append(f"| {c} | {cnt[c]} | {open_[c]} |")
    return "\n".join(rows)


def _render_uv_census(root: Path, truth: dict) -> str:
    """docs/139 的全资产 UV 普查表：全部读 `reports/uv/<资产>/<件>_uv.json`，一个数都不手抄。

    **为什么收进生成块**：139 的旧表是 2026-11-29 手抄的，而抄的正是 `glb_uv_peek` 解 JPEG
    尺寸偏 2 字节（宽恒 769）那版读数——手抄让「尺子错了」这件事在文档里裸奔了两天。
    rev 列就是防线：不等于当前 `glb_uv_peek.REV` 的行标 ⚠，说明该件读数出自旧解析，须重跑。
    """
    import json as _json
    from core.uv_peek_rev import REV as _UV_PEEK_REV   # 2026-12-20 下沉 core（原 glb_uv_peek.REV）
    base = reports_root(effective_tool_root(root)) / "uv"

    rows = ["| 资产 | GLB | rev | UV 岛（焊后优先） | 岛级 median px/m | 会糊岛（占表面%） | 大岛最糊 px/m | 材质 | 贴图尺寸 | 显存 MB | 主判词 |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    n = 0
    for rp in sorted(base.glob("*/*.json")):
        try:
            d = read_json(rp)
        except (OSError, ValueError):
            continue
        # R38-F5：比较/展示只认焊后口径（docs/723）。OBJ 读数带 uv_islands_welded；
        # GLB 读数没有 welded 键（其岛定义按（世界坐标, UV）建键，重复坐标已合并）。
        isl_n = d.get("uv_islands_welded") if isinstance(d, dict) else None
        if isl_n is None and isinstance(d, dict):
            isl_n = d.get("uv_islands")
        if isl_n is None:
            continue
        isl = d.get("island_density") or {}
        desc = d.get("tex_desc") or "无"
        rev = d.get("rev")
        rev_s = rev if rev == _UV_PEEK_REV else f"⚠ {rev or '无 rev'}"
        blur = ("—" if isl.get("blurred_lt500") is None
                else f"{isl.get('blurred_lt500')}（{isl.get('blur_area_pct', 0)}%）")
        rows.append(f"| {rp.parent.name} | `{d.get('file', '—')}` | {rev_s} | {isl_n} "
                    f"| {isl.get('median', '—')} | {blur} | {isl.get('worst_major', '—')} "
                    f"| {d.get('materials')} | {desc} | {d.get('vram_mb', '—')} | {d.get('verdict_code', d.get('verdict', '—'))} |")
        n += 1
    if not n:
        rows.append("| （无 UV 读数，跑 `variant_scan.py --asset <目录>` 或 `glb_uv_peek.py x.glb --json …`） | — | — | — | — | — | — | — | — | — | — |")
    return "\n".join(rows)


# 能力域枚举（docs/1110）：`016` 原有 A–E 分的是「谁跑」，不是「解决什么问题」，
# 结果 279 个工具里 128 个归不进任何功能域。这里按脚本名前缀给一个**粗粒度**归属，
# 只作导航用，边界件落到相邻域不算错。
CAP_RULES = (
    ("素材", ("ref_audit", "normalize_views", "rename_ref_slots", "slots", "layout_audit",
             "bootstrap_assets", "new_asset", "asset_index")),
    ("生成", ("gen3d", "genintake", "intake", "fetch", "tripo_pipeline", "samecheck",
             "normalize_asset_paths")),
    ("拆件", ("part_split", "part_peek", "split", "part_join", "head_split", "obj_peek",
             "mesh_topo", "mesh_topology")),
    ("绑前", ("rigfit", "g1gate", "tex_probe", "layout_scan", "flowcheck")),
    ("绑骨", ("facing", "pose_audit", "bone_", "check_bind", "rig_anatomy", "rig_families",
             "defrig", "repose", "skeleton", "clav_yoke")),
    ("绑权", ("weight", "misbind", "bind_gate", "bind_audit", "binding_sanity", "component_audit",
             "rig_fixup", "bind_flow", "bind_priority")),
    ("形变", ("glb_probe", "probe_deform", "bend_probe", "anim", "walkgen", "playback",
             "deform", "pose_", "long_shell", "seam", "selfint", "penetration")),
    ("表情", ("eyediag", "eye_", "morph", "face_crop", "uv_iris", "lip", "facial")),
    ("贴图", ("uv", "tex", "texture", "part_color", "skin_classify", "xatlas")),
    ("物理", ("spring", "cloth", "hair_phys", "houdini")),
    ("渲染", ("shot", "view_compare", "mesh_render", "pose_render", "turntable", "anim_render",
             "home_shot", "hilite", "paint_by_bone", "show_island", "sheet",
             "crop_turnaround", "limb_probe", "mesh_view", "outline")),
    ("治理", ("toollint", "docslint", "docgen", "docs_", "guard", "spec", "status", "manifest",
             "ledger", "code_index", "dupe", "dead_evidence", "repo_hygiene", "entry_check",
             "skill", "archive", "gate_", "readout", "freshness", "backup_manifest")),
)


def _cap_of(stem: str) -> str:
    for cap, toks in CAP_RULES:
        if any(t in stem for t in toks):
            return cap
    return "其他"


def _usage_counts(root: Path) -> dict:
    """每个脚本名在 docs（除 016 索引）里被提到多少篇 → 在用/备用/待归档。

    口径：按 token 命中，不是运行次数。只用于导航（哪 13 个该退役候选），不进闸门。
    """
    import collections

    tok = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
    cnt = collections.Counter()
    # 读 **HEAD 里的 docs**：本机脏文档（并行会话正在写）会让「在用(N)」在推送前后变，
    # 于是同一份生成块在本机与 CI 两边都判过期（12-11 第 15 步连红三次的同因之一）。
    import registry
    tracked = registry.tracked_files(root, "docs", "README.md", "AGENTS.md")
    texts = registry.tracked_texts(root, tracked) if tracked else None
    if texts is None:                       # 无 git → 退回盘上
        for p in list(root.glob("docs/*.md")) + [root / "README.md", root / "AGENTS.md"]:
            if p.is_file():
                texts[str(p.relative_to(root)).replace("\\", "/")] = \
                    p.read_text(encoding="utf-8", errors="ignore")
    for rel, text in texts.items():
        top_doc = rel.startswith("docs/") and rel.count("/") == 1
        if not (top_doc or rel in ("README.md", "AGENTS.md")):
            continue
        if Path(rel).name.startswith("016-"):
            continue
        for name in set(tok.findall(text)):
            cnt[name] += 1
    return cnt


def _index_pairs(here: Path):
    """→ [(真实路径, 相对路径)]：一个词干只出一行，族路径不再与根件撞成两行裸名。

    2026-12-12 实测：`tracked_stems` 把 `tools/glb/glb_probe.py` 折成 `glb_probe`，根件也在列
    → `docs/016` 每个 glb 件印两遍、且都是裸名（真实位置在 `glb/`）。
    优先**盘上还在**的那份；根件不存在时用族路径。
    """
    import registry

    rels = registry.tracked_rels(here) if hasattr(registry, "tracked_rels") else None
    if rels:
        cands = {}
        for rel in rels:
            cands.setdefault(Path(rel).stem, []).append(rel)
        pairs = []
        for stem_key in sorted(cands):
            live = [r for r in cands[stem_key] if (here / r).exists()]
            pick = sorted(live, key=lambda r: ("/" in r, r))[0] if live else sorted(cands[stem_key])[0]
            pairs.append((here / pick, pick))
        return pairs
    stems = registry.script_stems(here) or [p.stem for p in here.glob("*.py")]
    fams = list(registry.family_dirs(here))
    pairs = []
    for st in sorted(set(stems)):
        cand = here / f"{st}.py"
        if not cand.exists():
            for d in fams:
                q = d / f"{st}.py"
                if q.exists():
                    cand = q
                    break
        pairs.append((cand, cand.relative_to(here).as_posix()))
    return pairs


_FACTS: dict = {}
_FACTS_DIRTY = [False]


def _facts_path():
    from infrastructure.ci import gate_cache
    return gate_cache.CACHE_DIR / "ast_facts.json"


def _load_facts() -> None:
    import json
    if _FACTS:
        return
    try:
        _FACTS.update(read_json(_facts_path()))
    except (OSError, ValueError) as e:
        # 缓存读不了只是「本轮重算」，不是判据失效——但要说出来，否则缓存坏了永远静默全量
        print(f"docgen/ast_facts：缓存读不了，本轮重算（{e.__class__.__name__}: {e}）", file=sys.stderr)


def _ast_facts(src: str, path: str = "<src>") -> dict:
    """一次 parse 一次 walk，同时拿到「docstring 首段 / 是否真依赖 bpy / 有无 def main」。

    2026-12-15 实测：`_render_tool_index` 对 1024 个脚本各做两遍完整 parse
    （`_ast.get_docstring(_ast.parse())` 一遍、`fastast.uses_bpy` 再一遍），
    11.5s 全花在这里 —— 而两者要的是同一棵树。改成一遍并用内容 sha 落盘缓存，
    第二遍起（同一份脚本内容）零解析。

    口径与拆开时**逐字等价**：docstring 仍走 `ast.get_docstring`；bpy 仍按「真 import
    节点（含函数内延迟导入）+ runpy 包装器」判，SyntaxError 回退旧正则；main 仍按
    `^def main(` 正则（不是 AST——存量有 `def main():` 裸摸 argv 的形态，正则口径更宽）。
    """
    import ast as _ast
    import re
    _load_facts()
    sha = text_digest(src, "sha1", short=20, errors="replace")
    hit = _FACTS.get(sha)
    if hit is not None:
        return hit
    doc, is_bpy = "", False
    try:
        tree = fastast.parse(src, path)
    except SyntaxError:
        tree = None
        is_bpy = bool(re.search(r"\bimport\s+bpy\b", src))
    if tree is not None:
        try:
            doc = _ast.get_docstring(tree) or ""
        except TypeError:
            doc = ""
        has_runpy = False
        for n in fastast.walk(tree):
            if isinstance(n, _ast.Import):
                for a in n.names:
                    if a.name == "bpy" or a.name.startswith("bpy."):
                        is_bpy = True
                        break
                    if a.name == "runpy":
                        has_runpy = True
            elif isinstance(n, _ast.ImportFrom):
                mod = n.module or ""
                if mod == "bpy" or mod.startswith("bpy."):
                    is_bpy = True
                elif mod == "runpy":
                    has_runpy = True
        is_bpy = is_bpy or has_runpy
    first = ""
    for ln in doc.splitlines():
        ln = ln.strip()
        if ln:
            first = re.sub(r"^[\w./-]+\.py\s*[—-]\s*", "", ln)
            break
    v = {"doc": first, "bpy": bool(is_bpy), "main": bool(re.search(r"^\s*def\s+main\s*\(", src, re.M))}
    _FACTS[sha] = v
    _FACTS_DIRTY[0] = True
    return v


def _save_facts() -> None:
    if not _FACTS_DIRTY[0]:
        return
    import json
    try:
        p = _facts_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        keep = dict(sorted(_FACTS.items())[-4000:])   # 内容键会随改文件累积，留最近 4000 条
        write_json(p, keep)          # 原子：提交期可能两个闸同时渲染索引
        _FACTS_DIRTY[0] = False
    except OSError as e:
        print(f"docgen/ast_facts：缓存写不进去（{e}），本轮结果照用、下次重算", file=sys.stderr)


def _render_tool_index(root: Path, truth: dict) -> str:
    """`docs/016` 附录：盘上每个脚本一行（名字 / 形态 / docstring 首句）。

    为什么进生成器：016 正文五层分类是**人的判断**（不能自动派生），但「哪些脚本存在、
    各自一句话是什么」是盘上事实。2026-12-06 实测 278 个脚本里 35 个从未入表——
    手写清单必然滞后。这里只生成附录，正文仍手写；`toollint/index-coverage` 保证覆盖。

    闸门口径（2026-12-12）：`table --check` 对这块**只比名字集合**（`_index_names`）。
    「在用(N)」与首句摘要每次增删脚本、每篇文档多提一次都会变，判红只会变成
    「每加一个测试件就被要求重生成 016」的跑步机。
    """
    import ast as _ast
    import registry

    here = tool_repo_root(root)
    usage = _usage_counts(root)
    # 脚本清单与 `toollint/index-coverage` 共用一个口径（registry.script_stems 去前缀的
    # stem）；生成器再按 stem 反解真实路径（根级优先，其次族目录）。2026-12-12 分层：
    # 旧写法拿 HEAD 的文件名直接 `here / name`，族目录件在根下找不到就被跳过 → 整族漏表。
    pairs = _index_pairs(here)
    texts = registry.tracked_texts(here, [rel for _, rel in pairs]) or {}
    rows = ["| 工具 | 形态 | 能力域 | 在用 | 用途（模块 docstring 首句） |",
            "|---|---|---|---|---|"]
    n = 0
    for p, name in pairs:
        if name == "__init__.py" or name.startswith((".tmp", "tmp_")):
            continue
        stem = Path(name).stem
        src = texts.get(name)
        if src is None:                      # 无 git / 该件不在 HEAD（新件尚未提交）
            try:
                src = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
        f = _ast_facts(src, str(p))
        doc, is_bpy, has_main = f["doc"], f["bpy"], f["main"]
        first = ""
        for ln in doc.splitlines():
            ln = ln.strip()
            if ln:
                # 族目录化后 stem 与名字不一致：`anim_probe_nonla.py — …` 的 stem 是
                # anim_probe_nonla 而首句写的是别人（docstring 抄来的「anim/anim_probe.py — …」），
                # 旧正则只剥了带目录的形态，剩下「anim_probe.py — …」整句留在表里。
                first = re.sub(r"^[\w./-]+\.py\s*[—-]\s*", "", ln)
                break
        if name.startswith("test_"):
            kind = "test"
        elif is_bpy:
            kind = "blender"
        elif has_main:
            kind = "cli"
        else:
            kind = "lib"
        if name.startswith("test_"):
            cap, use = "测试", "回归网"
        else:
            cap = _cap_of(stem)
            refs = usage.get(stem, 0)
            if refs >= 4:
                use = "在用(%d)" % refs
            elif refs >= 1:
                use = "备用(%d)" % refs
            else:
                # 新件 ≠ 没用：今天刚落的工具还没写文档，不能当退役候选（docs/1110 实测冤案）
                try:
                    age_days = (time.time() - p.stat().st_mtime) / 86400.0
                except OSError:
                    age_days = 0.0
                use = "新件(0)" if age_days < 14 else "待归档(0)"
        rows.append(f"| `{name}` | {kind} | {cap} | {use} | {first[:100] or '—'} |")
        n += 1
    rows.append(f"| （共 {n} 个） | — | — | — | 本块由 `python _rigcheck/run.py table --write` 生成，手改即红 |")
    _save_facts()
    return "\n".join(rows)


def _render_uv_terms(root: Path, truth: dict) -> str:
    """docs/017 §十二 的 UV 指标术语表：真源 = 工具仓 `core/uv_terms.py` 本身（2026-12-20 自 uv/ 下沉 core）。

    表是 `uv_terms.to_markdown()` 的逐字输出（指标/别名数量见 uv_terms --check，不在这里写死；别名在表里带「」引用，便于词形机检放过“引用旧词”）。做成生成块而不是手抄：
    指标名是测试按**运行时返回键**对账的那一份（tests/test_uv_metric_terms.py），
    手抄的文档表一旦与它漂开，正好回到「同一个词两种口径」的老问题。

    不读 truth：uv_terms 是静态注册表，与资产账本无关。
    """
    from core import uv_terms as UT   # 2026-12-20 下沉 core（基础设施只依赖 core）
    return UT.to_markdown()


GENERATORS = {
    # 「资产现状表」两块（assets-status / assets-overview）已于 2026-12-03 退役：
    # 资产账随六仓迁移进入独立仓 rigcheck-assets，主仓 README/900 不再承载资产，
    # 两块的真源（主仓 status.json）扫到 0 资产、块体真源塌缩拒写。
    # 渲染器 `_render_assets_status`/`_render_assets_overview` 保留在文件内——
    # rigcheck-assets 仓若将来要动态表，直接把注册抄回去即可（无需重写渲染器）。
    "tool-count": (_render_tool_count, ("docs/016-*.md",)),
    "tool-index": (_render_tool_index, ("docs/016-*.md",)),
    "tool-count-short": (_render_tool_count_short,
                          ("docs/README.md", "README.md", "docs/_archive/INDEX.md")),
    "critique-rounds": (_render_critique_rounds, ("docs/critiques/README.md",)),
    "critique-open": (_render_critique_open, ("docs/critiques/README.md",)),
    "docs-index": (_render_docs_index, ("docs/_archive/INDEX.md",)),
    "critique-coverage": (_render_critique_coverage,
                           ("docs/critiques/README.md",)),
    "uv-census": (_render_uv_census, ("docs/139-*.md",)),
    "adr-table": (_render_adr_table, ("docs/decisions/README.md",)),
    "uv-terms": (_render_uv_terms, ("docs/017-*.md",)),
}

# 生成块的**真源**（仓库相对 glob）。用来判「现算为什么变空」——见 block_guard。
# （assets-status / assets-overview 的条目随两块退役而摘除，见 GENERATORS 上方注释。）
SOURCES = {
    # 真源仍按**盘上** glob 数（block_guard 判的是「源目录还在不在」，与计数口径无关）；
    # 而块里的**数字**认工具仓 HEAD——两套口径各自解决一件事：源塌缩拒写、WIP 不污染计数。
    # 详见 _tool_counts 的 docstring。
    "tool-count": (f"{LOGICAL_TOOL_PREFIX}/*.py",),
    "tool-index": (f"{LOGICAL_TOOL_PREFIX}/*.py",),
    "tool-count-short": (f"{LOGICAL_TOOL_PREFIX}/*.py",),
    "critique-rounds": ("_rigcheck/reports/critique/ledger.json",),
    "critique-open": ("_rigcheck/reports/critique/ledger.json",),
    "critique-coverage": ("_rigcheck/reports/critique/ledger.json",),
    "docs-index": ("docs/[0-9]*.md",),
    "uv-census": ("_rigcheck/reports/uv/*/*.json",),
    # 术语表真源 = 注册表模块本身（静态，不读账本）；挂 glob 只为 block_guard 判「模块在不在」。
    "uv-terms": ("_rigcheck/core/uv_terms.py",),   # 2026-12-20 下沉 core（原 tools/uv/uv_terms.py）
    # 决策表真源 = 各 ADR 文件本身（H1 标题 + 「状态」行），不是任何台账 JSON。
    # 挂这条 glob 是为了 block_guard：docs/decisions/ 被清空时「现算出空表」必须拒写而不是覆盖。
    # 真源多一条 status.json：「影响」列要点名资产（pending_decisions），只看 ADR 文件算不出来。
    # 少写这条的代价（12-11 实测）：CI 的账仓克隆里 status.json 更旧，表内容不同却判「文档过期」，
    # block_guard 也判不了「真源塌缩」——声明比实现少一条，闸就指错方向。
    # 「影响」列要点名待拍板资产（truth.assets.pending_decisions），真源含账本读数；
    # 只 clone 账仓的 CI 里这份读数更旧，不声明进来就会判「文档过期」。
    "adr-table": ("docs/decisions/ADR-*.md", "_rigcheck/reports/status.json"),
}
# 数据行数掉到磁盘块的这个比例以下就算塌缩（资产退役是慢事，一次砍半不是正常更新）
SHRINK_RATIO = 0.5


# 块尾的来源清单注（写盘时带上，比对时剥掉：旧文档没这条也不该集体判过期）
SRC_NOTE_RE = re.compile(r"\n*<!--\s*src:[^>]*-->")


def _src_stat(root: Path, name: str) -> str:
    """该块声明的真源命中数，如 `_rigcheck/reports/uv/*/*.json=1`——写进块尾，也写进报红文案。"""
    pats = SOURCES.get(name)
    if not pats:
        return ""
    return " ".join(f"{g}={sum(1 for _ in Path(root).glob(g))}" for g in pats)


def _with_src(root: Path, name: str, body: str) -> str:
    src = _src_stat(root, name)
    return f"{body}\n<!-- src: {src} -->" if src else body


def _strip_src(body: str) -> str:
    return SRC_NOTE_RE.sub("", body).strip()


def _rows_of(md: str) -> int:
    """markdown 表的数据行数（去掉表头与 `|---|` 分隔行）；非表块返回 0。"""
    n = 0
    for ln in md.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        if set(s) <= set("|-: "):
            continue
        n += 1
    return max(0, n - 1)


def block_guard(root: Path, name: str, have: str, want: str) -> str:
    """现算块能不能覆盖磁盘块？返回 ''=可以，非 ''=**拒写的理由**。

    总则（docs/720 §七）：真源不在盘、或数据行数塌缩到一半以下，一律判「真源塌缩」而不是「文档过期」。
    起因是账仓里 `critique/ledger.json` 与 `uv/*/*.json` 被批量删走后，`table --write`
    会把 33 行台账索引与 19 行 UV 普查表**现算成空表再写回去**——文档证据被空读数洗掉，
    而且是静默的（`--check` 只会说「已过期，跑 --write」）。
    宁可让 doctor 红着，也不拿空表冒充。真要看新结果，加 `--allow-shrink`。
    """
    pats = SOURCES.get(name)
    if pats and not any(any(True for _ in Path(root).glob(g)) for g in pats):
        return f"真源整批不在盘（{'、'.join(pats)}）"
    hr, wr = _rows_of(have), _rows_of(want)
    if hr >= 2 and wr < hr * SHRINK_RATIO:
        return (f"现算 {wr} 行 < 磁盘 {hr} 行（掉到 {SHRINK_RATIO:.0%} 以下）"
                + (f"，真源命中 {_src_stat(root, name)}" if SOURCES.get(name) else ""))
    return ""


# fact 字段 → 取值函数
FACT_FIELDS = {
    "tri", "joints", "status", "glb", "blend", "known_limits_n", "morph",
    "face_ratio", "verdict", "deform",
}


def _fact_evidence_gap(have: str, want: str) -> bool:
    """账本没这份资产 vs 文档真写错：前者不判（CI 的 status.json 更旧）。

    只认「现算是 «未知资产»、盘上是实数」这一种组合——两边都未知说明文档本来就没值，
    那是文档的问题，照判。
    """
    if os.environ.get("RIGCHECK_EVIDENCE_PARTIAL") != "1":
        return False
    return "«未知资产" in want and "«未知资产" not in have


def _render_fact(root: Path, truth: dict, key: str) -> str:
    """单条「资产事实」：`资产::字段` → 当前值。"""
    try:
        dirname, field = key.split("::", 1)
    except ValueError:
        return f"«fact 语法错（缺 ::）：{key}»"
    hit = next((a for a in truth["assets"] if a["dir"] == dirname), None)
    if hit is None:
        return f"«未知资产：{dirname}»"
    if field not in FACT_FIELDS:
        return f"«未知字段：{field}»"
    glb_raw = (hit.get("files") or {}).get("glb") or {}
    blend_raw = (hit.get("files") or {}).get("blend") or {}
    if field == "tri":
        return _fmt_num(hit["tri"]) if hit["tri"] else "—"
    if field == "joints":
        return str(hit["joints"]) if hit["joints"] else "—"
    if field == "status":
        # 未出库的 S1 件台账里也常有 status=PASS——那是 S3 白模闸的 PASS（蕾娜/所长/百可花/静羽），
        # 写进「状态」读起来就是「这件过了」。指针 <S4 一律写「未出库」，素材标记优先。
        if hit.get("material"):
            return "素材"
        ptr = hit.get("pointer")
        if ptr is not None and ptr < 4:
            return "未出库"
        return hit["status"] or "未出库"
    if field == "glb":
        return Path(glb_raw["raw"]).name if glb_raw.get("raw") else "—"
    if field == "blend":
        return Path(blend_raw["raw"]).name if blend_raw.get("raw") else "—"
    if field == "known_limits_n":
        n = hit.get("known_limits_n")
        return str(n) if n is not None else "—"
    if field == "morph":
        return str(hit["morph"]) if hit["morph"] is not None else "—"
    if field == "face_ratio":
        if not (hit["tri"] and hit["joints"]):
            return "—"
        return f"{hit['tri'] / hit['joints']:,.0f}"
    if field == "verdict":
        return hit.get("verdict") or "—"
    if field == "deform":
        d = hit.get("deform") or {}
        if not d:
            return "未测"
        return f"{d['failed_poses']}/{d['poses_run']} 超线（{d['fail_ratio']:.0%}）"
    return f"«未知字段：{field}»"


# ── 块定位 / 应用 ──────────────────────────────────────────────────────────
def _md_walk(root: Path, skip: set[str]) -> list[Path]:
    """全树 .md 列表，按目录剪枝跳过嵌套仓（pathlib 的 `**/*.md` 会先把 2.4GB 字节仓
    走完再按 skip 过滤，本机实测 27s；剪枝后只剩 ~500 条目）。"""
    return walk_md_files(root, skip=skip)


def _md_candidates(root: Path, skip_parts: set) -> list[Path]:
    """含生成块记号的 md 候选：先问 `git grep`，问不到才全树走。

    2026-12-15 实测：兜底那一遍要把 661 篇 md 全读进内存再逐篇 `"auto:" not in raw`
    （8s 量级），而这批文档里真正带 `auto:`/`fact:` 记号的只有二十来篇。
    `git grep -l` 走同一份工作树内容，一次索引查询就能给出名单；未跟踪的新文档
    （还没进 index，grep 看不见）用 `ls-files -o` 补上，保证「刚写的文档」不被漏检。

    退回全树的两条路：不在 git 仓里、或 git 调不动。判据不因为提速而少查——
    名单一定是「grep 命中 ∪ glob 命中」，宁可多读不该读的，不可少读。
    """
    import subprocess
    pats = ["*.md"]
    hits: list[Path] = []
    got = False
    try:
        r = run_capture(git_argv(str(root), "grep", "-l", "-I", "-E", "auto:|fact:", "--", *pats, quote_path=True), timeout=60)
        if r.returncode in (0, 1):           # 0=有命中 1=没命中，都算「问到了」
            got = True
            hits += [root / ln for ln in r.stdout.splitlines() if ln.strip()]
            r2 = run_capture(git_argv(str(root), "ls-files", "-o", "--exclude-standard", "--", *pats, quote_path=True), timeout=60)
            if r2.returncode == 0:
                hits += [root / ln for ln in (r2.stdout or "").splitlines() if ln.strip()]
    except (OSError, subprocess.SubprocessError):
        got = False
    if not got:
        return list(_md_walk(root, skip_parts))
    out, seen = [], set()
    for p in hits:
        if skip_parts & set(p.relative_to(root).parts):
            continue
        if p in seen:
            continue
        seen.add(p)
        out.append(p)
    return out


def _targets(root: Path, only=None) -> list[Path]:
    """所有可能含生成块的文档（按 GENERATORS 的 glob 命中 + 全库扫一遍兜底）。

    `only` 给了块名时只取这些块声明的 glob——全库兜底要走 661 篇文档、逐个读全文才能
    找到"auto:"，实测 8s；`--only docs-index` 只关心 1 篇，没必要陪跑。
    """
    if only:
        out: list[Path] = []
        for name in only:
            g = GENERATORS.get(name)
            if not g:
                continue
            for pat in g[1]:
                for p in sorted(root.glob(pat)):
                    if p not in out:
                        out.append(p)
        return out
    out: list[Path] = []
    for pats in GENERATORS.values():
        for pat in pats[1]:
            out += sorted(root.glob(pat))
    # 兜底：任何含生成块记号的 md 都值得检查。
    # 跳过第三方/依赖目录（upstream 有 392 篇 md，与 toollint.SKIP_DIRS 同纪律，R10-F5）。
    # 四个嵌套独立仓（rigcheck-*/，各自带 .git，2026-12-03 六仓分治）：
    # 主仓的 table 检查只看本仓文档，嵌套仓的 说明.md/生成块由各仓自己的检查管，
    # 否则主仓 status 扫到 0 资产时会把嵌套仓里的 fact 占位符全判过期（跨界假红）。
    # `.work` 是本仓的草稿区（日志、隔离副本、临时 worktree）。2026-12-12 实测：
    # 往 `.work/` 里放一份 CI 复现用的 worktree，主仓 table 立刻多报 3 条红——
    # 判的是副本而不是活文档，且副本随工具数变化永远追不上 HEAD。
    skip_parts = {LOGICAL_TOOL_PREFIX, ".git", ".work", "upstream", "node_modules", "venv", ".venv",
                  VOLUME_ASSETS, VOLUME_BINDING, VOLUME_DIST, VOLUME_OPEN}
    for p in _md_candidates(root, skip_parts):
        # 相对 root 判跳过：root 本身就在 rigcheck-dist/ 里时，绝对路径 parts 必含
        # "rigcheck-dist" ⇒ 整棵树被判「嵌套仓」跳过，各仓自己的 说明.md 永远没人查
        # （2026-12-05 实测：table rigcheck-dist 报 0，实际 127 个 fact 里 25 个已漂）。
        if skip_parts & set(p.relative_to(root).parts):
            continue
        if p not in out:
            out.append(p)
    seen, uniq = set(), []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


def _read(doc: Path) -> str:
    """读文档，保留原行尾（newline="" 不做统一化）。"""
    with doc.open("r", encoding="utf-8", newline="") as f:
        return f.read()


def _dominant_eol(text: str) -> str:
    """文件原本的行尾风格（\\r\\n 或 \\n）。

    **为什么必须保留**：本仓库的 md 行尾不统一（README/900 是 LF，
    016/docs/README 是 CRLF）。写文件时若一律用 `newline="\\n"`，CRLF 文件会被
    整体改成 LF，`git diff` 变成「全文重写」——几百行假 diff，真改动被淹没。
    """
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    return "\r\n" if crlf > lf else "\n"


def _normalize(text: str) -> str:
    """行尾统一成 `\\n` 供匹配与生成（写回时再按原主导行尾还原）。

    **为什么必须归一**（2026-11-29 实测，静默失守）：块级记号的正则用
    `-->[ \\t]*\\n` 收行，CRLF 文件的 `-->\\r\\n` 匹配不到——于是整篇的生成块
    **一个都解析不出来**，`table --check` 报 0 问题、`--write` 报「重写 0 个文档」，
    doctor 全绿。实测 21 个含生成块的文档里 **13 个是 CRLF**（含 `AGENTS.md`、
    `docs/README.md`、9 份资产 `说明.md`），保护率是**名义**的，真正受检的只有
    8 个 LF 文件。
    """
    return text.replace("\r\n", "\n").replace("\r", "\n")


_SKIPPED_BLOCKS: list = []


def _tool_rows(text: str) -> dict:
    """工具索引块 → {文件名: 整行}（只认「竖线 + 反引号文件名」开头的那种行）。"""
    out = {}
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("| `") and s.count("|") >= 5:
            out[s.split("`")[1]] = s
    return out


def _tool_row_key(line: str) -> tuple:
    """一行的「语义列」：文件名 / 形态 / 能力域 / 用途——**不含「在用」计数**。

    「在用(N)」是现算引用数，同一份文档在两个仓、两分钟内算出来就可能不同
    （兄弟会话加一行 import 就变）。它不是文档写的口径，是读数；读数差不算漂移。
    """
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    if len(cells) < 5:
        return tuple(cells)
    return (cells[0], cells[1], cells[2], cells[4])


def _tool_index_only_grew(have_text: str, want_text: str):
    """文档块是不是「工具仓先走一步」的滞后版？→ 新增文件名列表 / None（真漂移）。

    跨仓时钟差：工具仓新件已提交，主仓 docs 还没重生成，tool-index 就少几行。
    2026-12-12 实测：兄弟会话连续提交工具，CI 每 13 分钟红一次（「844 行 vs 848 行」），
    而差别只是几行新件 + 引用计数——闸门因此变成噪音，所有人的提交都被它挡。
    放行条件收紧到：文档里每行都在现算里、同名行的语义列（形态/能力域/用途）一致、
    差别只有新增与「在用」计数。少行之外只要有一行**内容**不同、或有「文档里有、
    盘上没有」的工具，仍按真漂移判红。
    """
    have, want = _tool_rows(have_text), _tool_rows(want_text)
    if not have or set(have) - set(want):
        return None
    if any(_tool_row_key(have[k]) != _tool_row_key(want[k]) for k in have):
        return None
    added = sorted(set(want) - set(have))
    return added or None


def _index_names(text: str) -> list[str]:
    """`auto:tool-index` 的第一列（反引号里的相对路径），按出现顺序。

    为什么单独一个口径：这张表的「在用(N)/待归档」按 docstring 是**导航**而非判据
    （`_usage_counts` 自己写着「不进闸门」），但它随任何脚本增删、任何文档提词而变——
    于是每加一个测试件就要重生成 016，否则 CI 红在「生成块过期」。
    闸门只该守「该在表里的在、不该在的不在」，这里就只比名字集合。
    """
    out = []
    for ln in text.splitlines():
        if not ln.startswith("|"):
            continue
        cell = ln.split("|")[1].strip()
        m = re.match(r"^`([^`]+)`$", cell)
        if m and not m.group(1).startswith("（共"):
            out.append(m.group(1))
    return out


def _tool_footer_mismatch(have_text: str):
    """工具索引页脚「（共 N 个）」与表体实际数据行数不一致 → (声明, 实际)；否则 None。

    闸门盲区（2026-12-17 实测）：`_index_names` 只比名字集合、`_tool_index_only_grew`
    只比数据行，页脚计数行从不参与比较——016 表体 1074 行、页脚仍写 1071，table --check 判绿。
    这里补的是**文档自洽**：页脚数字必须等于本块自己的数据行数（不依赖工具仓是否先行）。
    """
    m = re.search(r"（共\s*(\d+)\s*个）", have_text)
    if not m:
        return None
    declared = int(m.group(1))
    actual = len(_index_names(have_text))
    if declared != actual:
        return declared, actual
    return None


def _legacy_tool_blocks(root):
    """新工具仓自管目录；主仓旧生成块是快照，迁移期不写回。"""
    import registry
    if (_tools_dir(root) / registry.CATALOG_NAME).is_file():
        return {"tool-index", "tool-count", "tool-count-short"}
    return set()


def check(root: Path, only=None, staged=False) -> tuple[list[str], list[str]]:
    """比对磁盘上的生成块与现算的块。返回 (problems, infos)。

    `only`：只查这些**块名**（与 `--write --only` 同义）。不给 = 全库。
    提交期用它把「只增删了根级脚本」的提交收窄到 tool-index / tool-count 三块，
    省掉 661 篇文档逐个读全文（实测 8s 起）。**别用它当默认**：收窄就是少查，
    少查的必须由调用方保证「这些块不可能受影响」，所以只在 staged 只有脚本时用。
    """
    root = Path(root).resolve()
    _SKIPPED_BLOCKS.clear()
    truth = _LazyTruth(root, staged=staged)
    legacy_tools = _legacy_tool_blocks(root)
    problems, infos = [], []
    # 台账坏 = 三个 critique 生成块的现算内容必然是「读不了」，此时「已过期」是连坐而非文档漂了；
    # 先单独报一条，省得有人去跑 table --write 把三张表真写成警告（修好 JSON 再写才复原）。
    check_ledger = not only or any(name.startswith("critique-") for name in only)
    led_err = _ledger_for(root)[1] if check_ledger else None
    if led_err:
        problems.append(
            f"锐评台账 JSON 坏了（{led_err[:70]}）：auto:critique-rounds/open/coverage "
            f"三块本轮无法生成 → 先修 `_rigcheck/reports/critique/ledger.json` 再 `table --write`"
            f"（下面这三块的「已过期」是连坐，不是文档真漂了）")

    def _cmp(doc, label, have, want, inline: bool, blk: str | None = None):
        if blk == "tool-index":
            fm = _tool_footer_mismatch(have)
            if fm:
                problems.append(
                    f"{doc.relative_to(root)}: 工具索引页脚计数自相矛盾（页脚写 {fm[0]}，"
                    f"表体实际 {fm[1]} 行）→ 跑 `python _rigcheck\\run.py table --write`")
                return
        if _strip_src(have) == _strip_src(want):
            return
        if blk == "tool-index" and _index_names(have) == _index_names(want):
            # 名字集合一致：差异只在「在用(N)」或首句摘要——那是导航信息，
            # 每加一个脚本/每写一句文档都会变，不能拿来判红（见 _index_names）。
            return
        rel = doc.relative_to(root)
        # CI 只 clone 账仓：以 `_rigcheck/reports/` 为真源的块（uv-census / critique-*）
        # 在那边必然少读数 → 现算行数缩水 → 判「已过期」，指路还是「跑 table --write」，
        # 而 write 只会把缩水的表写回去（真源塌缩的另一张脸）。这类块本次不判，只计数。
        if blk is not None and os.environ.get("RIGCHECK_EVIDENCE_PARTIAL") == "1":
            if any(s.startswith(LOGICAL_REPORTS_PREFIX_SLASH) for s in SOURCES.get(blk, ())):
                _SKIPPED_BLOCKS.append(f"{rel}:{label}")
                return
        # fact 占位符同理但更隐蔽：CI 的 status.json 少几件资产，`{{资产::tri}}`
        # 就现算成 «未知资产»，判词却是「文档里的 49,777 过期了」——读起来像文档写错，
        # 实际是账本没同步到那边。证据盘不完整时不判，只计数（12-12 第 15 步实测）。
        if label.startswith("fact ") and _fact_evidence_gap(have, want):
            _SKIPPED_BLOCKS.append(f"{doc.relative_to(root)}:{label}（账本缺资产）")
            return
        if blk is not None:
            why = block_guard(root, blk, have, want)
            if why:
                problems.append(
                    f"{rel}: 生成块 {label} **真源塌缩**（{why}）→ 本轮既不判过期也不写，"
                    f"先确认 `_rigcheck/reports/` 里的读数是否被删（docs/720 §七）")
                return
        if not inline and label.endswith("tool-index"):
            added = _tool_index_only_grew(have, want)
            if added:
                infos.append(
                    f"{rel}: 工具索引滞后 {len(added)} 行（{', '.join(added[:6])}"
                    f"{'…' if len(added) > 6 else ''}）——工具仓先提交、主仓文档后生成，"
                    f"下次 `table --write` 会带上；跨仓时钟差不算红")
                return
        if inline:
            note = ""
            if blk in ("tool-count", "tool-count-short"):
                wip = _tool_wip(root)
                if wip:
                    note = (f"（计数认工具仓 HEAD={wip[0]}；盘上 glob={wip[1]}，"
                            f"差的是未提交/未跟踪件，不算文档的账）")
            problems.append(
                f"{rel}: 行内块 {label} 与实际不符"
                f"（文件里 {have.strip()!r}，实际 {want.strip()!r}）{note}")
        else:
            hn, wn = len(have.splitlines()), len(want.splitlines())
            # 行数相同而内容不同是最常见的一种（加一篇文档、索引条目挪一位），
            # 老文案「磁盘 256 行 vs 现算 256 行」读起来像没错，等于把线索说丢了。
            shape = f"同为 {hn} 行但内容不同" if hn == wn else f"磁盘 {hn} 行 vs 现算 {wn} 行"
            # docs-index 的两遍陷阱（12-12 实测）：这块读各文档头部的 HEAD 文本，
            # 所以「改头 + --write + 提交」在本机是第一遍（看到旧头，0 过期），
            # CI 拿新 HEAD 一算就红。判词直接点出来，省得再猜一轮。
            hint = ("；注：docs-index 读文档头部的 HEAD 文本，改过某篇的头要"
                    "**提交后再跑一遍** --write（第一遍看不到自己的改动）"
                    if label == "docs-index" else "")
            problems.append(
                f"{rel}: 生成块 {label} 已过期（{shape}）"
                f"→ 跑 `python _rigcheck\\run.py table --write`{hint}")
            infos.append(f"    现算首行: {want.splitlines()[0][:90]}")
            # 行数相同只说「不一样」，不说「哪一行」——12-11 在 CI 上就卡在这里：
            # 「同为 828 行但内容不同」，谁也定位不到，只能猜。直接给出首个不同的行。
            hl, wl = have.splitlines(), want.splitlines()
            for i in range(min(len(hl), len(wl))):
                if _strip_src(hl[i]) != _strip_src(wl[i]):
                    infos.append(f"    首个不同行 L{i + 1}: 盘上 {hl[i][:70]!r} / 现算 {wl[i][:70]!r}")
                    break

    targets = _targets(root, only)
    staged_texts = None
    if staged:
        import registry
        staged_texts = registry.index_texts(
            root, [d.relative_to(root).as_posix() for d in targets]) or {}
    for doc in targets:
        try:
            if staged_texts is not None:
                raw_doc = staged_texts.get(doc.relative_to(root).as_posix())
                if raw_doc is None:
                    continue
                text = _normalize(raw_doc)
            else:
                text = _normalize(_read(doc))
        except (OSError, UnicodeDecodeError):
            continue
        masked = _mask_code(text)
        hits = 0
        block_spans = []
        for m in BLOCK_RE.finditer(masked):
            block_spans.append((m.start(), m.end()))
            name = m.group("name")
            if only and name not in only:
                continue
            hits += 1
            if name in legacy_tools:
                # 冻结历史快照不再重算，但「文档自洽」照样要查：表体 1074、页脚 1071
                # 曾因整块被跳过而在 table --check 里判绿（2026-12-17 实测）。
                if name == "tool-index":
                    fm = _tool_footer_mismatch(text[m.start("body"):m.end("body")])
                    if fm:
                        problems.append(
                            f"{doc.relative_to(root)}: 工具索引（历史快照）页脚计数自相矛盾"
                            f"（页脚写 {fm[0]}，表体实际 {fm[1]} 行）→ 改页脚对齐表体，"
                            f"或恢复 TOOL_CATALOG.txt 缺席后跑 `table --write` 重新生成")
                continue
            gen = GENERATORS.get(name)
            if gen is None:
                problems.append(f"{doc.relative_to(root)}: 未知生成块 auto:{name}")
                continue
            have = text[m.start("body"):m.end("body")]
            _cmp(doc, f"auto:{name}", have, _with_src(root, name, gen[0](root, truth)),
                 inline=False, blk=name)
        for m in INLINE_RE.finditer(masked):
            if any(a <= m.start() < b for a, b in block_spans):
                continue        # 块级记号不被行内正则重复消费
            name = m.group("name")
            if only and name not in only:
                continue
            hits += 1
            if name in legacy_tools:
                continue
            gen = GENERATORS.get(name)
            if gen is None:
                problems.append(f"{doc.relative_to(root)}: 未知行内块 auto:{name}")
                continue
            have = text[m.start("body"):m.end("body")]
            _cmp(doc, f"auto:{name}", have, gen[0](root, truth), inline=True, blk=name)
        facts = [] if only else list(FACT_RE.finditer(masked))
        for m in facts:
            hits += 1
            key = m.group("key").strip()
            want = _render_fact(root, truth, key)
            have = text[m.start("body"):m.end("body")]
            if have.strip() != want.strip():
                # 账本没同步到这份资产时，现算一律是 «未知资产»（CI 只 clone 账仓，
                # status.json 更旧）。此时判「文档过期」是把「账本旧」说成「文档错」，
                # 指路还让人去 --write，写下去就是拿占位符洗文档。只计数，不判。
                if _fact_evidence_gap(have, want):
                    _SKIPPED_BLOCKS.append(f"{doc.relative_to(root)}:fact {key}（账本缺资产）")
                    continue
                problems.append(
                    f"{doc.relative_to(root)}: fact 占位符 {key} 已过期"
                    f"（文件里 {have.strip()!r}，实际 {want.strip()!r}）"
                    f"→ 跑 `python _rigcheck\\run.py table --write`")
        # 裸占位符（没值 / 写错语法）：一定会被抓出来。
        # 只查**没被 FACT_RE 消费**的那些——否则正常占位符的开标记会被误报成裸的。
        consumed = [(m.start("open"), m.start("close")) for m in facts]
        for m in (() if only else FACT_BARE_RE.finditer(masked)):
            if any(s <= m.start() < e for s, e in consumed):
                continue
            problems.append(
                f"{doc.relative_to(root)}: 裸 fact 占位符 {m.group(0)!r}"
                f"（没有值也没有闭合标记 —— 写成了 <!--fact:...--> 却没有 <!--/fact-->）")
        # 记号在、却一个都没解析出来 = 静默失守（行尾/围栏屏蔽/语法写坏）。
        # 这一条正是 2026-11-29 那次 13 篇 CRLF 文档「doctor 全绿但其实没查」的护栏。
        # 查「只屏蔽行内代码、**不屏蔽围栏**」的版本：
        #   · 反引号里举例的 `<!-- auto:NAME -->` 是示例，不该红；
        #   · 真块被误放进围栏时必须红（那正是本护栏存在的目的）。
        # 且不再只认行首——行内块本来就不在行首（R38-F23）。
        guard = _CODE_SPAN_RE.sub(lambda mm: re.sub(r"[^\n]", " ", mm.group(0)), text)
        if only:
            has_marker = any(name in only for name in re.findall(r"<!--\s*auto:([\w-]+)", guard))
        else:
            has_marker = bool(re.search(r"<!--\s*(?:auto:|fact:)", guard))
        if hits == 0 and has_marker:
            problems.append(
                f"{doc.relative_to(root)}: 行首有生成块记号，却一个都没解析出来"
                f"——被代码围栏屏蔽了；此时该文件的生成块**完全没在受检**"
                f"（table --check 会静默判绿）")
    if _SKIPPED_BLOCKS:
        infos.append(
            f"证据盘不完整（RIGCHECK_EVIDENCE_PARTIAL=1）：{len(_SKIPPED_BLOCKS)} 个以 "
            f"`_rigcheck/reports/` 为真源的生成块本次不判过期（{', '.join(_SKIPPED_BLOCKS[:4])}…）"
            "——CI 只 clone 账仓，读数不在，现算必然缩水；本机照旧全判")
    return problems, infos


def _is_root_dup(doc: Path, root: Path, text: str) -> bool:
    """仓库根的 md 是否是 `docs/` 下同名件的**逐字副本**（2026-12-11）。

    留这份判定是因为踩过两次：
      ① 按「有没有同名文件」判 → 根 `README.md` 被当成副本挡掉，而它是有意的镜像
         （GitHub 首页入口 = `docs/README.md`，两份都进 git，两处计数必须一起动）；
      ② 只按文件名排除 README → 根 `016-…md` 这种**真正的垃圾副本**每跑一次生成器
         就被重写一遍，两份永远一样新，谁也看不出哪份是正本。
    于是判据落在**内容**上：逐字相同且不是 README ⇒ 副本，不维护。
    """
    rel = doc.relative_to(root)
    if len(rel.parts) != 1 or rel.name == "README.md":
        return False
    twin = root / "docs" / rel.name
    if not twin.is_file():
        return False
    return _normalize(_read(twin)) == text


class _LazyTruth(dict):
    """真源按需加载：`_truth()` 实测 9.75s，而 `docs-index` 这类块根本不读它。
    `--only docs-index` 时不该为一次用不到的账本扫描买单。只实现只读接口。"""

    def __init__(self, root, staged=False):
        super().__init__()
        self._root = root
        self._loaded = False
        self.staged = bool(staged)

    def _ensure(self):
        if not self._loaded:
            dict.update(self, _truth(self._root))     # 走 dict.update，避免递归
            self._loaded = True
        return self

    def __getitem__(self, k):
        return dict.__getitem__(self._ensure(), k)

    def get(self, k, d=None):
        return dict.get(self._ensure(), k, d)

    def __contains__(self, k):
        return dict.__contains__(self._ensure(), k)

    def __iter__(self):
        return dict.__iter__(self._ensure())

    def __len__(self):
        return dict.__len__(self._ensure())

    def keys(self):
        return dict.keys(self._ensure())

    def items(self):
        return dict.items(self._ensure())

    def values(self):
        return dict.values(self._ensure())


def write(root: Path, allow_shrink: bool = False, only=None, staged=False) -> tuple[int, list[str]]:
    """把所有生成块按现算结果重写。返回 (改动的文件数, 因真源塌缩被跳过的块)。

    `allow_shrink=True` 才允许「数据行数掉一半以上」的覆盖——留给真正的资产退役，默认拒。
    """
    root = Path(root).resolve()
    truth = _LazyTruth(root, staged=staged) if (only or staged) else _truth(root)
    legacy_tools = _legacy_tool_blocks(root)
    changed = 0
    skipped: list[str] = []
    for doc in _targets(root, only):
        try:
            raw = _read(doc)
        except (OSError, UnicodeDecodeError):
            continue
        if "auto:" not in raw and "fact:" not in raw:
            continue
        # 增量：只重算指定块。没提到任何目标块的文档直接跳过，省掉重算与比对。
        if only and not any(f"auto:{b}" in raw or f"fact:{b}" in raw for b in only):
            continue
        # 根级副本不维护（2026-12-11 实测）：仓库根曾出现 `016-tool_index_2026-11-29.md`
        # （与 `docs/` 下同名的逐字副本），`_md_walk` 兜底扫到它 ⇒ 每跑一次 `table --write`
        # 就把这份**没人读的副本**跟着重写一遍，两份永远"一样新"，谁也看不出哪份是正本。
        # 生成器只维护 `docs/` 那份；根级同名件点名要求删。
        eol = _dominant_eol(raw)
        text = _normalize(raw)
        if _is_root_dup(doc, root, text):
            skipped.append(f"{doc.relative_to(root)} —— 与 docs/{doc.name} 逐字相同的根级副本"
                           f"（正本是 docs/ 那份），不在维护范围；删掉根级这份后本提示消失")
            continue
        masked = _mask_code(text)

        def _block_repl(m):
            gen = GENERATORS.get(m.group("name"))
            if gen is None or m.group("name") in legacy_tools or (only and m.group("name") not in only):
                return None
            body = gen[0](root, truth)
            why = block_guard(root, m.group("name"),
                              text[m.start("body"):m.end("body")], body)
            if why and not allow_shrink:
                skipped.append(f"{doc.relative_to(root)} auto:{m.group('name')} —— {why}")
                return None  # 保留原块：宁可红，不拿空表覆盖
            return (f"{m.group('open')}\n"
                    f"{_with_src(root, m.group('name'), body)}\n<!-- /auto -->")

        def _inline_repl(m):
            gen = GENERATORS.get(m.group("name"))
            if gen is None or m.group("name") in legacy_tools or (only and m.group("name") not in only):
                return None
            body = gen[0](root, truth)
            why = block_guard(root, m.group("name"),
                              text[m.start("body"):m.end("body")], body)
            if why and not allow_shrink:
                skipped.append(f"{doc.relative_to(root)} auto:{m.group('name')}（行内）—— {why}")
                return None
            return f"{m.group('open')}{body.replace(chr(10), ' ')}{m.group('close')}"

        def _fact_repl(m):
            key = m.group("key").strip()
            val = _render_fact(root, truth, key)
            return f"{m.group('open')}{val}{m.group('close')}"

        # 在**屏蔽后的**文本上定位（正文里提到记号语法的地方不算），
        # 但按同样的下标回原文替换（屏蔽是等长的，下标不变）。
        edits = []
        for m in BLOCK_RE.finditer(masked):
            rep = _block_repl(m)
            if rep is not None:
                edits.append((m.start(), m.end(), rep))
        for m in INLINE_RE.finditer(masked):
            if any(s0 <= m.start() < e0 for s0, e0, _ in edits):
                continue        # 块级记号已被 BLOCK_RE 消费，别重复替换
            rep = _inline_repl(m)
            if rep is not None:
                edits.append((m.start(), m.end(), rep))
        if not only:
            for m in FACT_RE.finditer(masked):
                edits.append((m.start(), m.end(), _fact_repl(m)))
        if not edits:
            continue
        edits.sort(key=lambda e: e[0])
        new = text
        for s, e, rep in reversed(edits):
            new = new[:s] + rep + new[e:]
        if new != text:
            # 归一后生成的文本是纯 \n，写回按原主导行尾还原；
            # newline=""：不做任何行尾翻译，原样落盘（免「全文重写」的假 diff）
            out = new.replace("\n", eol) if eol != "\n" else new
            with doc.open("w", encoding="utf-8", newline="") as f:
                f.write(out)
            changed += 1
            print(f"  重写生成块: {doc.relative_to(root)}")
    return changed, skipped
