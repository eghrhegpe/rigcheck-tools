"""core/bl_bridge.py — 直接跟 Blender 里的 DSH 桥插件说话（不经 MCP）

    python _rigcheck\bl_bridge.py ping
    python _rigcheck\bl_bridge.py info
    python _rigcheck\bl_bridge.py exec --code "print(len(bpy.data.objects))"
    python _rigcheck\bl_bridge.py shot --out view.png

协议（从 addons/dsh_blender_bridge.py 读出来的，不是猜的）：
  - 明文 TCP，127.0.0.1:9876，一请求一响应，JSON 直接裸发，没有长度前缀
  - 请求 {"type": "...", "params": {...}}，响应 {"status": "success"|"error", "result": ...}
  - 插件在 blender -b 下拒绝启动 server（bpy.app.timers 需要主循环），必须开 GUI

存在的意义：MCP 只是这层 socket 之上的一层封装。没有 MCP 服务端和客户端配置时，
这个脚本照样能驱动 GUI 里的 Blender 做「看视口 / 抓截图 / 临时改场景」，
而批量数值活仍然走 blender -b 的确定性路径。
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import time
from pathlib import Path

HOST, PORT = "127.0.0.1", 9876


def call(payload: dict, host: str = HOST, port: int = PORT, timeout: float = 120.0) -> dict:
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.sendall(json.dumps(payload).encode("utf-8"))
        buf = b""
        deadline = time.time() + timeout
        while time.time() < deadline:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
            try:
                return json.loads(buf.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue  # 一帧没发完（插件的读法也是这样）
    raise RuntimeError(f"没有收到完整响应：{buf[:200]!r}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bl_bridge.py", description="DSH 桥 socket 客户端")
    ap.add_argument("--host", default=HOST)
    ap.add_argument("--port", type=int, default=PORT)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ping", help="只测连通")
    sub.add_parser("info", help="场景概要")

    e = sub.add_parser("exec", help="在 Blender 主线程执行一段 Python")
    e.add_argument("--code", required=True)

    sh = sub.add_parser("shot", help="抓视口截图")
    sh.add_argument("--out", required=True)
    sh.add_argument("--size", type=int, default=800, help="最长边像素")

    a = ap.parse_args(argv)
    hp = dict(host=a.host, port=a.port)

    try:
        if a.cmd == "ping":
            r = call({"type": "ping"}, **hp)
        elif a.cmd == "info":
            r = call({"type": "get_scene_info"}, **hp)
        elif a.cmd == "exec":
            r = call({"type": "execute_code", "params": {"code": a.code}}, **hp)
        elif a.cmd == "shot":
            r = call({"type": "get_viewport_screenshot",
                      "params": {"filepath": str(Path(a.out).resolve()), "max_size": a.size}}, **hp)
        else:
            raise SystemExit(f"未知子命令 {a.cmd}")
    except (ConnectionRefusedError, socket.timeout, RuntimeError) as ex:
        # R38-F54：deadline 超时时 call() 抛 RuntimeError（没收到完整响应），
        # 不接住 = 用户看到裸 traceback，而不是「桥没回话」的引导信息。
        print(f"连不上 {a.host}:{a.port} —— {ex}")
        print("检查：Blender 是否以 GUI 启动、插件是否启用、server 是否点了启动")
        return 2

    print(json.dumps(r, ensure_ascii=False, indent=1)[:4000])

    if a.cmd == "shot":
        p = Path(a.out).resolve()
        if p.exists():
            print(f"截图 → {p} ({p.stat().st_size // 1024} KB)")
        else:
            print("没有生成文件，检查 result 里的错误")
    return 0 if r.get("status") == "success" else 1


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))   # 移到 tools/rig 后补仓根（-I 会摘掉脚本目录）
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
