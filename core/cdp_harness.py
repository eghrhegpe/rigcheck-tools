"""cdp_harness.py — 13 份 CDP 无头 Edge 验证脚本的共用样板（docs/221）。

封装的正是过去每份脚本各抄一遍的那段：Edge/临时 serve 起停、/json 就绪轮询、
websocket 连接、cmd/ev/shot/wait、以及 finally 里的 terminate + rmtree。
脚本侧只留自己的检查逻辑。

用法（脚本里）：
    from core.cdp_harness import cdp_session, http_json, HERE

    async def run():
        async with cdp_session(a.serve_port, a.cdp_port, prefix="v3d") as cdp:
            await cdp.go(url)
            if not await cdp.wait("!!window.__viewerReady", 30):
                return {"ready": False}
            snap = await cdp.ev("JSON.stringify(window.__V.snapshot())")
            await cdp.shot(os.path.join(str(reports_root()), "x.png"))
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
from pathlib import Path
import asyncio
import base64
import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from paths_hash import REPO_ROOT, TOOL_REPO_ROOT  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, run_capture, py_argv  # docs/143 修复 #6（GBK 控制台下 print 中文会抛）
ensure_utf8_stdio()

try:
    import websockets
except ImportError:
    raise ImportError("需要 websockets：pip install websockets（本机通常已有）")

HERE = str(TOOL_REPO_ROOT)          # _rigcheck
REPO = str(REPO_ROOT)
# 浏览器发现（12-05）：原先硬编码 Windows Edge 路径 —— 于是整组「真浏览器契约/截图」脚本
# 在 Linux（云端第一跳、CI）上全部直接 sys.exit，前端等于没有可跑的闸门。
# 口径：显式 env > PATH 里的常见名 > Windows/macOS 安装位。EDGE 仍作兼容名保留。
_BROWSER_ENVS = ("RIGCHECK_BROWSER", "EDGE", "CHROME_PATH", "CHROMIUM_PATH")
# 顺序即偏好：Chrome 系在前，Edge 垫底。理由不是口味——GitHub runner 自带
# microsoft-edge 158，它在这个镜像里起不来（12-05 实测：dbus 刷屏 + CDP 永不就绪），
# 而 google-chrome 正常。Windows 作者机的 PATH 里本来就没有 chrome，仍落到 Edge 安装位。
_BROWSER_NAMES = ("google-chrome", "google-chrome-stable", "chrome",
                  "chromium", "chromium-browser",
                  "msedge", "microsoft-edge", "microsoft-edge-stable")
_BROWSER_PATHS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)


def browser_candidates():
    """全部候选，按偏好排序、去重。挑一个就用第一个；起不来就顺次换下一个。"""
    import shutil
    out = []
    for ev in _BROWSER_ENVS:
        p = os.environ.get(ev)
        if p and os.path.isfile(p) and p not in out:
            out.append(p)
    for name in _BROWSER_NAMES:
        w = shutil.which(name)
        if w and w not in out:
            out.append(w)
    for p in _BROWSER_PATHS:
        if os.path.isfile(p) and p not in out:
            out.append(p)
    return out


def find_browser():
    """返回首选候选；找不到 → None（调用方给可操作报错）。"""
    cands = browser_candidates()
    return cands[0] if cands else None


EDGE = find_browser() or ""


def browser_died_message(errlog_path, lines=20, exe=None):
    """CDP 没起来时的报错必须是可归因的：哪个浏览器、什么版本、它自己说了什么。"""
    try:
        with open(errlog_path, encoding="utf-8", errors="replace") as f:
            tail = "".join(f.readlines()[-lines:]).strip()
    except Exception as e:                      # 日志都没了也要说清
        tail = f"（读不到浏览器日志：{e}）"
    exe = exe or EDGE
    ver = ""
    try:
        ver = run_capture([exe, "--version"], timeout=20).stdout.strip()
    except Exception as e:            # 说不出版本也要说出来，别让报错缺一截
        ver = f"（--version 取不到：{e}）"
    return (f"headless 浏览器 CDP 未就绪（20s）：{exe or '（未找到）'} {ver}\n"
            f"  常见原因：沙箱（加 --no-sandbox）/ /dev/shm 太小（--disable-dev-shm-usage）"
            f" / 无 GPU 时 WebGL 起不来（swiftshader 参数已在用）\n"
            f"  浏览器 stderr 末 {lines} 行：\n{tail}")


def _gl_flags() -> list:
    """headless 的 GL 开关。默认 `--disable-gpu`（2D 页面更快、更稳）。

    `CDP_GL=1` 换 SwiftShader 软件光栅，原因（2026-12-06 实测）：defect_viewer 的
    app.js 在**模块顶层**就 `new THREE.WebGLRenderer()`，`--disable-gpu` 下建上下文必抛
    「Error creating WebGL context」，整个 ES module 在求值阶段中止 → 页面只剩外壳、
    `__stat0` 不存在、资产下拉只有占位项（看着像"空数据"，其实是 SPA 没起来）。
    """
    if _no_gl():
        # 确定性复现"没有 WebGL"：只 disable-gpu 不够——本机 chromium 146 会自己回落到
        # 软件光栅（实测 webgl2=true）。要连软件路径一起关掉，degrade 分支才能被测到。
        return ["--disable-gpu", "--disable-software-rasterizer", "--disable-webgl"]
    if os.environ.get("CDP_GL", "").lower() in ("1", "on", "swiftshader", "true"):
        return ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
    return ["--disable-gpu"]


def _no_gl() -> bool:
    """CDP_NO_GL=1 → 真关 WebGL（含软件回落），用来验 app.js 的降级路径。

    注意：默认模式下 _spawn_and_wait 仍会追加 SwiftShader（见那里的注释），
    所以"无 CDP_GL"≠"无 WebGL"——这两件事历史上被混为一谈。
    """
    return os.environ.get("CDP_NO_GL", "").lower() in ("1", "on", "true")


def _spawn_and_wait(cand, cdp_port, window, prefix, ready_timeout=20):
    """起一个候选浏览器并等 CDP 就绪。成功 (proc, errlog, udd, "")，失败 (None, None, None, 归因)。

    每个候选各自一个 user-data-dir 与日志：失败的那台要能独立归因，
    不能被下一台的成功掩盖，也不能泄漏临时目录给下一台。
    """
    udd = tempfile.mkdtemp(prefix=f"edge{prefix}_")
    # root 下 Chromium 拒绝启动（容器/CI 的常见形态）——按 uid 判，不靠环境变量开关
    # 无 GPU 的 Linux/容器里 Chromium 起不来 WebGL（THREE.WebGLRenderer 直接抛
    # "Error creating WebGL context"）——Windows Edge 有硬件 GL，所以这个坑只在新平台出现。
    # SwiftShader 软件光栅是官方给 headless 的路；新内核需显式允许（--enable-unsafe-swiftshader）。
    # 默认追加 SwiftShader：无 GPU 的 Linux/容器里宁可软件光栅，也别让 3D 页起不来。
    # CDP_NO_GL=1 时整组撤掉（否则 --disable-webgl 会被软件光栅抵消，降级分支永远测不到）。
    extra = [] if _no_gl() else ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
    # 沙箱：root（容器）与 CI runner 上都常因 user namespace 受限而秒退，报错只有一句
    # 「CDP 未就绪」。CI 环境不加沙箱只影响这台一次性机器，不影响用户数据。
    if ((hasattr(os, "geteuid") and os.geteuid() == 0)
            or os.environ.get("CI") or os.path.exists("/.dockerenv")):
        extra += ["--no-sandbox", "--disable-dev-shm-usage"]
    # stderr 落文件而不是 DEVNULL：否则「Chrome 为什么死」被删掉，只剩一句「CDP 未就绪」
    errlog = tempfile.NamedTemporaryFile(prefix=f"edge{prefix}_", suffix=".log", delete=False)
    proc = subprocess.Popen([cand, "--headless", *_gl_flags(), *extra,
                             f"--remote-debugging-port={cdp_port}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             f"--window-size={window}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=errlog)
    if wait_http(f"http://127.0.0.1:{cdp_port}/json",
                 lambda ts: any(t.get("type") == "page" for t in ts), ready_timeout):
        return proc, errlog, udd, ""
    why = browser_died_message(errlog.name, exe=cand).replace("（20s）", f"（{ready_timeout}s）")
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()
    try:
        errlog.close()
    except Exception as e:            # 关不了日志不影响归因，但要留痕（否则等于静默）
        print(f"[cdp] 关浏览器日志失败：{e}", file=sys.stderr)
    shutil.rmtree(udd, ignore_errors=True)   # 失败那台的临时 profile 立刻清掉，别堆在 /tmp
    return None, None, None, why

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
        raise ValueError(f"[cdp] 视口格式错：{spec!r}，应为 WxH（如 1280x720）")


def http_json(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def free_port():
    """挑一个当前空闲的本地端口。

    为什么不用固定端口：`_ViewerHTTPServer.allow_reuse_address = False`（R46-F15，
    防两个服务抢同一端口），于是上一条 serve 退出后留下的 TIME_WAIT 会让下一轮
    bind 直接 EADDRINUSE——CI 里 boot 冒烟与完整契约是**同一台机器连着两步**，
    8123/8201 固定端口必然踩（run 306~310 的「临时 serve 未就绪」全是这个）。
    """
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


VIEWER_SERVE_SCRIPT = Path(TOOL_REPO_ROOT) / "tools" / "viewer" / "viewer_serve.py"


def wait_http(url, pred, limit, *, exited=None, http_get=None):
    t0 = time.time()
    while time.time() - t0 < limit:
        if exited is not None and exited():
            return False
        try:
            if pred((http_get or http_json)(url)):
                return True
        except Exception as exc:
            last_error = exc
        time.sleep(0.4)
    return False


@contextlib.contextmanager
def serve_process(cmd, cwd, port, *, prefix="serve_", env=None, timeout=30):
    """起长驻临时 viewer_serve 并等 /api/status 就绪；长驻进程不宜走 run_capture，故封装在此。"""
    log = tempfile.NamedTemporaryFile(prefix=prefix, suffix=".log", delete=False)
    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        if not wait_http(f"http://127.0.0.1:{port}/api/status",
                         lambda d: isinstance(d, dict) and "assets" in d, timeout,
                         exited=lambda: proc.poll() is not None):
            raise RuntimeError("临时 viewer_serve 未就绪："
                               + Path(log.name).read_text(errors="replace")[-400:])
        yield proc, log.name
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        try:
            log.close()
            os.unlink(log.name)
        except OSError as exc:
            print(f"[serve] 清理临时日志失败: {exc}", file=sys.stderr)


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
        return (r.get("result") or {}).get("value")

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
    cands = browser_candidates()
    if not cands:
        raise RuntimeError("找不到无头浏览器：设 RIGCHECK_BROWSER（或 EDGE）指向 chrome/chromium/edge "
                 "可执行文件；PATH 里已找过 google-chrome/chromium/msedge")
    serve = None
    if with_serve:
        if not serve_port:                 # 0/None = 自动挑端口
            serve_port = free_port()
        # 端口已被占 = 上一次的 serve 没退干净（Ctrl-C / 超时被杀）。旧实现会照常起新的、
        # 新进程 bind 失败、检查连上**旧进程**——旧进程的 env/根目录可能完全是另一套，
        # 于是「绿」得莫名其妙（12-05 夹具首跑就撞上：连的是没注入夹具的旧服务）。
        with socket.socket() as _s:
            _s.settimeout(0.5)
            if _s.connect_ex(("127.0.0.1", serve_port)) == 0:
                raise RuntimeError(f"端口 {serve_port} 已被占用（旧 serve 未退？）：先停掉它，"
                         f"或用 --serve-port 换一个")
        # serve 的输出留档：就绪失败时它是唯一线索（CI 上只看到「临时 serve 未就绪」，
        # 不知道是起不来还是 /api/status 报错——run 306~308 连瞎三次）。
        serve_log = tempfile.NamedTemporaryFile(prefix="serve_", suffix=".log", delete=False)
        serve = subprocess.Popen(
            serve_cmd or py_argv(VIEWER_SERVE_SCRIPT, "--port", serve_port),
            cwd=serve_cwd or (HERE if serve_cmd else REPO),
            stdout=serve_log, stderr=subprocess.STDOUT)
    edge = errlog = None
    failures = []
    udd = None
    for cand in cands:
        proc, log, udd_try, why = _spawn_and_wait(cand, cdp_port, window, prefix)
        if proc:
            edge, errlog, udd = proc, log, udd_try
            if cand != EDGE:
                print(f"[cdp] 用 {cand}（首选起不来，已顺延）", file=sys.stderr)
            break
        failures.append(why)
    if edge is None:
        # 逐个都试过：把每台的归因一起贴出来，别让人猜是哪台、为什么
        raise RuntimeError("没有候选浏览器能起来（共试 %d 个）：\n%s" % (len(cands), "\n".join(failures)))
    try:
        # 就绪判据用「有没有 assets 这个键」，不是「assets 非空」：CI 的 reports/defect
        # 是空目录（夹具模式自己合成读数），用非空判会让 serve 永远"没就绪"——run 306/307
        # 的「临时 serve 未就绪」就是这么来的。端口占用上面已经挡过，不会连到旧服务。
        if with_serve and not wait_http(f"http://127.0.0.1:{serve_port}/api/status",
                                        lambda d: isinstance(d, dict) and "assets" in d, 20,
                                        exited=lambda: serve.poll() is not None):
            try:
                body = http_json(f"http://127.0.0.1:{serve_port}/api/status")
            except Exception as exc:                      # noqa: BLE001
                body = f"（/api/status 取不到：{exc}）"
            try:
                lines = [l.rstrip() for l in Path(serve_log.name)
                         .read_text(encoding="utf-8", errors="replace")
                         .splitlines(keepends=True) if l.strip()]
            except Exception:                              # noqa: BLE001
                lines = ["（serve 日志读不到）"]
            # GitHub 每步只留 10 条注解：把异常末行单独钉一条，其余压成一条，
            # 否则 15 行日志正好把 exception 那行挤掉（run 309 就是这样）。
            raise RuntimeError("临时 serve 未就绪：%s\n  /api/status → %r\n  serve 末行：%s\n  serve 尾 6 行：\n%s"
                     % (lines[-1] if lines else "（无输出）", body,
                        lines[-1] if lines else "", "\n".join(lines[-6:])))
        if not wait_http(f"http://127.0.0.1:{cdp_port}/json",
                         lambda ts: any(t.get("type") == "page" for t in ts), 20):
            raise RuntimeError(browser_died_message(errlog.name))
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
        if errlog is not None:
            try:
                errlog.close()
            except Exception as e:    # 同上：收摊失败要说，不静默
                print(f"[cdp] 关浏览器日志失败：{e}", file=sys.stderr)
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
