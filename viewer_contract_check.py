"""查看器「AI 操作契约」运行时验证（152）——静态闸门之外，验的是真浏览器里的真行为。

为什么要有这个：run.py 的 doctor/viewer_ai_contract 只证明「清单与源码对得上」，
证明不了「清单在页面里真的找得到」「?pose= 真的会选中姿态」「超线边表真的有文本」。
这三条只能拿真浏览器验——本机有 Edge，走 CDP（同 home_shot.py 那条已跑通的路由，
Edge 的 --screenshot flag 对 SPA 首页是实测死路，见 docs/150）。

验什么（五条）：
  1. 清单里的**静态** testid 在活 DOM 里一个不少；
  2. ?pose=N 深链 → 快照 sel_pose == N（姿态真的进了 URL 且生效）；
  3. ?off= 深链 → 快照 layers 与 URL 一致（图层开关真的还原了）；
  4. 超线边读数表有纯文本（不是画布像素）——脚本能直接 innerText 取数；
  5. window.__V 成员可调用、快照字段/全局量齐全（js_api 契约，160）。

另外验一条正向操作：__V.setPose(i) 改姿态后 URL 里的 pose 参数跟着变（写回方向）。

6. UV 页（139 五轮加）：导航到 `?tab=uv` 后，三问块/对照表在活 DOM 里、岛分色图 `naturalWidth>0`
   （图真取得到，不是碎链）、点表行真的切换选中读数。三块是进页才渲染的生成式 DOM，
   所以从第 1 条的 defect 页并集里摘出来单独查，不算「缺失」。

    python _rigcheck/viewer_contract_check.py            # 打印报告，退出码 1 = 不通过
    python _rigcheck/viewer_contract_check.py --json out.json
"""
import argparse
import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import ensure_utf8_stdio   # docs/143 修复 #6（GBK 控制台下 print 中文会抛）
ensure_utf8_stdio()

try:
    import websockets
except ImportError:
    sys.exit("需要 websockets：pip install websockets（本机通常已有）")

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
EDGE = os.environ.get("EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
if not os.path.isfile(EDGE):
    sys.exit(f"找不到 Edge：{EDGE}（设环境变量 EDGE 指定）")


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


async def _cdp(ws, page_url, ready_js, limit=40):
    """开一页、等就绪条件，返回 (cmd 协程, 页面状态)。"""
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

    await cmd("Page.enable")
    await cmd("Runtime.enable")
    await cmd("Page.navigate", url=page_url)
    t0 = time.time()
    while time.time() - t0 < limit:
        try:
            r = await cmd("Runtime.evaluate", expression=ready_js, returnByValue=True)
            if r.get("result", {}).get("value"):
                return cmd
        except Exception:
            pass
        await asyncio.sleep(0.5)
    raise TimeoutError(f"等待就绪超时：{ready_js}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default="千恋万花-丛雨", help="资产目录名")
    ap.add_argument("--serve-port", type=int, default=8201)
    ap.add_argument("--cdp-port", type=int, default=9223)
    ap.add_argument("--pose", type=int, default=3, help="深链里指定的姿态下标")
    ap.add_argument("--json", default="", help="报告落点（JSON）")
    a = ap.parse_args()

    contract = json.load(open(os.path.join(HERE, "defect_viewer", "contract.json"), encoding="utf-8"))
    static_ids = [k for k in contract["static"] if not k.startswith("_")]

    serve = subprocess.Popen([sys.executable, os.path.join(HERE, "viewer_serve.py"),
                              "--port", str(a.serve_port)], cwd=REPO,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    udd = tempfile.mkdtemp(prefix="edgecontract_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu",
                             f"--remote-debugging-port={a.cdp_port}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1500,1150", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    report = {"ok": False, "asset": a.asset, "checks": []}

    def check(name, ok, detail=""):
        report["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)[:600]})
        print(("  ✅ " if ok else "  × ") + name + ((" — " + str(detail)[:200]) if detail else ""))

    try:
        if not wait_http(f"http://127.0.0.1:{a.serve_port}/api/status", lambda d: d.get("assets"), 15):
            sys.exit("临时 serve 未就绪")
        if not wait_http(f"http://127.0.0.1:{a.cdp_port}/json",
                         lambda ts: any(t.get("type") == "page" for t in ts), 20):
            sys.exit("headless Edge 的 CDP 未就绪")
        page = next(t for t in http_json(f"http://127.0.0.1:{a.cdp_port}/json") if t.get("type") == "page")

        # 挑一份有姿态的 defect 读数（没有读数就没什么可验的）
        metas = http_json(f"http://127.0.0.1:{a.serve_port}/api/datasources")
        cand = [m for m in metas if m.get("poses") and not m.get("error")]
        if not cand:
            sys.exit("没有可用的 defect 读数（/api/datasources 无 poses>0 的项）")
        data = cand[0]["file"]
        pose = min(a.pose, max(0, cand[0]["poses"] - 1))

        url = (f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=defect"
               f"&data={quote(data)}&pose={pose}&off=tHeat")
        print(f"[contract_check] 深链 {url}")

        async def run():
            async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
                cmd = await _cdp(ws, url, "!!(window.__viewerReady && window.__V)", 45)
                await asyncio.sleep(1.5)   # 让读数渲染完（缺陷 json 可能数 MB）

                async def ev(expr):
                    r = await cmd("Runtime.evaluate", expression=expr, returnByValue=True)
                    if r.get("exceptionDetails"):
                        return {"__error__": str(r["exceptionDetails"])[:300]}
                    return r.get("result", {}).get("value")

                dom_ids = await ev("JSON.stringify([...document.querySelectorAll('[data-testid]')]"
                                   ".map(e=>e.getAttribute('data-testid')))")
                dom_ids = json.loads(dom_ids) if isinstance(dom_ids, str) else (dom_ids or [])
                # UV 页三问块是「进 uv tab 才渲染」的生成式 DOM，本页（defect）查不到——
                # 不算缺失，但也不放过：下面专门导航到 tab=uv 逐个查活 DOM。
                deferred = {"vw-uv-q-method", "vw-uv-q-quality", "vw-uv-q-cost",
                            "vw-tex-q-slots", "vw-tex-q-cost"}
                missing = sorted(set(static_ids) - set(dom_ids) - deferred)
                check("静态 testid 全部出现在活 DOM 里", not missing,
                      f"{len(static_ids)} 个声明，DOM 缺 {len(missing)}：{missing[:8]}"
                      + f"（UV 页三块延迟到 tab=uv 查，共 {len(deferred)} 个）")

                # 163：形变页 tab 的声明（D_TAB_SPECS）与静态按钮必须 1:1。生成式 DOM 靠构造保证，
                # 静态 DOM 只能显式对账——缺按钮 / testid 改名 / aria-controls 指错容器 /
                # 容器缺 role=tabpanel / DOM 多出未登记按钮，页面都会挂进 window.__dTabAudit。
                audit = await ev("JSON.stringify(window.__dTabAudit ?? null)")
                audit = json.loads(audit) if isinstance(audit, str) else audit
                check("形变页 tab 声明与 DOM 一致（__dTabAudit）",
                      isinstance(audit, list) and not audit, f"__dTabAudit={audit}")

                snap = await ev("JSON.stringify(window.__V.snapshot())")
                snap = json.loads(snap) if isinstance(snap, str) else (snap or {})
                check("快照可读（window.__V.snapshot）", bool(snap.get("ready")),
                      f"asset={snap.get('asset')} tab={snap.get('tab')} data={snap.get('data')}")

                # window.__V API 面（160）：静态闸门只证明源码里有定义，这里验活页面真能调用
                jsapi = contract.get("js_api") or {}
                api_members = [k for k in (jsapi.get("members") or {}) if not k.startswith("_")]
                api_types = await ev("JSON.stringify(Object.fromEntries(%s.map(k => [k, typeof window.__V[k]])))"
                                     % json.dumps(api_members))
                api_types = json.loads(api_types) if isinstance(api_types, str) else (api_types or {})
                bad_api = {k: v for k, v in api_types.items() if v != "function"}
                check("__V 成员齐全且可调用（js_api 契约）", not bad_api,
                      f"{len(api_members)} 个成员，异常 {bad_api}")
                snap_fields = [k for k in (jsapi.get("snapshot_fields") or {}) if not k.startswith("_")]
                missing_fields = [k for k in snap_fields if k not in snap]
                check("快照字段齐全（js_api 契约）", not missing_fields,
                      f"{len(snap_fields)} 个字段，缺 {missing_fields[:8]}")
                gnames = [k for k in (jsapi.get("globals") or {}) if not k.startswith("_")]
                gvals = await ev("JSON.stringify(%s.map(k => [k, typeof window[k]]))" % json.dumps(gnames))
                gvals = dict(json.loads(gvals) if isinstance(gvals, str) else (gvals or []))
                bad_g = {k: v for k, v in gvals.items() if v == "undefined"}
                check("全局量存在（js_api 契约）", not bad_g, f"{gvals}")
                check("?pose= 深链选中对应姿态", snap.get("sel_pose") == pose,
                      f"期望 {pose}，实际 {snap.get('sel_pose')}")
                layers = snap.get("layers") or {}
                check("?off= 深链还原图层开关", layers.get("tHeat") is False and layers.get("tDef") is True,
                      f"tHeat={layers.get('tHeat')} tDef={layers.get('tDef')}")
                check("读数已加载（缺陷 json 到位）", (snap.get("pose_count") or 0) > 0,
                      f"pose_count={snap.get('pose_count')} gate={snap.get('gate_mm')}")

                # 读数表默认折叠（长表），先展开再读 innerText——折叠态 innerText 是空串，
                # 但 DOM 里的 textContent 一直可读（脚本两条路都通）。
                # 147 B3：id 从 contract.json dom_ids 段取（不再裸写）
                _di = contract.get("dom_ids", {})
                await ev("(function(){var p=document.getElementById('%s');if(p)p.open=true;})()"
                         % _di.get("edgePanel", "edgePanel"))
                await asyncio.sleep(0.4)
                edge_txt = await ev("(document.querySelector('[data-testid=\"vw-edge-table\"]')||{}).innerText || ''")
                edge_txt = edge_txt if isinstance(edge_txt, str) else ""
                check("超线边读数表有纯文本出口", len(edge_txt) > 40 and "mm" in edge_txt,
                      f"{len(edge_txt)} 字符：{edge_txt[:120]!r}")
                edge_raw = await ev("(document.querySelector('[data-testid=\"vw-edge-table\"]')||{}).textContent || ''")
                check("超线边读数表折叠态也读得到（textContent）", len(edge_raw or "") > 40,
                      f"{len(edge_raw or '')} 字符")
                n_rows = await ev("document.querySelectorAll('[data-testid=\"vw-edge-row\"]').length")
                check("超线边表行可寻址（vw-edge-row）", (n_rows or 0) > 0, f"{n_rows} 行")

                # 写回方向：程序化改姿态 → URL 的 pose 参数跟着变
                tgt = 0 if pose != 0 else (min(1, (snap.get("pose_count") or 1) - 1))
                await ev(f"window.__V.setPose({tgt})")
                await asyncio.sleep(0.6)
                after = json.loads(await ev("JSON.stringify(window.__V.snapshot())"))
                url_after = await ev("location.search")
                check("__V.setPose() 改姿态并写回 URL",
                      after.get("sel_pose") == tgt and f"pose={tgt}" in (url_after or ""),
                      f"sel_pose={after.get('sel_pose')} url={url_after}")

                # ── UV 页（139 五轮）：三问块是进页才渲染的生成式 DOM，静态清单只证明源码在，
                #    这里证明「页面上真找得到 + 岛分色图真取得到 + 点行真会换读数」。
                uv_url = f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=uv"
                cmd2 = await _cdp(ws, uv_url, "!!(window.__viewerReady && window.__V)", 45)

                async def ev2(expr):
                    r = await cmd2("Runtime.evaluate", expression=expr, returnByValue=True)
                    if r.get("exceptionDetails"):
                        return {"__error__": str(r["exceptionDetails"])[:300]}
                    return r.get("result", {}).get("value")

                dom_uv = json.loads(await ev2(
                    "JSON.stringify([...document.querySelectorAll('[data-testid]')]"
                    ".map(e=>e.getAttribute('data-testid')))") or "[]")
                need_uv = [t for t in ("vw-uv-verdict", "vw-uv-q-method", "vw-uv-q-quality",
                                       "vw-uv-q-cost", "vw-uv-table", "vw-uv-row") if t not in dom_uv]
                check("UV 页三问块与对照表出现在活 DOM 里", not need_uv,
                      f"UV 页 {len(dom_uv)} 个 testid，缺 {need_uv}")
                img = await ev2("(function(){var i=document.querySelector('[data-testid=\"vw-uv-map\"]');"
                                "return i?JSON.stringify([i.hidden,i.naturalWidth,i.currentSrc]):'';})()")
                hint = await ev2("!!(document.querySelector('.uv-map-missing') && "
                                 "!document.querySelector('.uv-map-missing').hidden)")
                if isinstance(img, str) and img:
                    hidden, w, src = json.loads(img)
                    if hidden or not w:
                        # PNG 不进库（2026-11-30 证据图瘦身）：换机器/新 clone 时图不在盘是合法态，
                        # 但页面必须把「怎么出图」摆出来，不许空挂。
                        check("岛分色图不在盘时给出生成命令（不空挂）", hint and w == 0 or hint,
                              f"hidden={hidden} naturalWidth={w}")
                    else:
                        check("岛分色图真的取得到（非碎图）", w > 64, f"{w}px src={src[-70:]}")
                else:
                    # 无图（零贴图件/旧读数没出图）时不许空挂：必须给「怎么出图」的处置文案
                    txt = await ev2("(document.querySelector('[data-testid=\"vw-uv-q-quality\"]')||{}).innerText || ''")
                    check("岛分色图缺失时页面给出处置文案", "--uvmap" in (txt or ""),
                          f"{(txt or '')[:90]!r}")
                rows = await ev2("document.querySelectorAll('[data-testid=\"vw-uv-row\"]').length")
                if (rows or 0) > 1:
                    await ev2("document.querySelectorAll('[data-testid=\"vw-uv-row\"]')[1].click()")
                    await asyncio.sleep(1.0)
                    on = await ev2("(document.querySelector('[data-testid=\"vw-uv-row\"].on')||{}).dataset"
                                   "?.i ?? null")
                    check("点 UV 表行切换三问块的选中读数", str(on) == "1", f"选中行 data-i={on}")
                else:
                    check("UV 表行数 ≥1（本资产只有一份读数，跳过点选）", (rows or 0) >= 1, f"{rows} 行")

                # ── 贴图页（210）：两问块进页才渲染的生成式 DOM，同 UV 页口径。
                #    证明「两问块 + 判词条 + 逐件表在活 DOM、点行真会换读数」。零贴图件（NO_IMAGE）
                #    也是合法态，不额外查图——本页无图要出，槽位明细是文字 chip。
                tex_url = f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=texture"
                cmdt = await _cdp(ws, tex_url, "!!(window.__viewerReady && window.__V)", 45)

                async def evt(expr):
                    r = await cmdt("Runtime.evaluate", expression=expr, returnByValue=True)
                    if r.get("exceptionDetails"):
                        return {"__error__": str(r["exceptionDetails"])[:300]}
                    return r.get("result", {}).get("value")

                dom_tex = json.loads(await evt(
                    "JSON.stringify([...document.querySelectorAll('[data-testid]')]"
                    ".map(e=>e.getAttribute('data-testid')))") or "[]")
                need_tex = [t for t in ("vw-tex-verdict", "vw-tex-q-slots",
                                        "vw-tex-q-cost", "vw-tex-table", "vw-tex-row") if t not in dom_tex]
                check("贴图页两问块与对照表出现在活 DOM 里", not need_tex,
                      f"贴图页 {len(dom_tex)} 个 testid，缺 {need_tex}")
                trows = await evt("document.querySelectorAll('[data-testid=\"vw-tex-row\"]').length")
                if (trows or 0) > 1:
                    await evt("document.querySelectorAll('[data-testid=\"vw-tex-row\"]')[1].click()")
                    await asyncio.sleep(1.0)
                    ton = await evt("(document.querySelector('[data-testid=\"vw-tex-row\"].on')||{}).dataset"
                                    "?.i ?? null")
                    check("点贴图表行切换两问块的选中读数", str(ton) == "1", f"选中行 data-i={ton}")
                else:
                    check("贴图表行数 ≥1（本资产只有一份读数，跳过点选）", (trows or 0) >= 1, f"{trows} 行")

                # ── 锐评台账页（194）：静态清单只证明源码在，这里证明「真取到数、列没错位、筛选真生效」。
                #    列错位是实测抓出来的：状态格写成 <td>${cell(x)}</td>（cell 自己带 td）→
                #    HTML 解析器就地拆行，整行列位左移一格，界面上「结论」列显示的是状态值。
                crit_url = f"http://127.0.0.1:{a.serve_port}/?tab=ledger&sec=crit"
                cmd3 = await _cdp(ws, crit_url, "!!(window.__viewerReady && window.__V)", 45)

                async def ev3(expr):
                    r = await cmd3("Runtime.evaluate", expression=expr, returnByValue=True)
                    if r.get("exceptionDetails"):
                        return {"__error__": str(r["exceptionDetails"])[:300]}
                    return r.get("result", {}).get("value")

                for _ in range(30):
                    if (await ev3("document.querySelectorAll('[data-testid=\"vw-crit-row\"]').length") or 0) > 0:
                        break
                    await asyncio.sleep(0.5)
                crows = await ev3("document.querySelectorAll('[data-testid=\"vw-crit-row\"]').length") or 0
                csnap = await ev3("JSON.stringify(window.__V.snapshot().crit)")
                csnap = json.loads(csnap) if isinstance(csnap, str) else {}
                check("锐评台账页真取到数（/api/critique → 活 DOM 行）",
                      crows > 0 and not csnap.get("error") and csnap.get("loaded"),
                      f"{crows} 行 · loaded={csnap.get('loaded')} sha={csnap.get('sha12')} error={csnap.get('error')}")
                # 196 加②：销账队列每行 11 格（发现/域/档位/状态/挂多久/计划/资产/结论/落地证伪/证据/销账）。
                # 列错位是实测抓出来的：状态格写成 <td>${cell(x)}</td>（cell 自己带 td）→
                # HTML 解析器就地拆行，整行列位左移一格，界面上「结论」列显示的是状态值。
                bad = await ev3("[...document.querySelectorAll('[data-testid=\"vw-crit-row\"]')]"
                                ".filter(r=>r.children.length!==11).length") or 0
                check("销账队列每行 11 格（列位不错位）", bad == 0 and crows > 0,
                      f"错位行 {bad} / {crows}")
                # 196 加①：销账队列行数 == 快照 shown（本地筛选与服务端口径一致，不漂移）。
                check("销账队列行数 == 快照 shown（排序源一致）",
                      crows == (csnap.get("shown") or 0) and csnap.get("view") == "queue",
                      f"DOM {crows} 行 vs 快照 shown={csnap.get('shown')} view={csnap.get('view')}")
                # 196 加③：销账按钮产出的可复制命令含 --set-status <id>（界面只读，命令给终端执行）。
                settle_cmd = await ev3("(document.querySelector('[data-testid=\"vw-crit-settle\"]')||{}).dataset.cmd||''")
                settle_id = await ev3("(document.querySelector('[data-testid=\"vw-crit-settle\"]')||{}).closest('[data-id]')?.dataset.id||''")
                check("销账命令含 --set-status <id>（可复制 CLI，界面不写台账）",
                      bool(settle_cmd) and ("--set-status " + settle_id) in settle_cmd,
                      f"cmd={settle_cmd!r} id={settle_id!r}")
                await ev3("var s=document.getElementById('critOpen');"
                          "s.checked=true;s.dispatchEvent(new Event('change'))")
                await asyncio.sleep(0.6)
                orows = await ev3("document.querySelectorAll('[data-testid=\"vw-crit-row\"]').length") or 0
                osnap = json.loads(await ev3("JSON.stringify(window.__V.snapshot().crit)") or "{}")
                check("「只看未结清」筛选真生效（行数=快照 open 数）",
                      orows == (osnap.get("open") or 0) and orows <= crows,
                      f"未结清 {orows} 行 vs 全量 {crows} 行，快照 open={osnap.get('open')}")

                report["snapshot"] = snap
                report["url"] = url
                report["edge_text_head"] = edge_txt[:800]
                return True

        asyncio.run(run())
        report["ok"] = all(c["ok"] for c in report["checks"])
    finally:
        edge.terminate()
        serve.terminate()
        import shutil
        shutil.rmtree(udd, ignore_errors=True)

    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"[contract_check] 报告 {a.json}")
    print("[contract_check] " + ("✅ 全通过" if report["ok"] else "❌ 有未通过项"))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
