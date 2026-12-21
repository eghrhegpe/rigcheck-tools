"""查看器「AI 操作契约」运行时验证（152）——静态闸门之外，验的是真浏览器里的真行为。

为什么要有这个：run.py 的 doctor/viewer_ai_contract 只证明「清单与源码对得上」，
证明不了「清单在页面里真的找得到」「?pose= 真的会选中姿态」「超线边表真的有文本」。
这三条只能拿真浏览器验——本机有 Edge，走 CDP（同 tools/viewer/home_shot.py 那条已跑通的路由，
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
import json
import os
import sys
from urllib.parse import quote

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
from core.cdp_harness import cdp_session, free_port, http_json, HERE   # 样板单源见 docs/221
from rigcheck_util import ensure_utf8_stdio, read_json  # noqa: E402
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from core import target_pick  # 默认查哪一件从 status.json 派生（docs/1017）
ensure_utf8_stdio()


TOPBAR_FIXTURE = r"""(() => {
  for (const id of ['gasset', 'outfitSel', 'genSel']) {
    const field = document.getElementById(id);
    field.append(new Option('长名字压力测试：永不枯萎的世界与终焉之花-春琉', 'fixture', true, true));
    field.closest('label').hidden = false;
  }
  const badge = document.getElementById('topVerdict');
  badge.textContent = '超标带限制';
  badge.hidden = false;
  document.getElementById('stepper').innerHTML = [5, 6].map(n =>
    '<span class="slane"><em>阶段</em>' + '<i>U11</i>'.repeat(n) + '</span>').join('');
})()"""

TOPBAR_LAYOUT = r"""(() => {
  const byId = id => document.getElementById(id);
  const header = byId('topbar'), box = header.getBoundingClientRect();
  const visible = e => !!e?.getClientRects().length;
  const refresh = byId('btnRailRefresh').getBoundingClientRect();
  const controls = [...header.querySelectorAll('select, button, .brand, .top-verdict, #stepper')]
    .filter(visible);
  return {
    width: innerWidth,
    required: ['gasset', 'topVerdict', 'btnCmd'].every(id => visible(byId(id)))
      && (visible(byId('btnTopActions')) || ['btnRailRefresh', 'btnDrawer'].every(id => visible(byId(id)))),
    overflow: controls.filter(e => {
      const r = e.getBoundingClientRect();
      return r.left < box.left || r.right > box.right + 0.5 || r.width < 24;
    }).map(e => e.id || e.className),
    workspaceY: byId('workspace').getBoundingClientRect().top,
    shellOverflow: header.scrollWidth > header.clientWidth,
    refreshBox: {left: refresh.left, right: refresh.right, width: refresh.width},
  };
})()"""

async def wait_topbar_layout(cdp, width):
    """Wait for both media-query state and DOM migration before measuring."""
    predicate = f"""(() => {{
      const compact = {width} <= 1180;
      return innerWidth === {width}
        && document.getElementById('topbar')?.classList.contains('is-compact') === compact
        && document.getElementById('dimPick')?.parentElement?.id === (compact ? 'topActions' : 'topbar');
    }})()"""
    if not await cdp.wait(predicate, 3):
        raise TimeoutError(f"{width}px 顶栏布局未就绪（尺寸、模式或控件宿主）")


TOPBAR_DISCLOSURE = r"""(() => {
  const toggle = document.getElementById('btnTopActions');
  if (!toggle) return { disclosure: false };
  const targets = ['outfitSel', 'genSel', 'btnRailRefresh', 'btnDrawer']
    .map(id => document.getElementById(id));
  const initiallyClosed = targets.every(e => !e.getClientRects().length);
  toggle.click();
  const opened = targets.every(e => e.getClientRects().length && e.getBoundingClientRect().right <= innerWidth)
    && toggle.getAttribute('aria-expanded') === 'true';
  targets[1].focus();
  targets[1].dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
  return { initiallyClosed, opened, closed: targets.every(e => !e.getClientRects().length),
           focus: document.activeElement === toggle, collapsed: toggle.getAttribute('aria-expanded') === 'false' };
})()"""


VARIANT_STAGE_FIXTURE = r"""(() => {
  const byId = id => document.getElementById(id);
  const pane = byId('pane-variant');
  pane.style.display = 'flex';
  pane.classList.add('v3d-open');
  byId('vViewStage').hidden = false;
  const host = byId('v3dHost');
  host.hidden = false;
  host.append(byId('viewport'));
})()"""

VARIANT_STAGE_LAYOUT = r"""(() => {
  const rect = id => document.getElementById(id).getBoundingClientRect();
  const host = rect('v3dHost'), canvas = rect('c');
  return {
    canvas: [canvas.width, canvas.height], hostWidth: host.width,
    canvasFullWidth: canvas.width >= host.width - 3 && canvas.width >= 200,
    diagnosticsBelow: rect('vPanel').top >= canvas.bottom - 0.5,
    toolsBelow: rect('vDock').top >= canvas.bottom - 0.5,
  };
})()"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default=None, help="资产目录名；省略时按 status.json 派生")
    ap.add_argument("--serve-port", type=int, default=0,
                    help="0=自动挑空闲端口；固定端口在 CI 连跑两步时会撞 TIME_WAIT")
    ap.add_argument("--cdp-port", type=int, default=9223)
    ap.add_argument("--pose", type=int, default=3, help="深链里指定的姿态下标")
    ap.add_argument("--json", default="", help="报告落点（JSON）")
    ap.add_argument("--fixture", action="store_true",
                    help="用 testdata/viewer_fixture 的合成 defect 读数跑**完整**契约。"
                         "给「新 clone / CI 里 reports/defect 是空的」用：真读数在盘时不加它也能跑。")
    ap.add_argument("--boot-only", action="store_true",
                    help="只验「页面能否启动」：无未捕获 JS 错、__viewerReady、__V 核心 API 可调用。"
                         "不读 defect/贴图读数——CI（无资产数据）与换机冒烟跑这一档")
    a = ap.parse_args()
    if not a.asset:
        a.asset = target_pick.pick("first_multi_outfit")

    if a.fixture:
        froot = os.path.join(HERE, "testdata", "viewer_fixture")
        if not os.path.isdir(froot):
            sys.exit(f"--fixture 缺夹具目录 {froot}（应为 testdata/viewer_fixture/defect/<资产>/*.json）")
        os.environ["RIGCHECK_FIXTURE_DATASOURCES"] = froot
        # 资产名跟夹具目录走：夹具是给哪件造的，就查哪件，不靠调用方记着传 --asset
        dirs = sorted(d for d in os.listdir(os.path.join(froot, "defect"))
                      if os.path.isdir(os.path.join(froot, "defect", d)))
        if not dirs:
            sys.exit(f"--fixture 夹具目录下没有 defect/<资产>/：{froot}")
        a.asset = dirs[0]
        print(f"[contract_check] 夹具模式：合成读数 {a.asset}（真实 reports/defect 为空也能跑完四页）")
        # 锐评台账页（/api/critique）读 reports/critique/ledger.json，而 reports/ 在 .gitignore 里
        # → CI 新 clone 一定没有它，第 10 步会红在「台账不可达」。
        # 夹具模式补一份种子台账（真件的裁剪副本，结构/引用完整），只补不覆盖。
        led = os.path.join(str(reports_root()), "critique", "ledger.json")
        seed = os.path.join(froot, "critique", "ledger.json")
        if os.path.isfile(seed) and not os.path.exists(led):
            os.makedirs(os.path.dirname(led), exist_ok=True)
            import shutil
            shutil.copyfile(seed, led)
            print(f"[contract_check] 夹具模式：补种子台账 → {os.path.relpath(led, HERE)}")

    contract = read_json(os.path.join(HERE, "defect_viewer", "contract.json"))
    # 启动冒烟：注入最早期的错误采集（addScriptToEvaluateOnNewDocument 在页面脚本前执行，
    # 否则 app.js 里模块级抛错只能表现为「等不到 __viewerReady」，归因全靠猜）
    BOOT_PROBE = ("window.__bootErrs=[];"
                  "addEventListener('error',e=>window.__bootErrs.push(String(e.message||e)));"
                  "addEventListener('unhandledrejection',e=>window.__bootErrs.push('reject: '+String(e.reason)));")
    static_ids = [k for k in contract["static"] if not k.startswith("_")]

    report = {"ok": False, "asset": a.asset, "checks": []}

    def check(name, ok, detail=""):
        report["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)[:600]})
        print(("  ✅ " if ok else "  × ") + name + ((" — " + str(detail)[:200]) if detail else ""))

    if not a.serve_port:
        # 端口在**调用方**定死：harness 里算的端口调用方拿不到，URL 会拼成 :0
        a.serve_port = free_port()

    async def run():
        # 旧脚本每页各起一个 _cdp；harness 一条会话多页导航即可（同一 ws、Page.enable 一次）。
        # 每页导航后都重新等就绪——Page.navigate 是整页重载，注入态会清掉。
        async with cdp_session(a.serve_port, a.cdp_port, prefix="contract") as cdp:
            if a.boot_only:
                vendor = os.path.join(HERE, "defect_viewer", "vendor", "three.module.js")
                if not os.path.isfile(vendor):
                    # three 是 vendored 依赖（.gitignore 排除，docs 口径 0.187.0）：新 clone /
                    # CI 未装依赖时启动必然失败，但那是**环境**不是页面。与「本机无 node」同口径 SKIP，
                    # 不判红也不判绿；装法与版本见 docs/756 §三。
                    print("[SKIP] defect_viewer/vendor/three.module.js 不在盘（依赖未安装，"
                          "非页面缺陷）：npm pack three@0.187.0 后拷 build/three.module.js + "
                          "build/three.core.js + examples/jsm/controls/OrbitControls.js 到 vendor/")
                    report["skipped"] = "vendor-missing"
                    return True
                await cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=BOOT_PROBE)
                await cdp.go(f"http://127.0.0.1:{a.serve_port}/")
                ready = await cdp.wait("!!(window.__viewerReady && window.__V)", 45, 0.5)
                await asyncio.sleep(0.8)
                errs = await cdp.ev("JSON.stringify(window.__bootErrs||[])",
                                    await_promise=False, on_error="dict")
                errs = json.loads(errs) if isinstance(errs, str) else (errs or [])
                check("页面启动无未捕获 JS 错误", not errs, f"{errs[:3]}")
                check("__viewerReady 就绪", ready,
                      "app.js 模块级抛错/资源 404 都会卡在这里（先看上一条）")
                api_members = [k for k in ((contract.get("js_api") or {}).get("members") or {})
                               if not k.startswith("_")]
                types = await cdp.ev(
                    "JSON.stringify(Object.fromEntries(%s.map(k => [k, typeof window.__V?.[k]])))"
                    % json.dumps(api_members), await_promise=False, on_error="dict")
                types = json.loads(types) if isinstance(types, str) else (types or {})
                bad = {k: v for k, v in types.items() if v != "function"}
                check("__V 核心 API 可调用", not bad, f"{len(api_members)} 个成员，异常 {bad}")
                body = await cdp.ev("(document.body.innerText||'').length",
                                    await_promise=False, on_error="dict")
                check("页面有可见文本（不是空白壳）", (body or 0) > 0, f"innerText={body}")
                if ready:
                    # 布局压力夹具必须在同一次求值里与测量一起注入：启动 1.2s 后的 status 轮询
                    # 会合法重渲染 stepper/选款/判决，若先注入再等 resize，夹具会被后台刷新覆盖，
                    # 导致 1181px 溢出和 390px 展开失败随机器快慢随机出现（同一份页面时绿时红）。
                    fixture_layout = f"(() => {{ {TOPBAR_FIXTURE}; return {TOPBAR_LAYOUT}; }})()"
                    fixture_disclosure = f"(() => {{ {TOPBAR_FIXTURE}; return {TOPBAR_DISCLOSURE}; }})()"
                    for width in (320, 390, 920, 1180, 1181, 1280, 1440, 1451):
                        await cdp.cmd("Emulation.setDeviceMetricsOverride", width=width, height=844,
                                      deviceScaleFactor=1, mobile=False)
                        await wait_topbar_layout(cdp, width)
                        layout = await cdp.ev(fixture_layout, on_error="raise")
                        check(f"{width}px 顶栏无溢出且保留资产、判决、搜索和操作",
                              not layout["overflow"] and not layout["shellOverflow"]
                              and layout["required"] and layout["workspaceY"] == 60
                              and (width <= 1180 or layout["refreshBox"]["width"] >= 34),
                              layout)
                    await cdp.cmd("Emulation.setDeviceMetricsOverride", width=390, height=844,
                                  deviceScaleFactor=1, mobile=False)
                    await wait_topbar_layout(cdp, 390)
                    behavior = await cdp.ev(fixture_disclosure, on_error="raise")
                    check("窄屏操作展开后原控件可达，Escape 关闭并交还焦点",
                          all(behavior.values()), behavior)
                    await cdp.ev(VARIANT_STAGE_FIXTURE, on_error="raise")
                    for width in (320, 390):
                        await cdp.cmd("Emulation.setDeviceMetricsOverride", width=width, height=844,
                                      deviceScaleFactor=1, mobile=False)
                        await cdp.wait(f"innerWidth === {width}", 3)
                        stage = await cdp.ev(VARIANT_STAGE_LAYOUT, on_error="raise")
                        check(f"{width}px 白模画布铺满舞台，诊断与工具不遮挡",
                              stage["canvasFullWidth"] and stage["canvas"][1] >= 240
                              and stage["diagnosticsBelow"] and stage["toolsBelow"], stage)
                report["url"] = f"http://127.0.0.1:{a.serve_port}/"
                return True
            # 挑一份有姿态的 defect 读数（没有读数就没什么可验的）。
            # 必须在会话内取——临时 serve 是 cdp_session 起的，进会话前端口还没起。
            # 首屏要扫全部读数元数据（冷缓存 + 机器慢时 3s 默认超时不够）；这里等结果，不设短超时。
            metas = http_json(f"http://127.0.0.1:{a.serve_port}/api/datasources", timeout=60)
            cand = [m for m in metas if m.get("poses") and not m.get("error")]
            if not cand:
                sys.exit("没有可用的 defect 读数（/api/datasources 无 poses>0 的项）")
            data = cand[0]["file"]
            pose = min(a.pose, max(0, cand[0]["poses"] - 1))

            url = (f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=defect"
                   f"&data={quote(data)}&pose={pose}&off=tWire")
            print(f"[contract_check] 深链 {url}")
            # 旧口径：awaitPromise 不设（False），异常返回 {"__error__"} 而非抛
            async def ev(expr):
                return await cdp.ev(expr, await_promise=False, on_error="dict")

            await cdp.go(url)
            if not await cdp.wait("!!(window.__viewerReady && window.__V)", 45, 0.5):
                raise TimeoutError("等待就绪超时：defect 页")
            await asyncio.sleep(1.5)   # 让读数渲染完（缺陷 json 可能数 MB）

            dom_ids = await ev("JSON.stringify([...document.querySelectorAll('[data-testid]')]"
                               ".map(e=>e.getAttribute('data-testid')))")
            dom_ids = json.loads(dom_ids) if isinstance(dom_ids, str) else (dom_ids or [])
            # UV 页三问块是「进 uv tab 才渲染」的生成式 DOM，本页（defect）查不到——
            # 不算缺失，但也不放过：下面专门导航到 tab=uv 逐个查活 DOM。
            deferred = {"vw-uv-q-method", "vw-uv-q-quality", "vw-uv-q-cost",
                        "vw-tex-q-slots", "vw-tex-q-cost",
                        # 12-04：UV 五 tab 由 page_tabs.js 按 UV_TAB_SPECS 生成，进 UV 页才在活 DOM 里
                        "vw-uv-tab-read", "vw-uv-tab-bridge", "vw-uv-tab-area",
                        "vw-uv-tab-locate", "vw-uv-tab-texture"}
            if a.fixture:
                # 条件渲染的三项：warn 条只在「读数不精确匹配」时挂出来，refimg 两个 tab 要有
                # 参考图在盘。夹具走的是 happy path，伪造告警去点亮它们反而违背夹具的意义。
                deferred |= {"vw-defect-warn", "vw-refimg-tab-new", "vw-refimg-tab-refs"}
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
            check("?off= 深链还原图层开关", layers.get("tWire") is False and layers.get("tDef") is True,
                  f"tWire={layers.get('tWire')} tDef={layers.get('tDef')}")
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

            # P1：finding → 顶点高亮。用合成 finding 打 0/1 两个合法索引，验「点云建出来 +
            # 追溯块有数 + 再点取消」；不依赖任何资产真的带 where（存量读数还没有这字段）。
            hl = json.loads(await ev("JSON.stringify(window.__V.highlight("
                                     "{code:'WEIGHT_SUM',msg:'合成判词',where:{verts:[0,1],count:2}}))"))
            check("__V.highlight() 建点云并出追溯块",
                  (hl.get("points") or 0) == 2 and not hl.get("hidden")
                  and "处异常顶点" in (hl.get("text") or ""),
                  f"points={hl.get('points')} text={hl.get('text','')[:80]!r}")
            hl2 = json.loads(await ev("JSON.stringify(window.__V.highlight("
                                      "{code:'WEIGHT_SUM',msg:'合成判词',where:{verts:[0,1],count:2}}))"))
            check("再点一次取消高亮", hl2.get("hidden") is True and (hl2.get("points") or 0) == 0,
                  f"hidden={hl2.get('hidden')} points={hl2.get('points')}")

            # P1 形变工作台布局：工具轨是真分栏（宽度计入视口、不压画布），
            # hlTrace / poseBar 在画布下方审查条里；展开工具轨时画布让出等量宽度。
            await cdp.emulate(1024, 720)
            await asyncio.sleep(0.25)
            await ev("document.querySelector('[data-testid=\"vw-defect-tab-3d\"]').click()")
            await asyncio.sleep(0.6)
            layout = json.loads(await ev("JSON.stringify((function(){"
                "var r=function(e){if(!e)return null;var b=e.getBoundingClientRect();"
                "return {x:Math.round(b.left),y:Math.round(b.top),w:Math.round(b.width),h:Math.round(b.height),"
                "right:Math.round(b.right),bottom:Math.round(b.bottom)};};"
                "var dock=document.getElementById('dDock'),c=document.getElementById('c');"
                "var dr=r(dock),cr=r(c);"
                "var ov=!!(dr&&cr&&dr.x<cr.right&&dr.right>cr.x&&dr.y<cr.bottom&&dr.bottom>cr.y);"
                "return {dockPos:dock?getComputedStyle(dock).position:null,dock:dr,canvas:cr,overlap:ov,"
                "  narrow:innerWidth <= 860,"
                "  toggle:!!document.getElementById('dRailToggle'),"
                "  classes:document.getElementById('dViewStage').classList.contains('workbench')"
                "    &&document.getElementById('panel').classList.contains('workbench-side')"
                "    &&document.getElementById('dStageCol').classList.contains('workbench-main')"
                "    &&document.getElementById('viewport').classList.contains('workbench-stage')"
                "    &&document.getElementById('dReviewStrip').classList.contains('workbench-review')"
                "    &&dock.classList.contains('workbench-rail'),"
                "  rightOfCanvas:!!(dr&&cr&&dr.x>=cr.right-1),"
                "  traceInStrip:!!document.querySelector('#dReviewStrip #hlTrace'),"
                "  poseInStrip:!!document.querySelector('#dReviewStrip #poseBar'),"
                "  traceInViewport:!!document.querySelector('#viewport #hlTrace')};"
                "})())"))
            check("形变工具轨是真分栏（不绝对定位、不与画布重叠、默认 40px）",
                  bool(layout.get("toggle")) and layout.get("dockPos") != "absolute"
                  and layout.get("overlap") is False
                  and (layout.get("dock") or {}).get("w", 0) <= 64,
                  f"dockPos={layout.get('dockPos')} dockW={(layout.get('dock') or {}).get('w')} "
                  f"overlap={layout.get('overlap')}")
            check("形变页使用公共 workbench 原语，工具轨位于画布右侧",
                  layout.get("classes") is True and layout.get("rightOfCanvas") is True,
                  f"classes={layout.get('classes')} rightOfCanvas={layout.get('rightOfCanvas')}")
            check("审查条承载 hlTrace/poseBar（画布不再被浮层盖住）",
                  layout.get("traceInStrip") and layout.get("poseInStrip")
                  and not layout.get("traceInViewport"),
                  f"traceInStrip={layout.get('traceInStrip')} poseInStrip={layout.get('poseInStrip')} "
                  f"traceInViewport={layout.get('traceInViewport')}")
            w0 = (layout.get("canvas") or {}).get("w") or 0
            d0 = (layout.get("dock") or {}).get("w") or 0
            opened = json.loads(await ev("JSON.stringify((function(){"
                "var t=document.getElementById('dRailToggle');if(!t)return {missing:true};t.click();"
                "var dEl=document.getElementById('dDock');"
                "var d=document.getElementById('dDock').getBoundingClientRect();"
                "var c=document.getElementById('c').getBoundingClientRect();"
                "return {dockW:Math.round(d.width),canvasW:Math.round(c.width),exp:t.getAttribute('aria-expanded'),"
                "  dockPos:getComputedStyle(dEl).position};"
                "})())"))
            check("展开工具轨为 250px：宽屏真分栏让宽，窄屏抽屉不挤画布",
                  opened.get("exp") == "true" and opened.get("dockW", 0) >= 200
                  and ((layout.get("narrow") and opened.get("dockPos") == "absolute"
                        and opened.get("canvasW", 0) >= w0 - 4)
                       or (not layout.get("narrow") and (w0 - opened.get("canvasW", 0)) >= 150)),
                  f"dock {d0}→{opened.get('dockW')} canvas {w0}→{opened.get('canvasW')} "
                  f"pos={opened.get('dockPos')} narrow={layout.get('narrow')}")
            await asyncio.sleep(0.25)
            backing = json.loads(await ev("JSON.stringify((function(){"
                "var c=document.getElementById('c');"
                "var r=c.getBoundingClientRect(),dpr=Math.min(devicePixelRatio,2);"
                "return {cssW:Math.round(r.width),cssH:Math.round(r.height),"
                "  bufW:c.width,bufH:c.height,expectW:Math.max(120,Math.round(r.width*dpr)),"
                "  expectH:Math.max(120,Math.round(r.height*dpr))};"
                "})())"))
            check("工具轨开合后 WebGL 缓冲随实际剩余矩形重算",
                  abs(backing.get("bufW", 0) - backing.get("expectW", -9)) <= 2
                  and abs(backing.get("bufH", 0) - backing.get("expectH", -9)) <= 2,
                  f"buffer {backing.get('bufW')}×{backing.get('bufH')} "
                  f"expect {backing.get('expectW')}×{backing.get('expectH')}")
            closed = json.loads(await ev("JSON.stringify((function(){"
                "var t=document.getElementById('dRailToggle');if(!t)return {missing:true};t.click();"
                "var d=document.getElementById('dDock').getBoundingClientRect();"
                "var c=document.getElementById('c').getBoundingClientRect();"
                "return {dockW:Math.round(d.width),canvasW:Math.round(c.width),exp:t.getAttribute('aria-expanded')};"
                "})())"))
            check("收起工具轨恢复 40px 与画布宽度",
                  closed.get("exp") == "false" and closed.get("dockW", 99) <= 64
                  and abs(closed.get("canvasW", 0) - w0) <= 4,
                  f"dock {opened.get('dockW')}→{closed.get('dockW')} "
                  f"canvas {opened.get('canvasW')}→{closed.get('canvasW')}")
            await cdp.emulate(760, 720)
            await asyncio.sleep(0.3)
            narrow_closed = json.loads(await ev("JSON.stringify((function(){"
                "var d=document.getElementById('dDock').getBoundingClientRect();"
                "var c=document.getElementById('c').getBoundingClientRect();"
                "return {dockW:Math.round(d.width),canvasW:Math.round(c.width)};"
                "})())"))
            await ev("document.getElementById('dRailToggle').click()")
            await asyncio.sleep(0.25)
            narrow_open = json.loads(await ev("JSON.stringify((function(){"
                "var dEl=document.getElementById('dDock'),d=dEl.getBoundingClientRect();"
                "var c=document.getElementById('c').getBoundingClientRect();"
                "return {dockW:Math.round(d.width),canvasW:Math.round(c.width),"
                "  pos:getComputedStyle(dEl).position};"
                "})())"))
            check("760px 展开工具轨转右侧抽屉，画布不被挤窄",
                  narrow_closed.get("dockW", 99) <= 64
                  and narrow_open.get("dockW", 0) >= 200
                  and narrow_open.get("pos") == "absolute"
                  and narrow_open.get("canvasW", 0) >= narrow_closed.get("canvasW", 0) - 4,
                  f"dock {narrow_closed.get('dockW')}→{narrow_open.get('dockW')} "
                  f"canvas {narrow_closed.get('canvasW')}→{narrow_open.get('canvasW')} "
                  f"pos={narrow_open.get('pos')}")
            await ev("document.getElementById('dRailToggle').click()")
            await cdp.emulate(1024, 720)
            await asyncio.sleep(0.25)

            # P2：三个页面共用一个 workbench 原语；变体页复用 40/250px 真分栏工具轨。
            await ev("""(function(){
              var host=document.getElementById('v3dHost'), dock=document.getElementById('vDock');
              var vp=document.getElementById('viewport'), pane=document.getElementById('pane-variant');
              pane.style.display='flex'; pane.classList.add('v3d-open');
              document.getElementById('vViewStage').hidden=false; host.hidden=false;
              host.insertBefore(vp, dock); window.dispatchEvent(new Event('resize'));
            })()""")
            await asyncio.sleep(0.35)
            variant_workbench = json.loads(await ev("JSON.stringify((function(){"
                "var host=document.getElementById('v3dHost'),dock=document.getElementById('vDock');"
                "var c=document.getElementById('c'),dr=dock.getBoundingClientRect(),cr=c.getBoundingClientRect();"
                "var visible=e=>!!(e&&e.getClientRects().length);"
                "return {classes:{host:host.classList.contains('workbench'),"
                "  side:document.getElementById('vPanel').classList.contains('workbench-side'),"
                "  stage:document.getElementById('viewport').classList.contains('workbench-stage'),"
                "  rail:dock.classList.contains('workbench-rail')},"
                "  dockPos:getComputedStyle(dock).position,dockW:Math.round(dr.width),"
                "  canvasW:Math.round(cr.width),overlap:dr.left<cr.right&&dr.right>cr.left,"
                "  toggle:!!document.querySelector('[data-testid=\"vw-variant-rail-toggle\"]'),"
                "  icons:[...dock.querySelectorAll('.workbench-rail-icon')].filter(visible).length};"
                "})())"))
            check("变体页复用 workbench 原语与 40px 右侧工具轨",
                  all(variant_workbench.get("classes", {}).values())
                  and variant_workbench.get("dockPos") != "absolute"
                  and variant_workbench.get("dockW", 99) <= 64
                  and variant_workbench.get("overlap") is False
                  and variant_workbench.get("toggle") is True
                  and variant_workbench.get("icons", 0) >= 4, variant_workbench)
            vw0 = variant_workbench.get("canvasW") or 0
            variant_open = json.loads(await ev("JSON.stringify((function(){"
                "var t=document.querySelector('[data-testid=\"vw-variant-rail-toggle\"]');"
                "var body=document.getElementById('vRailBody');"
                "if(!t)return {missing:true};t.click();"
                "var d=document.getElementById('vDock').getBoundingClientRect();"
                "var c=document.getElementById('c').getBoundingClientRect();"
                "return {dockW:Math.round(d.width),canvasW:Math.round(c.width),"
                "  exp:t.getAttribute('aria-expanded'),inert:body?body.inert:null};"
                "})())"))
            check("变体工具轨展开为 250px 真分栏并同步 ARIA",
                  variant_open.get("exp") == "true" and variant_open.get("dockW", 0) >= 200
                  and variant_open.get("inert") is False and (vw0 - variant_open.get("canvasW", 0)) >= 150,
                  f"canvas {vw0}→{variant_open.get('canvasW')} {variant_open}")
            await ev("document.querySelector('[data-testid=\"vw-variant-rail-toggle\"]').click()")
            await cdp.emulate(760, 720)
            await asyncio.sleep(0.25)
            variant_narrow0 = json.loads(await ev("JSON.stringify((function(){"
                "var d=document.getElementById('vDock').getBoundingClientRect();"
                "var c=document.getElementById('c').getBoundingClientRect();"
                "return {dockW:Math.round(d.width),canvasW:Math.round(c.width)};"
                "})())"))
            await ev("document.querySelector('[data-testid=\"vw-variant-rail-toggle\"]').click()")
            await asyncio.sleep(0.2)
            variant_narrow = json.loads(await ev("JSON.stringify((function(){"
                "var dEl=document.getElementById('vDock'),d=dEl.getBoundingClientRect();"
                "var c=document.getElementById('c').getBoundingClientRect();"
                "return {dockW:Math.round(d.width),canvasW:Math.round(c.width),"
                "  pos:getComputedStyle(dEl).position};"
                "})())"))
            check("760px 变体工具轨同样转抽屉，不挤窄画布",
                  variant_narrow.get("dockW", 0) >= 200
                  and variant_narrow.get("pos") == "absolute"
                  and variant_narrow.get("canvasW", 0) >= variant_narrow0.get("canvasW", 0) - 4,
                  f"canvas {variant_narrow0.get('canvasW')}→{variant_narrow.get('canvasW')} "
                  f"pos={variant_narrow.get('pos')}")
            await ev("document.querySelector('[data-testid=\"vw-variant-rail-toggle\"]').click()")
            await ev("""(function(){
              var host=document.getElementById('v3dHost'), pane=document.getElementById('pane-variant');
              host.hidden=true; pane.style.display='none'; pane.classList.remove('v3d-open');
              document.getElementById('vViewStage').hidden=true;
              document.getElementById('dStageCol').prepend(document.getElementById('viewport'));
              window.dispatchEvent(new Event('resize'));
            })()""")
            await cdp.emulate(1024, 720)
            await asyncio.sleep(0.25)

            # UV 3D 不硬塞左右栏：使用同一 workbench 的 stack 变体，把工具条固定在画布下方。
            await ev("""(function(){
              var host=document.getElementById('uv3dHost'),bar=host.querySelector('.uv3d-bar');
              document.getElementById('pane-uv').style.display='block'; host.hidden=false;
              host.insertBefore(document.getElementById('viewport'),bar);
              window.dispatchEvent(new Event('resize'));
            })()""")
            await asyncio.sleep(0.35)
            uv_workbench = json.loads(await ev("JSON.stringify((function(){"
                "var host=document.getElementById('uv3dHost'),bar=host.querySelector('.uv3d-bar');"
                "var vp=document.getElementById('viewport'),hr=host.getBoundingClientRect(),"
                "  vr=vp.getBoundingClientRect(),br=bar.getBoundingClientRect();"
                "var visible=e=>!!(e&&e.getClientRects().length);"
                "return {classes:{host:host.classList.contains('workbench'),"
                "  stack:host.classList.contains('workbench--stack'),"
                "  stage:vp.classList.contains('workbench-stage'),"
                "  review:bar.classList.contains('workbench-review')},"
                "  stage:[Math.round(vr.width),Math.round(vr.height)],"
                "  review:[Math.round(br.width),Math.round(br.height)],"
                "  below:vr.bottom<=br.top+0.5,inside:br.bottom<=hr.bottom+1,"
                "  controls:[...bar.querySelectorAll('button,input,label')].filter(visible).length};"
                "})())"))
            check("UV 3D 复用 workbench 堆叠原语，控制条位于画布下方",
                  all(uv_workbench.get("classes", {}).values())
                  and uv_workbench.get("below") is True and uv_workbench.get("inside") is True
                  and abs(uv_workbench.get("stage", [0])[0] - uv_workbench.get("review", [0])[0]) <= 2
                  and uv_workbench.get("controls", 0) >= 4, uv_workbench)
            await ev("""(function(){
              var host=document.getElementById('uv3dHost'); host.hidden=true;
              document.getElementById('pane-uv').style.display='none';
              document.getElementById('dStageCol').prepend(document.getElementById('viewport'));
              window.dispatchEvent(new Event('resize'));
            })()""")
            await asyncio.sleep(0.2)

            # ── UV 页（139 五轮）：三问块是进页才渲染的生成式 DOM，静态清单只证明源码在，
            #    这里证明「页面上真找得到 + 岛分色图真取得到 + 点行真会换读数」。
            uv_url = f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=uv"
            await cdp.go(uv_url)
            if not await cdp.wait("!!(window.__viewerReady && window.__V)", 45, 0.5):
                raise TimeoutError("等待就绪超时：UV 页")
            # 就绪 ≠ 渲染完：三问块要等 /api/uv 回来再进 DOM。原实现查得太早，
            # 真机慢盘/CI 上会读到空态（12-05 实测：同一页面手工等 3s 就全在）。
            for _ in range(80):
                if await ev("!!document.querySelector('[data-testid=\"vw-uv-table\"]')"):
                    break
                await asyncio.sleep(0.25)

            dom_uv = json.loads(await ev(
                "JSON.stringify([...document.querySelectorAll('[data-testid]')]"
                ".map(e=>e.getAttribute('data-testid')))") or "[]")
            need_uv = [t for t in ("vw-uv-verdict", "vw-uv-q-method", "vw-uv-q-quality",
                                   "vw-uv-q-cost", "vw-uv-table", "vw-uv-row",
                                   # 12-04 五 tab：五个 tab 按钮与五个 tabpanel 都在活 DOM 里
                                   "vw-uv-tab-read", "vw-uv-tab-bridge", "vw-uv-tab-area",
                                   "vw-uv-tab-locate", "vw-uv-tab-texture",
                                   "vw-uv-view-read", "vw-uv-view-bridge", "vw-uv-view-area",
                                   "vw-uv-view-locate", "vw-uv-view-texture")
                       if t not in dom_uv]
            check("UV 页三问/对照表/五 tab 与 tabpanel 出现在活 DOM 里", not need_uv,
                  f"UV 页 {len(dom_uv)} 个 testid，缺 {need_uv}")
            # 图/兜底条都是异步落地：img.onerror 可能晚于本检查一拍，不能读一次就判红。
            img = hint = None
            for _ in range(25):
                img = await ev("(function(){var i=document.querySelector('[data-testid=\"vw-uv-map\"]');"
                               "return i?JSON.stringify([i.hidden,i.naturalWidth,i.currentSrc]):'';})()")
                hint = await ev("!!(document.querySelector('.uv-map-missing') && "
                                "!document.querySelector('.uv-map-missing').hidden)")
                if hint:
                    break
                if isinstance(img, str) and img:
                    _hidden, _w, _src = json.loads(img)
                    if not _hidden and _w > 64:
                        break
                await asyncio.sleep(0.2)
            hint_txt = await ev("(document.querySelector('.uv-map-missing')||{}).innerText || ''")
            hint_txt = hint_txt if isinstance(hint_txt, str) else ""
            if isinstance(img, str) and img:
                hidden, w, src = json.loads(img)
                if hidden or not w:
                    # PNG 不进库（2026-11-30 证据图瘦身）：换机器/新 clone 时图不在盘是合法态，
                    # 但页面必须把「怎么出图」摆出来，不许空挂。
                    check("岛分色图不在盘时给出生成命令（不空挂）", bool(hint) and "--uvmap" in hint_txt,
                          f"hidden={hidden} naturalWidth={w} hint={hint!r} text={hint_txt[:90]!r}")
                else:
                    check("岛分色图真的取得到（非碎图）", w > 64, f"{w}px src={src[-70:]}")
            else:
                # 无图（零贴图件/旧读数没出图）时不许空挂：必须给「怎么出图」的处置文案
                txt = await ev("(document.querySelector('[data-testid=\"vw-uv-q-quality\"]')||{}).innerText || ''")
                check("岛分色图缺失时页面给出处置文案", "--uvmap" in (txt or ""),
                      f"{(txt or '')[:90]!r}")
            rows = await ev("document.querySelectorAll('[data-testid=\"vw-uv-row\"]').length")
            if (rows or 0) > 1:
                # 行是排序后的视图（生成源/贴图后重排），DOM 第 2 行的 data-i 不一定是 1。
                # 按「当前未选中的第一行」点，并回传它自己的 data-i；否则测试把正确选中判成红。
                target = await ev("(function(){var rows=[...document.querySelectorAll('[data-testid=\"vw-uv-row\"]')];"
                                  "var cur=document.querySelector('[data-testid=\"vw-uv-row\"].on');"
                                  "var c=cur?cur.dataset.i:'';var t=rows.find(r=>r.dataset.i!==c);"
                                  "if(!t)return '';t.click();return t.dataset.i;})()")
                # 点行是「重渲染整页」，不是就地改 class——固定 sleep 跟渲染赛跑（12-05 实测
                # 1.0s 不够，读到旧选中行）。改成轮询到预期选中出现为止。
                on = None
                for _ in range(40):
                    on = await ev("(document.querySelector('[data-testid=\"vw-uv-row\"].on')||{}).dataset"
                                  "?.i ?? null")
                    if str(on) == str(target):
                        break
                    await asyncio.sleep(0.25)
                check("点 UV 表行切换三问块的选中读数", str(on) == str(target) and target != "",
                      f"期望 data-i={target}，选中行 data-i={on}")
            else:
                check("UV 表行数 ≥1（本资产只有一份读数，跳过点选）", (rows or 0) >= 1, f"{rows} 行")

            # 几何缺失是合法态（夹具/换机器常没有同名 GLB），但 3D 报错时 2D pane 不能永远
            # 停在「几何读取中…」——两栏各自说自己的状态，不能一栏报错、另一栏假加载。
            n3 = await ev("(document.getElementById('uv3dNote')||{}).textContent || ''")
            if isinstance(n3, str) and any(w in n3 for w in ("找不到", "不可达", "失败", "error")):
                n2 = await ev("(document.getElementById('uv2dPairNote')||{}).textContent || ''")
                for _ in range(20):
                    if isinstance(n2, str) and n2 and "几何读取中" not in n2:
                        break
                    await asyncio.sleep(0.25)
                    n2 = await ev("(document.getElementById('uv2dPairNote')||{}).textContent || ''")
                check("几何缺失时 2D pane 不再空转", isinstance(n2, str) and bool(n2)
                      and "几何读取中" not in n2, f"3D={n3[:60]!r} 2D={n2[:80]!r}")

            # 2026-12-06 切读数竞态：慢 A 晚到不能覆盖快 B 的 D/页面。
            # 顶层 fetch 在页面里替换成可控延迟；只验 switchData 的代次提交，不依赖后端。
            await ev("""(function(){
              window.__raceBase = window.fetch.bind(window);
              window.__raceResp = (obj) => new Response(JSON.stringify(obj),
                {status:200, headers:{'Content-Type':'application/json'}});
              window.fetch = (url, opts) => {
                const s = String(url);
                if (s.includes('/fake/slow')) return new Promise(res =>
                  setTimeout(() => res(window.__raceResp({n_verts:111, gate_mm:1.11, poses:[]})), 800));
                if (s.includes('/fake/fast')) return Promise.resolve(
                  window.__raceResp({n_verts:222, gate_mm:2.22, poses:[]}));
                return window.__raceBase(url, opts);
              };
              window.__V.switchData('/fake/slow', {tab:'defect'});
              setTimeout(() => window.__V.switchData('/fake/fast', {tab:'defect'}), 50);
            })()""")
            await asyncio.sleep(1.5)
            race = json.loads(await ev("JSON.stringify(window.__V.counts())") or "{}")
            state = json.loads(await ev("JSON.stringify(window.__V.snapshot())") or "{}")
            check("慢 A 晚到不覆盖快 B（switchData 代次）",
                  race.get("data") == "/fake/fast" and race.get("verts") == 222
                  and state.get("data") == "/fake/fast",
                  f"data={race.get('data')} verts={race.get('verts')} snap={state.get('data')}")

            # ── 贴图页（210）：两问块进页才渲染的生成式 DOM，同 UV 页口径。
            #    证明「两问块 + 判词条 + 逐件表在活 DOM、点行真会换读数」。零贴图件（NO_IMAGE）
            #    也是合法态，不额外查图——本页无图要出，槽位明细是文字 chip。
            #    被检资产没有 `reports/texture/<资产>/*.json` 时面板本就不渲染（212 只登记了小春），
            #    默认 --asset 丛雨 因此恒吃两条假红 → 先换一件有读数的，全树都没有才跳。
            tex_root = os.path.join(str(reports_root()), "texture")
            # R38-F70：原外层 listdir 不分目录/文件就当候选，内层 os.listdir(tex_root, d) 遇
            # reports/texture/ 下的**松散文件**（非目录）抛 NotADirectoryError → 整段贴图页检查崩、
            # 跑不到。先 isdir 过滤掉非目录项。
            tex_assets = sorted(d for d in (os.listdir(tex_root) if os.path.isdir(tex_root) else [])
                                if os.path.isdir(os.path.join(tex_root, d))
                                and any(f.endswith(".json") for f in
                                        os.listdir(os.path.join(tex_root, d))))
            tex_asset = a.asset if a.asset in tex_assets else (tex_assets[0] if tex_assets else None)
            if not tex_asset:
                check("贴图页两问块与对照表出现在活 DOM 里", True,
                      "SKIP：全树无 reports/texture/*.json 读数，面板无数据可渲染")
            else:
                if tex_asset != a.asset:
                    print(f"[contract_check] 贴图页改用有读数的资产：{tex_asset}（被检件 {a.asset} 无贴图读数）")
                tex_url = f"http://127.0.0.1:{a.serve_port}/?asset={quote(tex_asset)}&tab=texture"
                await cdp.go(tex_url)
                if not await cdp.wait("!!(window.__viewerReady && window.__V)", 45, 0.5):
                    raise TimeoutError("等待就绪超时：贴图页")
                for _ in range(60):
                    if await ev("!!document.querySelector('[data-testid=\"vw-tex-table\"]')"):
                        break
                    await asyncio.sleep(0.25)

                dom_tex = json.loads(await ev(
                    "JSON.stringify([...document.querySelectorAll('[data-testid]')]"
                    ".map(e=>e.getAttribute('data-testid')))") or "[]")
                need_tex = [t for t in ("vw-tex-verdict", "vw-tex-q-slots",
                                        "vw-tex-q-cost", "vw-tex-table", "vw-tex-row") if t not in dom_tex]
                check("贴图页两问块与对照表出现在活 DOM 里", not need_tex,
                      f"贴图页 {len(dom_tex)} 个 testid，缺 {need_tex}（件={tex_asset}）")
                trows = await ev("document.querySelectorAll('[data-testid=\"vw-tex-row\"]').length")
                if (trows or 0) > 1:
                    await ev("document.querySelectorAll('[data-testid=\"vw-tex-row\"]')[1].click()")
                    ton = None
                    for _ in range(40):
                        ton = await ev("(document.querySelector('[data-testid=\"vw-tex-row\"].on')||{}).dataset"
                                       "?.i ?? null")
                        if str(ton) == "1":
                            break
                        await asyncio.sleep(0.25)
                    check("点贴图表行切换两问块的选中读数", str(ton) == "1", f"选中行 data-i={ton}")
                else:
                    check("贴图表行数 ≥1（本资产只有一份读数，跳过点选）", (trows or 0) >= 1,
                          f"{trows} 行（件={tex_asset}）")

            # ── 锐评台账页（194）：静态清单只证明源码在，这里证明「真取到数、列没错位、筛选真生效」。
            #    列错位是实测抓出来的：状态格写成 <td>${cell(x)}</td>（cell 自己带 td）→
            #    HTML 解析器就地拆行，整行列位左移一格，界面上「结论」列显示的是状态值。
            crit_url = f"http://127.0.0.1:{a.serve_port}/?tab=ledger&sec=crit"
            await cdp.go(crit_url)
            if not await cdp.wait("!!(window.__viewerReady && window.__V)", 45, 0.5):
                raise TimeoutError("等待就绪超时：锐评台账页")
            for _ in range(30):
                if (await ev("document.querySelectorAll('[data-testid=\"vw-crit-row\"]').length") or 0) > 0:
                    break
                await asyncio.sleep(0.5)
            crows = await ev("document.querySelectorAll('[data-testid=\"vw-crit-row\"]').length") or 0
            csnap = await ev("JSON.stringify(window.__V.snapshot().crit)")
            csnap = json.loads(csnap) if isinstance(csnap, str) else {}
            check("锐评台账页真取到数（/api/critique → 活 DOM 行）",
                  crows > 0 and not csnap.get("error") and csnap.get("loaded"),
                  f"{crows} 行 · loaded={csnap.get('loaded')} sha={csnap.get('sha12')} error={csnap.get('error')}")
            # 196 加②：销账队列每行 11 格（发现/域/档位/状态/挂多久/计划/资产/结论/落地证伪/证据/销账）。
            # 列错位是实测抓出来的：状态格写成 <td>${cell(x)}</td>（cell 自己带 td）→
            # HTML 解析器就地拆行，整行列位左移一格，界面上「结论」列显示的是状态值。
            bad = await ev("[...document.querySelectorAll('[data-testid=\"vw-crit-row\"]')]"
                           ".filter(r=>r.children.length!==11).length") or 0
            check("销账队列每行 11 格（列位不错位）", bad == 0 and crows > 0,
                  f"错位行 {bad} / {crows}")
            # 196 加①：销账队列行数 == 快照 shown（本地筛选与服务端口径一致，不漂移）。
            check("销账队列行数 == 快照 shown（排序源一致）",
                  crows == (csnap.get("shown") or 0) and csnap.get("view") == "queue",
                  f"DOM {crows} 行 vs 快照 shown={csnap.get('shown')} view={csnap.get('view')}")
            # 196 加③：销账按钮产出的可复制命令含 --set-status <id>（界面只读，命令给终端执行）。
            settle_cmd = await ev("(document.querySelector('[data-testid=\"vw-crit-settle\"]')||{}).dataset.cmd||''")
            settle_id = await ev("(document.querySelector('[data-testid=\"vw-crit-settle\"]')||{}).closest('[data-id]')?.dataset.id||''")
            check("销账命令含 --set-status <id>（可复制 CLI，界面不写台账）",
                  bool(settle_cmd) and ("--set-status " + settle_id) in settle_cmd,
                  f"cmd={settle_cmd!r} id={settle_id!r}")
            await ev("var s=document.getElementById('critOpen');"
                     "s.checked=true;s.dispatchEvent(new Event('change'))")
            await asyncio.sleep(0.6)
            orows = await ev("document.querySelectorAll('[data-testid=\"vw-crit-row\"]').length") or 0
            osnap = json.loads(await ev("JSON.stringify(window.__V.snapshot().crit)") or "{}")
            check("「只看未结清」筛选真生效（行数=快照 open 数）",
                  orows == (osnap.get("open") or 0) and orows <= crows,
                  f"未结清 {orows} 行 vs 全量 {crows} 行，快照 open={osnap.get('open')}")
            # R23-F7：资产筛选真生效——从下拉选一个真实归属，剩余行的「资产」格（第 7 格）
            # 必须都含它。只比行数不够：错列/显示旧值也会让行数变少却看起来「筛了」。
            await ev("var o=document.getElementById('critOpen');o.checked=false;"
                     "o.dispatchEvent(new Event('change'))")
            picked = await ev("""(function(){
              const s=document.getElementById('critAsset'); if(!s) return '';
              const o=[...s.options].find(x=>x.value && x.value!=='__none__');
              if(!o) return '';
              s.value=o.value; s.dispatchEvent(new Event('change'));
              return o.value;
            })()""")
            await asyncio.sleep(0.6)
            if picked:
                arows = await ev("document.querySelectorAll('[data-testid=\"vw-crit-row\"]').length") or 0
                miss = await ev("""(function(){
                  const want=%s;
                  return [...document.querySelectorAll('[data-testid="vw-crit-row"]')]
                    .filter(r=>!((r.children[6]||{}).textContent||'').includes(want)).length;
                })()""" % json.dumps(picked))
                miss = miss if isinstance(miss, int) else 0
                check("资产筛选真生效（剩余行都含所选资产）", arows > 0 and miss == 0,
                      f"资产={picked} · {arows} 行 · 不含该资产的行={miss}")
            else:
                check("资产筛选真生效（剩余行都含所选资产）", False, "下拉里没有真实资产选项")
            # R23-F7：轮次索引行可点筛（点击 = 把搜索框设成该轮 id，复用搜索通道）
            rlink = await ev("""(function(){
              const s=document.getElementById('critAsset');
              if(s){ s.value=''; s.dispatchEvent(new Event('change')); }
              const b=document.querySelector('[data-testid="vw-crit-round-link"]');
              if(!b) return JSON.stringify({round:'', search:''});
              const rid=b.dataset.round||''; b.click();
              return JSON.stringify({round:rid,
                                     search:(document.getElementById('critSearch')||{}).value||''});
            })()""")
            rlink = json.loads(rlink) if isinstance(rlink, str) else {}
            await asyncio.sleep(0.6)
            lrows = await ev("document.querySelectorAll('[data-testid=\"vw-crit-row\"]').length") or 0
            check("轮次索引行可点筛（搜索框=轮次 id 且有行）",
                  bool(rlink.get("round")) and rlink.get("search") == rlink.get("round") and lrows > 0,
                  f"round={rlink.get('round')!r} search={rlink.get('search')!r} rows={lrows}")

            # 空态三支（docs/1032）：无源 / 加载失败。文案来自 js/empty_stats.js 单源；
            # 失败态必须把原因露出来（拆前 renderStats 会把它抹成一句「失败了」）。
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?tab=defect")
            await cdp.wait("!!(window.__viewerReady && window.__V)", 45, 0.5)
            await asyncio.sleep(0.8)
            t0 = await ev("(document.getElementById('stats')||{}).textContent||''")
            check("空态·未选数据源文案", isinstance(t0, str) and t0.strip() == "未选资产、未选数据源：3D 保持空白。",
                  repr(t0)[:120])
            live = await ev("(document.getElementById('statsLive')||{}).textContent||''")
            check("空态也播报（statsLive 不空）", isinstance(live, str) and "3D 保持空白" in live,
                  repr(live)[:120])

            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?tab=defect"
                         f"&data={quote('/__no_such__/defect_none.json')}")
            await cdp.wait("!!(window.__viewerReady && window.__V)", 45, 0.5)
            await asyncio.sleep(1.0)
            t1 = await ev("(document.getElementById('stats')||{}).textContent||''")
            check("空态·加载失败带原因",
                  isinstance(t1, str) and "数据加载失败" in t1 and "（" in t1
                  and "请到「数据源」选可用项" in t1, repr(t1)[:160])

            report["snapshot"] = snap
            report["url"] = url
            report["edge_text_head"] = edge_txt[:800]
            return True

    asyncio.run(run())
    report["ok"] = all(c["ok"] for c in report["checks"])

    if a.json:
        write_json(a.json, report, indent=2)
        print(f"[contract_check] 报告 {a.json}")
    print("[contract_check] " + ("✅ 全通过" if report["ok"] else "❌ 有未通过项"))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
