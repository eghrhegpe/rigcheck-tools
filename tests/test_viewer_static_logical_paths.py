# -*- coding: utf-8 -*-
"""Viewer 静态路由：`/_rigcheck/...` 必须服务当前工具仓与外置报告根。

独立 worktree 运行时，主仓里可能另有一份旧的 `_rigcheck` 克隆；若静态件先按
主仓根解析，页面会加载旧 JS/CSS（例如缺少姿态证据卡），而 API 却是新代码。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.viewer import viewer_serve  # noqa: E402


def _handler(directory: Path):
    h = object.__new__(viewer_serve.Handler)
    h.directory = str(directory)
    return h


def test_logical_tool_and_reports_paths_ignore_stale_root_copy():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        root = tmp / "hub"
        tool = tmp / "worktree"
        reports = tmp / "external-reports"
        (root / "_rigcheck" / "defect_viewer").mkdir(parents=True)
        (root / "_rigcheck" / "defect_viewer" / "app.js").write_text("stale", encoding="utf-8")
        (root / "_rigcheck" / "reports").mkdir(parents=True)
        (root / "_rigcheck" / "reports" / "status.json").write_text("stale", encoding="utf-8")
        (tool / "defect_viewer").mkdir(parents=True)
        (tool / "defect_viewer" / "app.js").write_text("fresh", encoding="utf-8")
        (reports / "defect").mkdir(parents=True)
        (reports / "defect" / "a.json").write_text("fresh-report", encoding="utf-8")
        (root / "index.html").write_text("root", encoding="utf-8")

        old = (viewer_serve.HERE, viewer_serve.REPORTS, viewer_serve.ROOT)
        viewer_serve.HERE, viewer_serve.REPORTS, viewer_serve.ROOT = str(tool), str(reports), str(root)
        try:
            h = _handler(root)
            got_js = h.translate_path("/_rigcheck/defect_viewer/app.js?v=1")
            got_report = h.translate_path("/_rigcheck/reports/defect/a.json")
            got_root = h.translate_path("/index.html")
            got_bad = h.translate_path("/_rigcheck/../secret")
            assert Path(got_js) == tool / "defect_viewer" / "app.js", got_js
            assert Path(got_js).read_text(encoding="utf-8") == "fresh"
            assert Path(got_report) == reports / "defect" / "a.json", got_report
            assert Path(got_report).read_text(encoding="utf-8") == "fresh-report"
            assert Path(got_root) == root / "index.html", got_root
            assert got_bad.endswith(".__denied_traversal__"), got_bad
        finally:
            viewer_serve.HERE, viewer_serve.REPORTS, viewer_serve.ROOT = old


if __name__ == "__main__":
    test_logical_tool_and_reports_paths_ignore_stale_root_copy()
    print("viewer 逻辑静态路径 1 项全过")
