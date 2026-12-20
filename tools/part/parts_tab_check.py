"""验证「分件预期」收敛为变体页第五 tab（docs/161）：阶段轴无独立分件入口、
逐件读数在变体页内可读、3D 视口借还不污染、旧 ?tab=part 深链兼容。

用法：python _rigcheck/parts_tab_check.py [--asset <资产目录名>] [--serve-port 9000]
只读浏览器交互，不改交付件；截图落 _rigcheck/reports/parts_tab_*.png，结果 JSON 打 stdout。
"""
# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import asyncio
import os, sys, json, argparse
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tools.viewer.cdp_harness import cdp_session, HERE   # 样板单源见 docs/221
from rigcheck_util import ensure_utf8_stdio, emit_json   # docs/143 修复 #6（GBK 控制台 print ✓⚠→ 会抛）
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from tools.part import target_pick  # 默认查哪一件从 status.json 派生（docs/1017）
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
ensure_utf8_stdio()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default=target_pick.pick("max_parts"))
    ap.add_argument("--serve-port", type=int, default=9000)
    ap.add_argument("--cdp-port", type=int, default=9231)
    ap.add_argument("--json", default=None, help="结果 JSON 落盘路径（给了就写；stdout 照旧）")
    a = ap.parse_args()

    async def run():
        # 本脚本不自起 serve，指到 --serve-port（默认 9000）上已在跑的控制台
        async with cdp_session(a.serve_port, a.cdp_port, with_serve=False, prefix="parts") as cdp:
            ev = cdp.ev

            await cdp.emulate()
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=variant")
            ok = await cdp.wait("!!window.__viewerReady && !!document.querySelector('#variantGrid .vcard')", 30)
            if not ok:
                return {"ready": False, "error": "viewer/variant 未就绪"}

            shell = await ev("""(() => ({
              railPartBtn: !!document.querySelector('#rail button[data-tab="part"]'),
              railTabs: [...document.querySelectorAll('#rail button[data-tab]')].map(b => b.dataset.tab),
              fifthTab: document.getElementById('vTabParts')?.textContent.trim() || null,
              fiveTabs: document.querySelectorAll('#pane-variant .vtabs .vt').length,
              partPaneGone: !document.getElementById('pane-part'),
              partBodyInVariant: !!document.querySelector('#pane-variant #partBody')
            }))()""")

            # 点第五 tab → 逐件体检渲染
            await ev("document.getElementById('vTabParts').click()")
            ok2 = await cdp.wait("!!document.querySelector('#partBody table.pt')", 30)
            parts = await ev("""(() => {
              const s = window.__V && window.__V.snapshot ? window.__V.snapshot() : {};
              return {
                tab: s.tab, vtab: s.vtab, url: location.search,
                viewPartsHidden: document.getElementById('vViewParts').hidden,
                viewStageHidden: document.getElementById('vViewStage').hidden,
                chipCount: document.querySelectorAll('#partPick .chipbtn').length,
                rowCount: document.querySelectorAll('#partBody table.pt tr').length,
                pngCount: document.querySelectorAll('#partBody img').length,
                viewportParent: document.getElementById('viewport').parentElement.id,
                v3dHostHidden: document.getElementById('v3dHost').hidden,
                selectedTab: document.getElementById('vTabParts').getAttribute('aria-selected')
              };
            })()""")
            png_parts = os.path.join(str(reports_root()), "parts_tab_parts.png")
            await cdp.shot(png_parts)

            # 切 3D：借走视口，分件 panel 必须隐藏
            await ev("document.getElementById('vTab3D').click()")
            ok3 = await cdp.wait("document.getElementById('viewport').parentElement.id === 'v3dHost'", 30)
            stage = await ev("""(() => ({
              viewPartsHidden: document.getElementById('vViewParts').hidden,
              viewportParent: document.getElementById('viewport').parentElement.id,
              v3dHostHidden: document.getElementById('v3dHost').hidden
            }))()""")

            # 切回分件：视口归还形变页，不留隐藏 tab 里的活渲染器
            await ev("document.getElementById('vTabParts').click()")
            await asyncio.sleep(0.8)
            back = await ev("""(() => ({
              viewPartsHidden: document.getElementById('vViewParts').hidden,
              viewportParent: document.getElementById('viewport').parentElement.id,
              v3dHostHidden: document.getElementById('v3dHost').hidden,
              paneVariantDisplay: document.getElementById('pane-variant').style.display
            }))()""")

            # 旧深链 ?tab=part 兼容
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=part")
            ok4 = await cdp.wait("!!window.__viewerReady && !!document.querySelector('#partBody table.pt')", 30)
            legacy = await ev("""(() => {
              const s = window.__V && window.__V.snapshot ? window.__V.snapshot() : {};
              return { ready: !!window.__viewerReady, hasV: !!window.__V,
                       tab: s.tab ?? null, vtab: s.vtab ?? null,
                       viewPartsHidden: document.getElementById('vViewParts').hidden,
                       railActive: document.querySelector('#rail button.active')?.dataset.tab || null,
                       partBodyHead: (document.getElementById('partBody')?.textContent || '').slice(0, 160),
                       vlog: (window.__vlog || []).slice(-6) };
            })()""")
            png_legacy = os.path.join(str(reports_root()), "parts_tab_legacy.png")
            await cdp.shot(png_legacy)
            return {"ready": True, "shell": shell, "partsReady": ok2, "parts": parts,
                    "stageReady": ok3, "stage": stage, "back": back,
                    "legacyReady": ok4, "legacy": legacy,
                    "shotParts": png_parts, "shotLegacy": png_legacy}

    result = asyncio.run(run())
    emit_json(result, a.json)
    # R38-F72：`.get(k, {})` 不保护「键值为 None」——页面未就绪时 ev 返回 None，
    # 再 .get 抛 AttributeError ⇒ 判 FAIL 的路径反成裸异常、VERDICT 打不出。先归一。
    s, p, st, bk, lg = (result.get(k) or {} for k in ("shell", "parts", "stage", "back", "legacy"))
    good = (result.get("ready") and result.get("partsReady") and result.get("stageReady")
            and result.get("legacyReady")
            and not s.get("railPartBtn") and s.get("fiveTabs") == 5
            and s.get("fifthTab") == "分件预期" and s.get("partPaneGone")
            and s.get("partBodyInVariant")
            and p.get("tab") == "variant" and p.get("vtab") == "parts"
            and not p.get("viewPartsHidden") and p.get("rowCount", 0) > 1
            and st.get("viewPartsHidden") and st.get("viewportParent") == "v3dHost"
            and bk.get("viewportParent") in ("pane-defect", "dViewStage") and not bk.get("viewPartsHidden")
            and lg.get("tab") == "variant" and lg.get("vtab") == "parts"
            and not lg.get("viewPartsHidden"))
    print("VERDICT:", "PASS" if good else "FAIL")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
