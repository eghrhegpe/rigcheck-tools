"""docdup.py — 文档近重复检测：同一结论带数字养在 N 处

    python _rigcheck\\run.py docdup .

为什么存在：docs 是知识库，重复养两份 = 每篇多一处要同步维护的副本，
手抄数字会漂（与 docgen 的「数字只活在一处」互补——那管生成块，这里管全文）。
真正值得报的不是阶段指针样板（AGENTS 本来就要求手写固定格式，
资产 说明.md 默认排除、--include-notes 才包含），
而是「一个编号文档几乎整个被另一个编号文档复制」——同一结论带数字养在两处，
改一处漏一处，是幻觉的温床。**独立复现记录不算**（AGENTS 鼓励，
400↔600 那对 containment 才 5%，默认阈值 40% 不命中）。

三层探测（默认只报 ②，①③ 是 infos 不阻断——信任比覆盖重要，宁可漏几条不产假阳性）：
① 跨文件逐字同句（默认 ≥24 字，剥 auto/markdown 后）：可能命中 AGENTS 要求的
   阶段指针样板（「当前S5完，下一步入口：S6终产物等定调（ADR-001）」），
   所以只做 infos 供人工判读，不阻断；
② 文件对 shingle 包含率（默认 ≥40% 的较小文件）→ problems：
   一个文档几乎整个在另一个里，同一结论养在两处；
③ 高频短语扩散（≥3 文件）：只报 top 10 摘要，不阻断。

排除：upstream/（第三方 clone 树，509 个 md 会盖满结果，**不排除则整个扫描是废数**）、
      .work/（试验中间件）、_rigcheck/（工具仓）、.git/、sandbox/。
GBK 防护：main() 里 sys.stdout.reconfigure(utf-8)，否则 Windows 控制台中文短语打印会炸。
"""
from __future__ import annotations

import collections
import os
import re
import sys
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from rigcheck_util import LOGICAL_TOOL_PREFIX, SNAPSHOT_BACKUP_DIR  # 快照夹（docs/148）单一来源
from proc_io import ensure_utf8_stdio  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

# 第三方 clone 树 / 试验中间件 / 工具仓 / 引擎缓存——全排除。
# upstream/ 尤其关键：6 个 clone 仓库 509 个 md 全是它们的，不排除则扫描是废数。
SKIP_DIRS = {".git", "upstream", ".work", LOGICAL_TOOL_PREFIX, "node_modules",
             "sandbox", ".office-claw", ".workbuddy", "__pycache__",
             "legacy", "papers", "reference", "vendor"}
SKIP_DIRS.add(SNAPSHOT_BACKUP_DIR)   # 迁移快照夹（docs/148）：整夹已退出主仓，旧版 说明.md 是
                                     # 迁回前的历史副本，收进来 = 同一资产两份互相矛盾状态进扫描


def _md_files(root: Path, include_notes: bool) -> list[str]:
    """收全仓 md：默认只收 docs/ + AGENTS.md（资产 说明.md 有手写样板，--include-notes 才包含）"""
    out = []
    for p in root.rglob("*.md"):
        rel = p.relative_to(root).as_posix()
        # R38-F37：原来对整个路径做子串匹配——SKIP_DIRS 里有 'upstream'/'legacy'，
        # docs/735-upstream_notes.md 这种文件名含目录名的文档被整篇误排除（漏扫）。
        # 排除的是「目录段」，就按路径段比。
        parts = rel.split("/")
        if any(seg in parts for seg in SKIP_DIRS):
            continue
        if not include_notes and rel != "AGENTS.md" and not rel.startswith("docs/"):
            continue
        out.append(rel)
    return sorted(out)


def _clean(t: str) -> str:
    """归一化：剥 auto 块/注释、代码围栏、行内代码、链接、markdown 语法 + 所有空白。
    auto 块不剥会被 docgen 的生成内容误判成重复（生成块本来就该活在一处）。"""
    t = re.sub(r"<!--.*?-->", "", t, flags=re.S)
    t = re.sub(r"```.*?```", "", t, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"[|#*>`\s]+", "", t)
    return t


# ------------------------------------------------------------------ ① 逐字同句
def check_sents(texts: dict, min_sent: int) -> dict:
    """跨文件逐字同句 → {句子: [文件...]}。只报 ≥min_sent 字的（短句/样板误报太多）。"""
    owner: dict[str, set] = collections.defaultdict(set)
    for rp, t in texts.items():
        for s in re.split(r"[。！？；;\n]", t):
            if len(s) >= min_sent:
                owner[s].add(rp)
    return {s: sorted(fs) for s, fs in owner.items() if len(fs) > 1}


# ------------------------------------------------------------------ ② 文件对包含率
def check_pairs(texts: dict, sh_len: int = 30, step: int = 8,
                contain_pct: float = 40.0) -> list:
    """文件对 shingle 包含率：共享 shingle 数 / 较小文件的 shingle 总数 ≥ 阈值 → 一个文档
    几乎整个在另一个里。返回 [(containment, shared, a, b)]，按包含率降序。"""
    sh = {rp: _shingles(t, sh_len, step) for rp, t in texts.items()}
    names = sorted(sh)
    hits = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            inter = len(sh[names[i]] & sh[names[j]])
            if inter < 5:
                continue
            cont = inter / min(len(sh[names[i]]), len(sh[names[j]]))
            if cont >= contain_pct / 100.0:
                hits.append((cont, inter, names[i], names[j]))
    hits.sort(reverse=True)
    return hits


def _shingles(t: str, sh_len: int, step: int) -> set:
    return {t[i:i + sh_len] for i in range(0, max(0, len(t) - sh_len + 1), step)}


# ------------------------------------------------------------------ ③ 短语扩散
# 中文判定：_clean 剥光空白后按固定步长切短语，纯英文路径会被切成
# "ython_rigche"/"------------" 这类碎片——实测 413 条里前 30 全 cjk=0，
# 全是噪声（docs/查重认知）。只认含中文的句子片段，才是「同一结论」的候选。
def _cjk_count(s: str) -> int:
    return sum(1 for ch in s if "\u4e00" <= ch <= "\u9fff")


def check_phrases(texts: dict, phrase_len: int = 12, step: int = 6,
                  min_files: int = 3, min_cjk: int = 6) -> dict:
    """高频短语扩散 → {短语: set(文件)}。只报在 ≥min_files 个文件里出现过的，
    供「同一结论是否养在多处」的人工判读（不阻断）。

    min_cjk 过滤：剥空白后切出的英文路径/分隔符碎片（------------、known_limits、
    ython_rigche）是这份 docs 仓库的固有噪声——每条都在几十个文件出现，却无语义。
    只保留含 ≥min_cjk 个中文字符的片段，否则整份报告前 10 条全是垃圾。
    """
    cnt: collections.Counter = collections.Counter()
    where: dict[str, set] = collections.defaultdict(set)
    for rp, t in texts.items():
        seen = set()
        for i in range(0, len(t) - phrase_len + 1, step):
            ph = t[i:i + phrase_len]
            if ph in seen or _cjk_count(ph) < min_cjk:
                continue
            seen.add(ph)
            cnt[ph] += 1
            where[ph].add(rp)
    return {ph: where[ph] for ph in cnt if len(where[ph]) >= min_files}


def lint(root: Path, include_notes: bool = False, contain_pct: float = 40.0,
         min_sent: int = 24) -> tuple:
    root = Path(root).resolve()
    problems, infos = [], []
    files = _md_files(root, include_notes=include_notes)
    if not files:
        return [f"没有扫描到任何 md 文件（--path 指对了吗？排除列表：{sorted(SKIP_DIRS)}）"], []
    texts = {rp: _clean((root / rp).read_text(encoding="utf-8", errors="replace"))
             for rp in files}

    # ① 跨文件逐字同句（infos——阶段指针样板会命中，人工判读）
    dups = check_sents(texts, min_sent)
    cross_buckets: collections.Counter = collections.Counter()
    for s, fs in dups.items():
        cross_buckets[tuple(sorted({rp for rp in fs}))] += 1
    if dups:
        infos.append(f"跨文件逐字同句（≥{min_sent} 字）：{len(dups)} 句——"
                     f"可能是阶段指针样板（AGENTS 要求手写固定格式），人工判读；top 3：")
        for s, fs in sorted(dups.items(), key=lambda x: -len(x[1]))[:3]:
            infos.append(f"  [{len(fs)} 处] {s[:70]}")

    # ② 文件对 shingle 包含率（problems——真正的重复养在两处）
    pairs = check_pairs(texts, contain_pct=contain_pct)
    for cont, inter, a, b in pairs[:20]:
        problems.append(
            f"近重复文件对（包含率 {cont:.0%}，共享 {inter} 个 {30} 字片段）："
            f"{a}  <->  {b}——同一结论养在两处，选真源（并进编号文档 / 挂 auto 块 / 索引瘦一行）")

    # ③ 高频短语扩散（infos——不阻断）
    # 判据：带中文的复用片段绝大多数是「跨文档正常引用」（同一结论被多处引用
    # 是 docs 的应有之义），不是「同一结论养两处」——后者由 ② 包含率抓。
    # 所以这里只报数量 + 一句判读提示，不再列 top10 制造焦虑（旧版 top10 还
    # 全是 ------------ 这种无中文噪声，见 docs/查重认知）。
    spread = check_phrases(texts)
    if spread:
        infos.append(f"中文复用片段（≥3 文件）：{len(spread)} 条——多为跨文档正常引用，"
                     f"「同一结论养两处」请看上方包含率；本层不阻断。")

    return problems, infos


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="文档近重复检测：同一结论带数字养在 N 处")
    ap.add_argument("path", nargs="?", default=".", help="仓库根")
    ap.add_argument("--include-notes", action="store_true",
                    help="把资产 说明.md 也纳入扫描（默认排除：手写阶段指针样板会误报）")
    ap.add_argument("--contain-pct", type=float, default=40.0,
                    help="文件对包含率阈值（%%，默认 40：较小文件的 40%% 片段在另一个里）")
    ap.add_argument("--min-sent", type=int, default=24,
                    help="跨文件逐字同句的最短长度（默认 24 字，越低误报越多）")
    a = ap.parse_args(argv)

    # GBK 防护：infos 里的中文短语来自文档正文，Windows 控制台 GBK 编码会炸
    ensure_utf8_stdio()

    problems, infos = lint(Path(a.path), include_notes=a.include_notes,
                           contain_pct=a.contain_pct, min_sent=a.min_sent)
    for p in problems:
        print("× " + p)
    for i in infos:
        print("· " + i)
    print(f"\ndoc-dup：{len(problems)} 个问题 / {len(infos)} 条提醒"
          f"（--include-notes={a.include_notes}，--contain-pct={a.contain_pct}）")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
