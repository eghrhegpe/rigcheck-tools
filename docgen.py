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

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import status_scan  # 机读真源：扫全树 → asset.json + 目录

# 块级：`<!-- auto:NAME -->` 独占一行 … `<!-- /auto -->` 独占一行
BLOCK_RE = re.compile(
    r"(?m)^(?P<open>[ \t]*<!--\s*auto:(?P<name>[\w-]+)\s*-->)[ \t]*\n"
    r"(?P<body>.*?)"
    r"^[ \t]*<!--\s*/auto\s*-->[ \t]*$",
    re.S,
)
# 行内：`<!--auto:NAME-->…<!--/auto-->`（**无空格**版，与块级不同形）
INLINE_RE = re.compile(
    r"(?P<open><!--auto:(?P<name>[\w-]+)-->)"
    r"(?P<body>.*?)"
    r"(?P<close><!--/auto-->)",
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
    import obj_peek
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
            return obj_peek.tri_only(str(best))
        except Exception:
            pass
    glbs = sorted(status_scan._mesh_files(asset_dir, ".glb"))
    if glbs:
        best = max(glbs, key=lambda f: _ver_rank(f.stem))
        try:
            import glb_gate
            return glb_gate.gate(str(best)).get("triangles")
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
            # 未出库：面数真源在原始生成件上（OBJ 优先，口径同 rigfit）
            tri = _source_tri(root / a["dir"])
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
        })
    return {"assets": assets, "doc": doc}


def _tool_counts(root: Path) -> tuple[int, int]:
    """(脚本总数, 其中 _ 开头临时脚本数)。入库数 = 总数 − 临时数。"""
    here = root / "_rigcheck"
    if not here.is_dir():
        here = Path(__file__).resolve().parent
    scripts = [p.stem for p in here.glob("*.py") if p.name != "__init__.py"]
    return len(scripts), sum(1 for s in scripts if s.startswith("_"))


# ── 各生成块的渲染 ──────────────────────────────────────────────────────────
def _fmt_num(v) -> str:
    return f"{v:,}" if isinstance(v, (int, float)) else "—"


def _render_assets_status(root: Path, truth: dict) -> str:
    """根 README 的「资产现状」表：资产|状态|三角面|骨数|交付 GLB 指针。"""
    rows = ["| 资产 | 状态 | 三角面 | 骨数 | 交付 GLB 指针 |",
            "|---|---|---|---|---|"]
    for a in truth["assets"]:
        st = a["status"] or "未出库"
        tri = _fmt_num(a["tri"])
        joints = _fmt_num(a["joints"]) if a["joints"] else "—"
        glb = f"`{a['glb_name']}`" if a["glb_name"] else "—"
        rows.append(f"| {a['dir']} | {st} | {tri} | {joints} | {glb} |")
    return "\n".join(rows)


def _render_assets_overview(root: Path, truth: dict) -> str:
    """docs/900 §四 的机器列：资产|阶段|asset_id|面/骨|交付指针。

    「下一步 / 备注」列是人写的判断（哪条 ADR 卡着），**不放进生成块**——
    见 900 里紧跟其后的人工表。
    """
    rows = ["| 资产 | 阶段 | asset_id | 面/骨 | 交付指针 |",
            "|---|---|---|---|---|"]
    for a in truth["assets"]:
        stage = f"S{a['pointer']}" if a.get("pointer") is not None else "—"
        aid = a["asset_id"] if a["asset_id"] and a["asset_id"] != "-" else "—"
        face = (f"{_fmt_num(a['tri'])}/{a['joints'] or '—'}"
                if a["tri"] else "—")
        ptr = f"`{a['glb_stem']}.*`" if a["glb_stem"] else "未绑骨，无 `asset.json`"
        rows.append(f"| {a['dir']} | {stage} | {aid} | {face} | {ptr} |")
    return "\n".join(rows)


def _render_tool_count(root: Path, truth: dict) -> str:
    """「N 个脚本 / M 入库 + K 临时」。"""
    total, tmp = _tool_counts(root)
    return f"{total} 个脚本 / {total - tmp} 入库 + {tmp} 临时"


def _render_tool_count_short(root: Path, truth: dict) -> str:
    total, _ = _tool_counts(root)
    return str(total)


# 生成块名 → (渲染函数, 期望所在文件的 glob 相对模式)
def _ledger_for(root: Path):
    """读锐评台账（不崩版）：返回 (doc, error_or_None)。见 critique_log.load 的 strict=False。"""
    import critique_log
    doc = critique_log.load(Path(root), strict=False)
    return doc, doc.get("_error")


_LEDGER_BROKEN = ("> ⚠ **锐评台账读不了，本表未生成**：`_rigcheck/reports/critique/ledger.json` "
                  "不是合法 JSON（{err}）。\n>\n> 修好它再跑 `python _rigcheck\\run.py table --write .`；"
                  "在此之前 `table --check` 会把这块报红——**这是数据坏了，不是文档过期**。")


def _render_critique_rounds(root: Path, truth: dict) -> str:
    """锐评台账的轮次索引表：轮次|日期|覆盖域|发现数|档位分布|状态分布。"""
    import critique_log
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
        import glbchunk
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


def _render_critique_open(root: Path, truth: dict) -> str:
    """未结清的锐评发现清单（挂起 / 待复核 / 线索）——**这是台账的真正用途**。"""
    import critique_log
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
    import critique_log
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
    import glb_uv_peek
    base = Path(root) / "_rigcheck" / "reports" / "uv"

    rows = ["| 资产 | GLB | rev | UV 岛 | 岛级 median px/m | 会糊岛（占表面%） | 大岛最糊 px/m | 材质 | 贴图尺寸 | 显存 MB | 主判词 |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    n = 0
    for rp in sorted(base.glob("*/*.json")):
        try:
            d = _json.loads(rp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or "uv_islands" not in d:
            continue
        isl = d.get("island_density") or {}
        desc = d.get("tex_desc") or "无"
        rev = d.get("rev")
        rev_s = rev if rev == glb_uv_peek.REV else f"⚠ {rev or '无 rev'}"
        blur = ("—" if isl.get("blurred_lt500") is None
                else f"{isl.get('blurred_lt500')}（{isl.get('blur_area_pct', 0)}%）")
        rows.append(f"| {rp.parent.name} | `{d.get('file', '—')}` | {rev_s} | {d.get('uv_islands')} "
                    f"| {isl.get('median', '—')} | {blur} | {isl.get('worst_major', '—')} "
                    f"| {d.get('materials')} | {desc} | {d.get('vram_mb', '—')} | {d.get('verdict_code', d.get('verdict', '—'))} |")
        n += 1
    if not n:
        rows.append("| （无 UV 读数，跑 `variant_scan.py --asset <目录>` 或 `glb_uv_peek.py x.glb --json …`） | — | — | — | — | — | — | — | — | — | — |")
    return "\n".join(rows)


GENERATORS = {
    "assets-status": (_render_assets_status, ("README.md",)),
    "assets-overview": (_render_assets_overview, ("docs/900-*.md",)),
    "tool-count": (_render_tool_count, ("docs/016-*.md",)),
    "tool-count-short": (_render_tool_count_short,
                          ("docs/README.md", "README.md")),
    "critique-rounds": (_render_critique_rounds, ("docs/critiques/README.md",)),
    "critique-open": (_render_critique_open, ("docs/critiques/README.md",)),
    "anim-summary": (_render_anim_summary, ("docs/003-PIPELINE.md",)),
    "critique-coverage": (_render_critique_coverage,
                           ("docs/critiques/README.md",)),
    "uv-census": (_render_uv_census, ("docs/139-*.md",)),
}

# 生成块的**真源**（仓库相对 glob）。用来判「现算为什么变空」——见 block_guard。
SOURCES = {
    "assets-status": ("_rigcheck/reports/status.json",),
    "assets-overview": ("_rigcheck/reports/status.json",),
    "tool-count": ("_rigcheck/*.py",),
    "tool-count-short": ("_rigcheck/*.py",),
    "critique-rounds": ("_rigcheck/reports/critique/ledger.json",),
    "critique-open": ("_rigcheck/reports/critique/ledger.json",),
    "critique-coverage": ("_rigcheck/reports/critique/ledger.json",),
    # 原声明带 `*/*/*/asset.json`（服装层台账），实测**全仓 0 命中且渲染器根本不读它**：
    # `_render_anim_summary` 走 status.json 的 `truth["assets"]` 顶层 `files.glb`，
    # 而 AGENTS 目录约定写「子目录旧副本一律删掉」、`1001` 把服装层读数放 `files.outfits`。
    # 声明一个恒 0 的源 = block_guard 的「真源命中数」在骗人（多源歧义在生成器侧的实例）。
    # 服装层指针的动作段数尚未进这块——挂 `1005` §七 余项，不在这里偷偷加行。
    "anim-summary": ("_rigcheck/reports/status.json", "*/asset.json"),
    "uv-census": ("_rigcheck/reports/uv/*/*.json",),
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
    "face_ratio",
}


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
    return f"«未知字段：{field}»"


# ── 块定位 / 应用 ──────────────────────────────────────────────────────────
def _targets(root: Path) -> list[Path]:
    """所有可能含生成块的文档（按 GENERATORS 的 glob 命中 + 全库扫一遍兜底）。"""
    out: list[Path] = []
    for pats in GENERATORS.values():
        for pat in pats[1]:
            out += sorted(root.glob(pat))
    # 兜底：任何含生成块记号的 md 都值得检查。
    # 跳过第三方/依赖目录（upstream 有 392 篇 md，与 toollint.SKIP_DIRS 同纪律，R10-F5）。
    skip_parts = {"_rigcheck", ".git", "upstream", "node_modules", "venv", ".venv"}
    for p in sorted(root.glob("**/*.md")):
        if skip_parts & set(p.parts):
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


def check(root: Path) -> tuple[list[str], list[str]]:
    """比对磁盘上的生成块与现算的块。返回 (problems, infos)。"""
    root = Path(root).resolve()
    truth = _truth(root)
    problems, infos = [], []
    # 台账坏 = 三个 critique 生成块的现算内容必然是「读不了」，此时「已过期」是连坐而非文档漂了；
    # 先单独报一条，省得有人去跑 table --write 把三张表真写成警告（修好 JSON 再写才复原）。
    _, led_err = _ledger_for(root)
    if led_err:
        problems.append(
            f"锐评台账 JSON 坏了（{led_err[:70]}）：auto:critique-rounds/open/coverage "
            f"三块本轮无法生成 → 先修 `_rigcheck/reports/critique/ledger.json` 再 `table --write`"
            f"（下面这三块的「已过期」是连坐，不是文档真漂了）")

    def _cmp(doc, label, have, want, inline: bool, blk: str | None = None):
        if _strip_src(have) == _strip_src(want):
            return
        rel = doc.relative_to(root)
        if blk is not None:
            why = block_guard(root, blk, have, want)
            if why:
                problems.append(
                    f"{rel}: 生成块 {label} **真源塌缩**（{why}）→ 本轮既不判过期也不写，"
                    f"先确认 `_rigcheck/reports/` 里的读数是否被删（docs/720 §七）")
                return
        if inline:
            problems.append(
                f"{rel}: 行内块 {label} 与实际不符"
                f"（文件里 {have.strip()!r}，实际 {want.strip()!r}）")
        else:
            problems.append(
                f"{rel}: 生成块 {label} 已过期"
                f"（磁盘 {len(have.splitlines())} 行 vs 现算 {len(want.splitlines())} 行）"
                f"→ 跑 `python _rigcheck\\run.py table --write`")
            infos.append(f"    现算首行: {want.splitlines()[0][:90]}")

    for doc in _targets(root):
        try:
            text = _normalize(_read(doc))
        except (OSError, UnicodeDecodeError):
            continue
        masked = _mask_code(text)
        hits = 0
        for m in BLOCK_RE.finditer(masked):
            hits += 1
            name = m.group("name")
            gen = GENERATORS.get(name)
            if gen is None:
                problems.append(f"{doc.relative_to(root)}: 未知生成块 auto:{name}")
                continue
            have = text[m.start("body"):m.end("body")]
            _cmp(doc, f"auto:{name}", have, _with_src(root, name, gen[0](root, truth)),
                 inline=False, blk=name)
        for m in INLINE_RE.finditer(masked):
            hits += 1
            name = m.group("name")
            gen = GENERATORS.get(name)
            if gen is None:
                problems.append(f"{doc.relative_to(root)}: 未知行内块 auto:{name}")
                continue
            have = text[m.start("body"):m.end("body")]
            _cmp(doc, f"auto:{name}", have, gen[0](root, truth), inline=True, blk=name)
        for m in FACT_RE.finditer(masked):
            hits += 1
            key = m.group("key").strip()
            want = _render_fact(root, truth, key)
            have = text[m.start("body"):m.end("body")]
            if have.strip() != want.strip():
                problems.append(
                    f"{doc.relative_to(root)}: fact 占位符 {key} 已过期"
                    f"（文件里 {have.strip()!r}，实际 {want.strip()!r}）"
                    f"→ 跑 `python _rigcheck\\run.py table --write`")
        # 裸占位符（没值 / 写错语法）：一定会被抓出来。
        # 只查**没被 FACT_RE 消费**的那些——否则正常占位符的开标记会被误报成裸的。
        consumed = [(m.start("open"), m.start("close")) for m in FACT_RE.finditer(masked)]
        for m in FACT_BARE_RE.finditer(masked):
            if any(s <= m.start() < e for s, e in consumed):
                continue
            problems.append(
                f"{doc.relative_to(root)}: 裸 fact 占位符 {m.group(0)!r}"
                f"（没有值也没有闭合标记 —— 写成了 <!--fact:...--> 却没有 <!--/fact-->）")
        # 记号在、却一个都没解析出来 = 静默失守（行尾/围栏屏蔽/语法写坏）。
        # 这一条正是 2026-11-29 那次 13 篇 CRLF 文档「doctor 全绿但其实没查」的护栏。
        # 只认「行首」的记号：正文里用反引号举例的 `<!-- auto:NAME -->`（AGENTS:70
        # 那种）是示例不是记号，不该红。
        if hits == 0 and re.search(r"(?m)^[ \t]*<!--\s*(?:auto:|fact:)", text):
            problems.append(
                f"{doc.relative_to(root)}: 行首有生成块记号，却一个都没解析出来"
                f"——被代码围栏屏蔽了；此时该文件的生成块**完全没在受检**"
                f"（table --check 会静默判绿）")
    return problems, infos


def write(root: Path, allow_shrink: bool = False) -> tuple[int, list[str]]:
    """把所有生成块按现算结果重写。返回 (改动的文件数, 因真源塌缩被跳过的块)。

    `allow_shrink=True` 才允许「数据行数掉一半以上」的覆盖——留给真正的资产退役，默认拒。
    """
    root = Path(root).resolve()
    truth = _truth(root)
    changed = 0
    skipped: list[str] = []
    for doc in _targets(root):
        try:
            raw = _read(doc)
        except (OSError, UnicodeDecodeError):
            continue
        if "auto:" not in raw and "fact:" not in raw:
            continue
        eol = _dominant_eol(raw)
        text = _normalize(raw)
        masked = _mask_code(text)

        def _block_repl(m):
            gen = GENERATORS.get(m.group("name"))
            if gen is None:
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
            if gen is None:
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
            rep = _inline_repl(m)
            if rep is not None:
                edits.append((m.start(), m.end(), rep))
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
