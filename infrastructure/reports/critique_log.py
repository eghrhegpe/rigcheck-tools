"""critique_log — 锐评结论的机读台账 + 分类/档位闸门

**为什么有它**（2026-11-29 实测触发）：
仓库里跑过 5 轮锐评（子代理审计/质疑/取证，`105` 两篇 + `125`/`503`），
但**只有「采纳 / 未采纳」两栏进了文档，原始发现清单当场丢了**
（`105-11-28` §信息流三视角审计、后端审计两轮）。
丢了等于没发生——下一轮无法回归「当初提的 10 条实现了没有」，
也没法证明哪条结论被谁证伪、依据是什么。

本脚本 = **预先分类 + 三档 + 证据必挂 + 落地必填** 四条：

1. **预先分类**：`TAXONOMY` 八个主题域在**开评之前**就写死。
   一轮锐评必须先声明覆盖哪几个域（`declared_categories`），
   发现清单每条必须落在**已声明**的域里——
   超范围的要么扩声明、要么换轮，**不允许把没归类的发现顺手丢掉**。
   （历史上丢掉的正是这些「不知道该归哪」的发现。）
2. **三档**：`已复核`（主代理用工具/读数重跑过）/ `待复核`（读了但没重跑）/ `线索`（未验证）。
   `已复核` 必须挂**可打开的证据路径**；`线索` 不允许标 `采纳`。
3. **落地必填、计划另存**：状态 `采纳` 的必须写 `landed`（doc 编号 / 段落 / 代码），
   否则下一轮没人知道这条到底做没做；**没做的方案写 `plan`，绝不写 `landed`**——
   2026-11-29 复审实测：30 条挂起项把计划写进 `landed`，下一轮读到
   「新增 status_consistency.py」就当成了已实现（而那文件根本不存在）。
   `landed` = 已落地，机器强制只允许出现在「采纳」上。
4. **证伪留痕**：状态 `证伪` 的必须写清被谁/什么证伪——
   证伪记录比结论本身值钱（`132` 四次自我打脸就是靠这个立住的）。

台账落 `_rigcheck/reports/critique/ledger.json`（机器可读，工具仓）。
人读的索引在 `docs/critiques/README.md`（由 `docgen` 生成表格）。

## schema 2（2026-12-01，docs/196）：结清留痕 + 结构化数值 + 资产归属

schema 1 只有 11 个键、**零数值字段**（R23-F1）、`status_at` 只覆盖 2/218 条——
「当初提的 10 条实现了没有」无法回归。schema 2 只**加派生字段，不改任何原文**：

- `status_history[]`：**追加式**结清留痕 `[{status, at, by, note?}]`。
  改状态是追加而非覆盖，`status_at` 由 `status_history[-1].at` 回填（兼容旧字段）。
  存量迁移只补**单元素**（当前状态 + `by:"migrate"`）——**不伪造历史时点**，
  伪造 = 又一次自证式数据（与 `backup_manifest` 那次同族，docs/194 §二）。
- `metrics{}`：可选结构化数值块（`peak_mm`/`over_total`/`failed_poses`/`unit`/`caliber`/`src`）。
  **只加空壳不填数**：存量条目一律缺省 → 界面显示「未结构化，不能自动对账」。
  绝不从 `claim` 散文正则抽数回填（AGENTS「文档里的机器数字一律不手抄」）。
- `assets[]`：资产归属目录名。**显式写入优先**（`--add-finding/--edit-finding --assets`），
  缺省才由证据/落地/待办路径反解；读侧用 `assets_source: explicit|inferred` 如实标源，
  界面不得把推断值当权威归属（R23-F7）。

用法：
    python _rigcheck\\run.py critique .          # 校验台账（doctor 也跑这条）
    python _rigcheck\\critique_log.py --init .    # 建空台账
    python _rigcheck\\critique_log.py --stats .   # 覆盖率/积压统计
    python _rigcheck\\critique_log.py . --add-round R12 --scope ... --categories 工具,流程
    python _rigcheck\\critique_log.py . --add-finding --round R12 --id R12-F1 \\
        --category 工具 --tier 已复核 --claim ... --status 采纳 --evidence a.py --landed ...
    python _rigcheck\\critique_log.py . --set-status R7-F17 --status 采纳 --landed ...   # 结清挂起项
    python _rigcheck\\critique_log.py . --edit-finding R7-F17 --claim "..." --evidence a.py  # 改写错的条目
    python _rigcheck\\critique_log.py . --migrate-history   # 幂等：补 status_history（不动原文）
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import LOGICAL_REPORTS_PREFIX_SLASH, LOGICAL_TOOL_PREFIX_SLASH, sha256_of  # noqa: E402

import argparse
import functools
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path

# 本文件自己的 ledger_path 指锐评台账（reports/critique/），与资产账本无关——跨根解析用别名引
from rigcheck_util import ledger_path as asset_ledger_path, auto_bind_root, asset_dir_candidates
from rigcheck_util import reports_root, effective_tool_root, tool_repo_root  # 账本在工具仓，不随 --path 资产根漂（docs/753）
from rigcheck_util import file_lock  # R43-F3：写事务跨进程锁；落盘走 write_json

# ── 预先分类（开评前定死，别在评审中临时加域）────────────────────────────
TAXONOMY = ["结构", "绑定", "形变", "动作", "贴图", "文档", "工具", "流程"]

# 三档
TIERS = ["已复核", "待复核", "线索"]

# 四种状态
STATUSES = ["采纳", "拒绝", "证伪", "挂起"]

# ── schema 2（2026-12-01，docs/196）────────────────────────────────────
SCHEMA = 2
# 结清留痕的来源标记：cli = 命令行写路径；migrate = 存量迁移补的单元素（不伪造历史时点）
HISTORY_BY = ["cli", "migrate"]

# 已复核的证据必须能在仓库里打开（相对仓库根）
_EVIDENCE_MUST_EXIST_FOR = "已复核"

# landed 里点名的脚本必须真实存在（R10-F1：治「假装已经做完了：新增了 x.py」——
# 那条 landed 机器判它合法采纳，而 x.py 根本不存在。landed=已落地，只能写真实存在的东西；
# 没做的写 plan，plan 允许文件还不存在）。
_PY_REF_RE = re.compile(r"[A-Za-z0-9_][\w./\\-]*\.py")
# R11-F2：三类漏网/误报的预处理——URL（http://a.com/x.py）整个剥掉；
# 「diagnostics/probes/obj_peek.py/uv_peek.py」这类散文连写把 .py/ 拆成两个 token；
# 裸名 rglob 跳过第三方/临时目录，避免 upstream/ 里的同名文件让本地缺件蒙混通过。
_URL_RE = re.compile(r"https?://\S+")
_CONCAT_RE = re.compile(r"\.py[/\\]")
_SKIP_SEARCH_PARTS = {".git", ".work", "upstream", "node_modules", "venv", ".venv", "legacy"}
# 「新增 xxx 模块/检查器/脚本」这种不写 .py 的措辞，不能当落地证据（R11-F2）
_NEW_WORDS = ("新增", "新建", "创建", "落地到")
_NEW_NOUNS = ("模块", "检查器", "脚本")
# landed 自带这些词 = 作者自己说没落地，不能算「采纳」（R11-F3）
_NOT_DONE_WORDS = ("待落地", "待实现", "未落地", "尚未落地")


@functools.lru_cache(maxsize=8)
def _name_index(base_str: str) -> frozenset:
    """一个根下所有文件名集合，**每个根只走一遍**。

    2026-12-12 fuzz 抓到：原来每个缺失 token 各 rglob 一次 →
    成本 = 缺失数 × 全仓文件数；给个空目录当根本该 0.1s，实测 >25s 卡死。
    索引一次，之后是集合查表。
    """
    base = Path(base_str)
    idx = set()
    for dirpath, dirnames, filenames in os.walk(base):
        # 边遍历边剪：rglob 是"走完再过滤"，4104 个目录 10s；这里跳过整个子树。
        dirnames[:] = [d for d in dirnames if d not in _SKIP_SEARCH_PARTS]
        idx.update(filenames)
    return frozenset(idx)


def _find_local(base: Path, name: str):
    return name in _name_index(str(base)) or None


def _missing_script_refs(root: Path, text: str) -> list[str]:
    """landed 文本里出现的 *.py，逐个核对是否存在。返回找不到的 token。"""
    text = _CONCAT_RE.sub(".py ", _URL_RE.sub(" ", text or ""))
    missing = []
    for m in _PY_REF_RE.finditer(text):
        tok = m.group(0).replace("\\", "/")
        tool = tool_repo_root(root)
        if tok.startswith(LOGICAL_TOOL_PREFIX_SLASH):
            if (tool / tok[len(LOGICAL_TOOL_PREFIX_SLASH):]).exists():
                continue
        if (root / tok).exists():
            continue
        name = Path(tok).name
        if "/" not in tok:
            # 根不像仓库（没有工具仓）就在根本身找——不许回落到**本仓**：
            # 用户指一个空目录时，沉默地去扫自己的仓既慢又不是他要看的（2026-12-12 fuzz）。
            bases = ((tool, root / "docs", root)
                     if tool.is_dir()
                     else (root / "docs", root))
            if any(_find_local(base, name) for base in bases if base.is_dir()):
                continue
        missing.append(tok)
    return missing


def _claims_new_script_no_ref(text: str) -> bool:
    """声称「新增/落地到 模块/检查器/脚本」却没点名任何 .py → 无法验证的落地声明。"""
    t = text or ""
    if not any(w in t for w in _NEW_WORDS):
        return False
    if not any(w in t for w in _NEW_NOUNS):
        return False
    return _PY_REF_RE.search(t) is None


def ledger_path(root: Path) -> Path:
    # 账本权威在工具仓；主仓根恰好同址，资产根/成品根下不能再各拼一份（docs/753）。
    return reports_root(effective_tool_root(root)) / "critique" / "ledger.json"


def empty_ledger() -> dict:
    return {
        "schema": SCHEMA,
        "note": ("锐评结论台账。rounds[] 每轮必须先声明 declared_categories（覆盖哪些主题域），"
                 "findings[] 每条必须落在已声明的域里——超范围先扩声明，"
                 "不允许把没归类的发现丢掉（历史上丢的就是这些）。"),
        "rounds": [],
    }


def load(root: Path, strict: bool = True) -> dict:
    """读台账。`strict=True`（CLI 校验/写路径）坏了直接终止；`strict=False`（docgen 渲染）
    坏了返回空台账 + `_error`，让生成块自己说「台账读不了」。

    为什么不是一律崩：2026-12-01 实测一个截断字节的 `ledger.json` 会让**整条 `run.py table`**
    （check 与 --write 都是）在第一个 critique 生成块上 SystemExit 退出——其余文档的生成块
    同时停止刷新，而报错只指向 ledger，看不出「table 已经死了」。渲染侧降级 + 明说，
    坏数据仍会被 `table --check` 报红（生成块与实际不符），但不再连坐。
    """
    p = ledger_path(root)
    if not p.exists():
        return empty_ledger()
    try:
        return read_json(p)
    except json.JSONDecodeError as e:
        if strict:
            raise SystemExit(f"台账 JSON 坏了：{p}\n  {e}")
        doc = empty_ledger()
        doc["_error"] = str(e)
        return doc


def save(root: Path, doc: dict) -> None:
    p = ledger_path(root)
    # R43-F3：原子落盘——写一半崩/并发读侧不会读到截断的 ledger（旧 write_text 非原子）。
    write_json(p, doc, indent=2, newline=True)


# ── 校验 ──────────────────────────────────────────────────────────────────
def check(root: Path) -> tuple[list[str], list[str]]:
    """返回 (problems, infos)。"""
    root = Path(root).resolve()
    p = ledger_path(root)
    problems: list[str] = []
    infos: list[str] = []

    if not p.exists():
        problems.append(
            f"锐评台账不存在：{p.relative_to(root)}\n"
            f"  → 跑 `python _rigcheck\\critique_log.py --init .` 建台账")
        return problems, infos

    doc = load(root)
    rounds = doc.get("rounds")
    if not isinstance(rounds, list):
        problems.append("台账格式错：`rounds` 不是数组")
        return problems, infos

    seen_round: set[str] = set()
    seen_finding: set[str] = set()
    all_covered: set[str] = set()

    for ri, rnd in enumerate(rounds):
        rid = str(rnd.get("id") or f"<第{ri+1}轮无id>")
        where = f"台账第 {ri+1} 轮 {rid}"

        if rid in seen_round:
            problems.append(f"{where}：轮次 id 重复")
        seen_round.add(rid)

        # 预先分类：声明覆盖哪些域
        declared = rnd.get("declared_categories")
        if not isinstance(declared, list) or not declared:
            problems.append(f"{where}：**没声明覆盖的主题域**"
                            f"（declared_categories 为空）——锐评必须先声明范围，"
                            f"否则发现清单会像 `105` 那两轮一样当场丢掉")
            declared = []
        for c in declared:
            if c not in TAXONOMY:
                problems.append(f"{where}：声明的域 `{c}` 不在分类表里 {TAXONOMY}")
        if len(set(declared)) != len(declared):
            problems.append(f"{where}：declared_categories 有重复")

        # 声明了但本轮没碰的域 —— 不逐轮报（太吵），最后汇总成「全局未覆盖域」
        covered = set()
        for f in rnd.get("findings") or []:
            covered.add(f.get("category"))
        all_covered |= covered

        if not (rnd.get("scope") or "").strip():
            problems.append(f"{where}：没写 scope（本轮审什么）")
        if not (rnd.get("date") or "").strip():
            problems.append(f"{where}：没写 date")

        for fi, f in enumerate(rnd.get("findings") or []):
            fid = str(f.get("id") or f"<{rid} 第{fi+1}条无id>")
            fwhere = f"{where} 发现 {fid}"
            if fid in seen_finding:
                problems.append(f"{fwhere}：发现 id 重复")
            seen_finding.add(fid)

            cat = f.get("category")
            if cat not in TAXONOMY:
                problems.append(f"{fwhere}：分类 `{cat}` 不在分类表里 {TAXONOMY}")
            elif declared and cat not in declared:
                problems.append(
                    f"{fwhere}：分类 `{cat}` **不在本轮声明的域** {declared} 内"
                    f"——先扩 declared_categories 或换轮，"
                    f"别让它变成「不知道该归哪」而丢掉")

            tier = f.get("tier")
            if tier not in TIERS:
                problems.append(f"{fwhere}：档位 `{tier}` 不在 {TIERS}")

            if not (f.get("claim") or "").strip():
                problems.append(f"{fwhere}：没写 claim（发现是什么）")

            status = f.get("status")
            if status not in STATUSES:
                problems.append(f"{fwhere}：状态 `{status}` 不在 {STATUSES}")

            ev = f.get("evidence") or []
            if not isinstance(ev, list):
                problems.append(f"{fwhere}：evidence 必须是数组（每项一个仓库相对路径）")
                ev = []
            if tier == _EVIDENCE_MUST_EXIST_FOR and not ev:
                problems.append(f"{fwhere}：档位「已复核」必须挂证据路径"
                                f"（渲染图/读数 JSON/源码行号），没有就不能算已复核")
            # 只要写了证据就必须存在（不管档位）——写了不存在的路径等于没挂。
            # 证据允许带源码行号（`_rigcheck/x.py:29-31`）：剥掉 :行号 段再查存在性，
            # 整串当路径查在 Windows 下永远 False（`:` 不是合法文件名字符），R16 实测 24 假红。
            for e in ev:
                ep = evidence_path(e)
                if not (root / ep).exists():
                    problems.append(f"{fwhere}：证据路径不存在 → `{e}`")

            if status == "采纳":
                landed_txt = (f.get("landed") or "").strip()
                if not landed_txt:
                    problems.append(f"{fwhere}：状态「采纳」必须写 landed"
                                    f"（落地到哪个 doc 编号/段落/代码），"
                                    f"否则下一轮没人知道做没做")
                else:
                    for miss in _missing_script_refs(root, landed_txt):
                        problems.append(
                            f"{fwhere}：landed 点名的脚本不存在 → `{miss}`"
                            f"（landed 只能写已落地的东西；未做的请写 plan）")
                    if _claims_new_script_no_ref(landed_txt):
                        problems.append(
                            f"{fwhere}：landed 声称新增「模块/检查器/脚本」却没点名任何 .py"
                            f"——无法核验，请写到具体文件，或改用 plan")
                    for w in _NOT_DONE_WORDS:
                        if w in landed_txt:
                            problems.append(
                                f"{fwhere}：landed 含「{w}」——这不是已落地，"
                                f"请改用 plan 并把状态降为「挂起」")
                if tier == "线索":
                    problems.append(f"{fwhere}：档位「线索」不允许标「采纳」"
                                    f"——线索要先复核成「已复核」或「待复核」")
            elif (f.get("landed") or "").strip():
                # 2026-11-29 复审实测：30 条非采纳项把「计划」写进 landed，
                # 下一轮读到「新增 status_consistency.py」会当成已实现。
                # landed = 已落地，只给「采纳」；没做的写 plan。
                problems.append(f"{fwhere}：状态「{status}」却写了 landed"
                                f"——`landed` 专指**已经落地**，只允许用于「采纳」；"
                                f"没做的方案请写 `plan`（否则下一轮会把计划当成已完成）")

            if status == "证伪":
                if not (f.get("falsified_by") or "").strip():
                    problems.append(f"{fwhere}：状态「证伪」必须写 falsified_by"
                                    f"（被什么读数/工具/哪篇 doc 推翻）"
                                    f"——证伪记录比结论本身值钱")

            # ── schema 2 派生字段校验（docs/196）──
            hist = f.get("status_history")
            if hist is not None:
                if not isinstance(hist, list):
                    problems.append(f"{fwhere}：status_history 必须是数组（追加式结清留痕）")
                    hist = []
                for hi, e in enumerate(hist):
                    if not isinstance(e, dict):
                        problems.append(f"{fwhere}：status_history 第 {hi+1} 条不是对象")
                        continue
                    if e.get("status") not in STATUSES:
                        problems.append(f"{fwhere}：status_history 第 {hi+1} 条状态"
                                        f" `{e.get('status')}` 不在 {STATUSES}")
                    if e.get("by") not in HISTORY_BY:
                        problems.append(f"{fwhere}：status_history 第 {hi+1} 条 by "
                                        f" `{e.get('by')}` 不在 {HISTORY_BY}")
                    if not (e.get("at") or "").strip():
                        problems.append(f"{fwhere}：status_history 第 {hi+1} 条缺 at（时点）")
                if hist and status not in [e.get("status") for e in hist
                                           if isinstance(e, dict)]:
                    problems.append(
                        f"{fwhere}：当前状态 `{status}` 不在 status_history 里"
                        f"——留痕与当前状态对不上（结清后忘了追加？）")
                if hist:
                    last = hist[-1]
                    if isinstance(last, dict) and (f.get("status_at") or "") != (last.get("at") or ""):
                        problems.append(
                            f"{fwhere}：status_at `{f.get('status_at')}` 与 status_history 末条 "
                            f"`{last.get('at')}` 不一致——两者应同源")
            elif (f.get("status_at") or "").strip():
                # 有 status_at 却无 history = 旧字段残留，迁移后两者必须并存
                problems.append(
                    f"{fwhere}：有 status_at 但没有 status_history"
                    f"——跑 `critique_log.py --migrate-history .` 补留痕")
            met = f.get("metrics")
            if met is not None and not isinstance(met, dict):
                problems.append(f"{fwhere}：metrics 必须是对象（结构化数值块）")
            asl = f.get("assets")
            if asl is not None and not isinstance(asl, list):
                problems.append(f"{fwhere}：assets 必须是数组（资产目录名）")

    # R23-F8：轮次前缀冲突只告警不判红——存量裸 id（R14/R16/R18-21）是历史事实，改名会断
    # docs 里的大量 finding 引用；新轮次由 add_round 拦（强制日期后缀），存量消费端按 date 消歧。
    for g in round_prefix_groups(rounds):
        ids = " / ".join(f"{x['id']}@{x['date']}" for x in g["ids"])
        infos.append(f"轮次前缀 {g['prefix']} 命中 {len(g['ids'])} 轮：{ids}"
                     f"——按前缀取轮前先按 id 精确命中、再按 date 消歧（R23-F8）")
    for rnd in rounds:
        p = round_num(rnd.get("id"))
        if not p:
            continue
        bad = [str(f.get("id")) for f in (rnd.get("findings") or [])
               if not re.match(rf"^{re.escape(p)}-F\d+$", str(f.get("id") or ""))]
        if bad:
            infos.append(f"轮次 {rnd.get('id')} 有 {len(bad)} 条发现 id 未带 `{p}-F<n>` 前缀"
                         f"（{', '.join(bad[:3])}{' …' if len(bad) > 3 else ''}）"
                         f"——按前缀取发现会漏（R23-F8）")

    # 全局覆盖缺口：分类表里从没被任何一轮碰过的域（值得排下一轮）
    gap = [c for c in TAXONOMY if c not in all_covered]
    if gap:
        infos.append(f"分类表里从未被锐评覆盖过的域：{gap}"
                     f"（排下一轮时优先挑这些）")

    return problems, infos


def is_open(f: dict) -> bool:
    """这条发现是否**未结清**（还欠着东西）。

    - `挂起`：明确还没裁决 → 未结清。
    - `待复核`/`线索` **且** 状态是 `采纳`：采纳了但证据没复核 → 未结清（最需要盯的）。
    - `待复核`/`线索` **且** 状态是 `拒绝`：**已结清**——拒绝本身就是终态，
      「没复核」只说明当初拒得干脆，不代表还欠账。
    - `证伪`：已结清（证伪记录本身就是结论）。
    """
    if f.get("status") == "挂起":
        return True
    if f.get("tier") in ("待复核", "线索") and f.get("status") == "采纳":
        return True
    return False


# ── schema 2 派生字段（docs/196）───────────────────────────────────────
def _asset_dirs(root: Path) -> list[str]:
    """仓库根下的资产目录名（判据：有 asset.json）——反解 assets[] 的候选集。

    只认「目录里有 asset.json」这一条硬信号，不猜文件名、不扫 reports/：
    台账里的证据路径常常是 `_rigcheck/reports/...`，按路径前缀猜资产名会串台。
    2026-12-03 账本搬家后资产住在兄弟仓：枚举域 = 主仓根 + rigcheck-assets + rigcheck-dist，
    账本经 ledger_path 跨根认（assets 根下的账删了也能从 dist 认回来）。
    """
    out = set()
    for base in asset_dir_candidates(root):
        bind = auto_bind_root(base)
        try:
            for p in base.iterdir():
                if p.is_dir() and asset_ledger_path(p, bind).exists():
                    out.add(p.name)
        except OSError:
            pass
    return sorted(out)


def infer_assets(f: dict, asset_dirs: list[str]) -> list[str]:
    """从证据/落地/待办/证伪文本里反解资产目录名。

    只认**完整目录名**出现在文本里（资产目录名含中文与连字符，撞名概率极低）。
    返回的是**推断值**——界面必须标「推断」，不能当权威归属。
    """
    blob = " ".join([
        str(f.get("claim") or ""), str(f.get("landed") or ""),
        str(f.get("plan") or ""), str(f.get("falsified_by") or ""),
    ] + [str(e) for e in (f.get("evidence") or [])])
    return [d for d in asset_dirs if d and d in blob]


def _history(f: dict) -> list[dict]:
    """结清留痕（可能为空——存量未迁移的条目）。"""
    h = f.get("status_history")
    return h if isinstance(h, list) else []


def append_history(f: dict, status: str, at: str, by: str = "cli", note: str = "") -> None:
    """**追加**一条结清留痕（不覆盖历史）。

    为什么追加而非覆盖：台账存在的意义就是回归「当初提的 10 条实现了没有」
    （`docs/critiques/README.md` 开头）。就地覆盖状态 = 那 5 轮锐评的原始发现清单
    当场丢失（建台账的起因），schema 2 不许重演。
    """
    h = _history(f)
    entry = {"status": status, "at": at, "by": by}
    if note:
        entry["note"] = note
    h.append(entry)
    f["status_history"] = h
    f["status_at"] = at          # 兼容旧字段：与 history 末条一致


def _parse_date(s: str) -> date | None:
    s = (s or "").strip()[:10]
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def age_days(f: dict, today: date | None = None) -> int | None:
    """这条未结清项**挂了多久**（天）。

    口径：取 `status_history` 里**第一次进入当前未结清状态**的时点，到今天。
    - 没有 history（存量未迁移）→ None（界面显示「未知」，不猜）。
    - history 里没有当前状态（迁移前就改过状态、没留痕）→ None。
    这不是新增状态语义，只是把已有留痕折算成天数。
    """
    today = today or date.today()
    cur = f.get("status")
    if cur == "挂起":
        target = "挂起"
    elif f.get("tier") in ("待复核", "线索") and cur == "采纳":
        target = "采纳"
    else:
        return None
    h = _history(f)
    first = None
    for e in h:
        if isinstance(e, dict) and e.get("status") == target:
            d = _parse_date(str(e.get("at") or ""))
            if d and (first is None or d < first):
                first = d
    if first is None:
        return None
    return (today - first).days


def migrate_history(root: Path, dry_run: bool = False) -> dict:
    """schema 1 → 2：给每条 finding 补 `status_history` 单元素 + `status_at`。

    **只加派生字段，不碰 `claim`/`landed`/`plan`/`evidence`/`falsified_by` 任何原文。**
    幂等：已有 `status_history` 的条目原样不动，连跑两次结果 deep-equal。

    单元素里的 `at` 用**轮次日期**（发现是哪天提的），不是「迁移当天」——
    迁移当天是伪造时点；轮次日期至少是真的「这条发现存在的那天」。
    `by:"migrate"` 明说这不是一次真实的状态变更。
    """
    root = Path(root).resolve()
    doc = load(root)
    changed = {"schema": 0, "findings": 0, "rounds": 0}
    for rnd in doc.get("rounds") or []:
        rdate = (rnd.get("date") or "").strip()
        for f in rnd.get("findings") or []:
            if _history(f):
                continue
            status = f.get("status")
            if status not in STATUSES:
                continue
            f["status_history"] = [{"status": status, "at": rdate, "by": "migrate"}]
            f["status_at"] = rdate
            changed["findings"] += 1
        changed["rounds"] += 1
    if doc.get("schema") != SCHEMA:
        doc["schema"] = SCHEMA
        changed["schema"] = 1
    if not dry_run and (changed["findings"] or changed["schema"]):
        save(root, doc)
    return changed


def api_view(root: Path, view: str = "index", fid: str | None = None) -> dict:
    """资产控制台 `/api/critique` 的只读视图：轮次索引 + 发现全量 + 分类覆盖 + 台账指纹。

    与 docgen 的分工：docgen 出**静态三张表**进 `docs/critiques/README.md`，这里出**可筛选的
    机读数据**进控制台页面。两边都不改台账，读的是同一份 `ledger.json`，且都走 `strict=False`
    ——坏 JSON 要让界面明说「台账读不了」，而不是把请求打崩（R22-F6 同族）。

    `view="detail"` + `fid` → 单条详情（含完整 `status_history`）；`view="index"`（默认）→ 全量索引。
    **无参返回形状保持不变**（`viewer_contract_check.py` 现有 3 项断言与前端缓存键依赖它）。
    """
    root = Path(root).resolve()
    p = ledger_path(root)
    out = {"generated": datetime.now().astimezone().isoformat(timespec="seconds"),
           "path": None, "exists": p.exists(), "sha12": None, "error": None,
           "view": view,
           "taxonomy": TAXONOMY, "tiers": TIERS, "statuses": STATUSES,
           "rounds": [], "findings": [], "coverage": [], "stats": {}}
    try:
        out["path"] = str(p.relative_to(root)).replace("\\", "/")
    except ValueError:
        out["path"] = str(p).replace("\\", "/")
    if p.exists():
        h = sha256_of(p, short=12)
        if h is not None:
            out["sha12"] = h
    doc = load(root, strict=False)
    if doc.get("_error"):
        out["error"] = doc["_error"]
        return out
    rounds = doc.get("rounds") if isinstance(doc.get("rounds"), list) else []
    # R23-F8：轮次顺序认 date（33/33 齐全），不认 id 字符串——裸 R14 与带日期 R14 并存时
    # 字符串排序会把 11-30 排到 12-01 后面。稳定 tiebreak 用 id。
    rounds = sorted(rounds, key=round_key)
    asset_dirs = _asset_dirs(root)
    cnt = {c: 0 for c in TAXONOMY}
    opn = {c: 0 for c in TAXONOMY}
    today = date.today()
    for rnd in rounds:
        fs = rnd.get("findings") or []
        t = {k: 0 for k in TIERS}
        s = {k: 0 for k in STATUSES}
        n_open = 0
        for f in fs:
            if f.get("tier") in t:
                t[f["tier"]] += 1
            if f.get("status") in s:
                s[f["status"]] += 1
            c = f.get("category")
            if c in cnt:
                cnt[c] += 1
                if is_open(f):
                    opn[c] += 1
            open_ = is_open(f)
            if open_:
                n_open += 1
            hist = _history(f)
            # R23-F7：显式 `assets`（--add-finding/--edit-finding 写入）优先；缺省才从
            # 证据/落地/待办文本反解。`assets_source` 让界面能如实标注「推断」而非当权威归属。
            _asl = f.get("assets")
            if isinstance(_asl, list):
                assets, assets_src = _asl, "explicit"
            else:
                assets, assets_src = infer_assets(f, asset_dirs), "inferred"
            rec = {
                "id": f.get("id"), "round": rnd.get("id"), "date": rnd.get("date"),
                "category": c, "tier": f.get("tier"), "status": f.get("status"),
                "claim": f.get("claim"), "landed": f.get("landed"), "plan": f.get("plan"),
                "falsified_by": f.get("falsified_by"), "evidence": f.get("evidence") or [],
                "open": open_,
                # ── schema 2 派生字段（docs/196）──
                "status_history": hist,
                "has_history": bool(hist),
                "age_days": age_days(f, today),
                "assets": assets,
                "assets_source": assets_src,
                "metrics": f.get("metrics") or None,
                "status_at": f.get("status_at") or (hist[-1].get("at") if hist else None),
            }
            out["findings"].append(rec)
            if view == "detail" and fid and str(rec["id"]) == str(fid):
                out["detail"] = rec
        out["rounds"].append({"id": rnd.get("id"), "date": rnd.get("date"),
                              "scope": rnd.get("scope"), "agents": rnd.get("agents"),
                              "declared_categories": rnd.get("declared_categories") or [],
                              "n": len(fs), "n_open": n_open,
                              "per_tier": t, "per_status": s})
    out["coverage"] = [{"category": c, "n": cnt[c], "open": opn[c]} for c in TAXONOMY]
    # R23-F8：前缀冲突的机读清单（界面/脚本按前缀取轮前先看它，别 startswith 一把梭）。
    out["round_id_collisions"] = round_prefix_groups(rounds)
    # stats 的形状**不动**（既有测试用 deep-equal 断言它，加键即红）。
    # schema 2 的两个覆盖率放顶层：留痕覆盖 = 有 status_history 的条数，
    # 结构化覆盖 = 有 metrics 的条数（存量 0 —— 指标回填器未做，见 docs/196）。
    out["with_history"] = sum(1 for f in out["findings"] if f["has_history"])
    out["with_metrics"] = sum(1 for f in out["findings"] if f.get("metrics"))
    out["with_explicit_assets"] = sum(1 for f in out["findings"] if f.get("assets_source") == "explicit")
    out["stats"] = {"rounds": len(rounds), "findings": len(out["findings"]),
                    "open": sum(1 for f in out["findings"] if f["open"]),
                    "per_tier": {k: sum(1 for f in out["findings"] if f.get("tier") == k) for k in TIERS},
                    "per_status": {k: sum(1 for f in out["findings"] if f.get("status") == k)
                                   for k in STATUSES}}
    # 销账队列的排序源（docs/196 §界面）：未结清项按「先做哪条」排，不按时间排。
    # 1) 挂得久的在前（age_days 大的在前；无留痕的排最后——不猜时点）
    # 2) 有 plan 的在前（没方案的先补方案）
    # 3) 同域聚拢（一次处理一批）
    open_list = [f for f in out["findings"] if f["open"]]
    open_list.sort(key=lambda x: (-(x["age_days"] if x["age_days"] is not None else -1),
                                  0 if (x.get("plan") or "").strip() else 1,
                                  str(x.get("category") or ""), str(x.get("id") or "")))
    out["open_by_age"] = open_list
    if view == "detail" and fid and "detail" not in out:
        out["error"] = f"找不到发现：{fid}"
    return out


def set_status(root, fid, status, landed=None, plan=None, falsified_by=None, note=None) -> None:
    """改一条发现的处置（挂起 → 采纳等）。R8-F4 同纪律：**枚举与必填在写之前判**，
    不靠事后再被 `check` 打回。

    为什么要有：结清一条挂起项原先只能手编 `ledger.json`——那正是 R8-F4 建写路径要消灭的东西
    （手编会写出「采纳但没有 landed」「线索标成采纳」这类机检才发现的坏状态）。

    schema 2（docs/196）：状态变更**追加**到 `status_history[]`（不覆盖历史），
    `status_at` 与末条留痕的时点一致。
    """
    doc = load(root)
    if status not in STATUSES:
        raise SystemExit(f"状态不在 {STATUSES}：{status}")
    hit = None
    for rnd in doc.get("rounds") or []:
        for f in rnd.get("findings") or []:
            if str(f.get("id")) == str(fid):
                hit = (rnd, f)
                break
        if hit:
            break
    if hit is None:
        raise SystemExit(f"找不到发现：{fid}（`--stats` 看现有条目）")
    rnd, f = hit
    if status == "采纳":
        txt = (landed if landed is not None else f.get("landed") or "").strip()
        if not txt:
            raise SystemExit("状态「采纳」必须 --landed（落地到哪个 doc/代码），"
                             "否则下一轮没人知道做没做")
        miss = _missing_script_refs(Path(root).resolve(), txt)
        if miss:
            raise SystemExit(f"landed 点名的脚本不存在：{miss}")
        if _claims_new_script_no_ref(txt):
            raise SystemExit("landed 声称新增模块/检查器/脚本却没点名任何 .py")
        for w in _NOT_DONE_WORDS:
            if w in txt:
                raise SystemExit(f"landed 含「{w}」——这不是已落地，请留在 挂起 并写 --plan")
        if f.get("tier") == "线索":
            raise SystemExit("档位「线索」不允许标「采纳」——先复核成「已复核」或「待复核」")
        f["landed"] = txt
        f.pop("plan", None)
    elif status == "证伪":
        txt = (falsified_by if falsified_by is not None else f.get("falsified_by") or "").strip()
        if not txt:
            raise SystemExit("状态「证伪」必须 --falsified-by（被什么读数/工具/哪篇 doc 推翻）")
        f["falsified_by"] = txt
    else:
        if landed:
            raise SystemExit("`landed` 只能用于「采纳」")
        if plan:
            f["plan"] = plan.strip()
    if plan is not None and status != "采纳":
        f["plan"] = plan.strip()
    f["status"] = status
    at = date.today().isoformat()
    f["status_at"] = at
    # 控制台销账按钮生成的命令一直带 --note（契约 vw-crit-settle），但 CLI 原先没有这个参数
    # → 复制出来执行直接 unrecognized arguments。补参数并写进留痕（by=cli 之外的变更说明）。
    append_history(f, status, at, by="cli", note=(note or "").strip())
    save(root, doc)
    print(f"已改状态 {fid}：{rnd.get('id')} → {status}")


def edit_finding(root, fid, *, claim=None, category=None, tier=None, evidence=None,
                 assets=None) -> None:
    """改一条发现的内容（claim / category / tier / evidence / assets）。

    R23-F3：`set_status` 只接 status/landed/plan/falsified_by，claim/category/tier/evidence
    写错只能手编 `ledger.json`——而 `critique_log.py` 的注释自述手编正是要消灭的坏状态来源，
    这是当前最大的自相矛盾。本函数补上这个写出口。

    护栏与 `--add-finding` 同严：枚举先判、证据路径写时校验存在性。
    """
    root = Path(root).resolve()
    doc = load(root)
    hit = None
    for rnd in doc.get("rounds") or []:
        for f in rnd.get("findings") or []:
            if str(f.get("id")) == str(fid):
                hit = (rnd, f)
                break
        if hit:
            break
    if hit is None:
        raise SystemExit(f"找不到发现：{fid}")
    rnd, f = hit
    if category is not None:
        if category not in TAXONOMY:
            raise SystemExit(f"分类不在分类表：{category}（可选 {TAXONOMY}）")
        declared = rnd.get("declared_categories") or []
        if declared and category not in declared:
            raise SystemExit(f"分类 {category} 不在本轮声明的域 {declared} 内")
    if tier is not None and tier not in TIERS:
        raise SystemExit(f"档位不在 {TIERS}：{tier}")
    if claim is not None and not claim.strip():
        raise SystemExit("--claim 不能为空")
    # R38-F28：守卫必须判**本调用即将写入的** tier，不是旧档位。
    # 原先 f.get("tier") 在 evidence 块里读到旧值，升档（线索→已复核）无证据时不触发。
    new_tier = tier if tier is not None else f.get("tier")
    # 同时拦「已复核+采纳」以外的非法档位-状态组合：把已采纳条目降成线索。
    if new_tier == "线索" and f.get("status") == "采纳":
        raise SystemExit("档位「线索」不能配状态「采纳」——先把 status 降回 挂起 或 改为 证伪")
    if evidence is not None:
        ev = _parse_list(evidence)
        miss = _missing_evidence(root, ev)
        if miss:
            raise SystemExit(f"证据路径不存在：{miss}")
        f["evidence"] = ev
        if new_tier == "已复核" and not ev:
            raise SystemExit("档位「已复核」必须挂证据路径")
    if category is not None:
        f["category"] = category
    if tier is not None:
        f["tier"] = tier
    if claim is not None:
        f["claim"] = claim.strip()
    if assets is not None:
        f["assets"] = _parse_list(assets)
    save(root, doc)
    print(f"已改发现 {fid}（{rnd.get('id')}）")


# 219 账/料判据（docs/219）：锐评台账的 `evidence[]` 只该指「账」——唯一存放处的读数、
# 源码、doc。可重跑的探针 dump（`_rigcheck/reports/**` 里那些 MB 级 defect/part 导出件）
# 按判据不进任何库，于是探针跑完后路径必然变红：台账 25 条死路径全部属于这一族（实测 16 条发现，
# 每条都还留有 ≥1 条活证据）。红灯长期挂着 = 检查失去信号价值，真漂移会被淹在旧红里
# （AGENTS「账仓已跟踪却不在盘一律处理掉」是同一条纪律的另一面）。
# 所以给一个**受约束的退役出口**：只允许退役指向 `_rigcheck/reports/` 的死路径，
# 且必须写 reason；退役项进 `evidence_retired[]` 留痕，不静默删除。
# 指向代码/docs 的死路径不在这里处理——那是真漂移，只能改路径或改结论。
_RETIRABLE_PREFIX = LOGICAL_REPORTS_PREFIX_SLASH


def prune_evidence(root, fid, reason) -> None:
    """把一条发现里「已不存在的 dump 证据」移到 `evidence_retired[]` 留痕。"""
    root = Path(root).resolve()
    if not (reason or "").strip():
        raise SystemExit("--prune-evidence 必须 --reason（退役理由：按 219 判据出库？重跑命令是什么？）")
    doc = load(root)
    hit = None
    for rnd in doc.get("rounds") or []:
        for f in rnd.get("findings") or []:
            if str(f.get("id")) == str(fid):
                hit = (rnd, f)
                break
        if hit:
            break
    if hit is None:
        raise SystemExit(f"找不到发现：{fid}")
    rnd, f = hit
    ev = f.get("evidence") or []
    live, dead = [], []
    for e in ev:
        (live if (root / evidence_path(e)).exists() else dead).append(e)
    if not dead:
        raise SystemExit(f"{fid} 的证据全在盘，没有可退役项")
    out_of_scope = [e for e in dead if not evidence_path(e).replace("\\", "/").startswith(_RETIRABLE_PREFIX)]
    if out_of_scope:
        raise SystemExit(f"这些死证据不指向 reports/ 读数，不算「料出库」而是真断链，"
                         f"得改路径或改结论：{out_of_scope}")
    if not live:
        raise SystemExit(f"{fid} 退役后一条证据都不剩——先重跑探针落账或把档位降到「待复核」，"
                         "别把「已复核」挂在空证据上")
    at = date.today().isoformat()
    f.setdefault("evidence_retired", [])
    for e in dead:
        f["evidence_retired"].append({"path": e, "reason": reason.strip(), "date": at})
    f["evidence"] = live
    save(root, doc)
    print(f"已退役 {fid} 的 {len(dead)} 条 dump 证据（留 live {len(live)} 条）")


def _missing_evidence(root: Path, ev: list[str]) -> list[str]:
    """证据路径写时校验（剥 `:行号` 后查存在性）。

    R23-F4：`add_finding` 只判「已复核必须挂证据」，拼错的路径要等 `run.py critique` 才红。
    `check` 里的同一判据已经剥过行号（Windows 下 `:` 不是合法文件名字符，R16 实测 24 假红），
    这里用同一套剥法，避免「写时绿、检查时红」的双口径。
    """
    miss = []
    for e in ev:
        ep = evidence_path(e)
        if not (Path(root) / ep).exists():
            miss.append(e)
    return miss


def _next_fid(doc: dict, round_id: str) -> str:
    """自动分配发现 id：`R{轮次号}-F{下一个}`。

    R23-F4：编号原要手算，拼重靠事后兜底。轮次 id 形如 `R23` / `R22-2026-12-01-ledger-display-reliability`
    ——前者直接取 `R23`，后者取前缀 `R22`（与既有 `R22-F5` 命名同形）。
    """
    m = re.match(r"^R(\d+)", str(round_id))
    prefix = f"R{m.group(1)}" if m else str(round_id)
    n = 0
    for rnd in doc.get("rounds") or []:
        for f in rnd.get("findings") or []:
            fid = str(f.get("id") or "")
            mm = re.match(rf"^{re.escape(prefix)}-F(\d+)$", fid)
            if mm:
                n = max(n, int(mm.group(1)))
    return f"{prefix}-F{n + 1}"


def round_num(round_id) -> str | None:
    """轮次 id 的 `R<n>` 前缀（R23-F8 的唯一分组键）；不是 R<n> 形状回 None。"""
    m = re.match(r"^R(\d+)", str(round_id or ""))
    return f"R{m.group(1)}" if m else None


def round_key(rnd: dict) -> tuple:
    """轮次稳定排序键：先 `date` 再 `id`。

    R23-F8：裸 id（R14/R16/R18-21）与带日期后缀的 id 混用，按 id 字符串排序会把
    R14（11-30）排到 R14-2026-12-01-…（12-01）之后。date 是 33/33 齐全的独立字段。
    """
    return (str(rnd.get("date") or ""), str(rnd.get("id") or ""))


def round_prefix_groups(rounds_):
    """按 `R<n>` 前缀聚合轮次，只返回命中 >1 轮 id 的组（R23-F8 机读清单）。

    返回 `[{"prefix": "R14", "ids": [{"id","date"}, ...]}]`。前缀是弱身份键：
    R14 与 R14-2026-12-01-… 都归 R14，按前缀取轮会命中两轮——调用方必须先按 id 精确命中，
    拿不到再按 date 消歧，不能只做 startswith。
    """
    groups: dict[str, list[dict]] = {}
    for rnd in rounds_ or []:
        p = round_num(rnd.get("id"))
        if not p:
            continue
        groups.setdefault(p, []).append({"id": rnd.get("id"), "date": rnd.get("date")})
    return [{"prefix": p, "ids": v}
            for p, v in sorted(groups.items())
            if len({str(x["id"]) for x in v}) > 1]


def stats(root: Path) -> dict:
    root = Path(root).resolve()
    doc = load(root)
    per_tier: dict[str, int] = {t: 0 for t in TIERS}
    per_status: dict[str, int] = {s: 0 for s in STATUSES}
    per_cat: dict[str, int] = {c: 0 for c in TAXONOMY}
    rounds = doc.get("rounds") or []
    for rnd in rounds:
        for f in rnd.get("findings") or []:
            if f.get("tier") in per_tier:
                per_tier[f["tier"]] += 1
            if f.get("status") in per_status:
                per_status[f["status"]] += 1
            if f.get("category") in per_cat:
                per_cat[f["category"]] += 1
    backlog = [
        f for rnd in rounds for f in (rnd.get("findings") or [])
        if is_open(f)
    ]
    return {
        "rounds": len(rounds),
        "findings": sum(len(r.get("findings") or []) for r in rounds),
        "per_tier": per_tier,
        "per_status": per_status,
        "per_category": per_cat,
        "backlog": len(backlog),
    }


def _parse_list(s: str) -> list[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def evidence_path(ev) -> str:
    """证据串 → 可查的路径。剥掉 `:行号` / `:12-34` 尾段并统一斜杠。

    单源（R31-F4）：`check`、`add_finding` 写时校验、以及 test_regression 的
    「账/账仓/料」归属判据都用这一套剥法——各剥一次就会出现「写时绿、检查时红」的双口径
    （R23-F4 已为 Windows 的 `:` 踩过 24 条假红）。
    """
    return re.sub(r":[0-9]+(-[0-9]+)?$", "", str(ev)).replace("\\", "/")


def add_round(root, rnd_id, rnd_date, scope, agents, categories) -> None:
    """R8-F4：写路径 —— 枚举校验在写之前，而不是手编 JSON 撞 check 才知道。"""
    doc = load(root)
    if any(str(r.get("id")) == rnd_id for r in doc.get("rounds") or []):
        raise SystemExit(f"轮次 id 已存在：{rnd_id}")
    cats = _parse_list(categories)
    if not cats:
        raise SystemExit("--categories 必填（逗号分隔，至少一个主题域）")
    bad = [c for c in cats if c not in TAXONOMY]
    if bad:
        raise SystemExit(f"分类不在分类表：{bad}（可选 {TAXONOMY}）")
    if not (scope or "").strip():
        raise SystemExit("--scope 必填（本轮审什么）")
    rnd_date = (rnd_date or date.today().isoformat()).strip()
    # R23-F8：新轮次不允许与既有轮次共用 `R<n>` 前缀（存量裸 id 是历史事实，只告警；
    # 新增一律带日期后缀，否则「按前缀取轮」从此永远命中两轮）。
    p = round_num(rnd_id)
    if p:
        clash = [str(r.get("id")) for r in doc.get("rounds") or []
                 if round_num(r.get("id")) == p]
        if clash:
            raise SystemExit(
                f"轮次前缀 {p} 已被占用：{clash}——新轮次 id 必须带日期后缀"
                f"（如 {p}-{rnd_date}-主题），别再落一个裸 {p}（R23-F8）")
    doc.setdefault("rounds", []).append({
        "id": rnd_id, "date": rnd_date, "scope": scope.strip(),
        "agents": (agents or "").strip(),
        "declared_categories": cats, "findings": [],
    })
    save(root, doc)
    print(f"已加轮次 {rnd_id}（{rnd_date}，域 {cats}）")


def add_finding(root, *, round_id, fid, category, tier, claim, status,
                evidence=None, landed=None, plan=None, falsified_by=None,
                assets=None) -> None:
    root = Path(root).resolve()
    doc = load(root)
    rnd = next((r for r in doc.get("rounds") or [] if str(r.get("id")) == round_id), None)
    if rnd is None:
        raise SystemExit(f"找不到轮次：{round_id}")
    declared = rnd.get("declared_categories") or []
    if category not in TAXONOMY:
        raise SystemExit(f"分类不在分类表：{category}（可选 {TAXONOMY}）")
    if declared and category not in declared:
        raise SystemExit(f"分类 {category} 不在本轮声明的域 {declared} 内")
    if tier not in TIERS:
        raise SystemExit(f"档位不在 {TIERS}：{tier}")
    if status not in STATUSES:
        raise SystemExit(f"状态不在 {STATUSES}：{status}")
    if not (claim or "").strip():
        raise SystemExit("--claim 必填")
    all_ids = {str(f.get("id")) for r in doc.get("rounds") or [] for f in r.get("findings") or []}
    # R23-F4：编号原要手算（且须与既有前缀同形），这里自动分配；显式给了就用给的。
    if not fid:
        fid = _next_fid(doc, str(round_id))
    if fid in all_ids:
        raise SystemExit(f"发现 id 已存在：{fid}")
    ev = _parse_list(evidence)
    if tier == "已复核" and not ev:
        raise SystemExit("档位「已复核」必须 --evidence（逗号分隔路径）")
    # R23-F4：证据路径写时校验存在性，不再等 run.py critique 才红。
    miss = _missing_evidence(root, ev)
    if miss:
        raise SystemExit(f"证据路径不存在：{miss}")
    if status == "采纳":
        if not (landed or "").strip():
            raise SystemExit("状态「采纳」必须 --landed；没做的请用 挂起 + --plan")
        miss = _missing_script_refs(root, landed)
        if miss:
            raise SystemExit(f"landed 点名的脚本不存在：{miss}")
        if _claims_new_script_no_ref(landed):
            raise SystemExit("landed 声称新增模块/检查器/脚本却没点名任何 .py")
        for w in _NOT_DONE_WORDS:
            if w in landed:
                raise SystemExit(f"landed 含「{w}」——这不是已落地，请用 挂起 + --plan")
    elif landed:
        raise SystemExit("`landed` 只能用于「采纳」；没做的请用 --plan")
    if status == "证伪" and not (falsified_by or "").strip():
        raise SystemExit("状态「证伪」必须 --falsified-by")
    f = {"id": fid, "category": category, "tier": tier,
         "claim": claim.strip(), "status": status}
    if ev:
        f["evidence"] = ev
    if landed:
        f["landed"] = landed.strip()
    if plan:
        f["plan"] = plan.strip()
    if falsified_by:
        f["falsified_by"] = falsified_by.strip()
    # R23-F7：`--assets` 原先只有 --edit-finding 消费，--add-finding 广告了却静默丢弃。
    # 显式归属优先于读时推断（api_view 的 assets_source 据此标 explicit/inferred）。
    asl = _parse_list(assets)
    if asl:
        f["assets"] = asl
    # schema 2：新增条目自带一条留痕（来源 cli——这是一次真实的写入）
    at = date.today().isoformat()
    f["status_at"] = at
    f["status_history"] = [{"status": status, "at": at, "by": "cli"}]
    rnd.setdefault("findings", []).append(f)
    save(root, doc)
    print(f"已加发现 {fid} → {round_id}（{status}）")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="锐评结论台账：校验 / 建表 / 统计 / 追加")
    ap.add_argument("path", nargs="?", default=".", help="仓库根")
    ap.add_argument("--init", action="store_true", help="建空台账（已存在则不覆盖）")
    ap.add_argument("--stats", action="store_true", help="只打统计")
    # R8-F4 写路径
    ap.add_argument("--add-round", metavar="ID", help="追加一轮（需 --scope --categories）")
    ap.add_argument("--add-finding", action="store_true", help="追加一条发现（需 --round --id ...）")
    ap.add_argument("--set-status", metavar="ID",
                    help="改一条发现的处置（结清挂起项用；需 --status，采纳还要 --landed）")
    ap.add_argument("--edit-finding", metavar="ID",
                    help="改一条发现的内容（claim/category/tier/evidence；R23-F3）")
    ap.add_argument("--prune-evidence", metavar="ID",
                    help="退役一条发现里已不存在的 reports/ dump 证据（需 --reason；"
                         "移到 evidence_retired[] 留痕，219 账/料判据）")
    ap.add_argument("--reason", help="退役理由（配合 --prune-evidence）")
    ap.add_argument("--migrate-history", action="store_true",
                    help="schema 1→2：幂等补 status_history（不动任何原文）")
    ap.add_argument("--dry-run", action="store_true", help="只算不落盘（配合 --migrate-history）")
    ap.add_argument("--date", help="轮次日期（默认今天）")
    ap.add_argument("--scope", help="本轮审什么")
    ap.add_argument("--agents", help="参与代理/方法")
    ap.add_argument("--categories", help="声明覆盖域，逗号分隔")
    ap.add_argument("--round", dest="round_id", help="发现所属轮次 id")
    ap.add_argument("--id", dest="fid", help="发现 id")
    ap.add_argument("--category", help="主题域")
    ap.add_argument("--tier", help="档位")
    ap.add_argument("--claim", help="发现是什么")
    ap.add_argument("--status", help="状态")
    ap.add_argument("--evidence", help="证据路径，逗号分隔")
    ap.add_argument("--assets", help="资产归属目录名，逗号分隔（schema 2；缺省由路径推断）")
    ap.add_argument("--landed", help="已落地到哪（仅采纳）")
    ap.add_argument("--note", help="状态变更备注（写入 status_history[].note；控制台销账命令同款）")
    ap.add_argument("--plan", help="未做的方案")
    ap.add_argument("--falsified-by", dest="falsified_by", help="被什么推翻（仅证伪）")
    args = ap.parse_args(argv)

    if not Path(args.path).is_dir():
        # 2026-12-12 fuzz：`@@@` 这种不存在的根会让 rglob 从错误位置扫全盘（>25s 卡死），
        # 先判存在再干活——用法错就一句提示 + rc=2，不许装成"正在检查"。
        print(f"× 仓库根不存在或不是目录：{args.path}", file=sys.stderr)
        return 2
    root = Path(args.path).resolve()

    if args.add_round:
        with file_lock(ledger_path(root)):
            add_round(root, args.add_round, args.date, args.scope, args.agents, args.categories)
        return 0
    if args.set_status:
        with file_lock(ledger_path(root)):
            set_status(root, args.set_status, args.status, args.landed, args.plan,
                       args.falsified_by, args.note)
        return 0
    if args.edit_finding:
        if not any([args.claim, args.category, args.tier, args.evidence, args.assets]):
            raise SystemExit("--edit-finding 至少要给一个要改的字段"
                             "（--claim / --category / --tier / --evidence / --assets）")
        with file_lock(ledger_path(root)):
            edit_finding(root, args.edit_finding, claim=args.claim, category=args.category,
                         tier=args.tier, evidence=args.evidence, assets=args.assets)
        return 0
    if args.prune_evidence:
        with file_lock(ledger_path(root)):
            prune_evidence(root, args.prune_evidence, args.reason)
        return 0
    if args.migrate_history:
        with file_lock(ledger_path(root)):
            ch = migrate_history(root, dry_run=args.dry_run)
        print(f"迁移{'（未落盘）' if args.dry_run else ''}：schema 标记 {ch['schema']} · "
              f"补 status_history {ch['findings']} 条 / {ch['rounds']} 轮")
        return 0
    if args.add_finding:
        need = {"round_id": "--round", "category": "--category",
                "tier": "--tier", "claim": "--claim", "status": "--status"}
        for k, flag in need.items():
            if not getattr(args, k):
                raise SystemExit(f"{flag} 必填")
        with file_lock(ledger_path(root)):
            add_finding(root, round_id=args.round_id, fid=args.fid, category=args.category,
                        tier=args.tier, claim=args.claim, status=args.status,
                        evidence=args.evidence, landed=args.landed, plan=args.plan,
                        falsified_by=args.falsified_by, assets=args.assets)
        return 0

    if args.init:
        p = ledger_path(root)
        if p.exists():
            print(f"台账已存在，不覆盖：{p}")
        else:
            save(root, empty_ledger())
            print(f"已建台账：{p}")
        return 0

    if args.stats:
        st = stats(root)
        print(f"轮次 {st['rounds']} ｜ 发现 {st['findings']} ｜ 待处理积压 {st['backlog']}")
        print(f"  档位   {st['per_tier']}")
        print(f"  状态   {st['per_status']}")
        print(f"  分类   {st['per_category']}")
        return 0

    problems, infos = check(root)
    for i in infos:
        print(f"· {i}")
    for p_ in problems:
        print(f"× {p_}")
    print(f"\ncritique-check：{len(problems)} 个问题")
    return 1 if problems else 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    from rigcheck_util import exit_cli
    sys.exit(exit_cli(main))
