"""验证变体页 3D 诊断模式（162）：五种单选着色、动态图例/指导栏、点件联动分件预期。

用法：python _rigcheck/tools/gate/vmode_check.py [--asset <资产目录名>] [--serve-port 9000]
只读浏览器交互，截图落 _rigcheck/reports/vmode_*.png，结果 JSON 打 stdout。
"""
# path bootstrap: repo root + script dir (moved into tools/gate)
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
from rigcheck_util import ensure_utf8_stdio   # docs/143 修复 #6（GBK 控制台 print ✓⚠→ 会抛）
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from tools.part import target_pick  # 默认查哪一件从 status.json 派生（docs/1017）
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
ensure_utf8_stdio()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default=target_pick.pick("first_multi_outfit"))
    ap.add_argument("--serve-port", type=int, default=9000)
    ap.add_argument("--cdp-port", type=int, default=9237)
    a = ap.parse_args()

    async def run():
        # 本脚本不自起 serve，指到 --serve-port（默认 9000）上已在跑的控制台
        async with cdp_session(a.serve_port, a.cdp_port, with_serve=False, prefix="vmode") as cdp:
            ev = cdp.ev
            await cdp.emulate()
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=variant&vtab=3d")
            ok = await cdp.wait("!!window.__viewerReady && !document.getElementById('v3dHost').hidden "
                                "&& !!document.getElementById('vGuide').textContent.trim()", 30)
            if not ok:
                return {"ready": False, "error": "variant/3d 未就绪"}

            shell = await ev("""(() => ({
              modeBtns: document.querySelectorAll('#vModes .vmode').length,
              defaultOn: document.querySelector('#vModes .vmode.on')?.dataset.mode || null,
              oldCompGone: !document.getElementById('vComp'),
              oldSusGone: !document.getElementById('vSus'),
              sumLink: !!document.getElementById('vSumSus'),
              legend: document.getElementById('vlegend').textContent.trim(),
              guide: document.getElementById('vGuide').textContent.trim()
            }))()""")

            async def mode_state(mode):
                await ev(f"document.querySelector('#vModes .vmode[data-mode={mode}]').click()")
                await asyncio.sleep(0.5)
                return await ev("""(() => {
                  const s = window.__V.snapshot();
                  return { vmode: s.vmode, url: location.search,
                           on: document.querySelector('#vModes .vmode.on')?.dataset.mode,
                           legend: document.getElementById('vlegend').textContent.trim(),
                           guide: document.getElementById('vGuide').textContent.trim() };
                })()""")

            m_flags = await mode_state('flags')
            m_band = await mode_state('band')
            m_clay = await mode_state('clay')
            m_sus = await mode_state('sus')
            png_flags = os.path.join(str(reports_root()), "vmode_flags.png")
            await ev("document.querySelector('#vModes .vmode[data-mode=flags]').click()")
            await asyncio.sleep(0.4)
            await cdp.shot(png_flags)

            # 点 3D 模型：在 canvas 中心派发 pointerdown/up，射线拾取件
            await ev("""(() => {
              const c = document.getElementById('c'), r = c.getBoundingClientRect();
              const x = r.left + r.width / 2, y = r.top + r.height / 2;
              c.dispatchEvent(new PointerEvent('pointerdown', {clientX:x, clientY:y, bubbles:true}));
              c.dispatchEvent(new PointerEvent('pointerup', {clientX:x, clientY:y, bubbles:true}));
            })()""")
            await asyncio.sleep(0.5)
            picked = await ev("""(() => ({
              guide: document.getElementById('vGuide').textContent.trim(),
              hasGo: !!document.getElementById('vGoPartsPart')
            }))()""")

            # 点「去分件预期看这件」→ 跳第五 tab 并高亮对应行
            if picked.get("hasGo"):
                await ev("document.getElementById('vGoPartsPart').click()")
                await asyncio.sleep(0.9)
            linked = await ev("""(() => {
              const s = window.__V.snapshot();
              return { tab: s.tab, vtab: s.vtab,
                       highlighted: document.querySelectorAll('#partBody table.pt tbody tr[style*="background"]').length,
                       rows: document.querySelectorAll('#partBody table.pt tbody tr').length };
            })()""")
            png_link = os.path.join(str(reports_root()), "vmode_link.png")
            await cdp.shot(png_link)

            # 深链 ?vmode=flags 直接落判据分色
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}"
                         "&tab=variant&vtab=3d&vmode=flags")
            ok2 = await cdp.wait("!!window.__viewerReady && "
                                 "document.querySelector('#vModes .vmode.on')?.dataset.mode === 'flags'", 30)
            deep = await ev("""(() => ({ vmode: window.__V.snapshot().vmode,
              legend: document.getElementById('vlegend').textContent.trim() }))()""")
            return {"ready": True, "shell": shell, "flags": m_flags, "band": m_band,
                    "clay": m_clay, "sus": m_sus, "picked": picked, "linked": linked,
                    "deepReady": ok2, "deep": deep,
                    "shotFlags": png_flags, "shotLink": png_link}

    result = asyncio.run(run())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    s = result.get("shell", {})
    good = (result.get("ready") and result.get("deepReady")
            and s.get("modeBtns") == 5 and s.get("defaultOn") == "sus"
            and s.get("oldCompGone") and s.get("oldSusGone") and s.get("sumLink")
            and (result.get("flags") or {}).get("vmode") == "flags"
            and "碎裂" in (result.get("flags") or {}).get("legend", "")
            and "vmode=flags" in (result.get("flags") or {}).get("url", "")
            and (result.get("band") or {}).get("vmode") == "band"
            and "腿/臀" in (result.get("band") or {}).get("legend", "")
            and (result.get("clay") or {}).get("vmode") == "clay"
            and (result.get("sus") or {}).get("vmode") == "sus"
            and "可疑" in (result.get("sus") or {}).get("guide", "")
            and (result.get("picked") or {}).get("hasGo")
            and (result.get("linked") or {}).get("vtab") == "parts"
            and (result.get("linked") or {}).get("highlighted", 0) >= 1
            and (result.get("deep") or {}).get("vmode") == "flags")
    print("VERDICT:", "PASS" if good else "FAIL")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
