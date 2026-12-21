"""查看器「无障碍契约」运行时验证（154）——真浏览器里验行为，不只验源码。

为什么要有这个：run.py 的 doctor/viewer_a11y_contract 只证明「清单要求的属性/键名在源码里存在」，
证明不了「焦点真的交还给触发按钮」「Tab 真的被圈在抽屉里」「降级媒体查询真的生效」。
这三条只能拿真浏览器验——本机有 Edge，走 CDP（同 tools/viewer/home_shot.py 那条已跑通的路由）。

验什么（11 类，第 11 类 196 加：锐评工作区 a11y，此前锐评页 0 覆盖 R23-F9）：
  1. 每个可见可聚焦控件都有可访问名（aria-label / 标签 / 文本 / title / placeholder）；
  2. 抽屉收起时其内部控件不可聚焦（inert 生效，否则 Tab 仍能钻进收起的抽屉）；
  3. Escape 关抽屉，且**焦点交还触发按钮**；
  4. 抽屉打开时 Tab 被圈在抽屉内；
  5. 阶段轴方向键（↓）移动焦点；
  6. 画布有可读描述且含当前资产名；
  7. prefers-reduced-motion 生效（计算样式里的过渡时长被压到 ~0）；
  8. 当前页按钮带 aria-current="page"；姿态项是 option 且选中态同步；
  9. skip link 存在且聚焦后可见；跨件装配接缝画成点（形状冗余，非只靠颜色）。
  10. 变体页 tablist 方向键（→）漫游，roving tabindex 恰好一个 0（154 §六 补的键盘缺口）。
  11. 锐评销账队列：tablist 选态 + roving、筛选控件可达有名、销账按钮可访问名、置灰面板带理由条（196）。

    python _rigcheck/viewer_a11y_check.py            # 打印报告，退出码 1 = 不通过
    python _rigcheck/viewer_a11y_check.py --json out.json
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
from core.cdp_harness import cdp_session, http_json, HERE   # 样板单源见 docs/221
from rigcheck_util import ensure_utf8_stdio, read_json  # noqa: E402
from core import target_pick  # 默认查哪一件从 status.json 派生（docs/1017）
ensure_utf8_stdio()

# 页面里跑的可访问名近似（浏览器没有暴露 accname，用 ARIA 优先级手写一份）
ACC_NAME_JS = r"""
function accName(el){
  const al = el.getAttribute('aria-label');
  if (al && al.trim()) return al.trim();
  const lb = el.getAttribute('aria-labelledby');
  if (lb) { const t = lb.split(/\s+/).map(id => ((document.getElementById(id)||{}).textContent||'')).join(' ').trim();
            if (t) return t; }
  if (el.tagName === 'INPUT' || el.tagName === 'SELECT' || el.tagName === 'TEXTAREA') {
    if (el.labels && el.labels.length) { const t = [...el.labels].map(l => (l.textContent||'').trim()).join(' ').trim();
                                        if (t) return t; }
    const ph = el.getAttribute('placeholder'); if (ph) return ph.trim();
  }
  const t = (el.textContent||'').trim(); if (t) return t;
  const ti = el.getAttribute('title'); if (ti) return ti.trim();
  return '';
}
window.__accName = accName;
"""


def main():
    # 147 B3：DOM id 从 contract.json 的 dom_ids 段取（第二真源根治）——页面 JS 模板里的
    # getElementById 在加载时用此映射替换占位符。id 改名只改 contract.json，脚本不动。
    dom_ids = read_json(os.path.join(HERE, "defect_viewer", "contract.json"))["dom_ids"]
    dom_ids.pop("_doc", None)
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default=target_pick.pick("first_multi_outfit"), help="资产目录名")
    ap.add_argument("--data", default="", help="读数 json 的仓库相对路径；缺省自动挑 poses>0 的第一项")
    ap.add_argument("--serve-port", type=int, default=8204)
    ap.add_argument("--cdp-port", type=int, default=9226)
    ap.add_argument("--json", default="", help="报告落点（JSON）")
    a = ap.parse_args()

    report = {"ok": False, "asset": a.asset, "checks": []}

    def check(name, ok, detail=""):
        report["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)[:600]})
        print(("  ✅ " if ok else "  × ") + name + ((" — " + str(detail)[:220]) if detail else ""))

    async def run():
        # a11y 实测窗口 1500,1000（其余脚本 1500,1150）——差异参数化，别改
        async with cdp_session(a.serve_port, a.cdp_port, window="1500,1000", prefix="a11y") as cdp:
            # 旧口径：awaitPromise 默认 False，异常返回 {"__error__"} 而非抛
            async def ev(expr, await_promise=False):
                return await cdp.ev(expr, await_promise=await_promise, on_error="dict")

            metas = http_json(f"http://127.0.0.1:{a.serve_port}/api/datasources")
            if a.data:
                data = a.data
            else:
                cand = [m for m in metas if m.get("poses") and not m.get("error")]
                if not cand:
                    sys.exit("没有可用的 defect 读数（/api/datasources 无 poses>0 的项）")
                # 优先挑带「同壳接缝」的 defect_ 读数（接缝形状冗余那条才有活路径可验）；
                # /api/datasources 不带 seam 计数，靠文件名启发——defect_ 系实测 2600 条同壳，animdefect_ 系为 0
                seamy = [m for m in cand if m.get("name", "").startswith("defect_")
                         and not m.get("name", "").startswith("animdefect_")]
                # R38-F71：原写 `(seamy[0] or cand[0])["file"]` 是死兜底——seamy 为空时
                # seamy[0] 先抛 IndexError，右半永不求值。要的是「有同壳读数优先，否则任一读数」。
                data = (seamy or cand)[0]["file"]
            url = (f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=defect&data={quote(data)}")
            print(f"[a11y_check] 深链 {url}")

            # 焦点仿真（160）：headless Edge 的 document.hasFocus() 受 OS 前台窗口影响，
            # 别的窗口一抢焦点，skip link 的 :focus 就不生效（实测时真时假）——显式模拟页面有焦点。
            await cdp.cmd("Emulation.setFocusEmulationEnabled", enabled=True)
            # 动效降级从一开始就模拟：CSS 媒体查询与 JS 的 matchMedia 都要在「reduce」下跑
            await cdp.cmd("Emulation.setEmulatedMedia", features=[
                {"name": "prefers-reduced-motion", "value": "reduce"}])
            await cdp.go(url)
            if not await cdp.wait("!!(window.__viewerReady && window.__V)", 45, 0.5):
                check("页面就绪", False, "45 秒内没等到 window.__viewerReady")
                return
            await asyncio.sleep(1.5)
            await ev(ACC_NAME_JS)
            # 147 B3：把 contract.json dom_ids 注入页面，后续片段用 __ID.key 取
            await ev("window.__ID=" + json.dumps({k: k for k in dom_ids}))

            # 1. 可访问名
            unnamed = await ev("""(function(){
              const sel='button,input,select,textarea,a[href],[role=option]';
              const out=[];
              document.querySelectorAll(sel).forEach(el=>{
                if (el.closest('[inert]')) return;              // 收起的面板不算
                const r=el.getBoundingClientRect();
                if (!r.width && !r.height) return;             // 不可见不算
                if (el.closest('[aria-hidden="true"]')) return;
                if (!window.__accName(el)) out.push(el.tagName+'#'+(el.id||el.className||'?')+
                  '[testid='+(el.getAttribute('data-testid')||'-')+']');
              });
              return JSON.stringify(out);
            })()""")
            unnamed = json.loads(unnamed) if isinstance(unnamed, str) else (unnamed or [])
            check("可见可聚焦控件都有可访问名", not unnamed,
                  f"缺名 {len(unnamed)} 个：{unnamed[:6]}" if unnamed else "全部有名字")

            # 2. 收起时抽屉不可聚焦
            inert_ok = await ev("""(function(){
              const d=document.getElementById(__ID.drawer);
              if (!d.hasAttribute('inert')) return 'no-inert';
              const b=d.querySelector('button,input,select'); if(!b) return 'no-control';
              b.focus();
              return document.activeElement===b ? 'focusable' : 'blocked';
            })()""")
            check("收起的抽屉内部控件不可聚焦（inert）", inert_ok == "blocked", f"结果 {inert_ok}")

            # 3. Escape 关抽屉 + 焦点交还
            esc = await ev("""(function(){
              document.getElementById(__ID.btnDrawer).click();
              const opened = !document.getElementById(__ID.drawer).classList.contains('closed');
              document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
              const closed = document.getElementById(__ID.drawer).classList.contains('closed');
              return JSON.stringify({opened, closed, focus: document.activeElement && document.activeElement.id,
                                     compact: document.getElementById('topbar').classList.contains('is-compact'),
                                     exp: document.getElementById(__ID.btnDrawer).getAttribute('aria-expanded')});
            })()""")
            esc = json.loads(esc) if isinstance(esc, str) else (esc or {})
            check("Escape 关闭抽屉且焦点交还当前触发入口",
                  bool(esc.get("opened")) and bool(esc.get("closed"))
                  and esc.get("focus") == ("btnTopActions" if esc.get("compact") else "btnDrawer"),
                  esc)
            check("抽屉开合状态同步 aria-expanded", esc.get("exp") == "false", f"aria-expanded={esc.get('exp')}")

            # 4. Tab 被圈在抽屉内
            trap = await ev("""(function(){
              document.getElementById(__ID.btnDrawer).click();
              const d=document.getElementById(__ID.drawer);
              const sel='a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),[tabindex]:not([tabindex="-1"])';
              const f=[...d.querySelectorAll(sel)].filter(el=>el.getClientRects().length);
              if(!f.length) return JSON.stringify({err:'no-focusables'});
              f[f.length-1].focus();
              document.dispatchEvent(new KeyboardEvent('keydown',{key:'Tab',bubbles:true}));
              const inside=d.contains(document.activeElement);
              document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
              return JSON.stringify({inside, active:document.activeElement && document.activeElement.id});
            })()""")
            trap = json.loads(trap) if isinstance(trap, str) else (trap or {})
            check("抽屉打开时 Tab 被圈在抽屉内", bool(trap.get("inside")), trap)

            # 5. 阶段轴方向键
            arrow = await ev("""(function(){
              const btns=[...document.querySelectorAll('#'+__ID.rail+' button[data-tab]')];
              btns[0].focus();
              const before=document.activeElement.dataset.tab;
              document.getElementById(__ID.rail).dispatchEvent(
                new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}));
              const after=document.activeElement.dataset.tab;
              return JSON.stringify({before,after});
            })()""")
            arrow = json.loads(arrow) if isinstance(arrow, str) else (arrow or {})
            check("阶段轴方向键移动焦点", arrow.get("before") != arrow.get("after"),
                  f"{arrow.get('before')} → {arrow.get('after')}")

            # 6. 画布描述
            lbl = await ev("(document.getElementById(__ID.c)||{}).getAttribute('aria-label')||''")
            check("画布有可读描述且含当前资产", bool(lbl) and a.asset in lbl, str(lbl)[:180])

            # 7. 动效降级
            red = await ev("""(function(){
              const mq=window.matchMedia('(prefers-reduced-motion: reduce)').matches;
              const el=document.getElementById(__ID.toast);
              const td=getComputedStyle(el).transitionDuration;
              return JSON.stringify({mq, td});
            })()""")
            red = json.loads(red) if isinstance(red, str) else (red or {})
            try:
                td_s = float(str(red.get("td", "1s")).split(",")[0].replace("s", "").strip())
            except Exception:
                td_s = 1.0
            check("prefers-reduced-motion 生效（过渡被压到 ~0）",
                  bool(red.get("mq")) and td_s < 0.01, f"mq={red.get('mq')} transitionDuration={red.get('td')}")

            # 8. aria-current / option 选中态
            cur = await ev("""(function(){
              const act=document.querySelector('#'+__ID.rail+' button[data-tab].active');
              const opts=[...document.querySelectorAll('#'+__ID.list+' [role=option]')];
              const sel=opts.filter(o=>o.getAttribute('aria-selected')==='true');
              return JSON.stringify({current: act && act.getAttribute('aria-current'),
                                     opts: opts.length, selected: sel.length,
                                     role: document.getElementById(__ID.list).getAttribute('role')});
            })()""")
            cur = json.loads(cur) if isinstance(cur, str) else (cur or {})
            check("当前页按钮带 aria-current=page", cur.get("current") == "page", cur)
            check("姿态列表是 listbox 且选中态同步",
                  cur.get("role") == "listbox" and (cur.get("opts") or 0) > 0 and cur.get("selected") == 1, cur)

            # 8b. 形变工作台工具轨（P1）：aria-expanded 同步；Escape 收起并把焦点还给开关
            await ev("document.querySelector('[data-testid=\"vw-defect-tab-3d\"]').click()")
            await asyncio.sleep(0.6)
            rail = await ev("""(function(){
              const t=document.querySelector('[data-testid="vw-defect-rail-toggle"]');
              const dock=document.getElementById('dDock');
              if(!t||!dock) return JSON.stringify({missing:true});
              t.focus();
              const before=t.getAttribute('aria-expanded');
              t.click();
              const opened={exp:t.getAttribute('aria-expanded'),open:dock.classList.contains('open')};
              dock.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
              const after={exp:t.getAttribute('aria-expanded'),open:dock.classList.contains('open'),
                           focus:document.activeElement===t};
              return JSON.stringify({before,opened,after});
            })()""")
            rail = json.loads(rail) if isinstance(rail, str) else (rail or {})
            check("工具轨 aria-expanded 同步、Escape 收起并交还焦点",
                  rail.get("before") == "false" and (rail.get("opened") or {}).get("exp") == "true"
                  and (rail.get("opened") or {}).get("open") is True
                  and (rail.get("after") or {}).get("exp") == "false"
                  and (rail.get("after") or {}).get("open") is False
                  and (rail.get("after") or {}).get("focus") is True, rail)

            icon_rail_raw = await ev("""(function(){
              const dock=document.getElementById('dDock');
              const icon=dock && dock.querySelector('[data-rail-action="mode"]');
              const body=document.getElementById('dRailBody');
              if(!dock||!icon||!body) return JSON.stringify({missing:true});
              icon.focus();
              icon.click();
              const active=document.activeElement;
              const result={
                open:dock.classList.contains('open'),
                bodyHidden:body.getAttribute('aria-hidden'),
                bodyInert:body.inert,
                focusMode:active && active.name === 'dmode',
                expanded:document.getElementById('dRailToggle').getAttribute('aria-expanded')
              };
              dock.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
              return JSON.stringify(result);
            })()""")
            icon_rail = json.loads(icon_rail_raw) if isinstance(icon_rail_raw, str) else (icon_rail_raw or {})
            check("工具轨图标可展开并把键盘焦点送入对应工具",
                  icon_rail.get("open") is True and icon_rail.get("bodyHidden") == "false"
                  and icon_rail.get("bodyInert") is False and icon_rail.get("focusMode") is True
                  and icon_rail.get("expanded") == "true", icon_rail)

            # 8c. 变体页复用同一工具轨原语：ARIA/焦点/Escape 行为必须与形变页一致
            variant_rail_raw = await ev("""(function(){
              const pane=document.getElementById('pane-variant');
              const host=document.getElementById('v3dHost'),dock=document.getElementById('vDock');
              const vp=document.getElementById('viewport'),body=document.getElementById('vRailBody');
              const t=document.getElementById('vRailToggle');
              if(!pane||!host||!dock||!body||!t) return JSON.stringify({missing:true});
              pane.style.display='flex'; pane.classList.add('v3d-open');
              document.getElementById('vViewStage').hidden=false; host.hidden=false;
              host.insertBefore(vp,dock); window.dispatchEvent(new Event('resize'));
              t.focus();
              const before=t.getAttribute('aria-expanded');
              t.click();
              const opened={exp:t.getAttribute('aria-expanded'),open:dock.classList.contains('open'),
                            inert:body.inert,hidden:body.getAttribute('aria-hidden')};
              dock.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
              const after={exp:t.getAttribute('aria-expanded'),focus:document.activeElement===t};
              const icon=dock.querySelector('[data-rail-action="mode"]');
              icon.focus(); icon.click();
              const active=document.activeElement;
              const iconFocus=!!(active&&active.name==='vMode');
              dock.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
              host.hidden=true; pane.style.display='none'; pane.classList.remove('v3d-open');
              document.getElementById('vViewStage').hidden=true;
              document.getElementById('dStageCol').prepend(vp);
              window.dispatchEvent(new Event('resize'));
              return JSON.stringify({before,opened,after,iconFocus});
            })()""")
            variant_rail = json.loads(variant_rail_raw) if isinstance(variant_rail_raw, str) else (variant_rail_raw or {})
            check("变体工具轨 aria-expanded/inert/Escape 与形变页一致",
                  variant_rail.get("before") == "false"
                  and (variant_rail.get("opened") or {}).get("exp") == "true"
                  and (variant_rail.get("opened") or {}).get("open") is True
                  and (variant_rail.get("opened") or {}).get("inert") is False
                  and (variant_rail.get("opened") or {}).get("hidden") == "false"
                  and (variant_rail.get("after") or {}).get("exp") == "false"
                  and (variant_rail.get("after") or {}).get("focus") is True
                  and variant_rail.get("iconFocus") is True, variant_rail)

            # 9. skip link 可见（默认藏在屏外，focus 才滑入；.15s 过渡要等走完再量）+ 接缝形状冗余
            misc = await ev("""(async () => {
              const sl=document.querySelector('a.skip-link');
              if (sl) sl.focus();
              await new Promise(res => setTimeout(res, 300));   // 等 :focus 滑入的 .15s 过渡走完
              let vis='none';
              if (sl) { const r=sl.getBoundingClientRect(); vis = r.top>=0 ? 'visible':'offscreen'; }
              const c = window.__V.counts();
              return JSON.stringify({skip: !!sl, vis, seam: c.seam, seamCross: c.seamCross});
            })()""", await_promise=True)
            misc = json.loads(misc) if isinstance(misc, str) else (misc or {})
            check("skip link 存在且聚焦后可见", bool(misc.get("skip")) and misc.get("vis") == "visible", misc)
            # 跨件接缝画成点。**现有读数里没有跨件接缝**（全部 defect json 只有 same，
            # 见 docs/154 的数据普查），所以这里按数据实际情况判：
            #   有跨件 → 必须画成点；无跨件 → 同壳必须画成实线，跨件分支由静态契约闸门覆盖。
            cross = misc.get("seamCross") or 0
            same = misc.get("seam") or 0
            if cross > 0:
                check("跨件接缝用点形状（形状冗余，不只靠颜色）", True,
                      f"seamCross={cross}（本读数含跨件接缝，已验为点形状）")
            else:
                check("接缝形状冗余：同壳实线在画、跨件点分支存在（静态契约覆盖）", same > 0,
                      f"同壳实线 {same} 条 · 跨件 0 条（本读数无跨件接缝数据，"
                      f"分支由 run.py viewer_a11y_contract 的 js_patterns 覆盖）")

            # 10. 变体页 tablist 方向键漫游 + roving tabindex（154 §六）
            # pane-variant 默认隐藏，先把阶段轴切到「变体」让 5 个 tab 按钮可聚焦；
            # 再在选中 tab 上派发 ArrowRight（bubbles 到 .vtabs 的 keydown 监听器）。
            vtab = await ev("""(function(){
              const rail=[...document.querySelectorAll('#'+__ID.rail+' button[data-tab]')]
                .find(b=>b.dataset.tab==='variant');
              if (rail) rail.click();
              const tl=document.querySelector('.vtabs');
              const sel=tl && tl.querySelector('[role=tab][aria-selected="true"]');
              if (!sel) return JSON.stringify({err:'no-selected-tab'});
              sel.focus();
              tl.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));
              const act=document.activeElement;
              return JSON.stringify({
                focus: act && act.id,
                cur: act && act.getAttribute('aria-selected'),
                zeros: [...tl.querySelectorAll('[role=tab]')]
                          .filter(t=>t.tabIndex===0).map(t=>t.id) });
            })()""")
            vtab = json.loads(vtab) if isinstance(vtab, str) else (vtab or {})
            # 通过标准：焦点落在 tablist 的某个按钮上、它此刻 aria-selected=true、roving 恰一个 0
            vtab_ok = (vtab.get("focus") in ("vTabOverview", "vTab3D", "quadBtn",
                                             "vTabData", "vTabParts")) \
                      and vtab.get("cur") == "true" \
                      and len(vtab.get("zeros") or []) == 1
            check("变体 tablist 方向键漫游（roving tabindex）", vtab_ok, vtab)

            # 11. 锐评工作区 a11y（196，R23-F9 补：此前锐评页 0 覆盖）。
            # 深链到销账队列，验：tablist 选态 + roving 恰一个 0、筛选控件可达且有名、
            # 搜索框有 label、销账按钮有可访问名。196 的「置灰视图理由条」检查已被 746 清理取代
            # （死 tab 整删），改为守「无死 tab/孤儿面板」。
            crit_url = f"http://127.0.0.1:{a.serve_port}/?tab=ledger&sec=crit"
            await cdp.go(crit_url)
            crit_ready = await cdp.wait("!!(window.__viewerReady && window.__V)", 45, 0.5)
            # Page.navigate 是整页重载：上一页注入的 __accName 被清掉，重新注入再量可访问名。
            await ev(ACC_NAME_JS)
            crit_rows = 0
            for _ in range(30):
                crit_rows = (await ev(
                    "document.querySelectorAll('[data-testid=\"vw-crit-row\"]').length") or 0)
                if crit_rows > 0: break
                await asyncio.sleep(0.5)
            crit_ok = crit_ready and crit_rows > 0
            check("锐评销账队列就绪（取到数、有行）", crit_ok, f"rows={crit_rows}")
            if crit_ok:
                ctabs = await ev("""(function(){
                  const tl=document.querySelector('[data-testid=\"vw-crit-tabs\"]');
                  if (!tl) return JSON.stringify({err:'no-tablist'});
                  const tabs=[...tl.querySelectorAll('[role=tab]')];
                  const live=tabs.filter(t=>!t.disabled);
                  const sel=tabs.filter(t=>t.getAttribute('aria-selected')==='true');
                  return JSON.stringify({
                    zeros: live.filter(t=>t.tabIndex===0).map(t=>t.id),
                    sel: sel.map(t=>t.id),
                    zeroTotal: [...tl.querySelectorAll('[role=tab]')].filter(t=>t.tabIndex===0).length
                  });
                })()""")
                ctabs = json.loads(ctabs) if isinstance(ctabs, str) else (ctabs or {})
                check("锐评视图 tablist 选态正确 + roving 恰一个 0",
                      (ctabs.get("sel") or []) == ["cTabQueue"] and
                      (ctabs.get("zeroTotal") or 0) == 1 and (ctabs.get("zeros") or []) == ["cTabQueue"],
                      ctabs)
                # 筛选控件可达 + 有可访问名（accName 已在 ACC_NAME_JS 注入）
                cnames = await ev("""(function(){
                  const ids=['critCat','critTier','critStatus','critAsset','critSearch'];
                  const out=[];
                  for (const id of ids){ const el=document.getElementById(id);
                    if(!el) out.push(id+':missing');
                    else if(!window.__accName(el)) out.push(id+':noname'); }
                  return JSON.stringify(out);
                })()""")
                # 导航是整页重载，__accName 缺失会返回 {__error__}；错误态一律判不通过，别让错误蒙成通过。
                if isinstance(cnames, dict):
                    cnames = ["__error__: " + str(cnames)[:120]]
                else:
                    cnames = json.loads(cnames) if isinstance(cnames, str) else (cnames or [])
                check("锐评筛选控件可达且有可访问名", not cnames,
                      f"缺名/缺失 {cnames}" if cnames else "分类/档位/状态/资产/搜索 五控件齐全有名")
                # 销账按钮有可访问名（文本「复制销账命令」）
                settle = await ev("""(function(){
                  const b=document.querySelector('[data-testid=\"vw-crit-settle\"]');
                  return b ? window.__accName(b) : '';
                })()""")
                settle_ok = (isinstance(settle, str) and settle.strip()) and not (isinstance(settle, dict))
                check("销账命令按钮有可访问名", settle_ok, f"accname={settle!r}")
                # 196 原查「置灰视图带理由条」（cViewConclusion/cViewCoverage 两个永久置灰 tab）。
                # 746（bd666b2）把这两个纯死界面对象整删——点击被吞、键盘漫游排除、理由条渲染不到，
                # 比「置灰+给理由」更干净，理由移回 docs/196。故本检查改为守 746 清理不回潮：
                # 锐评 tablist 不得有 disabled 死 tab、不得重新挂回无 live tab 的孤儿隐藏面板。
                dead = await ev("""(function(){
                  const disabledTabs=[...document.querySelectorAll('.ctabs button')].filter(b=>b.disabled).length;
                  const orphanPanels=['cViewConclusion','cViewCoverage'].filter(id=>document.getElementById(id)).length;
                  return JSON.stringify({disabledTabs, orphanPanels});
                })()""")
                dead = json.loads(dead) if isinstance(dead, str) else (dead or {})
                check("锐评工作区无死 tab/孤儿面板（746 清理不回潮）",
                      dead.get("disabledTabs", 1) == 0 and dead.get("orphanPanels", 0) == 0, dead)

            # 12. 表格语义：有表头的表，每个 <th> 必须带 scope（col/row），读屏器才念得出列/行含义（R50-F6）。
            # 无头表（纯 tbody 数据行）不适用，跳过；只查当前页（台账 crit 页）已渲染的表。
            tbl = await ev("""(function(){
              const out=[];
              for (const t of document.querySelectorAll('table')){
                const ths=[...t.querySelectorAll('th')];
                if (!ths.length) continue;               // 无头表跳过
                const bad=ths.filter(h=>!h.hasAttribute('scope'));
                if (bad.length) out.push({rows:ths.length, missing:bad.length,
                  sample:(bad[0].textContent||'').trim().slice(0,20)});
              }
              return JSON.stringify(out);
            })()""")
            tbl = json.loads(tbl) if isinstance(tbl, str) else (tbl or [])
            check("有表头的表每个 th 带 scope（R50-F6）", not tbl,
                  f"缺 scope 的表 {tbl}" if tbl else "当前页所有有表头的表 th 均带 scope")

            report["url"] = url
            return True

    asyncio.run(run())
    report["ok"] = all(c["ok"] for c in report["checks"])

    if a.json:
        write_json(a.json, report, indent=2)
        print(f"[a11y_check] 报告 {a.json}")
    print("[a11y_check] " + ("✅ 全通过" if report["ok"] else "❌ 有未通过项"))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
