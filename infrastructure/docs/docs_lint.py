"""docs_lint.py — 文档层一致性 lint：引用悬空 / README 收录缺失 / 分发表指向不存在

    python _rigcheck\\run.py docslint .

为什么存在：docs 是这个仓库的记忆，而记忆的第一杀手是「指着一个不存在的东西说得斩钉截铁」。
`status` 的 scan_md_pointers 已经管资产路径（X/绑定成品/y.glb 这类），这里补它不管的三层：
① docs 内部互引的文件名（`602`、`200-ch_...md`）指到的文档必须存在；
② README 全量清单 ↔ docs/*.md 双向收录（新文档忘挂索引=写给自己看的）；
③ run.py STAGE_DOCS 阶段分发表 + brief「该读」指向的文档必须存在——分发列表是手维护的，
   文件改名/重号后它会静默指向空气。
只查「指到的东西存不存在」，不判内容对错（内容裁决是 106 那次「v7 全部对」教训，机器替不了）。
"""
import os as _os, sys as _sys
_ROOT = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
for _p in (_ROOT, _os.path.dirname(_os.path.abspath(__file__))):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
from infrastructure.registry import slots
from core.gitdiff import added_line_numbers

import os
import re
from pathlib import Path

from rigcheck_util import LOGICAL_TOOL_PREFIX_SLASH, asset_dir_candidates, auto_bind_root, run_capture, git_argv  # 账本/说明分仓（2026-12-03）
from rigcheck_util import reports_root, effective_tool_root, tool_repo_root  # 读数/脚本在工具仓，不随 --path 资产根漂（2026-12-04 docs/753）

# 引用形态两种：反引号里的编号/文件名（`602`、`105-defect_viewer_2026-11-28.md`），
# 以及不带反引号的完整文件名。裸数字（表格里的 3,493、正文「105 个」）不算引用——
# lint 的信任比覆盖重要：宁可漏几条马虎引用，不产假阳性。
RE_REF_BT = re.compile(r"`((?:\d{3}|1\d{3})(?:-[\w\-]+)?(?:\.md)?)`")
RE_REF_FILE = re.compile(r"(?<![\w\-/.])((?:\d{3}|1\d{3})-[A-Za-z0-9_][\w\-]*\.md)(?![\w\-])")
RE_DOCS_PATH = re.compile(r"docs[\\/]([\w\-./]+\.md)")
RE_SCRIPT = re.compile(r"_rigcheck[\\/]([\w\-]+\.py)")
RE_STAGETOK = re.compile(r"^(?:\d{3}|1\d{3})(-[\w\-]+)?$")   # 分发表 token 合法形态（小节号 2.2 之类不算）

_NUMERIC_NAME = re.compile(r"^(\d{3,4})-")
_DATED_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}-")
_YEAR_LIKE = re.compile(r"^(?:19|20)\d{2}-")


def num_prefix(filename: str) -> str | None:
    """文档名的**段编号**；日期前缀不算编号（`2026-12-08-x.md` 不是编号 2026）。

    2026-12-08 实测：编号段封盘后新文档走 `YYYY-MM-DD-<topic>`，撞号检查用
    `^\\d{3,4}-` 裸正则会把两篇同日文档读成「编号 2026 撞成 2 篇」的假红。
    「什么算编号」只有这一份定义，撞号检查与编号索引都走它。
    """
    if _DATED_NAME.match(filename) or _YEAR_LIKE.match(filename):
        return None
    m = _NUMERIC_NAME.match(filename)
    return m.group(1) if m else None


def name_complies(filename: str) -> bool:
    """docs 命名规范：三位/四位编号，或 `YYYY-MM-DD-<topic>.md`（编号段封盘后的新形态）。

    纯函数，便于现状快照（`test_docs_lint_naming.py`）。判断分三种：
    ① `19xx/20xx-` 开头的一律按日期处理，必须是 `YYYY-MM-DD-<topic>` 完整形态
       ——否则 `2026-12-08.md`（缺 topic）和 `2026-1-8-plan.md`（没补零）会被
       `^\\d{3,4}-` 当成四位编号放过，这类半成品一旦进索引就无法自解释是什么；
    ② 其余三位/四位编号（`105-` / `1018-`）放行；
    ③ 没有编号也不是日期 → 不合规。
    """
    stem = filename[:-3] if filename.endswith(".md") else filename
    if _YEAR_LIKE.match(stem):
        return bool(_DATED_NAME.match(stem))
    return bool(_NUMERIC_NAME.match(stem))  # 有编号即合规


# 证据指针（读数 dump）：`_rigcheck/reports/xxx.json` / `reports/xxx.json`。
# 2026-12-02 加（R35-F4）：docs/219 立了「料（可重跑 dump）不进库、账才进库」的判据，
# 于是文档里引用的 reports/*.json 会随清理消失——指针一死，那条结论就只剩一句断言，
# 读者无从判断它与另一条矛盾结论哪条作废（这正是「左右互搏」的机制性来源之一）。
# 本条只查**存在性**，不判结论对错；不存在的读数指针要么重跑补证，要么把结论降级为「已转述」。
#
# 只认「指针形态」：反引号包裹，或行内明确说「读数落/证据/报告在」；
# 排除两类假阳性（实测各 3+ 处）：
#   ① 文件名举例（`reports/gate.json` 的 "root" 字段、绝对路径统计里的文件名）——不是指针；
#   ② 命令参数（`--out-json reports/gen/x.json`、`--out reports/x.png`）——产物本就不在盘。
RE_EVIDENCE_PTR = re.compile(r"`(?:_rigcheck/)?reports/([\w\-./]+\.(?:json|png|txt)|[\w\-./]+/)`")
RE_EVIDENCE_CTX = re.compile(r"(?:读数落|证据|报告在|读数在|输出到)\s*`?(?:_rigcheck/)?reports/([\w\-./]+\.(?:json|png|txt)|[\w\-./]+/)")
# 命令行形态：`--out-json reports/x.json` 之类，产物不在盘是正常的
RE_EVIDENCE_ARG = re.compile(r"--[\w\-]*(?:out|json|out-json|outdir)[=\s]+(?:_rigcheck/)?reports/")
# 规则/口径语境的第三类假阳性（2026-12-08 实测）：`--register 只认 reports/bindgate/`、
# `docs/、/tmp 一律拒`——路径在这里是**命名约定与白名单**，不是「去这儿看读数」。
# 判据只认这种明确限定范围的说法；单独出现「口径」不算，否则真指针会借"口径"逃检。
RE_EVIDENCE_RULE = re.compile(r"只认|一律拒|白名单|纳入白名单|落点口径")
# 本篇自己声明过的活路径（含 `.work/trials/…` 这类不在 reports 下、但确实在盘的料）。
RE_BACKTICK_FILE = re.compile(r"`([^`\s]+\.(?:json|png|txt))`")
# 现役文档的 `.work/` 临时读数（2026-12-08 加）：`.work` 会被清，只给现役文档上闸，
# 证据类老文档里的死指针是档案常态。花括号列表由函数里排除（不是真路径）。
RE_WORK_PTR = re.compile(r"`((?:_rigcheck/)?\.work/[\w\-./*]+\.(?:json|png|txt))`")

# 假阳性白名单（实测逐条核过）：占位示例 / 正文拿文件名讲字段而非指路
EVIDENCE_EXAMPLE = {"xxx.json", "xxx.png", "xxx.txt", "xx.json", "xx.txt",
                    "x.json", "x.png", "x.txt"}
EVIDENCE_BY_NAME = {"gate.json", "pmx_survey.json"}

# **兄弟裸名指针**（2026-12-02 实测补的盲区，R37）
#
# 上一版只认带 `reports/` 前缀的指针，于是文档里这种写法**闸门完全看不见**：
#     - 读数：`_rigcheck/reports/ch_congyu_deform.json`、`congyu_seam_v3.json`、`ch_congyu_anim.json`
# 后两个是**同一份读数清单里的兄弟**（没重复写目录），读者照样要点开——
# 点不开就是死链，一样是「结论失去可复核性」。实测这类死链 5 处（docs/201 ×3、docs/214 ×2）。
#
# 认法：行内同时出现 reports 指针时，把它旁边的裸文件名按**同一份清单**解析：
#   · 目录型指针 `reports/e1/` → 该目录下的同名文件；
#   · 文件型指针 `reports/ch_congyu_deform.json` → `reports/` 根下的同名文件；
#   · 再兜一层：全仓递归按 basename 找（`reports/defect/<资产>/x.json` 这类深层件也算活）。
# 找不到 → 死链候选。
#
# ⚠ 只在**同一行有 reports 指针**时才认裸名——否则 `asset.json` / `contract.json`
#   这类通用名会被全仓误判成死链（实测这类通用名满仓都是）。
RE_BARE_SIBLING = re.compile(r"`([\w\-.]+\.(?:json|png|txt))`")

# 自陈豁免（2026-12-02，R35-F4 收口时加的机器侧冻结名单 → 本轮改为读者可见口径）。
#
# 背景：按 docs/219 的账/料判据，料（探针可重跑的 dump）不进库，且 219 的清理把
# **文件本身也删了**（不是「出库但本机还在」）——所以 docs 里写死的 `reports/x.json`
# 会变成既不在库也不在本机的死链。实测 42 条 / 28 篇。
#
# 冻结名单的问题：机器侧豁免了，**读者看到的还是死指针**——按图索骥扑空，
# 且读者无从知道那条结论还该不该信。所以改成**文档自陈**：文档必须在指针所在行
# 明说该读数已出库/已转述，闸门才认；读者与机器读的是同一句话。
#
# 判据：指针所在**行**（或紧邻的前一行）出现下列任一自陈措辞即豁免。
# 措辞表是白名单式——新增措辞要在这里登记，登记前一律红（防止自陈被滥用成万能钥匙）。
RE_SELF_DECLARED = (
    "已出库", "按 docs/219", "按 219", "料不进库",
    "已转述", "不再在库", "已清理", "已删除", "已随 219", "已随 docs/219",
    "读数已删", "文件已删", "机读读数已",
)
# 自陈豁免**只对本文档生效**，且要求该文档的指针行自己能说清——不接受「别处有说明」。
RE_SELF_DECLARED_WINDOW = 2   # 指针行 + 前 1 行

# 存量死证据指针基线（2026-12-02，R35-F4 引入 → **R37 已退休**）。
#
# 历史：按 docs/219 的账/料判据，料（探针可重跑的 dump）不进库，
# 且 219 的清理**连文件一起删了** → docs 里写死的 `reports/x.json` 变成死链。
# 当时引入机器侧冻结名单兜住 42 条存量（只减不增，销一条少一条）。
#
# ⚠ 2026-12-02（R37）：**本名单已清空并退休**。
# 机器侧名单有个结构性问题：它豁免了机器，**读者看到的还是死指针**——
# 按图索骥扑空，且读者无从知道那条结论还该不该信。
# 换成「文档正文自陈」后，机器与读者读的是**同一句话**，
# 42 条存量逐条销成 ① 改指活着的替代读数 ② 正文自陈「已出库/已转述」。
#
# 实测销账路径（复核命令）：
#     python _rigcheck/dead_evidence_report.py       # 存量债清单
#     python _rigcheck/dead_evidence_report.py --json
# 销完 = 清单里 `not_self_declared` 归零。此后**不再有基线**——
# 新增死指针一律出红（docslint 第 ⑤ 条），由文档自己负责说清为什么点不开。
DEAD_EVIDENCE_BASELINE = frozenset()

# 「证据盘不完整」时被跳过的指针（只给计数，不落基线）。
_SKIPPED_EVIDENCE: list = []
_DEAD_EVIDENCE: list = []   # [(doc, ptr)]：死证据指针存量债（体检，不判红）


def evidence_partial() -> bool:
    """CI 上只 clone 了账仓（1676 件 / 18MB），本机的 `.work/` 与大件料都不在里面。

    这时第 ⑤ 条的「指针不存在」判的不是文档欠账，而是「这台机器没那份读数」——
    按 docs/219 料（可重跑 dump）本来就不进库。开关由 `ci.yml` 显式给出，
    本机 pre-commit **不开**，所以红线仍在作者自己的机器上生效；
    CI 侧照旧打印被跳过的条数，不许静默（与 toollint `--since` 同一取向：
    闸要能跑，能跑才有人信；静默变绿才是真事故）。
    """
    return os.environ.get("RIGCHECK_EVIDENCE_PARTIAL") == "1"


def _doc_index(docs: Path) -> dict:
    """编号 / stem / 完整文件名 → 文件名。"""
    idx = {}
    for p in sorted(docs.glob("*.md")):
        num = num_prefix(p.name)
        if num:
            idx.setdefault(num, p.name)
        idx[p.stem] = p.name
        idx[p.name] = p.name
    # 2026-12-09 代际归档（D13）：归档件的编号仍算「存在」——砍的是「每篇都要进全量清单」
    # 这条登记义务，不是知识本身。否则一次归档会让正文里上百处 `` `203` `` 全变「引用没有
    # 对应文档」（实测 39→306）。值写相对 docs 的路径，回查时能直接点开。
    for p in sorted(docs.glob("_archive/**/*.md")):
        if p.name == "INDEX.md":
            continue
        rel = p.relative_to(docs).as_posix()
        num = num_prefix(p.name)
        if num:
            idx.setdefault(num, rel)
        idx.setdefault(p.stem, rel)
        idx.setdefault(p.name, rel)
    return idx


def _resolve(token: str, idx: dict) -> str | None:
    t = token.strip().removesuffix(".md")
    if t in idx:
        return idx[t]
    # "003-S1" 这类「编号-节名」写法回落到编号本身（人写的是 doc 003 的 S1 节）
    m = re.match(r"^(\d{3,4})-", t)
    if m:
        return idx.get(m.group(1))
    return None


def _line_bounds(text: str, pos: int) -> tuple[int, int]:
    """pos 所在行的 [起, 止)。"""
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    if end < 0:
        end = len(text)
    return start, end


def _self_declared(text: str, pos: int, ptr: str) -> bool:
    """这个指针本身有没有「自陈已出库/已转述」。

    读者与机器读同一句话：文档自己说清了这条读数不在盘了，闸门就不该再报它，
    而读者也能在同一行看到「为什么点不开」。措辞表是白名单（RE_SELF_DECLARED），
    新增措辞必须先登记，登记前一律红——防止自陈被滥用成万能钥匙。

    **必须逐指针判定**（2026-12-02 实测修的错）：一行里出现两个指针时，
    只有一个自陈不能把另一个也放过去——否则「a 已出库」会顺带豁免同段的 b。
    认三种写法：
      ① 指针所在行里有自陈措辞；
      ② **紧邻的前一行**有自陈措辞，且该行提到这个指针的文件名
         （「其中 a.json 已出库」这种逐个点名）；
      ③ 指针所在行有自陈措辞，且该行**只出现这一个** reports 指针
         （整段自陈适用于本段唯一那一个读数）。

    另加 **文档头部声明**：头部「来源」行是全文的源头声明，
    那里说清「本篇读数已出库」后，正文各处引用同一读数不必重复自陈
    （2026-12-02 实测：docs/184 头部已声明，正文 §实测表里的同一指针却照样红）。
    """
    ls, le = _line_bounds(text, pos)
    line = text[ls:le]
    base = ptr.rstrip("/").split("/")[-1]

    # 本行/本段里出现过的其他 reports 指针（用来判「本行自陈到底在说谁」）
    seg_start = text.rfind("\n", 0, max(0, ls - 1)) + 1
    seg = text[seg_start:le]
    others = set()
    for rx in (RE_EVIDENCE_PTR, RE_EVIDENCE_CTX):
        for m in rx.finditer(seg):
            others.add(m.group(1).rstrip(".,;:)"))
    others.discard(ptr)
    solo = not others          # 本段只有这一个 reports 指针 → 段内自陈适用于它

    # ① **点名豁免**：指针所在行或其紧邻的前/后 1 行出现自陈措辞，
    #    且那行**明确点名了这个指针**（「其中 a.json 已出库」）。
    #    点名是强信号——说清了是哪个文件，所以窗口放宽到前后各 1 行。
    #
    #    ⚠ 关键：判定「点名」时必须**剔除指针自己的路径**——
    #    否则 `reports/p2.json` 这个路径里天然含 `p2.json`，
    #    同行的 `p1.json` 一自陈就会把 p2 也放过（2026-12-02 实测踩到）。
    for near in (line, _adjacent_line(text, ls, +1), _adjacent_line(text, ls, -1)):
        if not near:
            continue
        if not _has_self_wording(near):
            continue
        if near is line:
            # R38-F11：本行按**小句/括号作用域**判（名字或指针自己所在的那一处），
            # 不再用「剥掉别人路径后残文里还有没有文件名」——旧判据把当前指针路径
            # 还原成裸名留在残文里，对当前指针**恒真**，等于「本行有措辞」就豁免。
            if _line_declares_name(near, base, ptr=ptr):
                return True
        else:
            # 相邻行只认**裸写**的文件名（指针路径整段抹掉）——
            # 相邻行重复写了同一条指针不算「点名」（那本来就是同一行的话）。
            masked = _mask_pointer_spans(near.replace("`", ""))
            if _named_in(masked, base, ptr):
                return True

    # ② **solo 豁免**：本行或紧邻前一行有自陈措辞，且本段只有这一个 reports 指针
    #    （措辞没点名具体文件，但这一段只谈这一个读数，不存在歧义）。
    if solo:
        if _has_self_wording(line):
            return True
        prev = _adjacent_line(text, ls, -1)
        if prev and _has_self_wording(prev):
            return True

    # ③ **整段豁免**：本行或紧邻前一行有自陈措辞。
    #    「整段」= 这一段谈的就是这几个读数（段内 reports 指针 ≤ 本指针所在的那个组）。
    #    写法上认两种：
    #      · 措辞是**集合式点名**（「这两个读数」「上述三份 JSON」）——人读得懂指的是本段全部；
    #      · 本行/前一行把本段所有 reports 指针**逐个点名**了。
    if _collective_self_declared(text, ls, le, line, others, ptr):
        return True

    # ④ **文档头部声明**：头部「来源」行是全文的源头声明——
    #    那里说清「本篇读数已出库」后，正文各处引用同一读数不必重复自陈。
    #    只认**点名的**（头部必须点名这个指针），否则头部一句笼统的「读数已出库」
    #    就能把全文所有指针一起放过——那等于回到机器侧静默豁免的老毛病。
    if _header_declares(text, base, ptr):
        return True

    return False


def _header_declares(text: str, base: str, ptr: str) -> bool:
    """文档头部四行里有没有点名这个指针的自陈。

    只看头部（前 12 行内、以 `> ` 开头的引用行）——头部是 docs/README.md
    生成块的唯一人工源，那里的声明会显示在索引上，读者一眼看得见。
    """
    for i, line in enumerate(text.splitlines()[:12]):
        if not line.startswith(">"):
            continue
        if not _has_self_wording(line):
            continue
        if _line_declares_name(line, base, ptr=ptr):
            return True
    return False


def _has_self_wording(s: str) -> bool:
    """这段文字里有没有自陈措辞。

    **先剥反引号再匹配**：文档里写「按 `docs/219` 账/料判据」时，`docs/219` 带反引号，
    而措辞表登记的是「按 docs/219」（无反引号）——不剥就漏认，
    于是「明明写了已出库」的文档被误报死链（2026-12-02 实测踩到 docs/125 L137）。
    """
    plain = s.replace("`", "")
    return any(k in plain for k in RE_SELF_DECLARED)


def _named_in(residue: str, base: str, ptr: str) -> bool:
    """残文里有没有点名这个指针。

    认三种点名写法（都是人读文档时真会写的）：
      ① 完整文件名：`a.json`
      ② 省略扩展名的 stem：`a`（写「q1/q2/q3 已出库」这种）
      ③ 裸路径：`defect/xxx/a.json`
    stem 判定要求**词边界**：否则 `a.json` 会被 `qa.json` 误命中。
    """
    if base in residue or ptr in residue:
        return True
    stem = base.rsplit(".", 1)[0]
    if not stem:
        return False
    return re.search(r"(?<![\w.-])" + re.escape(stem) + r"(?![\w.-])", residue) is not None


def _collective_self_declared(text: str, ls: int, le: int, line: str, others: set,
                              ptr: str) -> bool:
    """整段自陈：本段/本行的措辞说的是**本段全部**读数（集合式点名）。

    认这两种写法（人读得懂、机器也该认）：
      · 「这两个读数已出库」「上述三份 JSON 已删除」——显式集合词；
      · 本行/前一行把本段所有 reports 指针**逐个点名**了。
    """
    if not others:
        return False
    collective = ("这两个读数", "这两个", "这三条", "这三条读数", "上述", "以上",
                  "这两个文件", "这三条文件", "这些读数", "这些文件", "上述读数",
                  "上述文件", "三份 json", "两份 json")
    window = line
    prev = _adjacent_line(text, ls, -1)
    if prev:
        window = prev + "\n" + window
    if not _has_self_wording(window):
        return False
    # 集合词只在**括号外**才覆盖整段：写在某个名字括号里的「（均已出库）」
    # 只管括号内那几个名字，不能把同行/同段的其它指针一起洗绿（R38-F24）。
    flat = _strip_brackets(window)
    if any(k in flat for k in collective):
        return True
    # 逐个点名：本段所有 reports 指针都在残文里被点到
    residue = window
    for rx in (RE_EVIDENCE_PTR, RE_EVIDENCE_CTX):
        residue = rx.sub(" ", residue)
    all_ptrs = {ptr} | others
    return all(_named_in(residue, p.rstrip("/").split("/")[-1], p) for p in all_ptrs)


def _adjacent_line(text: str, line_start: int, direction: int) -> str:
    """取 line_start 所在行的相邻行（direction=+1 下一行 / -1 上一行）。"""
    if direction > 0:
        end = text.find("\n", line_start)
        if end < 0:
            return ""
        nxt = end + 1
        nxt_end = text.find("\n", nxt)
        return text[nxt:nxt_end if nxt_end > 0 else len(text)]
    if line_start <= 0:
        return ""
    prev_end = line_start - 1
    prev_start = text.rfind("\n", 0, prev_end) + 1
    return text[prev_start:prev_end]


def _resolve_sibling(root: Path, name: str, ptrs: list[str]) -> bool:
    """兄弟裸名能不能在盘上找到。

    解析顺序（先窄后宽）：
      ① 目录型指针 → 该目录下同名文件；
      ② 文件型指针 → `reports/` 根下同名文件；
      ③ 全仓递归按 basename 找（深层件如 `reports/defect/<资产>/x.json`）。
    找到任一即算活。
    """
    rep = reports_root(effective_tool_root(root))
    for p in ptrs:
        base = rep / p
        cand = (base / name) if p.endswith("/") else (base.parent / name)
        if cand.exists():
            return True
    if (rep / name).exists():
        return True
    return _find_by_basename(root, name)


_BASENAME_CACHE: dict[str, set[str]] = {}


def _find_by_basename(root: Path, name: str) -> bool:
    """全仓递归按 basename 找（排除 .git / __pycache__）。

    只认**文件**，且跳过版本控制与缓存目录——否则 `.git` 里的历史对象
    会让任何死名都「找到」，闸门形同虚设。
    """
    key = str(root)
    names = _BASENAME_CACHE.get(key)
    if names is None:
        names = set()
        skip = {".git", "__pycache__", ".work", "node_modules"}
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in skip]
            for f in files:
                names.add(f)
        _BASENAME_CACHE[key] = names
    return name in names


def _mask_pointer_spans(s: str) -> str:
    """把 reports 指针（`reports/x.json` / `读数落 reports/x.json`）整段替换成空格。

    长度与标点位置保持不动 ⇒ 小句切分结果不变；之后在残文里找**裸名字**，
    才不会被指针自己的路径「天然含文件名」骗成点名（R38-F11 的根因：
    旧实现把当前指针路径还原成裸文件名留在残文里，`_named_in` 对当前指针恒 True）。
    """
    chars = list(s)
    for rx in (RE_EVIDENCE_PTR, RE_EVIDENCE_CTX):
        for m in rx.finditer(s):
            for i in range(m.start(), m.end()):
                chars[i] = " "
    return "".join(chars)


def _strip_brackets(s: str) -> str:
    """抹掉所有括号内的内容（括号层级内的字符换成空格）。

    R38-F24：集合词（`均已` 等）写在某个名字的括号里时只覆盖**该括号内**的名字，
    不能把同行其它名字一起豁免——所以判「整段集合式自陈」前先把括号内容摘掉。
    """
    out = []
    depth = 0
    for ch in s:
        if ch in _OPEN_BRACKET:
            depth += 1
            out.append(" ")
        elif ch in _CLOSE_BRACKET:
            depth = max(0, depth - 1)
            out.append(" ")
        else:
            out.append(" " if depth else ch)
    return "".join(out)


def _clause_bounds(plain: str, pos: int, end: int):
    """pos..end 所在小句的范围（按 `_CLAUSE_SPLIT` 切；不含括号内容）。"""
    start = 0
    for m in _CLAUSE_SPLIT.finditer(plain):
        if m.start() <= pos:
            start = m.end()
        else:
            break
    stop = len(plain)
    for m in _CLAUSE_SPLIT.finditer(plain):
        if m.start() >= end:
            stop = m.start()
            break
    return start, stop


def _enclosing_bracket(plain: str, pos: int) -> str:
    """pos 所在的**最内层**括号内容（不在任何括号里 → 空串）。

    R38-F24 的补充：说明常写在名字外围的括号里
    （头部 `> 来源：本机实跑（读数落 X，该读数按 219 已出库）`），
    措辞与名字同在一个括号内 → 覆盖该括号内的名字；括号外的名字不受影响。
    """
    stack = []          # [(open_char, open_index)]
    for i, ch in enumerate(plain):
        if ch in _OPEN_BRACKET:
            stack.append((ch, i))
        elif ch in _CLOSE_BRACKET:
            if not stack:
                continue
            _, a = stack.pop()
            if a < pos < i:
                return plain[a + 1:i]      # 先闭合的 = 最内层
    return ""


def _declared_in_clause(plain: str, pos: int, end: int) -> bool:
    """某个名字（裸名或指针）**所在小句**里有没有自陈措辞/集合词。

    三层作用域（都只覆盖名字自己）：
      ① 名字所在小句（括号内容摘掉后判措辞）；
      ② 名字后紧邻的括号（`x（已出库）`）；
      ③ 名字本身处在括号内时的该层括号（头部 `（读数落 X，该读数已出库）`）。
    括号一闭，后面的并列名字与它无关（R38-F24）。
    """
    a, b = _clause_bounds(plain, pos, end)
    flat = _strip_brackets(plain[a:b])
    if _has_self_wording(flat) or _has_collective_wording(flat):
        return True
    att = _attached_bracket(plain, end)
    if att and (_has_self_wording(att) or _has_collective_wording(att)):
        return True
    enc = _enclosing_bracket(plain, pos)
    if enc and (_has_self_wording(enc) or _has_collective_wording(enc)):
        return True
    return False


def _line_declares_name(line: str, name: str, ptr: str = "") -> bool:
    """这一行里，**这个文件**有没有被自陈覆盖（R38-F11 / R38-F24 的共同判据）。

    认两种定位：① 行内**裸写**的文件名（指针路径已抹掉，不算）；② 指针本身
    （`ptr` 给出时）。任一出现处所在小句 + 紧邻括号里有措辞/集合词 → 覆盖。
    多出现处逐个判：点名写在别的括号里（`（a.json / b.json 均已出库）`）也算。
    """
    plain = line.replace("`", "")
    masked = _mask_pointer_spans(plain)
    stems = [name]
    stem = name.rsplit(".", 1)[0]
    if stem and stem != name:
        stems.append(stem)
    for st in stems:
        for m in re.finditer(r"(?<![\w.-])" + re.escape(st) + r"(?![\w.-])", masked):
            if _declared_in_clause(masked, m.start(), m.end()):
                return True
    if ptr:
        i = plain.find(ptr)
        while i >= 0:
            if _declared_in_clause(masked, i, i + len(ptr)):
                return True
            i = plain.find(ptr, i + 1)
    return False


def _has_collective_wording(line: str) -> bool:
    """行里有没有**集合式**措辞（「上述三份」「这三个读数」「均已出库」）。"""
    plain = line.replace("`", "")
    for k in ("上述", "以上", "这三个", "这三个读数", "这两个", "这三个文件",
              "这些读数", "这些文件", "全部", "均已", "都已", "皆已"):
        if k in plain:
            return True
    return False


# 小句切分用的标点。**不含 `/`**——`/` 是路径分隔符，
# 按它切会把「已随 `docs/219` 出库」劈成两半，措辞落进碎片里认不出
# （实测 docs/152 L163：「已随 docs/219 出库」被劈成「已随 docs」+「219 出库」）。
_CLAUSE_SPLIT = re.compile(r"[、，,；;（）()【】\[\]｜|]+")

_OPEN_BRACKET = {"（": "）", "(": ")", "【": "】", "[": "]", "「": "」"}
_CLOSE_BRACKET = set(_OPEN_BRACKET.values())


def _attached_bracket(plain: str, name_end: int) -> str:
    """紧跟在名字后面的括号内容（`x.json`（该件已出库）→ 取「该件已出库」）。

    中文写法常把说明挂在名字后的括号里，括号一闭就只管这一个名字——
    所以括号内容必须算进该名字的「小句」，否则真自陈被漏判（实测 docs/214 L41）。
    """
    i = name_end
    while i < len(plain) and plain[i] in " \t":
        i += 1
    if i >= len(plain) or plain[i] not in _OPEN_BRACKET:
        return ""
    close = _OPEN_BRACKET[plain[i]]
    depth = 0
    for j in range(i, len(plain)):
        ch = plain[j]
        if ch in _OPEN_BRACKET:
            depth += 1
        elif ch in _CLOSE_BRACKET:
            depth -= 1
            if depth == 0:
                return plain[i + 1:j]
    return plain[i + 1:]


def _self_declared_line(line: str, name: str) -> bool:
    """兄弟裸名的自陈判定——**按名字所在小句**判（R38-F11 / R38-F24）。

    为什么必须按小句：中文的「X（原 `a.json` 已出库、文件已删）、`b.json`、`c.json`」
    里，「已出库」只覆盖**紧挨着它的那一个** a.json——括号一闭，后面并列的 b/c 毫厘无伤。
    按整行判会把 b/c 一起放过（实测踩到 docs/201 L13：三个名字一个被点名、两个没点名）。

    R38-F24 修的第二个漏洞：集合词（「均已出库」）原先按**整行**短路，
    写在 a 的括号里也能豁免 b/c。现在集合词只在名字自己的小句/括号里生效；
    点名写在别的括号里（`（a.json / b.json 均已出库）`）仍靠 `_line_declares_name`
    的逐出现处扫描认出来。
    """
    return _line_declares_name(line, name)


def walk_evidence(root: Path, text: str):
    """枚举一篇文档里的证据指针，逐条给出状态（**单一真源**，2026-12-08 收口）。

    产出 `(pointer, status, line_no)`，`status ∈ {"alive", "declared", "dead"}`：
      alive    —— 读数在盘（`reports/` 根，或本篇声明过的 `.work/…` 同名件）；
      declared —— 不在盘，但正文自陈「已出库/已转述」——读者看得见为什么点不开；
      dead     —— 不在盘也没自陈，就是欠账。

    为什么必须单份：`docs_lint` 的闸和 `dead_evidence_report` 的存量清单是两个读者。
    2026-12-08 实测过一次分叉——闸口径放宽后 `docs_lint` 已 16 项，清单却还在报
    「未销账 2 处」，因为清单自己抄了一份 `_walk_pointers`、没跟上豁免。
    两个读者必须读同一句话，否则「修好了」永远只是一半。
    """
    root = Path(root).resolve()
    rroot = reports_root(effective_tool_root(root))
    # 本篇声明过的、确实在盘的料（含 `.work/trials/…`）→ 它们的裸名可点开，不算死链。
    # 起因（2026-12-08 实测）：1125 正文先给全路径 `.work/trials/t3_quad_hardweld/mouth_chart_diag.json`，
    # 上文又用裸名引用它；只认 reports 根的旧实现把一个活件判成死指针。
    alive_names = set()
    for m in RE_BACKTICK_FILE.finditer(text):
        tok = m.group(1)
        cand = root / tok
        if not cand.exists():
            cand = rroot / tok
        if cand.exists():
            alive_names.add(Path(tok).name)

    seen = set()
    for rx in (RE_EVIDENCE_PTR, RE_EVIDENCE_CTX):
        for m in rx.finditer(text):
            rel = m.group(1).rstrip(".,;:)")
            if rel in EVIDENCE_EXAMPLE or rel in EVIDENCE_BY_NAME:
                continue
            line_start = text.rfind("\n", 0, m.start()) + 1
            line_end = text.find("\n", m.start())
            line = text[line_start:line_end if line_end > 0 else len(text)]
            if RE_EVIDENCE_ARG.search(line) or RE_EVIDENCE_RULE.search(line):
                continue
            if rel in seen:
                continue
            seen.add(rel)
            if (rroot / rel).exists():
                status = "alive"
            elif _self_declared(text, m.start(), rel):
                status = "declared"
            else:
                status = "dead"
            yield rel, status, text[:m.start()].count("\n") + 1

    # **兄弟裸名**：同一行的清单里，没重复写目录的裸文件名（`congyu_seam_v3.json`）。
    # 上一版闸门看不见这类死链（实测 5 处）——读者照样要点开，点不开就是死链。
    for i, raw_line in enumerate(text.splitlines(), 1):
        ptrs = []
        for rx in (RE_EVIDENCE_PTR, RE_EVIDENCE_CTX):
            for m in rx.finditer(raw_line):
                ptrs.append(m.group(1).rstrip(".,;:)"))
        if not ptrs:
            continue
        for m in RE_BARE_SIBLING.finditer(raw_line):
            name = m.group(1)
            if name in EVIDENCE_EXAMPLE or name in EVIDENCE_BY_NAME:
                continue
            if name in ptrs or name in seen:
                continue                      # 全长路径/同名已查过
            if name in alive_names or _resolve_sibling(root, name, ptrs):
                status = "alive"
            elif _self_declared_line(raw_line, name):
                status = "declared"
            else:
                status = "dead"
            seen.add(name)
            yield name, status, i


def dead_evidence_targets(root: Path) -> list[Path]:
    """死证据清单要扫的文档：docs/*.md + README/AGENTS。"""
    out = sorted((root / "docs").glob("*.md"))
    for extra in ("README.md", "AGENTS.md"):
        f = root / extra
        if f.exists():
            out.append(f)
    return out


def scan_dead_evidence(root: Path) -> list[dict]:
    """全仓所有非存活证据指针，逐条标出自陈状态（销账全量视图）。

    从 dead_evidence_report 搬进来（2026-12-12）：它原本调本模块 walk_evidence 判死链，
    本模块又反过来 import 它做常驻体检 → 2 元环。判据与本函数同源，搬回后依赖单向。
    """
    root = Path(root).resolve()
    rows = []
    for md in dead_evidence_targets(root):
        text = md.read_text(encoding="utf-8", errors="ignore")
        doc_rel = md.relative_to(root).as_posix()
        for rel, status, line_no in walk_evidence(root, text):
            if status == "alive":
                continue          # 在盘的料不是债
            rows.append({
                "doc": doc_rel,
                "pointer": rel,
                "self_declared": status == "declared",
                "line_no": line_no,
            })
    return rows


def scan_unsettled(root: Path) -> list[dict]:
    """扫出**未自陈**、且不在豁免基线里的死链（真正还欠着的账）。"""
    root = Path(root).resolve()
    rows = []
    for md in dead_evidence_targets(root):
        text = md.read_text(encoding="utf-8", errors="ignore")
        doc_rel = md.relative_to(root).as_posix()
        for rel, status, line_no in walk_evidence(root, text):
            if status != "dead":
                continue
            if (doc_rel, rel) in DEAD_EVIDENCE_BASELINE:
                continue
            rows.append({
                "doc": doc_rel,
                "pointer": rel,
                "self_declared": False,
                "line_no": line_no,
            })
    return rows


def work_pointers_dead(root: Path, text: str) -> list[tuple[str, int]]:
    """现役文档里指向 `.work/` 但盘上已经没有的读数（2026-12-08）。

    只给**现役**文档用（调用方按头部 `服役` 决定）：`.work` 是明确会被清的临时区，
    证据类历史文档里的死指针是档案常态，不值得当欠账；现役文档点不开才是断链。
    返回 `[(指针, 行号)]`，行号供处置时直接定位。

    三种写法不猜：
      · 含 `{...}` 的花括号列表是「一次跑多组」的记号，不是路径；
      · 含 `*` 的按 glob 判——有任一名命中即算在盘（`shots/fit/*_armfit_front.png`）；
      · 该行已自陈「已转述/不保留」→ 读者看得见原因，不上闸。

    `.work` 有两个根（2026-12-08 实测纠正）：文档裸写的 `.work/…` 是**仓库根**下
    按资产开的干活目录（`.work/unicorn_bind_4k_2026-12-07/parts.json` 就在那儿），
    工具自己的 scratch 才是 `_rigcheck/.work/…`（`docs/1125` 就是这么区分写的）。
    只查 `_rigcheck/.work` 会把 3 条活件判死，所以两边都查，任一在盘即算活。
    """
    root = Path(root).resolve()
    base = tool_repo_root(root)
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        for m in RE_WORK_PTR.finditer(line):
            tok = m.group(1).rstrip(".,;:)")
            if "{" in tok:
                continue
            if any(k in line for k in RE_SELF_DECLARED):
                continue
            if tok.startswith(LOGICAL_TOOL_PREFIX_SLASH):
                cands = [base / tok[len(LOGICAL_TOOL_PREFIX_SLASH):]]
            else:
                # 裸 `.work/…` 先认仓库根（文档的实际写法），再退回工具仓 scratch
                cands = [root / tok, base / tok]
            if "*" in tok:
                if any(any(c.parent.glob(c.name)) for c in cands):
                    continue
            elif any(c.exists() for c in cands):
                continue
            out.append((tok, i))
    return out


def dead_evidence(root: Path, doc_rel: str, text: str, lines=None) -> list[str]:
    """找出这篇文档里指向不存在读数的证据指针（R35-F4，2026-12-02）。

    判据与 219 的账/料总则配套：料（探针可重跑的 dump）不进库，且 219 的清理把
    文件本身也删了 → 指针会死 → 结论失去可复核性 → 读者无从判断两套矛盾结论哪条作废。

    只认指针形态（反引号包裹 / 明说「读数落」），排除三类假阳性：
      ① 占位示例（reports/xxx.json、reports/xxx.png）；
      ② 文件名举例（gate.json / pmx_survey.json，正文拿它讲字段名而非指路）；
      ③ 命令参数（--out-json reports/x.json，产物本就不在盘）。

    豁免两条（都要求**读者也看得见**，不能只在机器侧悄悄放行）：
      ④ 文档自陈（指针所在处明说「已出库/已转述」）——读者看得见为什么点不开；
      ⑤ 存量基线（DEAD_EVIDENCE_BASELINE）——过渡态，销一条少一条。
    """
    hits = sorted({(p, no) for p, status, no in walk_evidence(root, text)
                   if status == "dead" and (doc_rel, p) not in DEAD_EVIDENCE_BASELINE})
    if lines is not None:
        return [p for p, no in hits if no in lines]      # pre-commit：只认本次 +行
    return [p for p, _no in hits]


def _dup_numbers(docs: Path) -> dict:
    """docs 编号 → 文件名列表（撞号检测与「裸编号歧义」共用，避免两处各算一份）。"""
    dup: dict[str, list[str]] = {}
    for p in sorted(docs.glob("*.md")):
        num = num_prefix(p.name)
        if num:
            dup.setdefault(num, []).append(p.name)
    return dup


def _lint_header(p: Path, root: Path, text: str) -> tuple[list, bool]:
    """单个 docs/*.md 的头部四行判据。返回 (problems, 一句话超 240 字?) 。

    lint() 全仓扫描与 `--staged`（pre-commit 只判本次）共用这一处口径。
    """
    from infrastructure.docs import docs_meta
    problems: list[str] = []
    long_one = False
    if p.name == "README.md":
        return problems, long_one
    h = docs_meta.headers_of(text)
    miss = docs_meta.missing_keys(h)
    if miss:
        problems.append(
            f"docs/{p.name}：缺头部元数据 {miss}"
            "（旧四行：摘要/服役/来源/状态（旧标签「一句话」兼容）；结构化：主张/类型/前提/证据/边界/服役/状态，见 docs_meta.py）")
        return problems, long_one
    if h["服役"] not in docs_meta.SERVICES:
        problems.append(f"docs/{p.name}：服役 `{h['服役']}` 不在 {docs_meta.SERVICES}")
    # ⑨ 现役文档的 `.work/` 读数（2026-12-08 加）。`.work` 是会被清的临时区，
    #    证据类老文档里的指针死了是历史正常态；但现役文档是要照着干活的口径，
    #    读数点不开 = 复核链断。实测 6 篇 10 条（1003/713/1079/1116/1125/1129）。
    if h["服役"] == "现役":
        for ptr, line_no in work_pointers_dead(root, text):
            if evidence_partial():
                _SKIPPED_EVIDENCE.append(ptr)
                continue
            problems.append(
                f"docs/{p.name}:{line_no}：现役文档的 `.work` 读数 `{ptr}` 不在盘"
                "（.work 是临时区，会被清）——把读数拷进 `_rigcheck/reports/` 改指活路径，"
                "或正文自陈「已转述/不保留」")
    if docs_meta.is_structured(h):
        if h["类型"] not in docs_meta.HEADER_TYPES:
            problems.append(f"docs/{p.name}：头部类型 `{h['类型']}` 不在 {docs_meta.HEADER_TYPES}")
        ph = docs_meta.placeholder_fields(h)
        if ph:
            problems.append(f"docs/{p.name}：结构化头字段 {ph} 为空/占位（需写出实际前提、证据或边界）")
        n_one = len(docs_meta.claim_of(h))
        if n_one > 160:
            problems.append(f"docs/{p.name}：头部「主张」{n_one} 字 >160（索引只展示前 ~160 字）")
        return problems, long_one
    n_one = len(docs_meta.claim_of(h))
    if n_one > 240:
        problems.append(
            f"docs/{p.name}：头部「摘要」{n_one} 字 >240（索引只展示前 ~160 字，"
            "细节请移正文）")
    elif n_one > 160:
        long_one = True
    return problems, long_one


def _lineno(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _lint_refs(md: Path, root: Path, idx: dict, dup: dict, only_lines=None, *, text=None) -> list:
    """单个 md 的引用判据：文档引用存在性 / 裸编号歧义 / docs 路径 / 脚本 / 死证据指针。

    lint() 与 `--staged` 共用；全局项（编号唯一、INDEX 收录、auto 块）不在本函数内。
    `only_lines` 给「本次新增行号集」时只判落在这些行上的引用——改老文档一行，
    不该被那篇里的存量死链连坐（2026-12-09 实测：改 docs/016 一行就被它的存量
    死证据指针拦，只能 SKIP_PRECOMMIT，这正是 7a/7b 要避免的形态）。
    """
    docs = root / "docs"
    problems: list[str] = []
    if text is None:
        text = md.read_text(encoding="utf-8", errors="ignore")
    pos_lines = []           # 与 refs 一一对应的行号
    refs = []
    for m in RE_REF_BT.finditer(text):
        refs.append(m.group(1)); pos_lines.append(_lineno(text, m.start()))
    for m in RE_REF_FILE.finditer(text):
        refs.append(m.group(1)); pos_lines.append(_lineno(text, m.start()))
    rel_doc = md.relative_to(root).as_posix()

    def _ok(pos: int) -> bool:
        return only_lines is None or _lineno(text, pos) in only_lines

    for tok, no in zip(refs, pos_lines):
        if only_lines is not None and no not in only_lines:
            continue
        if _resolve(tok, idx) is None:
            problems.append(f"{rel_doc}：引用 `{tok}` 没有对应文档")
        elif re.fullmatch(r"\d{3,4}", tok) and len(dup.get(tok) or []) > 1:
            problems.append(f"{rel_doc}：裸编号 `{tok}` 有歧义"
                            f"（{dup[tok]}）——写全名，别让人猜指哪篇")
    for m in RE_DOCS_PATH.finditer(text):
        if not _ok(m.start()):
            continue
        if not (docs / m.group(1)).exists():
            # 2026-12-09 代际归档（D13）：`docs/<名>` 在根下没有、但在 `_archive/` 里有同名件
            # 就不算断——归档只是换了目录，编号与文件名不变。
            if not any(q.name == Path(m.group(1)).name for q in (docs / "_archive").rglob("*.md")):
                problems.append(f"{rel_doc}：引用 docs/{m.group(1)} 不存在")
    for m in RE_SCRIPT.finditer(text):
        if not _ok(m.start()):
            continue
        tool = tool_repo_root(effective_tool_root(root))
        # 引用 `_rigcheck/test_x.py` 而件已搬进 `tests/` → 仍算活：文档说的是「哪个测试」，
        # 不是「哪一层目录」。12-11 测试件整体下沉 tests/ 后，这条判据把 10+ 篇文档判死，
        # 而文件只是换了层——判据跟着搬，别让一次目录重构变成一批文档的欠账。
        if (tool / m.group(1)).exists() or \
                (tool / "tests" / m.group(1)).exists():
            continue
        # 2026-12-12 分层：族目录化后 `_rigcheck/bind_audit.py` 的真实位置是 `bind/bind_audit.py`。
        # 判据必须跟 `registry.script_file` 同一个解析口径（根 → 显式相对 → 族 → tests），
        # 否则每搬一次族，就让一批**没改一个字**的文档变成「引用不存在」。
        try:
            import registry as _reg
            if _reg.script_file(tool, m.group(1)).exists():
                continue
            fams = _reg.family_dirs(tool)
            if any((d / m.group(1)).exists() for d in fams):
                continue
        except (ImportError, OSError):
            # 没有 registry（别人的仓）或路径读不动：退回「按文件名判」——这里不额外报，
            # 也不吞成「合规」：下面那行 append 照常执行（与收窄前的行为逐字一致）
            _ = None
        problems.append(f"{rel_doc}：引用 _rigcheck/{m.group(1)} 不存在")
    # ⑤ 证据指针存在性（2026-12-02 加，R35-F4）
    # 判据与 219 的账/料总则配套：料不进库 → 指针会死 → 结论失去可复核性。
    # 报错形态给两条出路：重跑补证，或把该结论降级为「已转述/目视」。
    _dead = dead_evidence(root, rel_doc, text, lines=only_lines)
    if evidence_partial():
        _SKIPPED_EVIDENCE.extend(_dead)
    else:
        # 2026-12-12：死证据指针回「常驻体检（info）+ 清单」口径，不再逐条判红。
        # 依据就是 docs/219 的账/料总则：料（可重跑 dump、PNG）不进库，删料即删证据，
        # 指针必然成批死——上一轮账仓清理后一次死 41 条、横跨 12 篇，闸整段红掉，
        # 后续 7 步全 skip（正是「闸红变噪音 → 人人 SKIP」的入口）。
        # 判红只该给「新规矩没守住」；存量债给清单：`run.py dead-evidence .`。
        for rel in _dead:
            _DEAD_EVIDENCE.append((rel_doc, rel))
    return problems

def _cited_as_doc(ent: str, num: str) -> bool:
    r"""编号 `num` 在现役入口文本 `ent` 里是否以「文档引用」形态出现（2026-12-17 收窄）。

    旧口径 `(?<![\d])num(?![\d])` 把正文数字也当点名：`1024×1024`、`1051 mm`、`约 100%`、
    日期里的 `2026` 全算 → 提醒虚报 140 篇（其中还含几十个重复的 `2026`）。
    只认真引用：docs/N、`N`、`N-xxx.md`、`N …`（反引号内标题以编号开头）、N §、
    《N》、（N）/见 N、以及 `docs/001 / 119 / 712` 这类斜杠清单。
    """
    n = re.escape(num)
    pats = (
        rf"docs/{n}(?![\d])",
        rf"`{n}`",
        rf"`{n}-[^`\n]*?\.md`",
        rf"`{n}\s[^`\n]{{0,60}}`",
        rf"(?<![\d]){n}-[\w\u4e00-\u9fff]+\.md",
        rf"(?<![\d]){n}\s*§",
        rf"《{n}》",
        rf"[（(]\s*(?:见|参|据)?\s*{n}\s*[）)]",
        rf"(?:见|参见|参|据|按)\s*{n}(?![\d])",
        rf"docs/[^`\n]*?/\s*{n}(?![\d])",
    )
    return any(re.search(x, ent) for x in pats)


def _evidence_cited_in_entries(ent: str, docs: Path) -> list[str]:
    """现役入口（AGENTS / skill）按编号点名到的服役=证据 文档编号（保序去重）。

    日期命名件（`YYYY-MM-DD-…`）不参与编号点名——它的首段是年份，不是编号。
    """
    from infrastructure.docs import docs_meta
    hit: list[str] = []
    for p, text in docs_meta.iter_docs(docs):
        h = docs_meta.headers_of(text)
        if h.get("服役") != "证据":
            continue
        num = p.name.split("-")[0]
        if not num.isdigit():
            continue
        if re.match(r"^(19|20)\d{2}$", num) and re.match(r"^\d{4}-\d{2}-\d{2}-", p.name):
            continue
        if num not in hit and _cited_as_doc(ent, num):
            hit.append(num)
    return hit




# ── ⑧ Markdown 相对链接存在性（2026-12-17 加）────────────────────────────────────
# 盲区：原有死链判据（walk_evidence / scan_unsettled）只认「裸路径证据指针」，
#   `[docs/700](../../../../docs/700-xxx.md)` 这种 markdown 相对链接完全不查——
#   归档搬家后 11 条真死链零检出（docslint 仍判 0 问题）。这里只判本地相对链接：
#   http(s)/mailto/# 锚点跳过；不含 `.` 也不含 `/` 的裸标识（如 B 站 BV 号）跳过；
#   围栏代码块内的示例链接不算；docs/_archive/ 历史层不算（它的死链由证据指针闸门管）。
_MD_LINK_RE = re.compile(r"\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^)]*[\"'])?\s*\)")


def _md_link_problems(root: Path, p: Path, only_lines=None, *, text=None) -> list:
    from urllib.parse import unquote
    if text is None:
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return []
    out = []
    in_fence = False
    for i, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if only_lines is not None and i not in only_lines:
            continue
        for m in _MD_LINK_RE.finditer(line):
            t = m.group(1).strip()
            if not t or t.startswith(("#", "http://", "https://", "mailto:", "tel:", "data:", "/")):
                continue
            if "/" not in t and "." not in t:
                continue          # 裸标识（BV 号等），不是文件路径
            t_clean = unquote(t.split("#", 1)[0].split("?", 1)[0])
            if not t_clean:
                continue
            target = (p.parent / t_clean).resolve()
            if not target.exists():
                try:
                    relp = p.relative_to(root).as_posix()
                except ValueError:
                    relp = str(p)
                out.append(
                    f"{relp}:{i} 相对链接失效 `{t}`（解析为 `{target}` 不存在）——"
                    f"目标归档/改名后改指 `_archive/...`，或正文自陈并给出复核命令")
    return out


_ROOT_ENTRY_MD = ("AGENTS.md", "ACTIVE.md", "README.md", "REPO_MAP.md")
_ROOT_ENTRY_ALL = _ROOT_ENTRY_MD + ("llms.txt",)


def _active_md_files(root: Path) -> list:
    """现役层 md：根入口（AGENTS/ACTIVE/README/REPO_MAP/llms.txt）+ docs/（不含 _archive/）+ .agents/skills/。"""
    files = []
    for name in _ROOT_ENTRY_ALL:
        p = root / name
        if p.is_file():
            files.append(p)
    docs = root / "docs"
    if docs.is_dir():
        for p in sorted(docs.rglob("*.md")):
            if "_archive" in p.relative_to(docs).parts:
                continue
            files.append(p)
    skills = root / ".agents" / "skills"
    if skills.is_dir():
        files.extend(sorted(skills.rglob("*.md")))
    return files


def lint(root: Path):
    root = Path(root).resolve()
    docs = root / "docs"
    readme = docs / "README.md"
    problems, infos = [], []
    _SKIPPED_EVIDENCE.clear()
    _DEAD_EVIDENCE.clear()

    if not readme.exists():
        return ["docs/README.md 不存在——入口页没了"], []
    index = docs / "_archive" / "INDEX.md"
    if not index.exists():
        return ["docs/_archive/INDEX.md 不存在——证据全量索引没了"], []
    idx = _doc_index(docs)
    readme_text = readme.read_text(encoding="utf-8")
    index_text = index.read_text(encoding="utf-8")

    # ①a 编号唯一（2026-11-29 加，R7-F16）：docs/105 与 docs/116 各撞成两篇，
    #     `_doc_index` 用 setdefault 静默取排序第一篇——于是「引用 `105`」指哪篇
    #     全看文件名排序，docslint 一声不响。撞号必须当场红：改号（取该段最小
    #     未用号）+ 全仓改引用，否则裸引用永远有歧义。
    dup: dict[str, list[str]] = {}
    for p in sorted(docs.glob("*.md")):
        num = num_prefix(p.name)
        if num:
            dup.setdefault(num, []).append(p.name)
    for num, names in sorted(dup.items()):
        if len(names) > 1:
            problems.append(f"docs/ 编号 `{num}` 撞成 {len(names)} 篇：{names}"
                            f"——改号（该段最小未用号）并全仓改引用；"
                            f"在此之前任何裸引用 `{num}` 都无法判断指哪篇")

    # ① 证据全量索引 ↔ docs/*.md 双向收录（2026-12-08：全量表迁出根入口，住 _archive/INDEX.md）
    for p in sorted(docs.glob("*.md")):
        if p.name != "README.md" and p.name not in index_text:
            problems.append(f"docs/{p.name} 未收录进 docs/_archive/INDEX.md 全量清单")
    for m in re.finditer(r"\]\(\.\./([^)#\s]+?\.md)\)", index_text):
        if not (docs / m.group(1)).exists():
            problems.append(f"INDEX 清单指向不存在的 docs/{m.group(1)}")

    # ⑥ 头部元数据是索引的唯一人工位（2026-12-02 拍板，ADR-006 选 A；写法见 _rigcheck/docs_meta.py）
    #     翻方向的动机：这张表原本 185 行手写、每篇正文又各有一句自述——同一事实维护两处，
    #     就是锐评台账 R7 一整轮手抄漂移的温床。生成块 + 头部缺检 = 让「副本」不可能再存在。
    from infrastructure.docs import docs_meta

    if "<!-- auto:docs-index -->" not in index_text:
        problems.append("docs/_archive/INDEX.md 的「全量清单」不是 `auto:docs-index` 生成块——"
                        "手写表下次 `table --write` 会被整段覆盖，且手抄漂移无人拦")
    else:
        body = index_text.split("<!-- auto:docs-index -->", 1)[1].split("<!-- /auto", 1)[0]
        outside = index_text.replace(body, "")
        hand = re.findall(r"^\|\s*\[`(\d{3,4}-[\w\-.]+\.md)`\]", outside, re.M)
        if hand:
            problems.append(f"docs/_archive/INDEX.md 生成块之外还有 {len(hand)} 行手写索引：{hand[:4]}…"
                            "——人工位在文档头部四行，删掉这些副本")
    n_long = 0
    for p, text in docs_meta.iter_docs(docs):
        pr, long_one = _lint_header(p, root, text)
        problems.extend(pr)
        n_long += 1 if long_one else 0
    if n_long:
        infos.append(f"{n_long} 篇头部「摘要」超 160 字——索引只展示前 ~160 字，"
                     "建议压成单句（超 240 字已拦）")

    # ⑧ 死证据指针**存量债**（2026-12-02 加 R36，R37 改为常驻体检）。
    #     R35 引入机器侧冻结名单（只减不增）兜住 42 条存量；R36 把豁免口径改成
    #     「文档正文自陈」——机器与读者读同一句话，基线随即失去存在理由。
    #     R37：42 条逐条销完（`not_self_declared` 归零），**基线退休**。
    #     现在改成**常驻体检**：任何一条死链没销完都报出来（含兄弟裸名口径），
    #     不再靠「基线非空」当信号——基线空了也不代表没人欠账。
    try:
        _all = scan_dead_evidence(root)
        _unsettled = [r for r in _all if not r["self_declared"]]
        if _unsettled:
            infos.append(
                f"死证据指针未销账 {len(_unsettled)} 处"
                f"（{len({r['doc'] for r in _unsettled})} 篇文档）——"
                f"处置=改指活着的替代读数，或在正文自陈「已出库/已转述」；"
                f"清单见 `run.py dead-evidence .`")
        else:
            infos.append(
                f"死证据指针：无未销账（扫 {len(_all)} 处死链，全部已自陈或已改指活件）")
    except Exception as _e:      # 体检项不该把整轮 lint 带崩
        infos.append(f"死证据指针体检跳过（{type(_e).__name__}）")

    # ⑦ 服役=证据 的件被「现役入口层」（AGENTS / skill）点名 → 提醒（不是红：
    #     AGENTS 死路表本来就按号引证据）。但数量要看得见，否则证据档案会慢慢变成事实口径。
    ent = (root / "AGENTS.md").read_text(encoding="utf-8", errors="replace") if (root / "AGENTS.md").exists() else ""
    for sp in (root / ".agents" / "skills").rglob("*.md") if (root / ".agents").exists() else []:
        ent += sp.read_text(encoding="utf-8", errors="replace")
    ev_hit = _evidence_cited_in_entries(ent, docs)
    if ev_hit:
        infos.append(f"AGENTS / skill 点名引用了 {len(ev_hit)} 篇服役=证据的文档（{', '.join(ev_hit[:10])}…）："
                     "引出处合法，但别把证据档案当现行口径读——需要长期生效的那条应抽进教程层（tutorial-map §三）")

    targets = sorted(docs.glob("*.md"))
    for name in _ROOT_ENTRY_MD:
        p = root / name
        if p.is_file():
            targets.append(p)
    for md in targets:
        problems.extend(_lint_refs(md, root, idx, dup))

    if _DEAD_EVIDENCE:
        _docs = {d for d, _ in _DEAD_EVIDENCE}
        sample = "、".join(f"{d}:{p}" for d, p in _DEAD_EVIDENCE[:3])
        infos.append(
            f"死证据指针 {len(_DEAD_EVIDENCE)} 处（{len(_docs)} 篇文档）——料不进库，删料即删证据；"
            f"处置=改指活读数或正文自陈「已出库/已转述」。例：{sample}；"
            f"全量清单见 `run.py dead-evidence .`")

    if _SKIPPED_EVIDENCE:
        infos.append(
            f"证据盘不完整（RIGCHECK_EVIDENCE_PARTIAL=1）：{len(_SKIPPED_EVIDENCE)} 处指针的"
            "存在性本次不判——CI 只 clone 账仓，`.work/` 与大件料不在里面（docs/219 料不进库）；"
            "本机 pre-commit 照旧全判，红线在作者机器上")

    # ③ STAGE_DOCS 阶段分发表 → 文档存在性（brief「该读」的数据源，手维护最易漂移）
    from infrastructure.docs.stage_docs import STAGE_DOCS   # 纯数据单源，不再反向 import 编排器 run（2026-12-12，断环）
    for stage, entries in STAGE_DOCS.items():
        for entry in entries:
            for tok in entry.split("/"):
                tok = re.sub(r"[（(].*?[)）]|§.*$", "", tok).strip()
                if tok and RE_STAGETOK.match(tok) and _resolve(tok, idx) is None:
                    problems.append(f"run.py STAGE_DOCS S{stage} 指向 `{tok}` 没有对应文档")

    # ④ README 表格结构完整性（2026-11-29 加：收录检查的假阴性补丁）
    # 起因：`p.name in readme_text` 只查「出现过」，文档名被接到 bullet 末尾、
    # 两行挤成一行、整块掉进「收录规则」章节，全都照样通过 → 报 0 问题。
    # 三条低误报检测：单元格数漂移 / 正文行尾拼接表格行 / 表格行跑出清单章节。
    def _cells(line: str) -> int:
        # 反引号内的 `|`（如 `x.obj|x.glb`）不是分隔符，先剥掉再数。
        return re.sub(r"`[^`]*`", "", line).count("|")

    section, in_table, header_cols, tbl_start = "", False, 0, 0
    for i, line in enumerate(index_text.splitlines(), 1):
        if line.startswith("## "):
            section = line[3:].strip()
            in_table = False
            continue
        # ④-a 正文/列表行尾巴接上表格行：`。| `xxx.md` | ...`（117 那次就是这个形态）
        if not line.startswith("|") and re.search(r"。\|\s*`\d{3}-", line):
            problems.append(f"docs/_archive/INDEX.md:{i} 表格行被接到正文末尾（应独占一行）")
        if line.startswith("|"):
            n = _cells(line)
            if not in_table:
                in_table, header_cols, tbl_start = True, n, i
            elif n != header_cols:
                problems.append(
                    f"docs/_archive/INDEX.md:{i} 表格列数 {n}≠表头 {header_cols}（块起 L{tbl_start}，疑似两行合并或缺列）")
            if section != "全量清单":
                problems.append(f"docs/_archive/INDEX.md:{i} 表格行出现在「{section}」章节（应只在「全量清单」）")
        else:
            in_table = False

    # ⑤ 命名规范（提醒，不算问题）
    #    编号段已封盘（2026-12-08，ACTIVE §四）：新文档按 `YYYY-MM-DD-<topic>.md` 进 docs。
    #    规则必须同时放行两种形态——否则每篇新文档都吃一条「无编号」噪声：
    #    2026-12-08 实测 147 条提醒全来自这条，3 条真提醒被埋掉。
    for p in sorted(docs.glob("*.md")):
        if p.name != "README.md" and not name_complies(p.name):
            infos.append(f"docs/{p.name} 命名不合规（既无三位/四位编号，也非 `YYYY-MM-DD-<topic>`；"
                         f"收录规则见 docs/README.md 末节）")

    # ⑤a 资产说明.md 的目录表：首列声明的文件必须真在盘上（2026-11-29 加，R7-F40）
    #     目录表是「这个目录里有什么」的声明，声明一个不存在的文件 = 读者按图索骥扑空，
    #     比不写更坏。散文里提「已删除/存档」的旧文件是合法的，所以只查**表格首列**。
    #     区间/通配写法（`v1..v4` / `校服1~4` / `*.glb`）跳过；`x.blend/.glb` 拆成两个查。
    # 2026-12-03 账本搬家：说明.md 在 assets、账本在 dist，资产目录在候选根下都可能冒出来。
    # 这里查的是「说明.md 目录表声明的文件在不在盘上」，所以判据就一条：有 说明.md。
    # 声明的成品件可能落 dist（同资产名目录），候选域 = 本目录 + 各候选根的同名目录。
    # CI 里资产仓是 sparse 检出（`--filter=blob:none` + 只落 `说明.md`），模型字节
    # 根本不在盘——这一段的判据必然全红，而红的原因不是声明错了，是没有输入。
    # 显式跳过并**说出来**：静默 skip 是假绿的另一面（docs/756 的教训）。
    if os.environ.get("RIGCHECK_DOCSLINT_SKIP_ASSETS") == "1":
        infos.append("资产 说明.md 目录表检查跳过（RIGCHECK_DOCSLINT_SKIP_ASSETS=1，"
                     "CI 资产仓是 sparse 检出：模型字节不在盘，判据没有输入）")
    else:
        _bases = asset_dir_candidates(root)
        seen_assets = set()
        for b in _bases:
            for asset in sorted(b.iterdir()):
                if not asset.is_dir() or asset.name in seen_assets:
                    continue
                md = asset / "说明.md"
                if not md.exists():
                    continue
                seen_assets.add(asset.name)
                try:
                    md_rel = md.relative_to(root).as_posix()
                except ValueError:
                    md_rel = str(md)   # root 是兄弟仓外的调用方时别炸，报全路径
                for i, line in enumerate(
                        md.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                    m = re.match(r"^\|\s*`([^`\n]+\.(?:glb|blend|fbx|obj))`", line)
                    if not m:
                        continue
                    tok = m.group(1)
                    if ".." in tok or "~" in tok or "*" in tok:
                        continue
                    toks = [tok]
                    if tok.endswith(".blend/.glb"):
                        base = tok[: -len(".blend/.glb")]
                        toks = [base + ".blend", base + ".glb"]
                    for t in toks:
                        cands = [asset / t, asset / slots.DELIVER_CANON / Path(t).name, root / t]
                        cands += [bb / asset.name / t for bb in _bases if bb != asset.parent]
                        if not any(c.exists() for c in cands):
                            problems.append(
                                f"{md_rel}:{i} 目录表声明了盘上不存在的文件 "
                                f"`{t}`——补文件或改这一行（声明不存在的文件比不写更坏）")

    # ⑥ 清单条目链接形态（2026-11-29 加）：反引号文件名在 GitHub 上是灰底代码、点不动，
    #    本地看「收录了」、网页上看就是满屏断链。全量清单首列必须是 [x.md](x.md) 链接。
    #    只查「首列恰好是一个存在的 `NNN-*.md`」的行，bullet/目录行（vrm-tutorial/）不误报。
    section = ""
    for i, line in enumerate(index_text.splitlines(), 1):
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if section != "全量清单" or not line.startswith("|"):
            continue
        m = re.match(r"^\|\s*`(\d{3}-[\w.\-]+\.md)`\s*\|", line)
        if m and (docs / m.group(1)).exists():
            problems.append(f"docs/_archive/INDEX.md:{i} 清单条目 `{m.group(1)}` 是裸文件名"
                            f"（GitHub 渲染成代码文本点不动）→ run.py docslint --fix 一键链接化")

    # ⑧ Markdown 相对链接存在性（现役层：docs/ 非 _archive + .agents/skills/）
    for p in _active_md_files(root):
        problems.extend(_md_link_problems(root, p))

    return problems, infos


RE_TABLE_DOC = re.compile(r"^\|\s*`(\d{3}-[\w.\-]+\.md)`\s*\|")


def fix_links(docs_dir: Path) -> int:
    """把「全量清单」表格首列的裸 `NNN-xxx.md` 转成 [name](../name) 真链接（就地改 docs/_archive/INDEX.md）。

    只动全量清单章节、只动首列恰好是一个存在文件的行；已是链接的行（701）原样跳过。
    返回改动行数。
    """
    readme = docs_dir / "_archive" / "INDEX.md"
    lines = readme.read_text(encoding="utf-8").splitlines(keepends=True)
    section, changed = "", 0
    for i, line in enumerate(lines):
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if section != "全量清单" or not line.startswith("|"):
            continue
        m = RE_TABLE_DOC.match(line)
        if m and (docs_dir / m.group(1)).exists():
            name = m.group(1)
            lines[i] = line[:m.start(1) - 1] + f"[`{name}`](../{name})" + line[m.end(1) + 1:]
            changed += 1
    if changed:
        readme.write_text("".join(lines), encoding="utf-8")
    return changed


def _staged_path_map(root: Path) -> dict:
    """staged 路径 → 旧路径（重命名/复制时给旧路径，其余 None）。

    2026-12-20：旧 `--name-only --diff-filter=AM` 漏掉 R（重命名）→ 改名的文档在提交期
    整篇跳过；现在读 `--name-status -z -M`，同时保留旧路径供 `_added_linenos` 做
    真实行级 diff（只给新路径的话 git 会把整份重命名当新文件，存量问题会连坐）。
    """
    r = run_capture(git_argv(str(root), "diff", "--cached", "-M", "-z", "--name-status",
                             "--diff-filter=AMCRT"))
    toks = [t for t in (r.stdout or "").split("\0") if t != ""]
    out = {}
    i = 0
    while i < len(toks):
        st = toks[i]; i += 1
        if st[:1] in ("R", "C"):
            if i + 1 >= len(toks):
                break
            old, new = toks[i], toks[i + 1]; i += 2
            out[new] = old if st[:1] == "R" else None
        else:
            if i >= len(toks):
                break
            path = toks[i]; i += 1
            out[path] = None
    return out


def _staged_md(root: Path) -> list:
    """staged 里本次新增/改动/重命名的现役文本；不按工作树是否存在过滤。"""
    out = []
    for p in _staged_path_map(root):
        # 2026-12-09 代际归档：`docs/_archive/` 是归档桶，不进全量清单也不做头部判据
        is_root = p in _ROOT_ENTRY_ALL
        is_doc = p.endswith((".md", ".markdown")) and p.startswith("docs/") \
            and not p.startswith("docs/_archive/")
        is_skill = p.endswith((".md", ".markdown")) and p.startswith(".agents/skills/")
        if is_root or is_doc or is_skill:
            out.append(p)
    return out


def _added_linenos(root: Path, rel: str, old: str | None = None) -> set:
    """单个 staged 文件的 `+` 行号（-U0 只给变化行）：pre-commit 只判本次引入的。

    重命名/复制同时把旧路径传给 git，让 `-M` 能配对，避免整份新文件都被算成新增行。
    """
    paths = [rel] + ([old] if old else [])
    r = run_capture(git_argv(str(root), "diff", "--cached", "-M", "-U0", "--no-color", "--", *paths))
    return added_line_numbers(r.stdout)


def _staged_new(root: Path) -> list:
    """staged 里本次**新增**的文件（ADD），供「新文档全篇判」与「新文档必须带索引」用。"""
    r = run_capture(git_argv(str(root), "diff", "--cached", "--name-only", "-z", "--diff-filter=A"))
    return [p for p in (r.stdout or "").split("\0")
            if p and not p.startswith("docs/_archive/")]   # 归档件不算「新文档必须带索引」


def _staged_new_paths(root: Path) -> list:
    """staged 里本次新增/重命名/复制的**新路径**。

    与 `_staged_new` 的区别：改名只算新增行（旧问题不连坐），但新文件名同样要进
    `docs/_archive/INDEX.md`，否则改名会把原索引行变成旧名、新名成了未收录存量红。
    """
    r = run_capture(git_argv(str(root), "diff", "--cached", "-M", "--name-only", "-z",
                             "--diff-filter=ACR"))
    return [p for p in (r.stdout or "").split("\0")
            if p and not p.startswith("docs/_archive/")]


def lint_staged(root: Path, rels: list):
    """只判本次 staged 的 md（pre-commit 用，D7-7b）。

    为什么不是「跑全量 lint 再过滤」：全量 39 项存量绝大多数与本次改动无关，
    拿它们拦提交 = 任何人改任何文档都被拦到别人清零为止（和 E12 全量闸同一个坑）。
    这里只跑**文件局部判据**（头部四行、引用存在性、裸编号歧义；死证据仍是体检口径，
    见 dead_evidence_report.py —— 430c577 明确回收，存量太多，判红会拦所有人）；
    全局项（编号唯一、INDEX 收录、auto 块、README 表格）留给全量 lint 与 19:30 报文。
    """
    root = Path(root).resolve()
    docs = root / "docs"
    idx = _doc_index(docs)
    dup = _dup_numbers(docs)
    problems, infos = [], []
    long_n = 0
    newf = set(_staged_new(root))
    # 新增文档必须同时进 INDEX（table --write 会自动收录）：否则它一落地就是「未收录」存量红，
    # 且本闸只判本次——不在这里拦，就没人拦得住「新文档不带索引」这个源头（2026-12-09 实测）。
    # 行号来自暂存 diff，正文和 INDEX 必须来自同一个快照；不读未暂存草稿兜底。
    import registry
    rels = sorted(set(rels))
    index_rel = "docs/_archive/INDEX.md"
    if any("\n" in rel for rel in rels):
        return ["无法按行读取含换行符的暂存文档路径"], []
    snapshot = registry.index_texts(root, [index_rel, *rels])
    if snapshot is None:
        return ["无法读取暂存区文档，未执行提交期文档检查"], []
    missing = [rel for rel in rels if rel not in snapshot]
    if missing:
        return [f"{rel}：无法读取暂存区正文" for rel in missing], []
    index_text = snapshot.get(index_rel, "")
    new_docs = [p for p in _staged_new_paths(root) if p.startswith("docs/") and p.endswith(".md")
                and p.count("/") == 1 and Path(p).name != "README.md"]
    for p in new_docs:
        if Path(p).name not in index_text:
            problems.append(f"{p}：新增文档未收录进 docs/_archive/INDEX.md"
                            "——先跑 `python _rigcheck/run.py table --write` 再一起提交")
    olds = _staged_path_map(root)
    added = {rel: None if rel in newf else _added_linenos(root, rel, olds.get(rel))
             for rel in rels}
    for rel in rels:
        p = root / rel
        if p.suffix.lower() not in (".md", ".markdown"):
            continue
        only = added[rel]
        if p.parent == docs and (rel in newf or not only or any(n <= 40 for n in only)):
            # 头部判据只在「新文件」或「这次动了头部」时跑：改正文一行不该被那篇缺头连坐
            pr, long_one = _lint_header(p, root, snapshot[rel])
            problems.extend(pr)
            long_n += 1 if long_one else 0
        elif rel not in _ROOT_ENTRY_MD and p.parent != docs:
            continue
        problems.extend(_lint_refs(p, root, idx, dup, only_lines=only, text=snapshot[rel]))
    if long_n:
        infos.append(f"{long_n} 篇头部「摘要」超 160 字（建议压短；超 240 字已拦）")
    # ⑧ Markdown 相对链接（只判本次改动新增行；新文件全判；_archive/ 不算）
    for rel in rels:
        p = root / rel
        rp = rel
        if p.suffix.lower() not in (".md", ".markdown") and rp != "llms.txt":
            continue
        if rp.startswith("docs/_archive/"):
            continue
        if not (rp in _ROOT_ENTRY_ALL or rp.startswith("docs/") or rp.startswith(".agents/skills/")):
            continue
        problems.extend(_md_link_problems(root, p, added[rel], text=snapshot[rel]))
    return problems, infos


def main(argv=None) -> int:
    import sys
    argv = list(argv or [])
    staged = "--staged" in argv
    argv = [a for a in argv if a != "--staged"]
    root = Path(argv[0] if argv else ".")
    if staged:
        rels = _staged_md(root)
        if not rels:
            print("docs-lint(staged)：本次没有 docs/AGENTS 的 md 改动（跳）")
            return 0
        problems, infos = lint_staged(root, rels)
        for p in problems:
            print("× " + p)
        for i in infos:
            print("· " + i)
        print(f"\ndocs-lint(staged)：{len(problems)} 个问题（只判 {len(rels)} 个本次改动文件，存量不拦）")
        return 1 if problems else 0
    problems, infos = lint(root)
    for p in problems:
        print("× " + p)
    for i in infos:
        print("· " + i)
    print(f"\ndocs-lint：{len(problems)} 个问题 / {len(infos)} 条提醒")
    # 门牌：这一轮 lint 覆盖的 md 里有多少还没入库。CI 检出后 untracked 恒为 0，
    # 所以「本地报缺收录、CI 绿」的一种常见成因是：那份文档只 staged/untracked。
    from infrastructure.registry import provenance as _pv     # 同目录件；import 不上就是环境坏了，该红不该静默
    print("· " + _pv.count_label(_pv.count(root, "docs/*.md"), "docs"))
    return 1 if problems else 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    # 传 argv 是有意义的：`main(argv=None)` 一直在读 `argv[0]` 当根目录，但入口
    # 从来不给——于是 `python docs_lint.py main` 静默地 lint 了 cwd（12-05 实测：
    # 在 CI 布局里传 main 却报「docs/README.md 不存在」，因为 cwd 是 /tmp/ci4）。
    # 参数被吃掉比报错更坏：看起来像仓坏了。
    from core import gate_rc
    raise SystemExit(gate_rc.run_guarded(main, _sys.argv[1:]))
