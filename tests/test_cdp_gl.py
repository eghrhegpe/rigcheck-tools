# -*- coding: utf-8 -*-
"""test_cdp_gl.py — headless 的 GL 开关必须由 CDP_GL 决定，且两种模式互斥

背景（2026-12-06）：默认 `--disable-gpu` 下 WebGL 上下文创建必失败，而 viewer 的
app.js 在模块顶层就建 WebGLRenderer → 整页只剩外壳。`CDP_GL=1` 必须切到 SwiftShader，
否则"截图是空的"会被误读成"没数据"。
"""
import os
import sys
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.viewer import cdp_harness as ch  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

FAIL = []
N = [0]


def ok(name, cond):
    N[0] += 1
    if not cond:
        FAIL.append(name)


old = os.environ.get("CDP_GL")
try:
    os.environ.pop("CDP_GL", None)
    base = ch._gl_flags()
    ok("默认禁用 GPU", base == ["--disable-gpu"])

    os.environ["CDP_GL"] = "1"
    gl = ch._gl_flags()
    ok("CDP_GL=1 走 SwiftShader", "--use-angle=swiftshader" in gl)
    ok("CDP_GL=1 允许不安全软件 GL", "--enable-unsafe-swiftshader" in gl)
    ok("两种模式互斥（不许同时 disable-gpu）", "--disable-gpu" not in gl)

    os.environ["CDP_GL"] = "0"
    ok("CDP_GL=0 回默认", ch._gl_flags() == ["--disable-gpu"])
    # 2026-12-06 追加：CDP_NO_GL 才是"真无 GL"。只关 CDP_GL 不够——_spawn_and_wait 无条件
    # 追加 SwiftShader，本机 chromium 146 下 webgl2 仍为 true，降级分支永远测不到。
    os.environ.pop("CDP_GL", None)
    os.environ["CDP_NO_GL"] = "1"
    ng = ch._gl_flags()
    ok("CDP_NO_GL=1 关软件光栅", "--disable-software-rasterizer" in ng)
    ok("CDP_NO_GL=1 关 WebGL", "--disable-webgl" in ng)
    ok("CDP_NO_GL=1 与 swiftshader 互斥", "--use-angle=swiftshader" not in ng)
    ok("CDP_NO_GL 识别器认 1/on/true",
       all(ch._no_gl() is True for v in ("1", "on", "true")
           if (os.environ.__setitem__("CDP_NO_GL", v) or True)))
finally:
    for k in ("CDP_GL", "CDP_NO_GL"):
        os.environ.pop(k, None)
    if old is not None:
        os.environ["CDP_GL"] = old

ok("默认服务入口随 harness 同目录", ch.VIEWER_SERVE_SCRIPT.is_file())
with patch.object(ch, "http_json") as http:
    dead = ch.wait_http("unused", bool, 20, exited=lambda: True)
    ok("已退出服务不浪费 HTTP 等待", dead is False and http.call_count == 0)
with patch.object(ch, "http_json", return_value={"assets": []}) as http:
    live = ch.wait_http("unused", lambda value: "assets" in value, 20, exited=lambda: False)
    ok("运行中的服务仍须返回资产状态", live is True and http.call_count == 1)

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print(f"PASS {N[0]} 项")

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
