"""验证变体页五 tab 的配置驱动与能力门控（164）。

覆盖：
  A. 五按钮由 V_TAB_SPECS 生成（testid/label/aria 齐全，无硬编码空壳）
  B. 4 版资产（丛雨）：五 tab 全可用，点击切换显影与 URL 同步
  C. 1 版资产（蕾娜）：多模同框禁用 + 原因可见，深链 ?vtab=quad 回退概览
  D. GLB 变体源（百可花/tripo3d-p2，4 版）：分件预期与多模同框启用（2026-12-01 GLB 进变体登记，docs/704）
  E. 窄屏横滚：tablist 可横向滚动、按钮不换行挤压
  F. 方向键漫游跳过禁用 tab

用法：python _rigcheck/vtabs_config_check.py [--serve-port 9000] [--cdp-port 9241]
只读浏览器交互，截图落 _rigcheck/reports/vtabs_*.png。
"""
import asyncio
import os, sys, json, argparse
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
from tools.viewer.cdp_harness import cdp_session, HERE   # 样板单源见 docs/221
from rigcheck_util import ensure_utf8_stdio, emit_json   # docs/143 修复 #6（GBK 控制台 print ✓⚠→ 会抛）
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
ensure_utf8_stdio()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve-port", type=int, default=9000)
    ap.add_argument("--cdp-port", type=int, default=9241)
    ap.add_argument("--json", default=None, help="结果 JSON 落盘路径（给了就写；stdout 照旧）")
    a = ap.parse_args()

    report = {"checks": [], "verdict": "FAIL"}

    async def run():
        # 本脚本不自起 serve，指到 --serve-port（默认 9000）上已在跑的控制台
        async with cdp_session(a.serve_port, a.cdp_port, with_serve=False, prefix="vtabs") as cdp:
            def check(name, ok, detail=""):
                report["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)[:400]})
                print(("  ✅ " if ok else "  × ") + name + ((" — " + str(detail)[:200]) if detail else ""))

            async def ev(expr):   # 本页判据靠异常即失败，保持 raise 语义
                return await cdp.ev(expr, on_error="raise", err_max=300)

            async def shot(name):
                return await cdp.shot(os.path.join(str(reports_root()), name))

            await cdp.emulate()

            async def open_asset(asset, extra=""):
                url = (f"http://127.0.0.1:{a.serve_port}/?asset={quote(asset)}"
                       f"&tab=variant&vtab=overview{extra}")
                await cdp.go(url)
                ok = await cdp.wait("!!window.__viewerReady && !!document.getElementById('vTabOverview') "
                                    "&& !!document.querySelector('#variantGrid .vcard')"
                                    "&& !document.getElementById('vTabsNote')?.textContent.includes('拉取中')",
                                    30, 0.5)
                if not ok:
                    raise RuntimeError(f"{asset} 变体页未就绪")
                await asyncio.sleep(0.5)

            async def tab_state():
                return await ev("""(() => {
                  const g = id => document.getElementById(id);
                  const specs = [['overview','vTabOverview','概览','vViewOverview'],
                    ['3d','vTab3D','3D','vViewStage'],['quad','quadBtn','多模同框','vViewStage'],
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
                  [b["label"] for b in st["buttons"]] == ["概览", "3D", "多模同框", "数据表", "分件预期"]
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

            # C：蕾娜（1 版，多模同框应禁用）
            await open_asset("千恋万花-蕾娜")
            st3 = await tab_state()
            quad = next(b for b in st3["buttons"] if b["key"] == "quad")
            check("C 1 版资产禁用多模同框且给原因",
                  quad["disabled"] and "1 版" in quad["title"] and "多模同框" in st3["note"],
                  {"title": quad["title"], "note": st3["note"]})
            parts = next(b for b in st3["buttons"] if b["key"] == "parts")
            check("C 1 版资产保留分件预期", not parts["disabled"])

            # 深链落到禁用 tab：应回退概览
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote('千恋万花-蕾娜')}"
                         "&tab=variant&vtab=quad")
            await asyncio.sleep(3.0)
            st4 = await tab_state()
            check("C 深链落禁用 tab 回退概览",
                  st4["snapshot"]["vtab"] == "overview"
                  and next(b for b in st4["buttons"] if b["key"] == "overview")["selected"] == "true",
                  st4["snapshot"].get("vtab"))
            await shot("vtabs_gate_one.png")

            # D：百可花纯 GLB 源（4 版已登记）——2026-12-01 起 GLB 进变体登记，
            # part_peek 支持 GLB 后分件预期与多模同框都应启用（旧用例断言「禁用」已反转，docs/704）。
            await open_asset("闪耀星骑士-百可花", "&gen=" + quote("tripo3d-p2"))
            st5 = await tab_state()
            q5 = next(b for b in st5["buttons"] if b["key"] == "quad")
            p5 = next(b for b in st5["buttons"] if b["key"] == "parts")
            d5 = await ev("""(() => { const cs = [...document.querySelectorAll('#variantGrid .vcard')];
              return {n: cs.length, glb: cs.filter(c => /\\.glb$/i.test(c.dataset.name || '')).length}; })()""")
            check("D GLB 变体源启用分件预期与多模同框",
                  (not p5["disabled"]) and (not q5["disabled"]) and d5["glb"] >= 2,
                  {"parts_disabled": p5["disabled"], "quad_disabled": q5["disabled"],
                   "cards": d5["n"], "glb_cards": d5["glb"]})

            # E/F 用 1 版资产（蕾娜）：quad 禁用，方向键从 3D 跳过 quad 落数据表。
            await open_asset("千恋万花-蕾娜")
            # E：窄屏横滚
            await cdp.cmd("Emulation.setDeviceMetricsOverride", width=560, height=900,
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

    try:
        result = asyncio.run(run())
        report.update(result)
        report["verdict"] = "PASS" if all(c["ok"] for c in report["checks"]) else "FAIL"
    except Exception as e:
        report["error"] = str(e)[:500]
        print("  × 异常：", str(e)[:300])
    emit_json(report, a.json)
    write_json(os.path.join(str(reports_root()), "vtabs_config_check.json"), report, indent=2)
    sys.exit(0 if report.get("verdict") == "PASS" else 1)


if __name__ == "__main__":
    main()
