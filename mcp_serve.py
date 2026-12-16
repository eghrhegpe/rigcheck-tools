# -*- coding: utf-8 -*-
"""mcp_serve.py — 给 AI 的只读 MCP 入口（stdio）：工具检索 / clearance 证据查询 / 判据出图 / Blender GUI 桥。

    python _rigcheck/mcp_serve.py

四个工具（全是只读或只写你指定的 --out 文件；判据实现一律转调既有模块，本文件不新增判据）：
  · tools_search(keyword)        780 条 TOOLS 台账按关键词 AND 检索（找「哪件工具干这件事」）
  · clearance_pairs(csv, ...)     读 true_depth_pairs.csv 口径的证据表，按件/阈值过滤 + 分位统计
  · mesh_figure(args)             转调 mesh/mesh_figure.py（区域特写 / 任意平面截面，纯 PIL）
  · blender_bridge(cmd, ...)      转调 bl_bridge.py 的 socket 协议（GUI Blender 里的 dsh 桥）

为什么不搬进 MCP：门禁（s3gate / si_cluster / 退出码）留在 CLI 与 pre-commit / CI 里；
这里只是 AI 的一个「顺手的查询/出图口」，不替代 `run.py` 入口。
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

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

MAX_OUT = 6000


def tools_search(keyword: str, limit: int = 15) -> str:
    """按关键词（空格分词的 AND，大小写不敏感）检索 rigcheck_tools.TOOLS：返回 名称/file/runner/用途。"""
    from rigcheck_tools import TOOLS
    toks = [t.lower() for t in str(keyword).split() if t.strip()]
    if not toks:
        return "用法：tools_search(keyword='截面 高亮')——关键词用空格分隔，全部命中才算"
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
        return "无命中：%s（换短一点的词；purpose 是中文的，试试单个名词）" % " ".join(toks)
    lines = []
    for _sc, name, meta in hits[:max(1, int(limit))]:
        purpose = str(meta.get("purpose", "")).replace("\n", " ").strip()
        if len(purpose) > 150:
            purpose = purpose[:150] + "…"
        lines.append("%s  [%s · %s]  %s" % (name, meta.get("file", "?"), meta.get("runner", "?"), purpose))
    head = "命中 %d 条，显示前 %d 条：" % (len(hits), len(lines))
    return head + "\n" + "\n".join(lines)


def _pct(sorted_vals, q):
    if not sorted_vals:
        return 0.0
    k = min(len(sorted_vals) - 1, max(0, int(math.ceil(q * len(sorted_vals))) - 1))
    return round(float(sorted_vals[k]), 3)


def clearance_pairs(csv_path: str, part: int | None = None, min_w_mm: float = 0.0, limit: int = 10) -> str:
    """读真深度 evidence 表（列须含 face_a/face_b/part_a/part_b/true_depth_w_mm），按件号与阈值过滤并给分位统计。"""
    p = Path(csv_path)
    if not p.exists():
        return "找不到证据表：%s" % csv_path
    need = {"face_a", "face_b", "part_a", "part_b", "true_depth_w_mm"}
    with open(p, newline="", encoding="utf-8") as fh:
        rd = csv.DictReader(fh)
        miss = need - set(rd.fieldnames or [])
        if miss:
            return "表头缺列：%s（需要 %s）" % (sorted(miss), sorted(need))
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
    out = {
        "csv": str(p),
        "part_filter": part,
        "min_w_mm_strict": float(min_w_mm),
        "matched_pairs": len(sel),
        "w_max_mm": round(ws[-1], 3) if ws else 0.0,
        "w_p50_mm": _pct(ws, 0.50),
        "w_p95_mm": _pct(ws, 0.95),
        "top": [],
    }
    for w, r in sel[:max(1, int(limit))]:
        out["top"].append({
            "part_a": int(r["part_a"]), "part_b": int(r["part_b"]),
            "face_a": int(r["face_a"]), "face_b": int(r["face_b"]),
            "true_w_mm": round(w, 3),
            "old_mm": float(r.get("old_depth_mm", 0.0) or 0.0),
        })
    return json.dumps(out, ensure_ascii=False, indent=1)


def mesh_figure(args: str) -> str:
    """转调 mesh/mesh_figure.py：args 为一条命令行（如 "--in x.obj --out y.png --view front --span 0.15"）。"""
    tokens = shlex.split(str(args))
    if not tokens:
        return "用法：mesh_figure(args='--in x.obj --out y.png --view front --size 800')"
    if "-h" in tokens or "--help" in tokens:
        tokens = []
    cmd = [sys.executable, str(HERE / "mesh" / "mesh_figure.py")] + tokens
    try:
        cp = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return "mesh_figure 超时（300 s）"
    txt = "rc=%d\n" % cp.returncode + (cp.stdout or "")[-MAX_OUT:]
    if cp.stderr:
        txt += "\n[stderr]\n" + cp.stderr[-2000:]
    return txt


def blender_bridge(cmd: str, code: str = "", out: str = "", timeout: float = 60.0) -> str:
    """转调 bl_bridge 的 socket 协议：cmd ∈ ping / info / exec（--code）/ shot（--out）。GUI Blender 没开时返回引导。"""
    import bl_bridge
    try:
        if cmd == "ping":
            r = bl_bridge.call({"type": "ping"}, timeout=timeout)
        elif cmd == "info":
            r = bl_bridge.call({"type": "get_scene_info"}, timeout=timeout)
        elif cmd == "exec":
            if not code:
                return "用法：blender_bridge(cmd='exec', code='print(len(bpy.data.objects))')"
            r = bl_bridge.call({"type": "execute_code", "params": {"code": code}}, timeout=timeout)
        elif cmd == "shot":
            if not out:
                return "用法：blender_bridge(cmd='shot', out='/abs/path/view.png')"
            r = bl_bridge.call({"type": "get_viewport_screenshot",
                                "params": {"filepath": str(Path(out).resolve()), "max_size": 800}},
                               timeout=timeout)
        else:
            return "未知 cmd=%r（只认 ping / info / exec / shot）" % cmd
    except (ConnectionRefusedError, OSError, RuntimeError) as ex:
        return "连不上 Blender 桥 127.0.0.1:9876 —— %s\n检查：Blender 是 GUI 启动、dsh_blender_bridge 插件已启用并点了 server 启动" % ex
    return json.dumps(r, ensure_ascii=False)[:MAX_OUT]


def build_server():
    """建 FastMCP 实例（只在真跑服务/客户端测试时调用，import 本模块不依赖 mcp 包）。"""
    from fastmcp import FastMCP
    mcp = FastMCP("rigcheck-review")

    @mcp.tool()
    def rigcheck_tools_search(keyword: str, limit: int = 15) -> str:
        """按关键词检索 _rigcheck 工具台账（空格分词 AND）：找「哪件工具干这件事」，返回名称/file/runner/用途。"""
        return tools_search(keyword, limit=limit)

    @mcp.tool()
    def rigcheck_clearance_pairs(csv_path: str, part: int | None = None, min_w_mm: float = 0.0, limit: int = 10) -> str:
        """查询 clearance 真深度 evidence CSV（如 true_depth_pairs.csv）：按件号/阈值过滤，返回分位统计与最深对。"""
        return clearance_pairs(csv_path, part=part, min_w_mm=min_w_mm, limit=limit)

    @mcp.tool()
    def rigcheck_mesh_figure(args: str) -> str:
        """调用纯 PIL 判据出图工具 mesh_figure.py：参数是一条命令行（--in/--out/--view/--span/--slice-normal ...）。"""
        return mesh_figure(args)

    @mcp.tool()
    def rigcheck_blender_bridge(cmd: str, code: str = "", out: str = "") -> str:
        """与已打开的 GUI Blender 的 dsh 桥通信：cmd=ping/info/exec(code)/shot(out)。headless 批处理不走它。"""
        return blender_bridge(cmd, code=code, out=out)

    return mcp


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mcp_serve.py", description="rigcheck 只读 MCP 服务（stdio）")
    ap.add_argument("--selftest", action="store_true", help="不启服务，只打印四个工具名与一条 tools_search 结果")
    a = ap.parse_args(argv)
    if a.selftest:
        print(tools_search("截面 高亮", limit=3))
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
    _sys = sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    raise SystemExit(main())