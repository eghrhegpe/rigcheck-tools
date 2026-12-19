"""docs_meta.py — 每篇 docs 的头部元数据 = 索引的**唯一人工位**（ADR-006 选 A）。

为什么翻方向：`docs/README.md` 那张全量清单原本 185 行**手写**，每篇正文里又各有一句自述——
同一个事实维护两处，于是台账 R7 一整轮都在抓手抄漂移（F2/F3/F7/F11/F12/F23/F24/F39）。
把「是什么 / 来源 / 状态 / 服役」搬到每篇文件头的四行引用块里，索引改由
`docgen` 的 `docs-index` 生成块从这些头拼出来：**人工位从 185 行表变成 185 篇各自的头**，
改哪篇只改哪篇，索引不可能再和正文打架。

头部形状（紧跟 H1，2026-12-17 起支持两套；旧四行继续兼容）：

```markdown
# 105 · 标题

> 摘要：这篇讲什么（旧标签「一句话」继续兼容）
> 服役：现役 | 证据 | 归档
> 来源：本机实跑 / B 站字幕 / 读码
> 状态：12-02 建
```

结构化头（试点，现役/判据/裁决优先；`类型` 可枚举，`主张` 硬限 160 字）：

```markdown
> 主张：一句可证伪的话
> 类型：判据 | 实测 | 负结果 | 裁决 | 教程 | 调研
> 前提：适用资产、版本、工具条件
> 证据：可复跑命令或读数路径
> 边界：未覆盖、已知反例、失效条件
> 服役：现役 | 证据 | 归档
> 状态：落地日期与补充
```

三态服役（判据在 ADR-006 §总则）：

| 值 | 含义 | 谁能引 |
|---|---|---|
| 现役 | 结论仍会改变行为（判据、口径、标准） | AGENTS / skill / 学习路径 / brief「该读」 |
| 证据 | 只对某次试验成立，数字是证据不是知识（`tutorial-map` 的 C 层） | 只在教程/文档里按号引出处 |
| 归档 | 结论已作废或被更完整的篇取代，留档可溯源 | 谁都不该当现值读 |

跑法：
`python _rigcheck\\infrastructure\\docs\\docs_meta.py --seed`（一次性：从现有索引表回填头部，幂等）
`python _rigcheck\\infrastructure\\docs\\docs_meta.py --check`（列缺头/非法服役；`docs_lint` 已并进去）
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

# 文件从 `_rigcheck/` 根下沉 3 层；ROOT 仍是「主仓根」（docs 在其下）。
ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs"
# 工具仓根（`_rigcheck/`）仍需进 sys.path，供底部直跑时 import rigcheck_util。
_TOOL_ROOT = str(Path(__file__).resolve().parents[2])
if _TOOL_ROOT not in sys.path:
    sys.path.insert(0, _TOOL_ROOT)

SERVICES = ("现役", "证据", "归档")
KEYS = ("摘要", "服役", "来源", "状态")
LEGACY_SUMMARY_KEYS = ("摘要", "一句话")
# 结构化头（2026-12-17 试点）：把「主张 / 前提 / 证据 / 边界」显式写出来，
# 旧四行头继续兼容，不做全仓一次性迁移。
STRUCTURED_KEYS = ("主张", "类型", "前提", "证据", "边界", "服役", "状态")
HEADER_TYPES = ("判据", "实测", "负结果", "裁决", "教程", "调研")
_HDR_KEYS = ("主张", "类型", "前提", "边界", "摘要", "一句话", "服役", "证据", "来源", "状态")

# 头部键的四种常见写法都要认（2026-12-08 实测口径）：
#   `> 一句话：`（规范）／`> **一句话**：`／`> **一句话：**`／`- 一句话：`
# 值两侧的 `**` 一并剥掉。早先只认 `> key：` 时，加粗写法会被判「缺头」，
# 而报错信息只说缺、不说它其实认不出——写在别处的同一个键就白写了。
_HDR_RE = re.compile(
    r"^(?:>|[-*])?\s*(?:\*\*)?(?P<key>" + "|".join(_HDR_KEYS) + r")(?:\*\*)?"
    r"\s*[：:]\s*(?:\*\*)?(?P<val>.*)$")
HEAD_WINDOW = 20        # 头只认 H1 之后这 20 行内，正文深处的引用块不算头


def _write_preserve_eol(path: Path, text: str):
    """写回文件，按**原主导行尾**还原（R38-F29）。

    Path.write_text(encoding="utf-8") 默认 newline=None → Windows 上把 `\n` 翻译成 `\r\n`，
    LF 文件被整体改写成 CRLF，`git diff` 变成全文重写——真改动被几百行假 diff 淹没。
    原文件行尾从磁盘现读（in-memory text 已被 read_text 归一化成 `\n`，不能用来判）。
    与 docgen._dominant_eol 同判据，但不 import docgen（避免 docgen→docs_meta→docgen 循环）。
    """
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        raw = f.read()
    crlf = raw.count("\r\n")
    lf = raw.count("\n") - crlf
    eol = "\r\n" if crlf > lf else "\n"
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write(text.replace("\n", eol) if eol != "\n" else text)


def headers_of(text: str) -> dict:
    """取 H1 之后 `HEAD_WINDOW` 行内第一段元数据块（`> key：value`，容忍加粗/列表写法）。

    两个边界是刻意的（都有快照，见 `test_docs_meta.py`）：
    - **只认头部窗口（H1 之后 `HEAD_WINDOW` 行，或文件开头 `HEAD_WINDOW` 行）**：
      正文深处的引用块不算头，否则「文件里有一句 `> 状态：`」就能让缺头的文档白通过。
      窗口从**文件开头**算也必要：79x 这一批把四行写在 H1 **之上**（前置元数据风格），
      只认 H1 之后会把它们整批误判成缺头（2026-12-08 实测 6 篇）。
    - **块内最多隔 1 个空行**：连写是规范，隔一行多半是排版手误，仍认；
      隔两行以上就当作块结束——再往下捞会把正文列表当元数据。
    """
    lines = text.splitlines()
    h1 = next((i for i, line in enumerate(lines) if line.startswith("# ")), None)
    limit = min(len(lines), (h1 + HEAD_WINDOW) if h1 is not None else HEAD_WINDOW)
    out = {}
    blanks = 0
    for line in lines[:limit]:
        s = line.strip()
        if not s:
            if not out:
                continue           # H1 与头之间的空行属正常排版
            blanks += 1
            if blanks > 1:
                break
            continue
        m = _HDR_RE.match(s)
        if not m:
            if out:
                break              # 遇到第一行非元数据正文，块结束
            continue               # 头之前的副标题/分隔线不妨碍继续找
        blanks = 0
        val = m.group("val").strip().rstrip("**").strip()
        out.setdefault(m.group("key"), val)
    return out


def is_structured(h: dict) -> bool:
    """头部是不是结构化口径（出现主张/类型即按结构化规则校验；旧头里的边界行不算）。"""
    return "主张" in h or "类型" in h


def claim_of(h: dict) -> str:
    """索引「是什么」列的唯一来源：结构化用「主张」，旧头回落「摘要」（兼容旧标签「一句话」）。"""
    return (h.get("主张") or h.get("摘要") or h.get("一句话") or "").strip()


def evidence_of(h: dict) -> str:
    """索引「来源」列的唯一来源：结构化用「证据」，旧头回落「来源」。"""
    return (h.get("证据") or h.get("来源") or "").strip()


def missing_keys(h: dict) -> list:
    """按头部所属口径返回缺失字段；混写两套字段会被判缺键。"""
    if is_structured(h):
        return [k for k in STRUCTURED_KEYS if not h.get(k)]
    out = []
    if not any(h.get(k) for k in LEGACY_SUMMARY_KEYS):
        out.append("摘要")
    out += [k for k in ("服役", "来源", "状态") if not h.get(k)]
    return out


def placeholder_fields(h: dict) -> list:
    """结构化头的实质字段不能拿 `—`/`?`/过短占位糊弄。"""
    if not is_structured(h):
        return []
    out = []
    for k in ("前提", "证据", "边界"):
        v = (h.get(k) or "").strip()
        if len(v) < 4 or re.fullmatch(r"[\s\-—?？]+", v):
            out.append(k)
    return out


def iter_docs(docs_dir: Path | None = None):
    base = docs_dir or DOCS
    for p in sorted(base.glob("*.md")):
        yield p, p.read_text(encoding="utf-8", errors="replace")


def validate(docs_dir: Path | None = None) -> tuple[list, list]:
    """→ (problems, infos)。缺头 / 服役值非法 / 一句话是占位符都算问题。"""
    problems, infos = [], []
    for p, text in iter_docs(docs_dir):
        if p.name == "README.md":
            continue          # 索引自身不是被索引对象
        h = headers_of(text)
        miss = missing_keys(h)
        if miss:
            problems.append(f"{p.name}：缺头部元数据 {miss}（写法见 _rigcheck/infrastructure/docs/docs_meta.py 头注释）")
            continue
        if h["服役"] not in SERVICES:
            problems.append(f"{p.name}：服役 `{h['服役']}` 不在 {SERVICES}")
        claim = claim_of(h)
        if len(claim) < 6:
            problems.append(f"{p.name}：主张/一句话过短（{claim!r}），索引会没信息量")
        if is_structured(h) and h["类型"] not in HEADER_TYPES:
            problems.append(f"{p.name}：头部类型 `{h['类型']}` 不在 {HEADER_TYPES}")
        ph = placeholder_fields(h)
        if ph:
            problems.append(f"{p.name}：结构化头字段 {ph} 为空/占位（需写出实际前提、证据或边界）")
        if not ph and re.fullmatch(r"[\s\-—?]*", evidence_of(h)):
            infos.append(f"{p.name}：证据/来源为空/占位，建议补「本机实跑/读码/外部字幕」之一")
    return problems, infos


# ── 一次性回填：从 docs/README.md 的现有手写表搬进各篇头部 ───────────────────
_ROW_RE = re.compile(r"^\|\s*\[`(?P<file>[^`]+)`\]\([^)]+\)\s*\|\s*(?P<what>.*?)\s*\|\s*(?P<src>.*?)\s*\|\s*(?P<st>.*?)\s*\|\s*$")


def bullet_rows(readme_text: str) -> dict:
    """「按用途读」长条里的 `→ \\`NNN-xxx.md\\`（描述）` 形态 → {文件名: 描述}。

    9 篇只在长条里出现、不在表里（如 197/204/218/219/1004），用长条的括号说明当一句话，
    比从正文首段硬抠靠谱——那 9 篇的正文开头是「触发：…」叙事，不是结论。
    """
    out = {}
    for m in re.finditer(r"`(\d{3,4}-[\w\-]+\.md)`（([^）]{6,})）", readme_text):
        out.setdefault(m.group(1), m.group(2).strip())
    return out


def index_rows(readme_text: str) -> dict:
    """索引 / 生成块 → {文件名: (是什么, 来源, 状态)}。

    同时吃两种形状：手写的 4 列表（旧，seed 的输入）与 `docs-index` 生成的 5 列表（多一列服役）——
    反解一致才证明「生成块 ↔ 头部」可往返，`table --write` 不会两轮之间自抖。
    """
    out = {}
    for line in readme_text.splitlines():
        ln = line.strip()
        if not (ln.startswith("|") and ln.count("|") >= 5):
            continue
        cells = [c.strip() for c in ln.strip("|").split("|")]
        m = re.match(r"^\[`([^`]+\.md)`\]\(", cells[0])
        if not m:
            continue
        rest = cells[1:]
        if len(rest) >= 4:          # 是什么 | 服役 | 来源 | 状态
            what, src, st = rest[0], rest[-2], rest[-1]
        elif len(rest) == 3:        # 是什么 | 来源 | 状态
            what, src, st = rest
        else:
            continue
        out.setdefault(m.group(1), (what, src, st))
    return out


def _index_rows_legacy(readme_text: str) -> dict:
    ROW = re.compile(r"^\|\s*\[`(?P<file>[^`]+)`\]\([^)]+\)\s*\|\s*(?P<what>.*?)\s*\|\s*(?P<src>.*?)\s*\|\s*(?P<st>.*?)\s*\|\s*$")
    out = {}
    for line in readme_text.splitlines():
        m = ROW.match(line.strip())
        if m and m.group("file") not in out:
            out[m.group("file")] = (m.group("what"), m.group("src"), m.group("st"))
    return out


# 服役分族表（ADR-006 §总则 的机器版；判据一律**可枚举、可审计**，不做关键词猜测——
# 上一版按「正文出现几次 viewer」判定，把 1005 这种普查件误判成证据档案，误判即失真）。
# 与 `tutorial-map` §四 同源：C 层证据档案 = 逐资产试验段 + 查看器施工日志 + 性能/台账专项 + 调研留档。
VIEWER_LOG = {105, 106, 140, 141, 142, 146, 151, 152, 154, 155, 158, 159, 160, 161, 162, 163,
              164, 165, 166, 167, 169, 193, 196, 197, 198, 199, 202, 203, 204, 208, 209, 211, 212, 213}
PERF_LEDGER = {181, 188, 189, 191, 194}
SURVEY = {6, 144, 145, 147}
# tutorial-map §四 点名从 C 层捞回的判据篇 + 作废标记本身是活判据的件 → 保持现役
# 200 段也有 700 段那种「通用件漂进资产段」的历史漂移（214–221 是治理/工具账、210 是贴图审核路线）
# ——按段位一刀切会把**定义口径的篇**标成证据档案，brief 就不再推它了。
FORCE_ACTIVE = {184, 192, 195, 170, 171, 706, 707, 709, 712, 717, 705, 704, 720, 721,
                210, 214, 215, 216, 217, 218, 219, 220, 221,
                1000, 1001, 1002, 1003, 1004, 1005, 1006}
# 200 段（丛雨）只点名 200/201：202 起是查看器施工，不属逐资产试验
ASSET_TRIAL_200 = {200, 201}


_ACTIVE_CACHE: set[str] | None = None


def _active_names() -> set[str]:
    """ACTIVE.md 里点名的文档（活性层）。文件不存在时返回空集。"""
    global _ACTIVE_CACHE
    if _ACTIVE_CACHE is None:
        p = DOCS.parent / "ACTIVE.md"
        try:
            t = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            _ACTIVE_CACHE = set()
        else:
            names = set()
            for pat in (r"\]\(([^)]+?\.md)\)", r"`(docs/[^`]+?\.md)`"):
                names |= {Path(m.group(1)).name for m in re.finditer(pat, t)}
            _ACTIVE_CACHE = names
    return _ACTIVE_CACHE


def service_default(name: str, what: str = "", text: str = "", active: set[str] | None = None) -> str:
    """→ 现役 / 证据（归档只由人工点，机器永不自动判死）。

    2026-12-08 收口：默认值翻成「证据」，只有两条路能标「现役」——
    ① `ACTIVE.md` 点名的必读；② `001–099` 核心手册段。其余一律证据。
    新文档不再默认领「现役」，旧值不批量回写，靠自然衰减。

    分族（`docs/README.md` §收录规则 的段位 + ADR-006 的族表）：
    - 逐资产试验：200 段点名 200/201（丛雨）+ 300–699 整段（茉子/芳乃/小春/芦花）= 证据；
      **700 段例外**：`703+` 是漂移进来的通用工具件（docs/README 收录规则已注明），不算资产证据；
      **200 段同病**：202 起是查看器施工与治理账，按下面的名单族判、不按段位一刀切；
    - 查看器施工日志 / 性能台账专项 / 调研留档 三族按枚举名单 = 证据；
    - 其余（001–099 手册、100–199 通用方法、1000+ 通用续段、900 总览）= 现役。
    """
    act = _active_names() if active is None else active
    if name in act:
        return "现役"
    m = re.match(r"(\d+)", name)
    if not m:
        return "证据"
    n = int(m.group(1))
    return "现役" if n < 100 else "证据"


def reclass(docs_dir: Path | None = None, dry: bool = False):
    """只重写 `> 服役：` 一行（分族表改了以后重刷），不动其它头部。"""
    base = docs_dir or DOCS
    changed = []
    for p, text in iter_docs(base):
        if p.name == "README.md":
            continue
        h = headers_of(text)
        if "服役" not in h:
            continue
        want = service_default(p.name)
        if want == h["服役"]:
            continue
        new = re.sub(r"(?m)^(>\s*服役\s*[：:]\s*).*$", rf"\g<1>{want}", text, count=1)
        if not dry:
            _write_preserve_eol(p, new)  # R38-F29：按原行尾写回，避免 LF 文件被全文改写
        changed.append((p.name, h["服役"], want))
    return changed


def archive(names: list[str], superseded_by: str, docs_dir: Path | None = None,
            dry: bool = False) -> list[tuple[str, str]]:
    """R34-F5：把指定文档转入「归档」态，并在「状态」行追加取代者指针。

    判据（ADR-006 §总则「归档」）：结论已作废或被更完整的篇取代。
    用法：docs_meta.py --archive 125 --superseded-by 172 [--dry-run]
    归档后任何人都**不该把它当现值读**——被谁取代写进状态行，溯源闭环。
    """
    base = docs_dir or DOCS
    done = []

    def _resolve(n: str):
        """编号/文件名双口径：`125` → docs/125-facing_axis_*.md；带 .md 直取。"""
        if n.endswith(".md"):
            return base / n
        hits = sorted(base.glob(f"{n}-*.md")) or sorted(base.glob(f"{n}_*.md"))
        return hits[0] if hits else None

    for name in names:
        p = _resolve(name)
        if p is None or not p.is_file():
            print(f"× 找不到 {name}（编号或文件名），跳过")
            continue
        name = p.name
        text = p.read_text(encoding="utf-8", errors="replace")
        h = headers_of(text)
        if not h.get("服役"):
            print(f"× {name} 缺头部元数据，先 --seed 再归档")
            continue
        if h["服役"] == "归档":
            continue
        new = re.sub(r"(?m)^(>\s*服役\s*[：:]\s*).*$", r"\g<1>归档", text, count=1)
        if superseded_by:
            rp = _resolve(superseded_by)
            if rp is None or not rp.is_file():
                print(f"× 取代者 {superseded_by} 不在 docs/，拒绝写入死指针")
                continue
            ref = rp.name
            # 状态行追加「被 X 取代」；已有追加就跳过（幂等）
            if "被 `" + ref + "` 取代" not in new:
                new = re.sub(r"(?m)^(>\s*状态\s*[：:]\s*.*)$",
                             rf"\g<1>（被 `{ref}` 取代，{superseded_by} 为现值）", new, count=1)
        if not dry:
            _write_preserve_eol(p, new)  # R38-F29：按原行尾写回
        done.append((name, h["服役"]))
    return done



def first_sentence(text: str) -> str:
    """索引表里没行时的兜底：取 H1 之后第一段的第一句（≤110 字），去掉加粗与代码标记。"""
    lines = text.splitlines()
    buf = []
    started = False
    for ln in lines:
        s = ln.strip()
        if not started:
            if s.startswith("# "):
                started = True
            continue
        if not s or s.startswith((">", "|", "#", "```", "---")):
            if buf:
                break
            continue
        buf.append(s)
    para = " ".join(buf)
    para = re.sub(r"\*\*|`", "", para)
    para = re.split(r"[。；;]\s", para)[0] if para else ""
    return para[:110].rstrip("，,、 ")


def seed(docs_dir: Path | None = None, readme: Path | None = None, dry: bool = False):
    """把索引表里的三列写进各篇头部；已有头部不动（幂等，可反复跑）。

    索引里找不到行的（历史上只写在「按用途读」长条里，不在表内）走 `first_sentence` 兜底，
    来源/状态给保守默认值，并在返回值里单列出来让人复核一句话是否达意。
    """
    base = docs_dir or DOCS
    rm = readme or (base / "README.md")
    rows = index_rows(rm.read_text(encoding="utf-8", errors="replace"))
    blines = bullet_rows(rm.read_text(encoding="utf-8", errors="replace"))
    added, skipped, nomatch = [], [], []
    for p, text in iter_docs(base):
        if p.name == "README.md":
            continue
        if claim_of(headers_of(text)):
            skipped.append(p.name)
            continue
        if p.name in rows:
            what, src, st = rows[p.name]
        elif p.name in blines:
            what, src, st = blines[p.name], "本机实跑", "—"
            nomatch.append(p.name)
        else:
            what = first_sentence(text) or p.stem
            src, st = "本机实跑", "—"
            nomatch.append(p.name)
        svc = service_default(p.name, what, text)
        lines = text.splitlines()
        at = 0
        for i, ln in enumerate(lines):
            if ln.startswith("# "):
                at = i + 1
                break
        block = [f"> 摘要：{what}", f"> 服役：{svc}", f"> 来源：{src or '本机实跑'}", f"> 状态：{st or '—'}"]
        new = lines[:at] + [""] + block + lines[at:]
        # H1 后原本紧跟空行的，去掉重复空行
        new = re.sub(r"\n{3,}", "\n\n", "\n".join(new) + ("\n" if text.endswith("\n") else "")).splitlines()
        if not dry:
            _write_preserve_eol(p, "\n".join(new) + "\n")  # R38-F29：按原行尾写回
        added.append((p.name, svc))
    return {"added": added, "skipped": skipped, "nomatch": nomatch}


def render_index(rows_by_file: dict) -> str:
    """docs-index 生成块正文：按编号排序的 markdown 表。"""
    def key(item):
        name = item[0]
        m = re.match(r"(\d+)", name)
        return (int(m.group(1)) if m else 10 ** 9, name)
    out = ["| 文档 | 主张 | 服役 | 证据 | 状态 |", "|---|---|---|---|---|"]
    for name, h in sorted(rows_by_file.items(), key=key):
        out.append(f"| [`{name}`]({name}) | {claim_of(h)} | {evidence_of(h)} | {h['状态']} |")
    return "\n".join(out)


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if "--archive" in argv:
        i = argv.index("--archive")
        names = []
        for a in argv[i + 1:]:
            if a.startswith("--"):
                break
            names.append(a)
        sb = dict(zip(argv[::2], argv[1::2])).get("--superseded-by")
        if not names:
            print("用法：docs_meta.py --archive <文件名...> --superseded-by <取代者编号>")
            return 2
        done = archive(names, sb or "", dry="--dry-run" in argv)
        print(f"归档{'（未落盘）' if '--dry-run' in argv else ''}：{len(done)} 篇 → "
              + ", ".join(n for n, _ in done))
        return 0
    if "--reclass" in argv:
        ch = reclass(dry="--dry-run" in argv)
        from collections import Counter
        print(f"服役重判{'（未落盘）' if '--dry-run' in argv else ''}：改动 {len(ch)} 篇 → "
              f"{dict(Counter(f'{a}→{b}' for _, a, b in ch))}")
        for n, a, b in ch[:20]:
            print(f"  {n}: {a} → {b}")
        return 0
    if "--seed" in argv:
        r = seed(dry="--dry-run" in argv)
        from collections import Counter
        print(f"回填 {'（未落盘）' if '--dry-run' in argv else ''}：新写头部 {len(r['added'])} 篇 · "
              f"已有头部跳过 {len(r['skipped'])} 篇 · 索引里找不到行 {len(r['nomatch'])} 篇")
        print("  服役分布:", dict(Counter(s for _, s in r["added"])))
        if r["nomatch"]:
            print(f"  索引表无行、走「按用途读」长条或正文首段兜底的 {len(r['nomatch'])} 篇（请人工核一句话）:")
            print("   ", " ".join(r["nomatch"][:12]))
        return 0
    problems, infos = validate(DOCS if "--all" not in argv else DOCS)
    for i in infos:
        print(f"· {i}")
    for p_ in problems[:40]:
        print(f"× {p_}")
    if len(problems) > 40:
        print(f"… 共 {len(problems)} 条，只列前 40")
    print(f"\ndocs-meta：{len(problems)} 个问题 / {len(infos)} 条提醒")
    return 1 if problems else 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio; ensure_utf8_stdio()   # GBK 控制台下 ✓⚠→ 抛 UnicodeEncodeError（docs/143 修复 #6）
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        raise SystemExit(0)
    sys.exit(main())
