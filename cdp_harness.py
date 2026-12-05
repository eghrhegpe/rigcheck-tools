"""cdp_harness.py — 13 份 CDP 无头 Edge 验证脚本的共用样板（docs/221）。

封装的正是过去每份脚本各抄一遍的那段：Edge/临时 serve 起停、/json 就绪轮询、
websocket 连接、cmd/ev/shot/wait、以及 finally 里的 terminate + rmtree。
脚本侧只留自己的检查逻辑。

用法（脚本里）：
    from cdp_harness import cdp_session, http_json, HERE

    async def run():
        async with cdp_session(a.serve_port, a.cdp_port, prefix="v3d") as cdp:
            await cdp.go(url)
            if not await cdp.wait("!!window.__viewerReady", 30):
                return {"ready": False}
            snap = await cdp.ev("JSON.stringify(window.__V.snapshot())")
            await cdp.shot(os.path.join(HERE, "reports", "x.png"))
    result = asyncio.run(run())

13 份脚本实测只有五个差异点，全部参数化（docs/213 §六 说的「只差 timeout/window」
低估了——ev 的错误语义与 serve 起法也是分叉的）：
    with_serve=False      不起临时 serve，指到已在跑的端口（parts_tab/uv_hot/vmode/vtabs）
    window=              a11y 用 1500,1000，其余 1500,1150
    serve_cmd/serve_cwd  tab_insights 走 `run.py serve`（cwd=HERE），其余 viewer_serve.py
    ev(on_error=...)     "value" 忽略异常返回 None（多数）/ "dict" 返回 {"__error__"}（a11y、
                         contract）/ "raise" 抛错（vtabs、variant_selection）
    ev(await_promise=)   多数 True；contract/a11y/variant_selection 用 False

**默认 "value" 不再静默**（R38-F75）：JS 抛错时除了返回 None，还会 ①把详情记进
`cdp.last_error` ②往 stderr 打一行 `[cdp] JS 异常已吞…`。此前"页面坏了"与"页面正常但值本身为空"
在返回值上是同一个 None，上层拿它当业务值继续算 → 崩溃或假红都无从归因（F69/F72 都是这条派生）。
需要程序化区分时用 `on_error="dict"` 判 `__error__`，或 `on_error="raise"` 让它直接炸。
`wait()` 超时若谓词曾抛过 JS 异常，也会补一行诊断（超时 ≠ 业务没达成）。
"""
import asyncio
import base64
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import ensure_utf8_stdio   # docs/143 修复 #6（GBK 控制台下 print 中文会抛）
ensure_utf8_stdio()

try:
    import websockets
except ImportError:
    sys.exit("需要 websockets：pip install websockets（本机通常已有）")

HERE = os.path.dirname(os.path.abspath(__file__))          # _rigcheck
REPO = os.path.dirname(HERE)
# 浏览器发现（12-05）：原先硬编码 Windows Edge 路径 —— 于是整组「真浏览器契约/截图」脚本
# 在 Linux（云端第一跳、CI）上全部直接 sys.exit，前端等于没有可跑的闸门。
# 口径：显式 env > PATH 里的常见名 > Windows/macOS 安装位。EDGE 仍作兼容名保留。
_BROWSER_ENVS = ("RIGCHECK_BROWSER", "EDGE", "CHROME_PATH", "CHROMIUM_PATH")
_BROWSER_NAMES = ("msedge", "microsoft-edge", "microsoft-edge-stable",
                  "google-chrome", "google-chrome-stable", "chrome",
                  "chromium", "chromium-browser")
_BROWSER_PATHS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)


def find_browser():
    """返回可用的 Chromium 系可执行文件路径；找不到 → None（调用方给可操作报错）。"""
    import shutil
    for ev in _BROWSER_ENVS:
        p = os.environ.get(ev)
        if p and os.path.isfile(p):
            return p
    for name in _BROWSER_NAMES:
        w = shutil.which(name)
        if w:
            return w
    for p in _BROWSER_PATHS:
        if os.path.isfile(p):
            return p
    return None


EDGE = find_browser() or ""


def browser_died_message(errlog_path, lines=20):
    """CDP 没起来时的报错必须是可归因的：哪个浏览器、什么版本、它自己说了什么。"""
    try:
        with open(errlog_path, encoding="utf-8", errors="replace") as f:
            tail = "".join(f.readlines()[-lines:]).strip()
    except Exception as e:                      # 日志都没了也要说清
        tail = f"（读不到浏览器日志：{e}）"
    ver = ""
    try:
        ver = subprocess.run([EDGE, "--version"], capture_output=True, text=True,
                             timeout=20).stdout.strip()
    except Exception:
        pass
    return (f"headless 浏览器 CDP 未就绪（20s）：{EDGE or '（未找到）'} {ver}\n"
            f"  常见原因：沙箱（加 --no-sandbox）/ /dev/shm 太小（--disable-dev-shm-usage）"
            f" / 无 GPU 时 WebGL 起不来（swiftshader 参数已在用）\n"
            f"  浏览器 stderr 末 {lines} 行：\n{tail}")

# 视口单一源（2026-12-04）：headless Edge 的 --window-size 偶发被忽略，退化成 500×320；
# 而旧脚本里 emulate 默认值 1500×1150 又比用户真实浏览器宽（系统缩放下约 1280 CSS px），
# 截图与肉眼观感对不上。统一从 CDP_VIEWPORT=WxH 读，缺省沿用 1500×1150 不破坏既有基线。
VIEWPORT_ENV = "CDP_VIEWPORT"
DEFAULT_VIEWPORT = (1500, 1150)


def parse_viewport(spec):
    """'1280x720' / '1280,720' → (1280, 720)；空值 → 默认。非法直接报错，不静默。"""
    if not spec:
        return DEFAULT_VIEWPORT
    try:
        parts = str(spec).lower().replace("x", ",").split(",")
        if len(parts) != 2:
            raise ValueError
        w, h = int(parts[0]), int(parts[1])
        if not (320 <= w <= 7680 and 240 <= h <= 4320):
            raise ValueError
        return w, h
    except (ValueError, TypeError):
        sys.exit(f"[cdp] 视口格式错：{spec!r}，应为 WxH（如 1280x720）")


def http_json(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def wait_http(url, pred, limit):
    t0 = time.time()
    while time.time() - t0 < limit:
        try:
            if pred(http_json(url)):
                return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


class Cdp:
    """一条已连上的 page 会话（Page/Runtime 已 enable）。"""

    def __init__(self, ws):
        self._ws = ws
        self._id = 0
        # R38-F75：最近一次 ev 的 JS 异常详情（成功返回时清空）。调用方靠它把
        # 「页面坏了」与「页面正常但值为空」分开——返回 None 本身无法区分这两件事。
        self.last_error = None
        self.error_count = 0
        self.viewport = None  # emulate() 后记录，shot() 落图时打印，杜绝"图大图小"无据可查

    async def cmd(self, method, **params):
        self._id += 1
        mid = self._id
        await self._ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            msg = json.loads(await self._ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result", {})

    async def ev(self, expr, await_promise=True, on_error="value", err_max=1200):
        r = await self.cmd("Runtime.evaluate", expression=expr,
                           returnByValue=True, awaitPromise=await_promise)
        if r.get("exceptionDetails"):
            detail = str(r["exceptionDetails"])[:err_max]
            self.last_error = detail
            self.error_count += 1
            if on_error == "raise":
                raise RuntimeError(detail)
            if on_error == "dict":
                return {"__error__": str(r["exceptionDetails"])[:300]}
            # on_error="value"：历史语义是返回 None（多数脚本直接下标/get，改返回值会连环改判据），
            # 但**不许静默**——落 last_error + 一行 stderr，否则"页面坏了"与"值本身为空"
            # 在下游是同一个 None，只能靠崩在哪一行反推（R38-F75 根因）。
            print(f"[cdp] JS 异常已吞（on_error=\"value\" → None）: {expr.strip()[:80]}"
                  f"｜{detail[:200]}", file=sys.stderr)
        else:
            self.last_error = None
        return r.get("result", {}).get("value")

    async def go(self, url):
        await self.cmd("Page.navigate", url=url)

    async def wait(self, expr, limit=30, interval=0.4):
        """轮询 JS 表达式直到真值；超时返回 False（不抛）。

        谓词抛 JS 异常时不会被读成"业务没达成"：ev 会记 last_error 并打 stderr，
        超时时这里再补一行，指明"超时且谓词抛过错"（R38-F75 ③ / R38-F74）。
        """
        self.last_error = None
        t0 = time.time()
        while time.time() - t0 < limit:
            if await self.ev(expr):
                return True
            await asyncio.sleep(interval)
        if self.last_error:
            print(f"[cdp] wait 超时 {limit}s 且谓词抛过 JS 异常（超时≠业务失败）: "
                  f"{expr.strip()[:80]}｜{self.last_error[:160]}", file=sys.stderr)
        return False

    async def shot(self, path):
        # 实际视口以 emulate() 记录为准；未锁过则报"窗口参数"（可能被 Edge 忽略）。
        vp = self.viewport or "未锁（靠 --window-size，可能退化 500×320）"
        print(f"[cdp] shot {os.path.basename(path)} 视口={vp}", file=sys.stderr)
        s = await self.cmd("Page.captureScreenshot", format="png")
        with open(path, "wb") as f:
            f.write(base64.b64decode(s["data"]))
        return path

    async def emulate(self, width=None, height=None):
        # headless Edge 偶尔忽略 --window-size 以 500×320 起，截图退化成小图——
        # CDP 显式锁视口，保证截图尺寸与断言一致（variant_redesign 实测注释）。
        # 不传参时取 CDP_VIEWPORT（默认 1500×1150），让所有脚本共享一个可调口径。
        if width is None or height is None:
            width, height = parse_viewport(os.environ.get(VIEWPORT_ENV))
        await self.cmd("Emulation.setDeviceMetricsOverride", width=width, height=height,
                       deviceScaleFactor=1, mobile=False)
        self.viewport = f"{width}×{height} @1x"


@contextlib.asynccontextmanager
async def cdp_session(serve_port, cdp_port, *, with_serve=True, serve_cmd=None,
                      serve_cwd=None, window="1500,1150", prefix="cdp", viewport=None):
    """起（可选临时 serve +）headless Edge，等 CDP 就绪，连上 page；退出时统一收摊。

    就绪失败沿用旧脚本口径直接 sys.exit（消息进 stderr、退出码 1）。
    viewport=(w,h) 可选：给了就在 yield 前显式锁视口（推荐出图脚本用，绕开
    --window-size 被 Edge 忽略的坑）；不给则保持旧行为，脚本自己调 emulate()。
    """
    if not EDGE:
        sys.exit("找不到无头浏览器：设 RIGCHECK_BROWSER（或 EDGE）指向 chrome/chromium/edge "
                 "可执行文件；PATH 里已找过 msedge/google-chrome/chromium")
    serve = None
    if with_serve:
        serve = subprocess.Popen(
            serve_cmd or [sys.executable, os.path.join(HERE, "viewer_serve.py"),
                          "--port", str(serve_port)],
            cwd=serve_cwd or (HERE if serve_cmd else REPO),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    udd = tempfile.mkdtemp(prefix=f"edge{prefix}_")
    # root 下 Chromium 拒绝启动（容器/CI 的常见形态）——按 uid 判，不靠环境变量开关
    # 无 GPU 的 Linux/容器里 Chromium 起不来 WebGL（THREE.WebGLRenderer 直接抛
    # "Error creating WebGL context"）——Windows Edge 有硬件 GL，所以这个坑只在新平台出现。
    # SwiftShader 软件光栅是官方给 headless 的路；新内核需显式允许（--enable-unsafe-swiftshader）。
    _extra = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
    # 沙箱：root（容器）与 CI runner 上都常因 user namespace 受限而秒退，报错只有一句
    # 「CDP 未就绪」。CI 环境不加沙箱只影响这台一次性机器，不影响用户数据。
    if ((hasattr(os, "geteuid") and os.geteuid() == 0)
            or os.environ.get("CI") or os.path.exists("/.dockerenv")):
        _extra += ["--no-sandbox", "--disable-dev-shm-usage"]
    # stderr 落文件而不是 DEVNULL：否则「Chrome 为什么死」被删掉，只剩一句「CDP 未就绪」
    errlog = tempfile.NamedTemporaryFile(prefix=f"edge{prefix}_", suffix=".log", delete=False)
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu", *_extra,
                             f"--remote-debugging-port={cdp_port}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             f"--window-size={window}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=errlog)
    try:
        if with_serve and not wait_http(f"http://127.0.0.1:{serve_port}/api/status",
                                        lambda d: d.get("assets"), 20):
            sys.exit("临时 serve 未就绪")
        if not wait_http(f"http://127.0.0.1:{cdp_port}/json",
                         lambda ts: any(t.get("type") == "page" for t in ts), 20):
            sys.exit(browser_died_message(errlog.name))
        page = next(t for t in http_json(f"http://127.0.0.1:{cdp_port}/json")
                    if t.get("type") == "page")
        async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
            cdp = Cdp(ws)
            await cdp.cmd("Page.enable")
            await cdp.cmd("Runtime.enable")
            if viewport:
                await cdp.emulate(*viewport)
            yield cdp
    finally:
        try:
            errlog.close()
        except Exception:
            pass
        edge.terminate()
        try:
            edge.wait(timeout=5)
        except Exception:
            edge.kill()
        if serve:
            serve.terminate()
            try:
                serve.wait(timeout=5)
            except Exception:
                serve.kill()
        shutil.rmtree(udd, ignore_errors=True)
