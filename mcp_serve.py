# -*- coding: utf-8 -*-
"""mcp_serve.py — 给 AI 的只读 MCP 入口（stdio）：工具检索 / clearance 证据查询 / 判据出图 / Blender GUI 桥。

    python _rigcheck/mcp_serve.py
    python _rigcheck/mcp_serve.py --selftest      # 不启服务，打印工具清单与注解

对外 7 个工具 + 3 个资源 + 1 个提示模板（工具返回结构化 dict：structuredContent + 文本双份；判据一律转调既有模块，本文件不新增判据）：
  · rigcheck_tools_search   780 条 TOOLS 台账按关键词 AND 检索，带 offset 分页
  · rigcheck_clearance_pairs 读 true_depth_pairs.csv 口径证据表：按件/阈值过滤 + P50/P95 + 最深对
  · rigcheck_mesh_figure     转调 mesh/mesh_figure.py（区域特写 / 任意平面截面，纯 PIL）
  · rigcheck_blender_bridge  转调 bl_bridge.py 的 socket 协议（GUI Blender 里的 dsh 桥）
  · rigcheck_si_split        转调 si_split.py：自交拆同件自卷/跨件层叠 + 深度线分档（v3 约 40 s）
  · rigcheck_si_cluster      转调 si_cluster.py：件对×高度带×空间簇，原始对数与去重簇数同时给
  · rigcheck_run             跑 run.py 的只读子命令（白名单：status/brief/symbols/refs/tools/stages/spec/ledger）
另带 3 个资源（ledger/tools.json、ledger/summary、evidence/index）和 1 个提示模板（clearance_review）。

为什么不搬进门禁：s3gate / si_cluster 的判词与退出码留在 CLI（run.py）与 pre-commit / CI；
这里只是 AI 的只读查询与出图口。客户端配置示例见模块底部 `CLIENT_CONFIG_HINT`。
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, NotRequired, TypedDict

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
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


class ToolsSearchResult(TypedDict):
    ok: bool
    total: int
    offset: int
    shown: int
    truncated: bool
    hits: list[ToolHit]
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


def tools_search(keyword: str, limit: int = 15, offset: int = 0) -> dict:
    """按关键词（空格分词的 AND，大小写不敏感）检索 rigcheck_tools.TOOLS。

    返回 {ok, total, offset, shown, truncated, hits:[{name,file,runner,purpose}]}。
    keyword 为空或全不命中时 ok=False 并带用法提示。
    """
    from rigcheck_tools import TOOLS
    toks = [t.lower() for t in str(keyword).split() if t.strip()]
    if not toks:
        return _fail("用法：rigcheck_tools_search(keyword='截面 高亮')——空格分隔的多个词须全部命中；可再传 limit/offset 翻页")
    hits = []
    for name, meta in TOOLS.items():
        if not isinstance(meta, dict):
            continue
        hay = " ".join(str(x) for x in (name, meta.get("file", ""), meta.get("purpose", ""))).lower()
        if all(t in hay for t in toks):
            score = sum(hay.count(t) for t in toks)
            hits.append((-score, name, meta))
    hits.sort(key=lambda x: (x[0], x[1]))
    if not hits:
        return _fail("无命中：%s（换短一点的词；purpose 是中文的，试试单个名词）" % " ".join(toks))
    off = max(0, int(offset))
    lim = max(1, int(limit))
    page = hits[off:off + lim]
    rows = []
    for _sc, name, meta in page:
        purpose = str(meta.get("purpose", "")).replace("\n", " ").strip()
        rows.append({"name": name, "file": meta.get("file", "?"), "runner": meta.get("runner", "?"),
                     "purpose": purpose[:150] + ("…" if len(purpose) > 150 else "")})
    return {"ok": True, "total": len(hits), "offset": off, "shown": len(rows),
            "truncated": off + len(rows) < len(hits), "hits": rows}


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
            with open(jp, encoding="utf-8") as fh:
                raw = json.load(fh)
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
    with open(ev, encoding="utf-8") as fh:
        raw = json.load(fh)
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
                if not any(k in name.lower() for k in ("clearance", "depth", "s3", "audit", "probe", "viewcompare", "blender")):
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
        {"name": "rigcheck_clearance_pairs", "annotations": _ANN["clearance_pairs"]},
        {"name": "rigcheck_mesh_figure", "annotations": _ANN["mesh_figure"]},
        {"name": "rigcheck_blender_bridge", "annotations": _ANN["blender_bridge"]},
        {"name": "rigcheck_si_split", "annotations": _ANN["si_split"]},
        {"name": "rigcheck_si_cluster", "annotations": _ANN["si_cluster"]},
        {"name": "rigcheck_run", "annotations": _ANN["run_subcmd"]},
    ]


def build_server():
    """建 FastMCP 实例（只在真跑服务/客户端测试时调用，import 本模块不依赖 mcp 包）。"""
    from fastmcp import FastMCP
    from fastmcp.exceptions import ToolError
    mcp = FastMCP("rigcheck-review")

    def _wrap(fn, *a, **kw):
        res = fn(*a, **kw)
        if isinstance(res, dict) and res.get("ok") is False:
            raise ToolError(str(res.get("error", "调用失败")))
        return res

    @mcp.tool(name="rigcheck_tools_search", annotations=_ANN["tools_search"])
    def rigcheck_tools_search(keyword: str, limit: int = 15, offset: int = 0) -> ToolsSearchResult:
        """检索 _rigcheck 的 780 条工具台账：找「哪件工具干这件事」时先用它。

        keyword 用空格分隔多个词（全部命中才算，中文名词最好用）；limit/offset 翻页。
        返回 {ok, total, offset, shown, truncated, hits:[{name,file,runner,purpose}]}。
        例：keyword='截面 高亮' → mesh_figure。keyword 为空或无命中时报错并给用法。
        """
        return _wrap(tools_search, keyword, limit=limit, offset=offset)

    @mcp.tool(name="rigcheck_clearance_pairs", annotations=_ANN["clearance_pairs"])
    def rigcheck_clearance_pairs(csv_path: str, part: int | None = None, min_w_mm: float = 0.0,
                                 limit: int = 10, offset: int = 0) -> ClearanceResult:
        """查 clearance 真深度 evidence 表（如 true_depth_pairs.csv）：按件号与阈值过滤，返回分位与最深对。

        阈值是严格大于（min_w_mm=13 不含 13.000）；part=None 不滤件；相对路径按仓库根解析。
        返回 {ok, matched_pairs, w_max_mm, w_p50_mm, w_p95_mm, truncated, top:[{part_a,part_b,face_a,face_b,true_w_mm,old_mm}]}。
        例：csv_path='rigcheck-assets/…/true_depth_pairs.csv', part=4, min_w_mm=13 → 12 对、max 21.685。
        文件不存在 / 表头缺列时报错。
        """
        return _wrap(clearance_pairs, csv_path, part=part, min_w_mm=min_w_mm, limit=limit, offset=offset)

    @mcp.tool(name="rigcheck_mesh_figure", annotations=_ANN["mesh_figure"])
    def rigcheck_mesh_figure(args: str) -> MeshFigureResult:
        """转调纯 PIL 出图工具 mesh/mesh_figure.py（不依赖 Blender）：区域特写或任意平面截面。

        args 是一条命令行：--in 输入 OBJ、--out 输出 PNG、--view front/back/left/right/iso/dir:nx,ny,nz、
        --center x,y,z(mm)、--span 毫米、--size 像素、--hi 面号列表、--slice-normal/--slice-point 切截面。
        返回 {ok, rc, stdout, stderr, out_file, out_bytes}；rc≠0 时报错并带 stderr 尾部。
        例：args='--in v3.obj --out /tmp/s.png --view front --center 34,876,-6 --span 150 --size 800'。
        """
        return _wrap(mesh_figure, args)

    @mcp.tool(name="rigcheck_blender_bridge", annotations=_ANN["blender_bridge"])
    def rigcheck_blender_bridge(cmd: str, code: str = "", out: str = "") -> BridgeResult:
        """与已打开的 GUI Blender 的 dsh 桥（127.0.0.1:9876）通信：查看/改场景、抓视口截图。

        cmd ∈ ping / info（场景概要）/ exec（需 code，在 Blender 主线程执行 Python）/ shot（需 out，写 PNG）。
        返回 {ok, result}；GUI 未开或桥未启时返回引导文字；headless 批量数值活不要走它（用 run.py）。
        例：cmd='exec', code='print(len(bpy.data.objects))'；cmd='shot', out='/tmp/view.png'。
        """
        return _wrap(blender_bridge, cmd, code=code, out=out)

    @mcp.tool(name="rigcheck_si_split", annotations=_ANN["si_split"])
    def rigcheck_si_split(obj_path: str, min_depth_rel: float | None = None, lines_mm: str = "") -> SiSplitResult:
        """自交拆分（纯 Python，转调 si_split.py）：同件自卷 vs 跨件层叠，并按深度线分档。

        obj_path 可为相对仓库根路径；lines_mm 例如 '5,13'（逗号分隔，空=默认 0.5×/1×/2× 中位边长）。
        返回 {ok, rc, summary:{pairs,same,cross,deep_same,deep_cross,depth_lines,top_pairs…}, stdout}；
        耗时可达分钟级（大 OBJ）；找不到文件或失败时报错。
        """
        return _wrap(si_split, obj_path, min_depth_rel=min_depth_rel, lines_mm=lines_mm)

    @mcp.tool(name="rigcheck_si_cluster", annotations=_ANN["si_cluster"])
    def rigcheck_si_cluster(obj_path: str, line_mm: float = 5.0, radius_mm: float = 10.0,
                            outdir: str = "") -> SiClusterResult:
        """跨件层叠聚类（转调 si_cluster.py）：件对 × 高度带 × 空间连通簇，原始对数与去重簇数同时给。

        outdir 空则落系统临时目录；返回 {ok, rc, outdir, summary:{raw_pairs,clusters,part_pairs,unclassified…},
        clusters_top:[{cid,part_ids,band,raw_pairs,depth_p50,depth_p95,depth_max}], stdout}。
        注意：penetration_depth 是到平面有符号距离，不是 SDF；对数不等于独立缺陷数。
        """
        return _wrap(si_cluster, obj_path, line_mm=line_mm, radius_mm=radius_mm, outdir=outdir)

    @mcp.tool(name="rigcheck_run", annotations=_ANN["run_subcmd"])
    def rigcheck_run(subcmd: str, args: str = "") -> RunResult:
        """跑 run.py 的只读子命令（白名单：status/brief/symbols/refs/tools/stages/spec/ledger）。

        args 是该子命令的命令行参数串（如 subcmd='brief', args='--asset 特莉波卡'；'symbols', args='mesh_figure --json'）。
        返回 {ok, subcmd, rc, stdout(≤6000 字), stderr?, error?}；status 约 13 s；非白名单子命令报错并列出白名单。
        门禁（s3gate/gate/deliver 等）不在白名单——它们要退出码与 CI 同步，走 CLI。
        """
        return _wrap(run_subcmd, subcmd, args=args)

    @mcp.resource("rigcheck://ledger/tools.json")
    def rigcheck_ledger_tools() -> str:
        """_rigcheck 全量工具台账（JSON：count + tools[{name,file,runner,purpose}]）。"""
        return ledger_resource()

    @mcp.resource("rigcheck://ledger/summary")
    def rigcheck_ledger_summary() -> str:
        """_rigcheck 台账摘要：总数与按 runner 的计数。"""
        return ledger_summary()

    @mcp.resource("rigcheck://evidence/index")
    def rigcheck_evidence_index() -> str:
        """rigcheck-assets 下 evidence 目录清单（按目录汇总 csv/json/png/md 计数与代表文件）。"""
        return json.dumps(evidence_index(), ensure_ascii=False)

    @mcp.prompt()
    def clearance_review(csv_path: str) -> str:
        """clearance 核对的工作流提示：先查对、再查件、再出截面图。"""
        return clearance_review_prompt(csv_path)

    return mcp


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mcp_serve.py", description="rigcheck 只读 MCP 服务（stdio）")
    ap.add_argument("--selftest", action="store_true", help="不启服务，只打印工具/注解/摘要与一条检索")
    a = ap.parse_args(argv)
    if a.selftest:
        for s in tool_specs():
            print("%s  annotations=%s" % (s["name"], json.dumps(s["annotations"], ensure_ascii=False)))
        print("ledger.summary", ledger_summary())
        print("search", json.dumps(tools_search("截面 高亮", limit=2), ensure_ascii=False)[:300])
        return 0
    try:
        mcp = build_server()
    except ImportError as ex:
        print("缺少 mcp/fastmcp 包：%s（pip install fastmcp）" % ex)
        return 2
    mcp.run()
    return 0


if __name__ == "__main__":
    import os as _os
    import sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    raise SystemExit(main())