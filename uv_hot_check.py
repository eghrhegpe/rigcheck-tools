"""验证 UV 热区定位（165）：身高带投影、报告切换、点选详情、指导文案、空态隐藏。

用法：python _rigcheck/uv_hot_check.py [--asset 千恋万花-丛雨] [--serve-port 9000]
只读浏览器交互，截图落 _rigcheck/reports/uv_hot_*.png，结果 JSON 打 stdout。
"""
import os, sys, time, json, base64, argparse, tempfile, subprocess
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import ensure_utf8_stdio
ensure_utf8_stdio()

try:
    import asyncio, websockets
except ImportError:
    sys.exit("需要 websockets：pip install websockets")

HERE = os.path.dirname(os.path.abspath(__file__))
EDGE = os.environ.get("EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
if not os.path.isfile(EDGE):
    sys.exit(f"找不到 Edge：{EDGE}")


def http_json(url, timeout=2):
    import urllib.request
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default="千恋万花-丛雨")
    ap.add_argument("--serve-port", type=int, default=9000)
    ap.add_argument("--cdp-port", type=int, default=9251)
    a = ap.parse_args()

    udd = tempfile.mkdtemp(prefix="edgeuvhot_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu",
                             f"--remote-debugging-port={a.cdp_port}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1500,1150", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_http(f"http://127.0.0.1:{a.cdp_port}/json",
                         lambda ts: any(t.get("type") == "page" for t in ts), 20):
            sys.exit("headless Edge 的 CDP 未就绪")
        page = next(t for t in http_json(f"http://127.0.0.1:{a.cdp_port}/json") if t.get("type") == "page")

        async def run():
            async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
                _id = 0
                async def cmd(method, **params):
                    nonlocal _id; _id += 1; mid = _id
                    await ws.send(json.dumps({"id": mid, "method": method, "params": params}))
                    while True:
                        msg = json.loads(await ws.recv())
                        if msg.get("id") == mid:
                            if "error" in msg:
                                raise RuntimeError(msg["error"])
                            return msg.get("result", {})

                async def ev(expr):
                    r = await cmd("Runtime.evaluate", expression=expr, returnByValue=True,
                                  awaitPromise=True)
                    return r.get("result", {}).get("value")

                checks = []
                def check(name, ok, detail=""):
                    checks.append({"name": name, "ok": bool(ok), "detail": detail})
                    print(("  ✅ " if ok else "  × ") + name + (f" — {detail}" if detail else ""))

                await cmd("Page.enable"); await cmd("Runtime.enable")
                await cmd("Emulation.setDeviceMetricsOverride", width=1500, height=1150,
                          deviceScaleFactor=1, mobile=False)
                await cmd("Page.navigate", url=(
                    f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=uv"))
                ok = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("!!window.__viewerReady && !document.getElementById('uvHot').hidden "
                                "&& document.querySelectorAll('[data-testid=vw-uv-hot-pt]').length > 0"):
                        ok = True; break
                    await asyncio.sleep(0.4)
                check("A UV 页热区面板渲染出投影点", ok,
                      f"ready={ok}, pts={await ev('document.querySelectorAll(\"[data-testid=vw-uv-hot-pt]\").length')}")

                shell = await ev("""(() => ({
                  hidden: document.getElementById('uvHot').hidden,
                  srcBtns: document.querySelectorAll('[data-testid=vw-uv-hot-srcbtn]').length,
                  pts: document.querySelectorAll('[data-testid=vw-uv-hot-pt]').length,
                  src: document.getElementById('uvHotSrc').textContent.trim(),
                  detail: document.getElementById('uvHotDetail').textContent.trim(),
                  tip: document.querySelector('#uvHotDetail .uv-hot-tip')?.textContent.trim() || ''
                }))()""")
                check("B 默认报告有 src 标注与详情", shell["srcBtns"] >= 1 and shell["pts"] >= 3
                      and "中位" in shell["src"] and "选中热区" in shell["detail"],
                      f"srcBtns={shell['srcBtns']} pts={shell['pts']}")
                # C 的关键词跟着 139 五轮的三问处置文案改：旧列表（平涂/取色/部位/扩 UV）
                # 对应的是「拿 verdict 串正则猜」那版措辞，现在文案出自 UV_DISPOSE[code]，
                # 判据不变——必须同时给出**部位**与**处置**。
                DISPOSE_KW = ("平涂", "取色", "扩 UV", "留档", "known_limits", "单图集",
                              "draw call", "不受限", "重跑", "回生成端")
                BAND_KW = ("脚", "腿", "臀", "胸", "腰", "颈", "肩", "头", "顶")
                check("C 指导文案含部位与处置", any(k in shell["tip"] for k in DISPOSE_KW)
                      and any(k in shell["tip"] for k in BAND_KW), shell["tip"][:90])

                # 点第二个投影点 → 详情切换
                before = shell["detail"]
                await ev("document.querySelectorAll('[data-testid=vw-uv-hot-pt]')[1].click()")
                await asyncio.sleep(0.4)
                picked = await ev("""(() => ({
                  detail: document.getElementById('uvHotDetail').textContent.trim(),
                  onIdx: [...document.querySelectorAll('[data-testid=vw-uv-hot-pt]')]
                         .findIndex(e => e.classList.contains('on'))
                }))()""")
                check("D 点选热区切换详情与高亮", picked["onIdx"] == 1 and picked["detail"] != before,
                      f"onIdx={picked['onIdx']}")

                # 多报告切换（丛雨有 textured + sym_animated 两份）
                if shell["srcBtns"] >= 2:
                    await ev("document.querySelectorAll('[data-testid=vw-uv-hot-srcbtn]')[1].click()")
                    await asyncio.sleep(0.4)
                    switched = await ev("""(() => ({
                      src: document.getElementById('uvHotSrc').textContent.trim(),
                      pts: document.querySelectorAll('[data-testid=vw-uv-hot-pt]').length,
                      on: document.querySelectorAll('[data-testid=vw-uv-hot-srcbtn].on').length
                    }))()""")
                    check("E 切换报告更新热区", switched["on"] == 1 and switched["pts"] >= 3,
                          switched["src"][:70])
                else:
                    check("E 切换报告更新热区", True, "单报告资产，跳过")

                shot = await cmd("Page.captureScreenshot", format="png")
                png = os.path.join(HERE, "reports", "uv_hot.png")
                open(png, "wb").write(base64.b64decode(shot["data"]))

                # 空态：无 UV 读数的资产应隐藏热区面板（蕾娜 reports=0）
                await cmd("Page.navigate", url=(
                    f"http://127.0.0.1:{a.serve_port}/?asset={quote('千恋万花-蕾娜')}&tab=uv"))
                await asyncio.sleep(2.5)
                empty = await ev("""(() => ({
                  ready: !!window.__viewerReady,
                  hidden: document.getElementById('uvHot').hidden
                }))()""")
                check("F 无热区读数资产隐藏面板", empty["ready"] and empty["hidden"],
                      json.dumps(empty, ensure_ascii=False))

                return {"checks": checks, "verdict": "PASS" if all(c["ok"] for c in checks) else "FAIL"}
            return {"checks": [], "verdict": "FAIL", "error": "no run"}
        result = asyncio.run(run())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        print("VERDICT:", result["verdict"])
        return 0 if result["verdict"] == "PASS" else 1
    finally:
        edge.terminate()
        import shutil; shutil.rmtree(udd, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
