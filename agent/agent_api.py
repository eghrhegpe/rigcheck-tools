# -*- coding: utf-8 -*-
"""agent_api.py — AI 接入层纯函数（MCP 工具的实现体；无 fastmcp 依赖，可直接 import）。

mcp_serve.py（stdio 传输层）把这里的函数注册为 MCP 工具/资源/提示；本文件只管「查什么、返回什么」：
  · tools_search          788 条 TOOLS 台账按关键词 AND 检索，带 offset 分页
  · docs_search           项目文档正文检索（根入口 + docs/ + .agents/skills，active/_archive 分层，返回行号+摘录+主张）
  · clearance_pairs       读 true_depth_pairs.csv 口径证据表：按件/阈值过滤 + P50/P95 + 最深对
  · mesh_figure           转调 mesh/mesh_figure.py（区域特写 / 任意平面截面，纯 PIL）
  · si_split / si_cluster 转调同名脚本：自交拆分 / 跨件层叠聚类
  · run_subcmd            跑 run.py 只读子命令（白名单 RUN_WHITELIST）
  · blender_bridge        转调 bl_bridge.py 的 socket 协议（GUI Blender 里的 dsh 桥）
  · ledger_resource / ledger_summary / evidence_index / clearance_review_prompt（资源与提示的数据源）
判据一律转调既有模块，本文件不新增判据；门禁判词留在 CLI（run.py）与 pre-commit / CI。
"""
from __future__ import annotations

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402

import argparse
import csv
import json
import math
import re
import shlex
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any, NotRequired, TypedDict

AGENT_DIR = Path(__file__).resolve().parent      # _rigcheck/agent
HERE = AGENT_DIR.parent                           # _rigcheck（工具仓根；子脚本都在它下面）
ROOT = HERE.parent                                # 主仓根（相对路径按它解析；子进程 cwd）
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

MAX_OUT = 6000
CLIENT_CONFIG_HINT = {
    "mcpServers": {
        "rigcheck-review": {
            "command": "python",
            "args": ["/home/user/dev/AI-3d-model-library/_rigcheck/mcp_serve.py"],
        }
    }
}

# 六个工具的注解（MCP spec：readOnlyHint / destructiveHint / idempotentHint / openWorldHint）
_ANN = {
    "tools_search": {"title": "检索 rigcheck 工具台账", "readOnlyHint": True, "openWorldHint": False, "idempotentHint": True},
    "docs_search": {"title": "检索项目文档正文", "readOnlyHint": True, "destructiveHint": False,
                    "openWorldHint": False, "idempotentHint": True},
    "clearance_pairs": {"title": "查询 clearance 真深度证据", "readOnlyHint": True, "openWorldHint": False, "idempotentHint": True},
    "mesh_figure": {"title": "判据出图（特写/截面）", "readOnlyHint": False, "destructiveHint": False,
                    "idempotentHint": True, "openWorldHint": False},
    "blender_bridge": {"title": "驱动 GUI Blender（dsh 桥）", "readOnlyHint": False, "destructiveHint": True,
                       "idempotentHint": False, "openWorldHint": False},
    "si_split": {"title": "自交拆分（同件自卷 / 跨件层叠）", "readOnlyHint": False, "destructiveHint": False,
                 "idempotentHint": True, "openWorldHint": False},
    "si_cluster": {"title": "跨件层叠聚类（件对×高度带×空间簇）", "readOnlyHint": False, "destructiveHint": False,
                   "idempotentHint": True, "openWorldHint": False},
    "run_subcmd": {"title": "跑 run.py 只读子命令（白名单）", "readOnlyHint": True, "openWorldHint": False,
                   "idempotentHint": True},
}


# ── 结构化输出类型（FastMCP 由它们生成 outputSchema；error 只在 ok=False 时出现）───────────────
class ToolHit(TypedDict):
    name: str
    file: str
    runner: str
    purpose: str


class DocHit(TypedDict):
    path: str
    title: str


class ToolsSearchResult(TypedDict):
    ok: bool
    total: int
    offset: int
    shown: int
    truncated: bool
    hits: list[ToolHit]
    docs: list[DocHit]
    error: NotRequired[str]


class DocSearchSnippet(TypedDict):
    line: int
    text: str


class DocSearchHit(TypedDict):
    path: str
    doc_id: str
    title: str
    claim: str
    archived: bool
    score: float
    lines: int
    snippet: DocSearchSnippet


class DocsSearchResult(TypedDict):
    ok: bool
    total: int
    offset: int
    shown: int
    truncated: bool
    scope: str
    expanded: list[str]
    hits: list[DocSearchHit]
    error: NotRequired[str]


class PairRow(TypedDict):
    part_a: int
    part_b: int
    face_a: int
    face_b: int
    true_w_mm: float
    old_mm: float


class ClearanceResult(TypedDict):
    ok: bool
    csv: str
    part_filter: int | None
    min_w_mm_strict: float
    matched_pairs: int
    w_max_mm: float
    w_p50_mm: float
    w_p95_mm: float
    offset: int
    truncated: bool
    top: list[PairRow]
    error: NotRequired[str]


class MeshFigureResult(TypedDict):
    ok: bool
    rc: int
    stdout: str
    stderr: str
    out_file: NotRequired[str]
    out_bytes: NotRequired[int]
    error: NotRequired[str]


class SiSplitResult(TypedDict):
    ok: bool
    rc: int
    summary: dict[str, Any]
    stdout: str
    error: NotRequired[str]


class SiClusterResult(TypedDict):
    ok: bool
    rc: int
    outdir: str
    summary: dict[str, Any]
    clusters_top: list[dict[str, Any]]
    stdout: str
    error: NotRequired[str]


class RunResult(TypedDict):
    ok: bool
    subcmd: str
    rc: int
    stdout: str
    stderr: NotRequired[str]
    error: NotRequired[str]


class BridgeResult(TypedDict):
    ok: bool
    result: NotRequired[str]
    error: NotRequired[str]


REPO = ROOT


def _fail(msg: str) -> dict:
    return {"ok": False, "error": msg}


# 中文常用说法 → 英文/缩写（只扩大「查」的召回，不改台账）
_SYN = {
    "截面": ("section", "slice"), "切面": ("section", "slice"), "切片": ("slice", "section"),
    "出图": ("figure", "render", "plot", "png"), "截图": ("shot", "render", "png"),
    "穿模": ("clearance", "intersect", "penetration"), "穿透": ("clearance", "penetration", "intersect"),
    "穿深": ("clearance", "penetration", "depth"), "自交": ("self", "intersect"),
    "层叠": ("clearance", "cluster", "overlap"), "门禁": ("gate", "g1gate", "guard"),
    "权重": ("weight",), "骨骼": ("rig", "bone", "skel"), "骨架": ("rig", "skel", "bone"),
    "蒙皮": ("bind", "skin", "weight", "rig"), "贴图": ("texture", "tex"), "材质": ("material", "mat"),
    "裙摆": ("skirt",), "裙": ("skirt",), "头发": ("hair",), "手": ("hand",),
    "脚": ("foot", "feet", "footwear", "sock"), "鞋": ("footwear", "shoe"), "袜": ("sock",),
    "眼": ("eye",), "脸": ("face", "head"), "头": ("head",), "渲染": ("render", "shot"),
    "预览": ("preview", "render", "view"), "检查": ("check", "audit", "probe"),
    "验收": ("gate", "accept", "check"), "导出": ("export", "glb"), "拓扑": ("topo", "topology"),
    "布线": ("loop", "topo"), "聚类": ("cluster",), "去重": ("dedup", "uniq"),
}
_SEP_RE = re.compile(r"[^a-z0-9\u4e00-\u9fff]+")
_EXT_RE = re.compile(r"\.[a-z0-9]{2,4}(?![a-z0-9])")


def _desep(s: str) -> str:
    return _SEP_RE.sub("", str(s).lower())


def _field_hit(v: str, name_l: str, file_l: str, purpose_l: str) -> float:
    """单个变体在一个条目上的命中强度（0=未命中；name 3 / file 1.5 / purpose 1）。"""
    if not v:
        return 0.0
    ascii_short = len(v) <= 3 and not any("\u4e00" <= ch <= "\u9fff" for ch in v)
    if ascii_short:
        pat = re.compile(r"(?<![a-z0-9])" + re.escape(v))
        if pat.search(name_l):
            return 3.0
        if pat.search(file_l):
            return 1.5
        return 1.0 if pat.search(purpose_l) else 0.0
    if v in name_l:
        return 3.0
    if v in file_l:
        return 1.5
    return 1.0 if v in purpose_l else 0.0


def _variant_hit(v: str, e: dict) -> float:
    return _field_hit(v, e["name_l"], e["file_l"], e["purpose_l"])


def _variants(tok: str) -> tuple[str, ...]:
    seen = [tok]
    for alt in _SYN.get(tok, ()):
        if alt not in seen:
            seen.append(alt)
    return tuple(seen)


def _prep_entry(name: str, meta: dict) -> dict:
    f = str(meta.get("file", "")).replace("\\", "/").lower()
    file_l = _EXT_RE.sub("", f)
    purpose = _EXT_RE.sub(" ", str(meta.get("purpose", "")).lower().replace("\n", " "))
    return {"name": name, "meta": meta, "file_stem": file_l,
            "name_l": name.lower(), "file_l": file_l, "purpose_l": purpose,
            "name_d": _desep(name)}


_DOC_INDEX_CACHE: dict = {}


def _doc_index(root: str | Path | None = None) -> tuple[tuple[str, str], ...]:
    """根入口 + 现役 docs/**/*.md（不含 _archive/）+ .agents/skills/**/*.md 的 (相对路径, 标题) 索引。

    2026-12-17 补：原来只 glob docs/*.md，decisions/ADR-*.md 与 claims/CLAIMS.md 在标题检索里
    整层缺席，根入口（AGENTS.md / llms.txt）也查不到；现与 docs_search 的 active 语料同口径。
    缓存按 (路径, size, mtime_ns) 签名失效——长驻 MCP 进程里新建/改动文档也能即时看到。
    """
    base = Path(root) if root is not None else ROOT
    files = [(rel, f) for rel, f in _doc_files(base) if "/_archive/" not in "/" + rel]
    sig = []
    for rel, f in files:
        try:
            st = f.stat()
            sig.append((rel, st.st_size, st.st_mtime_ns))
        except OSError:
            sig.append((rel, -1, -1))
    key = str(base.resolve())
    cached = _DOC_INDEX_CACHE.get(key)
    if cached and cached[0] == sig:
        return cached[1]
    out = []
    for rel, f in files:
        title = ""
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for _ in range(12):
                    line = fh.readline(300)
                    if not line:
                        break
                    if line.lstrip().startswith("# "):
                        title = line.lstrip()[2:].strip()
                        break
        except OSError:
            continue
        out.append((rel, title or f.stem))
    res = tuple(out)
    _DOC_INDEX_CACHE[key] = (sig, res)
    return res

def _docs_search(toks: list[str], exclude: list[str], limit: int = 5) -> list[dict]:
    idx = _doc_index()
    scored = []
    for rel, title in idx:
        hay = (title + " " + rel).lower()
        hay_d = _desep(hay)
        ok = True
        sc = 0.0
        for t in toks:
            best = 0.0
            for v in _variants(t):
                vd = _desep(v)
                if v in hay or (len(vd) >= 2 and vd in hay_d):
                    best = max(best, 2.0 if v in title.lower() else 1.0)
            if best <= 0:
                ok = False
                break
            sc += best
        if not ok:
            continue
        if any(any(v in hay for v in _variants(x)) for x in exclude):
            continue
        scored.append((-sc, rel, title))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [{"path": rel, "title": title} for _s, rel, title in scored[:limit]]


# ── docs_search：证据层正文检索（根入口 + docs/ + .agents/skills）────────────────────────
_DOC_SCOPES = ("active", "all", "archive")
_DOC_HEADER_RE = re.compile(r"^>\s*(?:\*\*)?(一句话|主张)(?:\*\*)?\s*[:：]\s*(.+)$")
_DOC_ID_RE = re.compile(r"^(ADR-\d+|\d{2,4})(?:[-_]|$)")
_ASCII_TOKEN_RE = re.compile(r"^[a-z0-9_.%+\-]+$")
_DOC_CACHE: dict = {}


def _doc_id_of(rel: str) -> str:
    m = _DOC_ID_RE.match(Path(rel).name)
    return m.group(1) if m else ""


def _doc_claim_of(lines: list[str]) -> str:
    """头部元数据里的「一句话 / 主张」行（INDEX 生成块读的同一个字段）。"""
    for ln in lines[:30]:
        m = _DOC_HEADER_RE.match(ln.strip())
        if m:
            txt = m.group(2).replace("**", "").strip()
            return txt[:160] + ("…" if len(txt) > 160 else "")
    return ""


_ROOT_DOC_FILES = ("AGENTS.md", "ACTIVE.md", "README.md", "REPO_MAP.md", "llms.txt")


def _doc_files(root: Path) -> list[tuple[str, Path]]:
    """语料：根入口（AGENTS/ACTIVE/README/REPO_MAP/llms.txt）+ docs/ + .agents/skills。"""
    out = []
    for name in _ROOT_DOC_FILES:
        f = root / name
        if f.is_file():
            out.append((name, f))
    for base, pat in ((root / "docs", "**/*.md"), (root / ".agents" / "skills", "**/*.md")):
        if not base.is_dir():
            continue
        for f in sorted(base.glob(pat)):
            try:
                out.append((f.relative_to(root).as_posix(), f))
            except ValueError:
                continue
    return out


def _load_doc_corpus(root: Path, scope: str) -> list[dict]:
    """读根入口 + docs/ + skills 的 md（带签名缓存：文件增删改后自动重建，不拿旧正文冒充新结果）。"""
    root = Path(root)
    files = _doc_files(root)
    sig = []
    for rel, f in files:
        try:
            st = f.stat()
            sig.append((rel, st.st_size, st.st_mtime_ns))
        except OSError:
            sig.append((rel, -1, -1))
    key = (str(root.resolve()), scope)
    cached = _DOC_CACHE.get(key)
    if cached and cached[0] == sig:
        return cached[1]
    docs = []
    for rel, f in files:
        archived = "/_archive/" in ("/" + rel)
        if scope == "active" and archived:
            continue
        if scope == "archive" and not archived:
            continue
        try:
            txt = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = txt.splitlines()
        title = ""
        for ln in lines[:12]:
            if ln.startswith("# "):
                title = ln[2:].strip()
                break
        docs.append({
            "path": rel,
            "title": title or f.stem,
            "doc_id": _doc_id_of(rel),
            "claim": _doc_claim_of(lines),
            "archived": archived,
            "lines": lines,
            "low": txt.lower(),
        })
    _DOC_CACHE[key] = (sig, docs)
    return docs


def _token_pattern(v: str) -> re.Pattern:
    """短 ASCII/数字词按词边界（"45" 不吃 "145"、"0.9%" 不吃 "10.9%"）；中文按子串。"""
    if _ASCII_TOKEN_RE.match(v):
        return re.compile(r"(?<![a-z0-9_])" + re.escape(v) + r"(?![a-z0-9_])")
    return re.compile(re.escape(v))


def _doc_snippet(ln: str, terms: list[str], width: int = 180) -> str:
    s = ln.strip()
    if len(s) <= width:
        return s
    low = s.lower()
    pos = -1
    for t in terms:
        p = low.find(t)
        if p >= 0 and (pos < 0 or p < pos):
            pos = p
    if pos < 0:
        return s[:width] + "…"
    start = max(0, pos - 60)
    end = min(len(s), start + width)
    return ("…" if start > 0 else "") + s[start:end] + ("…" if end < len(s) else "")


def docs_search(keyword: str, limit: int = 8, offset: int = 0,
                scope: str = "active", root: str | Path | None = None) -> dict:
    """文档正文检索：根入口 + docs/ + .agents/skills 的 md，按关键词 AND 命中（不只看标题）。

    支持 `-词` 排除；头部的「一句话 / 主张」进评分并随命中返回（claim）；命中给行号 + 摘录。
    scope: active（默认，含根入口与 docs/ + skills，不含 _archive/）/ all（含归档，标 archived）/ archive（只看归档）。
    短 ASCII/数字词按词边界匹配；中文词无原始命中时回落既有中文→英文同义词表（expanded 标出）。
    """
    if scope not in _DOC_SCOPES:
        return _fail("非法 scope=%r：只认 active / all / archive" % (scope,))
    raw = [t.strip() for t in str(keyword).split() if t.strip()]
    exclude = [t[1:].lower() for t in raw if t.startswith("-") and len(t) > 1]
    toks = [t.lower() for t in raw if not t.startswith("-")]
    toks = [t for t in toks if not (len(t) == 1 and t.isascii() and t.isalnum())]
    if not toks:
        return _fail("用法：docs_search(keyword='身高 0.9% -归档词', scope='active')——空格分隔的多个词须在同一篇里全部命中；"
                     "可用 -词 排除、scope=active|all|archive 选层；单字符 ASCII 词会被忽略")
    docs = _load_doc_corpus(Path(root) if root else ROOT, scope)
    if not docs:
        return _fail("无命中：%s（未找到根入口、docs/ 或 .agents/skills/ 下的 md）" % " ".join(toks))

    pats_by_tok: list[list[tuple[str, re.Pattern]]] = []
    hits_by_tok: list[dict[int, float]] = []
    expanded: list[str] = []
    for tok in toks:
        variants = _variants(tok)
        pats = [(v, _token_pattern(v)) for v in variants]
        pats_by_tok.append(pats)
        matched: dict[int, float] = {}
        raw_hit = False
        syn_hit = False
        for i, d in enumerate(docs):
            low = d["low"]
            best = 0.0
            for v, pat in pats:
                if pat.search(low):
                    if v == tok:
                        raw_hit = True
                    else:
                        syn_hit = True
                    w = 1.0 if v == tok else 0.6
                    if w > best:
                        best = w
            if best > 0:
                matched[i] = best
        if not matched:
            # 去分隔符回落（"UV岛" ↔ "UV 岛"）
            for v, _pat in pats:
                vd = _desep(v)
                if len(vd) < 2:
                    continue
                for i, d in enumerate(docs):
                    if i in matched:
                        continue
                    if vd in _desep(d["low"]):
                        matched[i] = 0.5
                        if v == tok:
                            raw_hit = True
                        else:
                            syn_hit = True
        if not matched:
            return _fail("无命中：%s（词 %r 在所有文档里都没有命中；可去掉该词或 -排除词 再试）" % (" ".join(toks), tok))
        hits_by_tok.append(matched)
        if syn_hit and not raw_hit:
            expanded.append(tok)

    cand = set(hits_by_tok[0])
    for m in hits_by_tok[1:]:
        cand &= set(m)
    for x in exclude:
        xpats = [_token_pattern(v) for v in _variants(x)]
        cand = {i for i in cand if not any(p.search(docs[i]["low"]) for p in xpats)}
    if not cand:
        return _fail("无命中：%s（AND 交集为空，或被 -词 排除了）" % " ".join(toks))

    n_docs = len(docs)
    idf = [math.log((n_docs + 1) / (len(m) + 1)) + 0.1 for m in hits_by_tok]
    scored = []
    for idx in cand:
        d = docs[idx]
        lines = d["lines"]
        low_lines = [ln.lower() for ln in lines]
        line_scores = []
        n_hit_lines = 0
        for i, low_line in enumerate(low_lines):
            mk = [k for k, pats in enumerate(pats_by_tok) if any(p.search(low_line) for _v, p in pats)]
            if not mk:
                continue
            n_hit_lines += 1
            stripped = lines[i].lstrip()
            if i < 30 and (stripped.startswith(">") or stripped.startswith("|")):
                w = 2.5
            elif stripped.startswith("#"):
                w = 2.0
            elif stripped.startswith("|"):
                w = 1.5
            else:
                w = 1.0
            sw = sum(idf[k] for k in mk)
            same = len(mk) == len(toks)
            sc = w * sw * (1.0 + 0.5 * len(mk) / len(toks)) * (2.0 if same else 1.0)
            line_scores.append((sc, same, len(mk), sw, i))
        tlow = d["title"].lower()
        tmk = [k for k, pats in enumerate(pats_by_tok) if any(p.search(tlow) for _v, p in pats)]
        title_bonus = 0.0
        if tmk:
            title_bonus = (8.0 if len(tmk) == len(toks) else 2.0 * len(tmk)) * (sum(idf[k] for k in tmk) / len(toks))
        top = sorted(line_scores, key=lambda x: (-x[0], x[3]))[:4]
        score = title_bonus + sum(x[0] for x in top) + 0.2 * min(n_hit_lines, 10)
        if d["archived"]:
            score *= 0.4
        if line_scores:
            # 摘录行：先看是否同一行命中全部词，再看命中词数，平手取 idf 更高（更稀有词）的行，最后取靠前的
            best = max(line_scores, key=lambda x: (x[1], x[2], x[3], -x[4]))
            snip_line = best[4] + 1
            terms = [v for k in range(len(toks)) for v, _p in pats_by_tok[k]]
            snip_text = _doc_snippet(lines[best[4]], terms)
        else:
            snip_line, snip_text = 1, d["title"]
        scored.append({
            "path": d["path"],
            "doc_id": d["doc_id"],
            "title": d["title"],
            "claim": d["claim"],
            "archived": d["archived"],
            "score": round(float(score), 3),
            "lines": n_hit_lines,
            "snippet": {"line": snip_line, "text": snip_text},
        })
    scored.sort(key=lambda h: (-h["score"], h["path"]))
    total = len(scored)
    off = max(0, int(offset))
    lim = max(1, int(limit))
    page = scored[off:off + lim]
    return {"ok": True, "total": total, "offset": off, "shown": len(page),
            "truncated": off + len(page) < total, "scope": scope, "expanded": expanded, "hits": page}


def tools_search(keyword: str, limit: int = 15, offset: int = 0,
                 family: str | None = None) -> dict:
    """按关键词（空格分词的 AND，大小写不敏感，支持 -词 排除、中文同义词扩展）检索 TOOLS 台账。

    · 检索面：工具名 / 文件路径（去扩展名）/ purpose + 文档标题（现役 docs/**/*.md + skills + 根入口，另见 docs 字段）
    · 防干扰：短 ASCII 词按词边界匹配、.py 等扩展名不参与匹配、按 IDF×字段权重排序、-词 排除、
      family='skirt' 只查某个子目录族
    返回 {ok, total, offset, shown, truncated, hits:[{name,file,runner,purpose}], docs:[{path,title}]}。
    """
    from rigcheck_tools import TOOLS
    raw = [t.strip() for t in str(keyword).split() if t.strip()]
    exclude = [t[1:].lower() for t in raw if t.startswith("-") and len(t) > 1]
    toks = [t.lower() for t in raw if not t.startswith("-")]
    toks = [t for t in toks if not (len(t) == 1 and t.isascii() and t.isalnum())]
    if not toks:
        return _fail("用法：rigcheck_tools_search(keyword='截面 高亮 -legacy')——空格分隔的多个词须全部命中；"
                     "可用 -词 排除、family='skirt' 限定族；单字符 ASCII 词会被忽略")
    entries = []
    for name, meta in TOOLS.items():
        if not isinstance(meta, dict):
            continue
        e = _prep_entry(name, meta)
        if family:
            fam = family.strip().strip("/").lower()
            if not (e["file_stem"].startswith(fam + "/") or e["file_stem"].startswith(fam + "_")):
                continue
        entries.append(e)
    if not entries:
        return _fail("无命中：family=%r 下没有工具（family 用一级子目录名，如 skirt / uv / agent）" % family)
    # 每个词在候选集里的文档频率 → IDF 权重（越常见的词越轻）
    idf = {}
    for t in toks:
        df = 0
        for e in entries:
            if any(_variant_hit(v, e) > 0 for v in _variants(t)):
                df += 1
        idf[t] = math.log((len(entries) + 1) / (df + 1)) + 0.05
    q_desep = _desep(" ".join(toks))
    hits = []
    for e in entries:
        scores = []
        for t in toks:
            best = max(_variant_hit(v, e) for v in _variants(t))
            scores.append(best)
        if min(scores) <= 0:
            continue
        if exclude and any(any(_variant_hit(v, e) > 0 for v in _variants(x)) for x in exclude):
            continue
        score = sum(sc * idf[t] for sc, t in zip(scores, toks))
        if q_desep and q_desep == e["name_d"]:
            score += 50.0
        hits.append((-score, e["name"], e["meta"]))
    if not hits:
        hint = "；可去掉某个词或 -排除词 再试" if len(toks) > 1 or exclude else "；换短一点的词，purpose 是中文的"
        return _fail("无命中：%s（%s）" % (" ".join(toks), hint.strip("；")))
    hits.sort(key=lambda x: (x[0], x[1]))
    off = max(0, int(offset))
    lim = max(1, int(limit))
    page = hits[off:off + lim]
    rows = []
    for _sc, name, meta in page:
        purpose = str(meta.get("purpose", "")).replace("\n", " ").strip()
        rows.append({"name": name, "file": meta.get("file", "?"), "runner": meta.get("runner", "?"),
                     "purpose": purpose[:150] + ("…" if len(purpose) > 150 else "")})
    docs = _docs_search(toks, exclude)
    return {"ok": True, "total": len(hits), "offset": off, "shown": len(rows),
            "truncated": off + len(rows) < len(hits), "hits": rows, "docs": docs}


def _pct(sorted_vals, q):
    if not sorted_vals:
        return 0.0
    k = min(len(sorted_vals) - 1, max(0, int(math.ceil(q * len(sorted_vals))) - 1))
    return round(float(sorted_vals[k]), 3)


def clearance_pairs(csv_path: str, part: int | None = None, min_w_mm: float = 0.0,
                    limit: int = 10, offset: int = 0) -> dict:
    """读真深度 evidence 表（列须含 face_a/face_b/part_a/part_b/true_depth_w_mm），按件号与阈值过滤并给分位统计。"""
    p = Path(csv_path)
    if not p.is_absolute():
        p = ROOT / p
    if not p.exists():
        return _fail("找不到证据表：%s（相对路径按仓库根 %s 解析；可传绝对路径）" % (csv_path, ROOT))
    need = {"face_a", "face_b", "part_a", "part_b", "true_depth_w_mm"}
    with open(p, newline="", encoding="utf-8") as fh:
        rd = csv.DictReader(fh)
        miss = need - set(rd.fieldnames or [])
        if miss:
            return _fail("表头缺列：%s（需要 %s）" % (sorted(miss), sorted(need)))
        rows = list(rd)
    sel = []
    for r in rows:
        if part is not None and str(int(part)) not in (str(r["part_a"]), str(r["part_b"])):
            continue
        try:
            w = float(r["true_depth_w_mm"])
        except (TypeError, ValueError):
            continue
        if w > float(min_w_mm):
            sel.append((w, r))
    sel.sort(key=lambda x: -x[0])
    ws = sorted(w for w, _ in sel)
    off = max(0, int(offset))
    lim = max(1, int(limit))
    page = sel[off:off + lim]
    out = {
        "ok": True,
        "csv": str(p),
        "part_filter": (int(part) if part is not None else None),
        "min_w_mm_strict": float(min_w_mm),
        "matched_pairs": len(sel),
        "w_max_mm": round(ws[-1], 3) if ws else 0.0,
        "w_p50_mm": _pct(ws, 0.50),
        "w_p95_mm": _pct(ws, 0.95),
        "offset": off,
        "truncated": off + len(page) < len(sel),
        "top": [],
    }
    for w, r in page:
        out["top"].append({
            "part_a": int(r["part_a"]), "part_b": int(r["part_b"]),
            "face_a": int(r["face_a"]), "face_b": int(r["face_b"]),
            "true_w_mm": round(w, 3),
            "old_mm": float(r.get("old_depth_mm", 0.0) or 0.0),
        })
    return out


def mesh_figure(args: str) -> dict:
    """转调 mesh/mesh_figure.py：args 为一条命令行（如 "--in x.obj --out y.png --view front --span 0.15"）。

    返回 {ok(=rc==0), rc, stdout, stderr, out_file, out_bytes}；out_file 取自 --out（存在才给）。
    """
    tokens = shlex.split(str(args))
    if not tokens:
        return _fail("用法：rigcheck_mesh_figure(args='--in x.obj --out y.png --view front --span 0.15 --size 800')")
    out_path = None
    for i, t in enumerate(tokens):
        if t == "--out" and i + 1 < len(tokens):
            out_path = tokens[i + 1]
    cmd = [sys.executable, str(HERE / "mesh" / "mesh_figure.py")] + tokens
    try:
        cp = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return _fail("mesh_figure 超时（300 s）")
    res = {"ok": cp.returncode == 0, "rc": cp.returncode,
           "stdout": (cp.stdout or "")[-MAX_OUT:], "stderr": (cp.stderr or "")[-2000:]}
    if cp.returncode != 0:
        res["error"] = ("mesh_figure 退出码 %d：%s" % (cp.returncode, (cp.stderr or cp.stdout or "")[-400:])).strip()
    if out_path:
        op = Path(out_path)
        if not op.is_absolute():
            op = REPO / op
        res["out_file"] = str(op)
        res["out_bytes"] = op.stat().st_size if op.exists() else 0
    return res


def _resolve(path: str) -> Path:
    p = Path(str(path))
    return p if p.is_absolute() else (ROOT / p)


def si_split(obj_path: str, min_depth_rel: float | None = None, lines_mm: str = "", timeout: float = 900.0) -> dict:
    """转调 si_split.py：自交拆「同件自卷 / 跨件层叠」并按深度线分档（只读 OBJ，JSON 写临时文件后读回删）。"""
    import tempfile
    p = _resolve(obj_path)
    if not p.exists():
        return _fail("找不到 OBJ：%s" % obj_path)
    fd, jp = tempfile.mkstemp(prefix="si_split_", suffix=".json")
    import os
    os.close(fd)
    cmd = [sys.executable, str(HERE / "si_split.py"), str(p), "--json", jp]
    if min_depth_rel is not None:
        cmd.append("--min-depth-rel=%g" % float(min_depth_rel))
    if str(lines_mm).strip():
        cmd.append("--lines-mm=%s" % str(lines_mm).strip())
    try:
        try:
            cp = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return _fail("si_split 超时（%g s）" % timeout)
        summary: dict[str, Any] = {}
        if Path(jp).exists() and Path(jp).stat().st_size > 0:
            raw = read_json(jp)
            for k in ("pairs", "same", "cross", "deep_same", "deep_cross", "diag_mm", "median_edge_mm",
                      "mean_edge_mm", "min_depth_rel", "depth_rel_p50", "depth_rel_p90", "depth_rel_rel_max",
                      "same_gt1edge", "cross_gt1edge", "parts", "depth_lines", "note"):
                if k in raw:
                    summary[k] = raw[k]
            if "top_pairs" in raw:
                summary["top_pairs"] = raw["top_pairs"][:6]
        res = {"ok": cp.returncode == 0 and bool(summary), "rc": cp.returncode, "summary": summary,
               "stdout": (cp.stdout or "")[-2000:]}
        if not res["ok"]:
            res["error"] = ("si_split 失败 rc=%d：%s" % (cp.returncode, (cp.stderr or cp.stdout or "")[-400:])).strip()
        return res
    finally:
        if os.path.exists(jp):
            try:
                os.remove(jp)
            except OSError as ex:
                print("si_split 临时文件清理失败：%s" % ex, file=sys.stderr)


def si_cluster(obj_path: str, line_mm: float = 5.0, radius_mm: float = 10.0, outdir: str = "",
               timeout: float = 900.0) -> dict:
    """转调 si_cluster.py：跨件层叠按「件对 × 高度带 × 空间连通簇」聚类。outdir 空则写系统临时目录。"""
    import os
    import tempfile
    p = _resolve(obj_path)
    if not p.exists():
        return _fail("找不到 OBJ：%s" % obj_path)
    out = Path(outdir) if str(outdir).strip() else Path(tempfile.mkdtemp(prefix="rigcheck_si_cluster_"))
    if not out.is_absolute():
        out = ROOT / out
    out.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(HERE / "si_cluster.py"), str(p),
           "--line-mm=%g" % float(line_mm), "--radius-mm=%g" % float(radius_mm), "--outdir", str(out)]
    try:
        cp = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return _fail("si_cluster 超时（%g s）" % timeout)
    ev = out / "cluster_evidence.json"
    if cp.returncode != 0 or not ev.exists():
        return _fail("si_cluster 失败 rc=%d：%s" % (cp.returncode, (cp.stderr or cp.stdout or "")[-400:]))
    raw = read_json(ev)
    summary = {k: raw.get(k) for k in ("tool", "rev", "line_mm", "radius_mm", "diag_mm", "median_edge_mm",
                                       "raw_pairs", "self_pairs_over_line", "unclassified", "part_pairs",
                                       "clusters", "top3_share") if k in raw}
    rows = []
    for c in (raw.get("cluster_rows") or [])[:400]:
        rows.append({k: c.get(k) for k in ("cid", "part_ids", "band", "y_min", "y_max", "raw_pairs",
                                           "depth_p50", "depth_p95", "depth_max") if k in c})
    rows.sort(key=lambda r: -(float(r.get("depth_max") or 0.0)))
    return {"ok": True, "rc": cp.returncode, "outdir": str(out), "summary": summary,
            "clusters_top": rows[:8], "stdout": (cp.stdout or "")[-1500:]}


# run.py 只读子命令白名单：会改盘/会起服务/要 Blender 的子命令一律不收（门禁判词留在 CLI）
RUN_WHITELIST = {
    "status": "全树资产状态表（约 13 s，不开 Blender）",
    "brief": "单资产简报：args 传 '--asset <名字> [path]'",
    "symbols": "符号反查：args 传 '<名字正则> [--json]'",
    "refs": "引用反查：args 传 '<脚本名或词干> [--json]'",
    "tools": "脚本登记检查（台账 vs 盘上）",
    "stages": "阶段编号表",
    "spec": "判据口径唯一出口（args 可传 --md/--check）",
    "ledger": "台账核对（args 可传 --check/--growth）",
}


def run_subcmd(subcmd: str, args: str = "", timeout: float = 180.0) -> dict:
    """跑 run.py 的只读子命令（白名单 RUN_WHITELIST）；非白名单直接拒答。"""
    name = str(subcmd).strip()
    if name not in RUN_WHITELIST:
        return _fail("子命令 %r 不在只读白名单：只收 %s（门禁/改盘类请走 CLI）" % (name, ", ".join(sorted(RUN_WHITELIST))))
    extra = shlex.split(str(args)) if str(args).strip() else []
    cmd = [sys.executable, str(HERE / "run.py"), name] + extra
    try:
        cp = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return _fail("run.py %s 超时（%g s）" % (name, timeout))
    res = {"ok": True, "subcmd": name, "rc": cp.returncode,
           "stdout": (cp.stdout or "")[-MAX_OUT:]}
    if cp.stderr:
        res["stderr"] = cp.stderr[-2000:]
    if cp.returncode != 0:
        res["error"] = "run.py %s 退出码 %d：%s" % (name, cp.returncode, (cp.stderr or cp.stdout or "")[-300:])
    return res


def evidence_index() -> dict:
    """扫 rigcheck-assets 下两级 .work 目录：按证据目录汇总文件计数与代表文件（只读，给 AI 找证据用）。"""
    out = []
    for pat in ("rigcheck-assets/*/.work", "rigcheck-assets/*/*/.work"):
        for wd in sorted((ROOT / ".").glob(pat)):
            if not wd.is_dir():
                continue
            for d in sorted(p for p in wd.iterdir() if p.is_dir()):
                name = d.name
                if not any(k in name.lower() for k in ("clearance", "depth", "g1", "g1gate", "audit", "probe", "viewcompare", "blender")):
                    continue
                cnt = {"csv": 0, "json": 0, "png": 0, "md": 0}
                key_files = []
                for f in sorted(d.iterdir()):
                    if not f.is_file():
                        continue
                    ext = f.suffix.lower().lstrip(".")
                    if ext in cnt:
                        cnt[ext] += 1
                    if ext in ("csv", "json", "md") and len(key_files) < 6:
                        key_files.append(f.name)
                out.append({"dir": str(d.relative_to(ROOT)), "counts": cnt, "key_files": key_files})
    return {"ok": True, "count": len(out), "entries": out}


def blender_bridge(cmd: str, code: str = "", out: str = "", timeout: float = 60.0) -> dict:
    """转调 bl_bridge 的 socket 协议：cmd ∈ ping / info / exec（--code）/ shot（--out）。GUI Blender 没开时返回引导。"""
    import bl_bridge
    try:
        if cmd == "ping":
            r = bl_bridge.call({"type": "ping"}, timeout=timeout)
        elif cmd == "info":
            r = bl_bridge.call({"type": "get_scene_info"}, timeout=timeout)
        elif cmd == "exec":
            if not code:
                return _fail("用法：rigcheck_blender_bridge(cmd='exec', code='print(len(bpy.data.objects))')")
            r = bl_bridge.call({"type": "execute_code", "params": {"code": code}}, timeout=timeout)
        elif cmd == "shot":
            if not out:
                return _fail("用法：rigcheck_blender_bridge(cmd='shot', out='/abs/path/view.png')")
            r = bl_bridge.call({"type": "get_viewport_screenshot",
                                "params": {"filepath": str(Path(out).resolve()), "max_size": 800}},
                               timeout=timeout)
        else:
            return _fail("未知 cmd=%r（只认 ping / info / exec / shot）" % cmd)
    except (ConnectionRefusedError, OSError, RuntimeError) as ex:
        return _fail("连不上 Blender 桥 127.0.0.1:9876 —— %s\n检查：Blender 是 GUI 启动、dsh_blender_bridge 插件已启用并点了 server 启动" % ex)
    txt = json.dumps(r, ensure_ascii=False)
    return {"ok": r.get("status") == "success", "result": txt[:MAX_OUT]}


def ledger_resource() -> str:
    """全量台账 JSON：resources/read rigcheck://ledger/tools.json 用。"""
    from rigcheck_tools import TOOLS
    rows = []
    for name, meta in TOOLS.items():
        if not isinstance(meta, dict):
            continue
        rows.append({"name": name, "file": meta.get("file", ""), "runner": meta.get("runner", ""),
                     "purpose": str(meta.get("purpose", "")).strip()})
    return json.dumps({"count": len(rows), "tools": rows}, ensure_ascii=False)


def ledger_summary() -> str:
    """台账摘要（按 runner 计数）：小体量，适合先读它再决定要不要拉全量。"""
    from rigcheck_tools import TOOLS
    import collections
    c = collections.Counter()
    for _n, meta in TOOLS.items():
        if isinstance(meta, dict):
            c[str(meta.get("runner"))] += 1
    return json.dumps({"count": sum(c.values()), "by_runner": dict(c.most_common())}, ensure_ascii=False)


def clearance_review_prompt(csv_path: str) -> str:
    """提示模板：拿到一张真深度 evidence 表后，按什么顺序查 + 怎么用图核对。"""
    return (
        "你在做 S3d 跨件 clearance 核对（只读，不改模、不把 13 mm 抬回硬门槛）。证据表：%s\n"
        "步骤：\n"
        "1. 调 rigcheck_clearance_pairs(csv_path='%s', min_w_mm=13) 看深穿对总数与最深 top；\n"
        "2. 对每个可疑件号调 rigcheck_clearance_pairs(..., part=<件号>, min_w_mm=5) 看分布；\n"
        "3. 抽最深一对，用 rigcheck_mesh_figure 出截面图核对（--slice-normal/--slice-point 取自该行的 p/q 坐标），"
        "注意真深度不是 SDF，w<0.9 的对要标注次级置信；\n"
        "4. 报告必须分开写「原始 pair 数」与「去重空间簇数」，不要拿相邻三角形当独立缺陷。" % (csv_path, csv_path)
    )


def tool_specs() -> list[dict]:
    """给测试/--selftest 用的静态清单：名字、注解键、说明首行（不依赖 fastmcp）。"""
    return [
        {"name": "rigcheck_tools_search", "annotations": _ANN["tools_search"]},
        {"name": "rigcheck_docs_search", "annotations": _ANN["docs_search"]},
        {"name": "rigcheck_clearance_pairs", "annotations": _ANN["clearance_pairs"]},
        {"name": "rigcheck_mesh_figure", "annotations": _ANN["mesh_figure"]},
        {"name": "rigcheck_blender_bridge", "annotations": _ANN["blender_bridge"]},
        {"name": "rigcheck_si_split", "annotations": _ANN["si_split"]},
        {"name": "rigcheck_si_cluster", "annotations": _ANN["si_cluster"]},
        {"name": "rigcheck_run", "annotations": _ANN["run_subcmd"]},
    ]
