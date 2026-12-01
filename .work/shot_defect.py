"""临时走查：形变页三 tab（只读，不提交）。"""
import os, sys, time, json, base64, tempfile, subprocess
from urllib.parse import quote

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from rigcheck_util import ensure_utf8_stdio
ensure_utf8_stdio()

import asyncio, websockets

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
SERVE = "http://127.0.0.1:8127"
CDP = 9232
OUT = os.path.join(HERE, ".work")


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
        time.sleep(0.3)
    return False


def main():
    asset_label = sys.argv[1] if len(sys.argv) > 1 else "千恋万花-丛雨"
    udd = tempfile.mkdtemp(prefix="edge_shot_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu",
                             f"--remote-debugging-port={CDP}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1500,1150", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_http(f"http://127.0.0.1:{CDP}/json", lambda ts: any(t.get("type") == "page" for t in ts), 20)
        page = next(t for t in http_json(f"http://127.0.0.1:{CDP}/json") if t.get("type") == "page")

        async def run():
            async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
                _id = 0

                async def cmd(method, **params):
                    nonlocal _id
                    _id += 1
                    mid = _id
                    await ws.send(json.dumps({"id": mid, "method": method, "params": params}))
                    while True:
                        msg = json.loads(await ws.recv())
                        if msg.get("id") == mid:
                            if "error" in msg:
                                raise RuntimeError(msg["error"])
                            return msg.get("result", {})

                async def ev(expr):
                    r = await cmd("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
                    v = r.get("result", {})
                    if v.get("subtype") == "error":
                        raise RuntimeError(v.get("description"))
                    return v.get("value")

                async def shot(name):
                    s = await cmd("Page.captureScreenshot", format="png")
                    p = os.path.join(OUT, "shot_" + name + ".png")
                    open(p, "wb").write(base64.b64decode(s["data"]))
                    print("SHOT", p)

                await cmd("Page.enable"); await cmd("Runtime.enable")
                await cmd("Emulation.setDeviceMetricsOverride", width=1500, height=1150,
                          deviceScaleFactor=1, mobile=False)
                await cmd("Page.navigate", url=f"{SERVE}/?asset={quote(asset_label)}&tab=defect")
                ok = False
                t0 = time.time()
                while time.time() - t0 < 45:
                    if await ev("!!window.__viewerReady && !!document.getElementById('dPoseTable')"):
                        ok = True
                        break
                    await asyncio.sleep(0.4)
                if not ok:
                    print("NOT READY")
                await asyncio.sleep(1.2)

                info = await ev("""(() => {
                  const vis = id => { const e = document.getElementById(id); return !!e && !e.hidden && getComputedStyle(e).display !== 'none'; };
                  const sel = document.getElementById('srcsel');
                  return {
                    tabs: [...document.querySelectorAll('#dTabs [role=tab]')].map(b => b.textContent + (b.classList.contains('on') ? '*' : '')),
                    visible: { overview: vis('dViewOverview'), stage: vis('dViewStage'), table: vis('dViewTable') },
                    metrics: document.querySelectorAll('#dSummary [data-testid=vw-defect-metric]').length,
                    metricText: (document.getElementById('dSummary') || {}).innerText,
                    rows: document.querySelectorAll('#dPoseTable tr.row').length,
                    firstRow: (document.querySelector('#dPoseTable tr.row') || {}).innerText,
                    srcNote: (document.getElementById('srcNote') || {}).textContent,
                    optgroups: [...(sel ? sel.querySelectorAll('optgroup') : [])].map(g => g.label),
                    selected: sel ? sel.options[sel.selectedIndex] && sel.options[sel.selectedIndex].textContent.slice(0,40) : null,
                    vlog: (window.__vlog || []).filter(e => !e.ok),
                  };
                })()""")
                print("OVERVIEW", json.dumps(info, ensure_ascii=False, indent=1))
                await shot("defect_overview")

                # 点排行第一行进 3D
                await ev("document.querySelector('#dPoseTable tr.row').click()")
                await asyncio.sleep(1.5)
                info2 = await ev("""(() => {
                  const vp = document.getElementById('viewport').getBoundingClientRect();
                  const panel = document.getElementById('panel').getBoundingClientRect();
                  return {
                    tabOn: [...document.querySelectorAll('#dTabs [role=tab]')].filter(b => b.classList.contains('on')).map(b => b.textContent),
                    poseBar: (document.getElementById('poseBar') || {}).innerText,
                    selPoseItem: (document.querySelector('#list .pose.sel') || {}).innerText,
                    vp: [vp.x, vp.y, Math.round(vp.width), Math.round(vp.height)],
                    panelW: Math.round(panel.width),
                    canvas: (() => { const c = document.getElementById('c'); return [c.width, c.height]; })(),
                    vlog: (window.__vlog || []).filter(e => !e.ok),
                  };
                })()""")
                print("STAGE", json.dumps(info2, ensure_ascii=False, indent=1))
                await shot("defect_3d")

                await ev("document.getElementById('dTabTable').click()")
                await asyncio.sleep(0.6)
                info3 = await ev("(() => ({ tabOn: [...document.querySelectorAll('#dTabs [role=tab]')].filter(b=>b.classList.contains('on')).map(b=>b.textContent), stats: (document.getElementById('stats')||{}).innerText.slice(0,80), edgeRows: document.querySelectorAll('#edgeTable tr').length }))()")
                print("TABLE", json.dumps(info3, ensure_ascii=False, indent=1))
                await shot("defect_table")

                # 先来回切两轮（概览重绘两次）：若 keydown 接线随重绘累积，下面按一下会跳好几格
                await ev("(async()=>{const c=id=>document.getElementById(id);"
                         "for(const id of ['dTabOverview','dTab3D','dTabOverview']) c(id).click();})()")
                await asyncio.sleep(0.8)
                keys = await ev("""(function(){
                  const tl = document.getElementById('dTabs');
                  const tabs = () => [...tl.querySelectorAll('[role=tab]')];
                  const st = () => ({
                    focus: document.activeElement && document.activeElement.id,
                    on: tabs().filter(b=>b.classList.contains('on')).map(b=>b.textContent),
                    zero: tabs().filter(b=>b.tabIndex===0).map(b=>b.id),
                    sel: tabs().filter(b=>b.getAttribute('aria-selected')==='true').map(b=>b.id),
                    view: [...document.querySelectorAll('#pane-defect .dview')].filter(v=>!v.hidden).map(v=>v.id)
                  });
                  const press = k => tl.dispatchEvent(new KeyboardEvent('keydown',{key:k,bubbles:true,cancelable:true}));
                  const o = { audit: window.__dTabAudit };
                  tabs().find(b=>b.id==='dTabTable').focus();
                  press('ArrowRight'); o.arrowR = st();      // 读数表 → 回卷概览（一格，不是两格）
                  press('End');       o.end    = st();
                  press('Home');      o.home   = st();
                  press('ArrowLeft'); o.arrowL = st();
                  return JSON.stringify(o);
                })()""")
                print("KEYS", keys)

        asyncio.get_event_loop().run_until_complete(run())
    finally:
        edge.terminate()


main()
