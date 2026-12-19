# -*- coding: utf-8 -*-
"""tools/rig/mcp_serve.py — AI 接入层的 MCP 传输壳（stdio）：把 agent/agent_api.py 注册成 MCP 工具/资源/提示。

    python _rigcheck/mcp_serve.py                # 起 stdio MCP 服务（客户端配置示例见 agent_api.CLIENT_CONFIG_HINT）
    python _rigcheck/mcp_serve.py --selftest     # 不启服务，打印工具注解/台账摘要/一条检索

分层：本文件只做 FastMCP 注册（8 工具 + 3 资源 + 1 提示）与参数转发；查询/转调逻辑全在
`agent/agent_api.py`（纯 Python，无 fastmcp 也能被测试和别的入口复用）。
为什么不搬进门禁：g1gate / si_cluster 的判词与退出码留在 CLI（run.py）与 pre-commit / CI；
这里只是 AI 的只读查询与出图口。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/rig)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from agent.agent_api import (  # noqa: E402
    _ANN, CLIENT_CONFIG_HINT, RUN_WHITELIST,   # noqa: F401  (CLIENT_CONFIG_HINT/RUN_WHITELIST 供外部引用)
    blender_bridge, clearance_pairs, clearance_review_prompt, docs_search, evidence_index,
    ledger_resource, ledger_summary, mesh_figure, run_subcmd, si_cluster, si_split,
    tool_specs, tools_search,
    BridgeResult, ClearanceResult, DocsSearchResult, MeshFigureResult, RunResult, SiClusterResult,
    SiSplitResult, ToolsSearchResult,
)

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
    def rigcheck_tools_search(keyword: str, limit: int = 15, offset: int = 0,
                              family: str | None = None) -> ToolsSearchResult:
        """检索 _rigcheck 的工具台账（TOOLS）+ 文档标题（根入口 + 现役 docs/ + skills）：找「哪件工具/哪篇文档」时先用它。

        keyword 空格分隔多词（全部命中，中文可用且自动扩英文同义词）；支持 -词 排除；
        family='skirt' 只查某子目录族；短 ASCII 词按词边界匹配、.py 不参与匹配、按 IDF 排序防干扰；
        limit/offset 翻页。
        返回 {ok, total, offset, shown, truncated, hits:[{name,file,runner,purpose}], docs:[{path,title}]}。
        例：keyword='截面 高亮' → mesh_figure；'穿模 -层叠' → self_intersect 等。
        """
        return _wrap(tools_search, keyword, limit=limit, offset=offset, family=family)

    @mcp.tool(name="rigcheck_docs_search", annotations=_ANN["docs_search"])
    def rigcheck_docs_search(keyword: str, limit: int = 8, offset: int = 0,
                             scope: str = "active") -> DocsSearchResult:
        """检索项目文档正文（根入口 + docs/ + .agents/skills 的 md）：找「哪篇文档/哪次实测写过这个」时用它。

        keyword 空格分隔多词（同一篇内全部命中，支持 -词 排除）；中文词无原始命中时回落同义词表（expanded 标出）；
        scope=active（默认，不含 docs/_archive/）/ all（含归档，标 archived）/ archive（只看归档）。
        返回 {ok, total, offset, shown, truncated, scope, expanded, hits:[{path,doc_id,title,claim,archived,score,lines,snippet:{line,text}}]}。
        例：keyword='身高 0.9%' → 阈值手册/判据选择表；'gate_rc 单表' → 对应实测记录。
        """
        return _wrap(docs_search, keyword, limit=limit, offset=offset, scope=scope)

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
        门禁（g1gate/gate/deliver 等）不在白名单——它们要退出码与 CI 同步，走 CLI。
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
    ap = argparse.ArgumentParser(prog="tools/rig/mcp_serve.py", description="rigcheck 只读 MCP 服务（stdio）")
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
