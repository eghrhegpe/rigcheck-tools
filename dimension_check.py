"""验证资产次级维度选择器（docs/159）：服装/生成源从 status 派生、切服装联动封面角标、
参考图推测图不串台、URL 深链可复现、台账主档仍 12 项不变。

用法：python _rigcheck/dimension_check.py
只读浏览器交互，截图落 reports/dimension_*.png，JSON 结果打 stdout。
"""
import os, sys, time, json, base64, argparse, tempfile, subprocess, urllib.request
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import ensure_utf8_stdio
ensure_utf8_stdio()

try:
    import asyncio, websockets
except ImportError:
    sys.exit("需要 websockets：pip install websockets")

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
EDGE = os.environ.get("EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
if not os.path.isfile(EDGE):
    sys.exit(f"找不到 Edge：{EDGE}")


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default="千恋万花-丛雨")
    ap.add_argument("--multi-gen-asset", default="千恋万花-鞍马小春")
    ap.add_argument("--serve-port", type=int, default=8211)
    ap.add_argument("--cdp-port", type=int, default=9231)
    a = ap.parse_args()

    serve = subprocess.Popen([sys.executable, os.path.join(HERE, "viewer_serve.py"),
                              "--port", str(a.serve_port)], cwd=REPO,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    udd = tempfile.mkdtemp(prefix="dimchk_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu",
                             f"--remote-debugging-port={a.cdp_port}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1500,1150", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_http(f"http://127.0.0.1:{a.serve_port}/api/status", lambda d: d.get("assets"), 20):
            sys.exit("临时 serve 未就绪")
        if not wait_http(f"http://127.0.0.1:{a.cdp_port}/json",
                         lambda ts: any(t.get("type") == "page" for t in ts), 20):
            sys.exit("CDP 未就绪")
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
                            if "error" in msg: raise RuntimeError(msg["error"])
                            return msg.get("result", {})

                async def ev(expr):
                    r = await cmd("Runtime.evaluate", expression=expr, returnByValue=True,
                                  awaitPromise=True)
                    return r.get("result", {}).get("value")

                async def shot(name):
                    s = await cmd("Page.captureScreenshot", format="png")
                    p = os.path.join(HERE, "reports", "dimension_" + name + ".png")
                    open(p, "wb").write(base64.b64decode(s["data"]))
                    return p

                await cmd("Page.enable"); await cmd("Runtime.enable")
                await cmd("Emulation.setDeviceMetricsOverride", width=1500, height=1150,
                          deviceScaleFactor=1, mobile=False)
                await cmd("Page.navigate", url=(
                    f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=overview"))
                ok = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("!!window.__viewerReady && !!document.querySelector('.hero-visual img')"):
                        ok = True; break
                    await asyncio.sleep(0.4)
                if not ok:
                    return {"verdict": "FAIL", "reason": "页面未就绪"}

                status = http_json(f"http://127.0.0.1:{a.serve_port}/api/status?force=1")
                ass = next(x for x in status["assets"] if x["dir"] == a.asset)
                out_names = [o["name"] for o in ass.get("outfits", [])]
                gen_names = [g["name"] for g in ass.get("generations", [])]

                # ① 多服装资产：两个选择器出现且选项来自派生清单
                pick = await ev("""(() => {
                  try {
                    const o=document.getElementById('outfitSel'), g=document.getElementById('genSel');
                    return { outfitShown: !document.getElementById('dimOutfitWrap').hidden,
                      genShown: !document.getElementById('dimGenWrap').hidden,
                      outfits: o ? [...o.options].map(x=>x.value) : [],
                      gens: g ? [...g.options].map(x=>x.value) : [] };
                  } catch(e) { return {error:String(e)}; }
                })()""")
                geom = await ev("""(() => {
                  try {
                    const r = document.getElementById('dimPick').getBoundingClientRect();
                    const s = document.getElementById('outfitSel').getBoundingClientRect();
                    return { pickW: Math.round(r.width), pickH: Math.round(r.height),
                             selW: Math.round(s.width), selH: Math.round(s.height),
                             inView: r.top >= 0 && r.bottom <= innerHeight };
                  } catch(e) { return {error:String(e)}; }
                })()""")
                multi_ok = (len(out_names) > 1 and pick["outfitShown"]
                            and pick["outfits"] == out_names
                            and geom.get("selW", 0) > 40 and geom.get("inView") is True)
                # 丛雨 2026-12-01 起有 2 个生成源（tripo3d-p2 + 混元3d-3.1）；单源隐藏 / 多源显示+选项匹配 两分支都覆盖
                gen_ok = ((len(gen_names) < 2 and not pick["genShown"])
                          or (len(gen_names) >= 2 and pick["genShown"] is True
                              and pick["gens"] == gen_names))

                # ② 切服装：角标文案与图片跟着变
                before = await ev("""(() => ({ tag: document.querySelector('.hero-basis span')?.textContent,
                    src: document.querySelector('.hero-basis img')?.getAttribute('src') }))()""")
                await ev("""(() => { const o=document.getElementById('outfitSel'); o.value='和服';
                    o.dispatchEvent(new Event('change',{bubbles:true})); })()""")
                await asyncio.sleep(0.5)
                after = await ev("""(() => ({ tag: document.querySelector('.hero-basis span')?.textContent,
                    src: document.querySelector('.hero-basis img')?.getAttribute('src'),
                    url: location.search }))()""")
                switch_ok = ('和服' in (after['tag'] or '') and after['tag'] != before['tag']
                             and 'outfit=' in (after['url'] or ''))
                await shot("outfit_switch")

                # ③ 参考图页：页内服装 tab 行已删（docs/159），服装由页头选择器单一驱动；
                #    切到和服后显示的图必须全属和服，常服图不得串入。
                await ev("document.querySelector('#rail button[data-tab=refimg]').click()")
                await asyncio.sleep(0.6)
                ref = await ev("""(() => {
                  const tabs=[...document.querySelectorAll('[data-outfit-tab]')].map(b=>b.dataset.outfitTab);
                  const rels=[...document.querySelectorAll('.ref-figure figcaption span[title]')]
                    .map(s=>s.getAttribute('title')||'');
                  const imgs=[...document.querySelectorAll('.ref-figure img')].map(i=>{
                    const b=i.getBoundingClientRect();
                    return { alt:i.getAttribute('alt')||'', nw:i.naturalWidth, nh:i.naturalHeight,
                             w:Math.round(b.width), h:Math.round(b.height) };
                  });
                  return { tabs, nfigs: rels.length, rels, imgs,
                           sel: document.getElementById('outfitSel')?.value };
                })()""")
                ref_ok = (len(ref['tabs']) == 0 and ref['sel'] == '和服' and ref['nfigs'] > 0
                          and all('和服' in r for r in ref['rels'])
                          and not any('常服' in r for r in ref['rels']))
                # 横版图（三视图 2048x1152）渲染比例应跟随原图，不被 170px 竖框压成细条
                sheet = next((i for i in ref['imgs'] if '三视图' in i['alt'] and i['nw'] > 0), None)
                ratio_ok = bool(sheet) and abs(sheet['w']/sheet['h'] - sheet['nw']/sheet['nh']) < 0.15
                await shot("refimg_clean")

                # ④ 深链复现：带 ?outfit=和服 重新加载，选择器与角标应回到和服
                await cmd("Page.navigate", url=(
                    f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=overview&outfit={quote('和服')}"))
                await asyncio.sleep(1.2)
                deep = await ev("""(() => ({ sel: document.getElementById('outfitSel')?.value,
                    tag: document.querySelector('.hero-basis span')?.textContent }))()""")
                deep_ok = deep['sel'] == '和服' and '和服' in (deep['tag'] or '')

                # ⑤ 台账主档不炸：仍 12 项
                await ev("document.querySelector('#rail button[data-tab=ledger]').click()")
                await asyncio.sleep(0.5)
                cards = await ev("document.querySelectorAll('.acard').length")
                ledger_ok = cards == len(status["assets"])

                # ⑥ 真实双生成源资产：选择器出现 + 选项来自派生清单 + 切换进 URL
                mg = next((x for x in status["assets"] if x["dir"] == a.multi_gen_asset), None)
                mg_names = [g["name"] for g in (mg or {}).get("generations", [])]
                await cmd("Page.navigate", url=(
                    f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.multi_gen_asset)}&tab=overview"))
                await asyncio.sleep(1.2)
                mg_pick = await ev("""(() => {
                  try { const g=document.getElementById('genSel');
                    return { shown: !document.getElementById('dimGenWrap').hidden,
                      opts: g ? [...g.options].map(x=>x.value) : [] };
                  } catch(e) { return {error:String(e)}; } })()""")
                if len(mg_names) > 1:
                    await ev("""(() => { const g=document.getElementById('genSel');
                        g.value=g.options[1].value; g.dispatchEvent(new Event('change',{bubbles:true})); })()""")
                    await asyncio.sleep(0.4)
                mg_url = await ev("location.search")
                mg_ok = (len(mg_names) > 1 and mg_pick.get("shown") is True
                         and mg_pick.get("opts") == mg_names and "gen=" in (mg_url or ""))
                await shot("multi_gen")

                # ⑦ 变体页按生成源过滤：两源各自登记自有变体（2026-12-01 起 GLB 也登记，tripo 不再是"无 .obj 变体"）
                await ev("document.querySelector('#rail button[data-tab=variant]').click()")
                await asyncio.sleep(1.0)
                v_hunyuan = await ev("""(() => ({ n: document.querySelectorAll('.vcard').length,
                    note: (document.querySelector('#variantGrid .guide')?.textContent||'').trim().slice(0,80),
                    names: [...document.querySelectorAll('.vcard .nm')].map(x=>x.textContent) }))()""")
                await ev("""(() => { const g=document.getElementById('genSel'); g.value='tripo3d-p2';
                    g.dispatchEvent(new Event('change',{bubbles:true})); })()""")
                await asyncio.sleep(1.0)
                v_tripo = await ev("""(() => ({ n: document.querySelectorAll('.vcard').length,
                    note: (document.querySelector('#variantGrid .guide')?.textContent||'').trim().slice(0,80) }))()""")
                v_ok = (v_hunyuan["n"] >= 1 and "生成源" in v_hunyuan["note"]
                        and v_tripo["n"] >= 1 and "登记" in v_tripo["note"])
                await shot("variant_filtered")

                errors = await ev("(window.__vlog?window.__vlog():[]).length")
                verdict = "PASS" if all([multi_ok, gen_ok, switch_ok, ref_ok, ratio_ok, deep_ok,
                                         ledger_ok, mg_ok, not errors]) else "FAIL"
                return {"verdict": verdict, "outfits": out_names, "gens": gen_names,
                        "picker": pick, "geom": geom, "before": before, "after": after, "ref": ref,
                        "deep": deep, "ledger_cards": cards, "errors": errors,
                        "multi_gen": {"names": mg_names, "picker": mg_pick, "url": mg_url},
                        "variant_filter": {"hunyuan": v_hunyuan, "tripo": v_tripo},
                        "checks": {"multi_outfit": multi_ok, "single_gen_hidden": gen_ok,
                                   "switch_basis": switch_ok, "refimg_no_cross": ref_ok,
                                   "landscape_ratio": ratio_ok,
                                   "deeplink": deep_ok, "ledger_stable": ledger_ok,
                                   "multi_gen": mg_ok, "variant_filter": v_ok}}

        result = asyncio.run(run())
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        edge.terminate(); serve.terminate()
        try: edge.wait(timeout=5)
        except Exception: edge.kill()
        try: serve.wait(timeout=5)
        except Exception: serve.kill()


if __name__ == "__main__":
    main()
