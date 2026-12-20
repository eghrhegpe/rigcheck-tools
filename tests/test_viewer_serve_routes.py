"""viewer_serve 各 /api 路由必须真能返回 200（函数内 import 遮蔽过一次全线 500）。

R38-F91 实测：`/api/vcorr` 分支里写了 `from urllib.parse import parse_qs`，
把它变成 **do_GET 的局部变量**——只要这次请求不命中 /api/vcorr，局部名就没绑定，
后面所有用 parse_qs 的分支（/api/jobs、/api/critique …）全在 UnboundLocalError 上 500。
页面侧只表现为「/api/critique 不可达」，被当成环境问题查了半天。

这条测试按子进程起真 serve，逐路由打 200；不要再靠页面兜底文案反推。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from registry import find_script  # noqa: E402
ROUTES = ("/api/status", "/api/jobs?limit=1", "/api/critique", "/api/datasources",
          "/api/g1-evidence")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(url: str, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


class TestServeRoutes(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        script = find_script(HERE, "viewer_serve.py")
        if not script.is_file():
            raise FileNotFoundError(f"viewer serve entry unavailable: {script}")
        cls.port = _free_port()
        env = dict(os.environ, PYTHONPATH=str(HERE))
        import tempfile
        cls.log = tempfile.NamedTemporaryFile(prefix="serve_route_", suffix=".log", delete=False)
        cls.proc = subprocess.Popen([sys.executable, str(script),
                                     "--port", str(cls.port)],
                                    cwd=str(HERE), env=env,
                                    stdout=cls.log, stderr=subprocess.STDOUT)
        base = f"http://127.0.0.1:{cls.port}"
        t0 = time.time()
        while time.time() - t0 < 25:
            try:
                _get(base + "/api/status", timeout=5)
                return
            except Exception:
                if cls.proc.poll() is not None:
                    break
                time.sleep(0.4)
        cls.proc.kill()
        tail = Path(cls.log.name).read_text(encoding="utf-8", errors="replace")[-800:]
        raise AssertionError("serve 起不来：" + tail)

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        try:
            cls.proc.wait(timeout=10)
        except Exception:
            pass

    def test_every_route_returns_200_and_json(self):
        base = f"http://127.0.0.1:{self.port}"
        for route in ROUTES:
            with self.subTest(route=route):
                try:
                    code, body = _get(base + route)
                except urllib.error.HTTPError as exc:      # noqa: F821
                    self.fail(f"{route} → HTTP {exc.code}")
                self.assertEqual(code, 200, route)
                json.loads(body)                            # 必须是合法 JSON，不是 500 页面


if __name__ == "__main__":
    unittest.main()
