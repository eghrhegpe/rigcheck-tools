# -*- coding: utf-8 -*-
"""viewer_serve GET 路由表（_GET_ROUTES + Handler._get_*）的约束测试。

do_GET 从 19 段手写 if 收敛成「精确路径表 + 作业详情正则 + 静态兜底」后，锁住：
- 表里每个路径都映射到 Handler 上真实存在的 `_get_*` 方法；
- 精确路由与 `/api/jobs/<id>` 的派发参数正确；
- 未知路径不在表里、也不被作业正则误吃（继续走静态文件兜底）。
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.viewer import viewer_serve  # noqa: E402

EXPECTED_PATHS = {
    "/", "/api/datasources", "/api/jobs", "/api/pathwarn", "/api/tools",
    "/api/gate_where", "/api/g1-evidence", "/api/vcorr", "/api/status", "/api/refimgs",
    "/api/critique", "/api/partmap", "/api/obj-three", "/api/area3d",
    "/api/uv", "/api/uvmesh", "/api/thumb", "/api/texture", "/api/auxjson",
    "/api/intake", "/api/mesh-preview",
}


def test_route_table_covers_all_paths_and_methods_exist():
    table = viewer_serve._GET_ROUTES
    assert set(table) == EXPECTED_PATHS, set(table) ^ EXPECTED_PATHS
    assert len(table) == len(EXPECTED_PATHS) == 21
    H = viewer_serve.Handler
    for path, name in table.items():
        assert name.startswith("_get_") and callable(getattr(H, name, None)), (path, name)


def test_exact_and_job_regex_dispatch():
    sentinel = object()

    class Stub:
        last_path = None

        def __init__(self, path):
            self.path = path

        def _get_jobs(self):
            return ("jobs", self.path)

        def _get_job(self, jid):
            return ("job", jid)

    h = Stub("/api/jobs?limit=1")
    assert viewer_serve.Handler.do_GET(h) == ("jobs", "/api/jobs?limit=1")
    assert h.last_path == "/api/jobs"

    h2 = Stub("/api/jobs/job_abc-123")
    assert viewer_serve.Handler.do_GET(h2) == ("job", "job_abc-123")

    assert viewer_serve._JOB_ROUTE_RE.fullmatch("/api/jobs/abc_1-X")
    assert not viewer_serve._JOB_ROUTE_RE.fullmatch("/api/jobs/a/b")
    assert not viewer_serve._JOB_ROUTE_RE.fullmatch("/api/jobs/")


CASES = [("路由表覆盖与方法存在", test_route_table_covers_all_paths_and_methods_exist),
         ("精确表与作业正则派发", test_exact_and_job_regex_dispatch)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("viewer 路由表 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
