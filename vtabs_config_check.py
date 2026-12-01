"""验证变体页五 tab 的配置驱动与能力门控（164）。

覆盖：
  A. 五按钮由 V_TAB_SPECS 生成（testid/label/aria 齐全，无硬编码空壳）
  B. 4 版资产（丛雨）：五 tab 全可用，点击切换显影与 URL 同步
  C. 1 版资产（蕾娜）：4模同框禁用 + 原因可见，深链 ?vtab=quad 回退概览
  D. GLB 变体源（百可花/tripo3d-p2，4 版）：分件预期与 4模同框启用（2026-12-01 GLB 进变体登记，docs/704）
  E. 窄屏横滚：tablist 可横向滚动、按钮不换行挤压
  F. 方向键漫游跳过禁用 tab

用法：python _rigcheck/vtabs_config_check.py [--serve-port 9000] [--cdp-port 9241]
只读浏览器交互，截图落 _rigcheck/reports/vtabs_*.png。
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
    ap.add_argument("--serve-port", type=int, default=9000)
    ap.add_argument("--cdp-port", type=int, default=9241)
    a = ap.parse_args()

    udd = tempfile.mkdtemp(prefix="edgevtabs_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu",
                             f"--remote-debugging-port={a.cdp_port}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1500,1150", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    report = {"checks": [], "verdict": "FAIL"}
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
                    if "exceptionDetails" in r:
                        raise RuntimeError(str(r["exceptionDetails"])[:300])
                    return r.get("result", {}).get("value")

                def check(name, ok, detail=""):
                    report["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)[:400]})
                    print(("  ✅ " if ok else "  × ") + name + ((" — " + str(detail)[:200]) if detail else ""))

                async def shot(name):
                    r = await cmd("Page.captureScreenshot", format="png")
                    p = os.path.join(HERE, "reports", name)
                    with open(p, "wb") as f:
                        f.write(base64.b64decode(r["data"]))
                    return p

                await cmd("Page.enable"); await cmd("Runtime.enable")
                await cmd("Emulation.setDeviceMetricsOverride", width=1500, height=1150,
                          deviceScaleFactor=1, mobile=False)

                async def open_asset(asset, extra=""):
                    url = (f"http://127.0.0.1:{a.serve_port}/?asset={quote(asset)}"
                           f"&tab=variant&vtab=overview{extra}")
                    await cmd("Page.navigate", url=url)
                    ok = False; t0 = time.time()
                    while time.time() - t0 < 30:
                        if await ev("!!window.__viewerReady && !!document.getElementById('vTabOverview') "
                                    "&& !!document.querySelector('#variantGrid .vcard')"
                                    "&& !document.getElementById('vTabsNote')?.textContent.includes('拉取中')"):
                            ok = True; break
                        await asyncio.sleep(0.5)
                    if not ok:
                        raise RuntimeError(f"{asset} 变体页未就绪")
                    await asyncio.sleep(0.5)

                async def tab_state():
                    return await ev("""(() => {
                      const g = id => document.getElementById(id);
                      const specs = [['overview','vTabOverview','概览','vViewOverview'],
                        ['3d','vTab3D','3D','vViewStage'],['quad','quadBtn','4模同框','vViewStage'],
                        ['data','vTabData','数据表','vViewData'],['parts','vTabParts','分件预期','vViewParts']];
                      return {
                        buttons: specs.map(([k,id,label,panel]) => ({
                          key:k, present:!!g(id), label:g(id)?.textContent.trim(),
                          testid:g(id)?.getAttribute('data-testid'), role:g(id)?.getAttribute('role'),
                          controls:g(id)?.getAttribute('aria-controls') === panel,
                          disabled:!!g(id)?.disabled, title:g(id)?.title || '',
                          selected:g(id)?.getAttribute('aria-selected'), tabindex:g(id)?.tabIndex
                        })),
                        note: g('vTabsNote')?.textContent || '',
                        snapshot: window.__V.snapshot()
                      };
                    })()""")

                # A/B：丛雨（4 版，全可用）
                await open_asset("千恋万花-丛雨")
                st = await tab_state()
                check("A 五按钮由配置生成且 aria 齐全",
                      len(st["buttons"]) == 5 and all(b["present"] and b["role"] == "tab"
                      and b["controls"] and b["tabindex"] in (0, -1) for b in st["buttons"]),
                      [(b["label"], b["testid"], b["controls"]) for b in st["buttons"]])
                check("A 标签与 testid 逐项对齐",
                      [b["label"] for b in st["buttons"]] == ["概览", "3D", "4模同框", "数据表", "分件预期"]
                      and [b["testid"] for b in st["buttons"]] == ["vw-variant-tab-overview", "vw-variant-tab-3d",
                          "vw-quad-btn", "vw-variant-tab-data", "vw-variant-tab-parts"])
                check("B 4 版资产无门控原因条",
                      all(not b["disabled"] for b in st["buttons"]) and not st["note"], st["note"])

                await ev("document.getElementById('vTabParts').click()")
                await asyncio.sleep(0.9)
                st2 = await tab_state()
                b_url = await ev("location.search")
                b_sel = next(b for b in st2["buttons"] if b["key"] == "parts")["selected"]
                check("B 点分件预期切页 + URL/快照同步",
                      st2["snapshot"]["vtab"] == "parts" and "vtab=parts" in b_url
                      and b_sel == "true",
                      {"vtabsnap": st2["snapshot"].get("vtab"), "url": b_url, "selected": b_sel})
                await shot("vtabs_config_full.png")

                # C：蕾娜（1 版，4模同框应禁用）
                await open_asset("千恋万花-蕾娜")
                st3 = await tab_state()
                quad = next(b for b in st3["buttons"] if b["key"] == "quad")
                check("C 1 版资产禁用 4模同框且给原因",
                      quad["disabled"] and "1 版" in quad["title"] and "4模同框" in st3["note"],
                      {"title": quad["title"], "note": st3["note"]})
                parts = next(b for b in st3["buttons"] if b["key"] == "parts")
                check("C 1 版资产保留分件预期", not parts["disabled"])

                # 深链落到禁用 tab：应回退概览
                await cmd("Page.navigate", url=(f"http://127.0.0.1:{a.serve_port}/?asset={quote('千恋万花-蕾娜')}"
                                                 "&tab=variant&vtab=quad"))
                await asyncio.sleep(3.0)
                st4 = await tab_state()
                check("C 深链落禁用 tab 回退概览",
                      st4["snapshot"]["vtab"] == "overview"
                      and next(b for b in st4["buttons"] if b["key"] == "overview")["selected"] == "true",
                      st4["snapshot"].get("vtab"))
                await shot("vtabs_gate_one.png")

                # D：百可花纯 GLB 源（4 版已登记）——2026-12-01 起 GLB 进变体登记，
                # part_peek 支持 GLB 后分件预期与 4模同框都应启用（旧用例断言「禁用」已反转，docs/704）。
                await open_asset("闪耀星骑士-百可花", "&gen=" + quote("tripo3d-p2"))
                st5 = await tab_state()
                q5 = next(b for b in st5["buttons"] if b["key"] == "quad")
                p5 = next(b for b in st5["buttons"] if b["key"] == "parts")
                d5 = await ev("""(() => { const cs = [...document.querySelectorAll('#variantGrid .vcard')];
                  return {n: cs.length, glb: cs.filter(c => /\\.glb$/i.test(c.dataset.name || '')).length}; })()""")
                check("D GLB 变体源启用分件预期与 4模同框",
                      (not p5["disabled"]) and (not q5["disabled"]) and d5["glb"] >= 2,
                      {"parts_disabled": p5["disabled"], "quad_disabled": q5["disabled"],
                       "cards": d5["n"], "glb_cards": d5["glb"]})

                # E/F 用 1 版资产（蕾娜）：quad 禁用，方向键从 3D 跳过 quad 落数据表。
                await open_asset("千恋万花-蕾娜")
                # E：窄屏横滚
                await cmd("Emulation.setDeviceMetricsOverride", width=560, height=900,
                          deviceScaleFactor=1, mobile=False)
                await asyncio.sleep(0.5)
                nar = await ev("""(() => { const t = document.getElementById('vTabs'), cs = getComputedStyle(t);
                  return { overflowX: cs.overflowX, wrap: cs.flexWrap,
                           scrollable: t.scrollWidth > t.clientWidth,
                           btnNoWrap: getComputedStyle(document.getElementById('vTabParts')).whiteSpace }; })()""")
                check("E 窄屏横滚不换行",
                      nar["overflowX"] == "auto" and nar["wrap"] == "nowrap" and nar["btnNoWrap"] == "nowrap",
                      nar)

                # F：方向键跳过禁用 tab（1 版资产的 quad 禁用）
                focus = await ev("""(() => { const b = document.getElementById('vTab3D'); b.focus();
                  return document.activeElement === b; })()""")
                await ev("""document.getElementById('vTabs').dispatchEvent(
                  new KeyboardEvent('keydown', {key:'ArrowRight', bubbles:true}))""")
                await asyncio.sleep(0.3)
                landed = await ev("document.activeElement?.id")
                check("F 方向键跳过禁用 tab 落在数据表", focus and landed == "vTabData",
                      {"focus": focus, "landed": landed})
                await shot("vtabs_config_narrow.png")

                return report

        result = asyncio.run(run())
        report.update(result)
        report["verdict"] = "PASS" if all(c["ok"] for c in report["checks"]) else "FAIL"
    except Exception as e:
        report["error"] = str(e)[:500]
        print("  × 异常：", str(e)[:300])
    finally:
        edge.terminate()
        try: edge.wait(timeout=5)
        except Exception: edge.kill()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    with open(os.path.join(HERE, "reports", "vtabs_config_check.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    sys.exit(0 if report.get("verdict") == "PASS" else 1)


if __name__ == "__main__":
    main()
