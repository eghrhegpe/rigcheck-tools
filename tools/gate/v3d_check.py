"""验证「变体页就地 3D」：点白模变体的 🧊 3D 不跳页、自动勾 S1 图层、切回形变页归还 DOM。

用法：python _rigcheck/tools/gate/v3d_check.py [--asset <资产目录名>] [--out reports/v3d_check.png]
只读浏览器交互，不改交付件；结果以 JSON 打到 stdout。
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
from tools.part import target_pick  # 默认查哪一件从 status.json 派生（docs/1017）
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default=target_pick.pick("max_parts"))
    ap.add_argument("--out", default=str(reports_root() / "v3d_check.png"))
    ap.add_argument("--serve-port", type=int, default=8201)
    ap.add_argument("--cdp-port", type=int, default=9224)
    a = ap.parse_args()

    async def run():
        # 本脚本历史上不调 emulate（保持原行为，见 docs/221 差异表）
        async with cdp_session(a.serve_port, a.cdp_port, prefix="v3d") as cdp:
            ev = cdp.ev
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=variant")
            ok = await cdp.wait("!!window.__viewerReady && !!document.querySelector('#variantGrid .vcard')", 30)
            if not ok:
                return {"ready": False, "error": "viewer/variant 未就绪"}

            before = await ev("""(() => ({
              tab: new URLSearchParams(location.search).get('tab'),
              hostHidden: document.getElementById('v3dHost').hidden,
              canvasParent: document.getElementById('c').parentElement.id,
              cardCount: document.querySelectorAll('#variantGrid .vcard').length
            }))()""")

            # 点第一张有 3D 按钮的变体卡
            await ev("document.querySelector('#variantGrid .vcard').click()")
            ok2 = await cdp.wait("!document.getElementById('v3dHost').hidden && "
                                 "document.getElementById('viewport').parentElement.id === 'v3dHost'", 30)

            after = await ev("""(() => ({
              tab: new URLSearchParams(location.search).get('tab'),
              snapshotTab: window.__V && window.__V.snapshot && window.__V.snapshot().tab,
              hostHidden: document.getElementById('v3dHost').hidden,
              canvasParent: document.getElementById('c').parentElement.id,
              viewportParent: document.getElementById('viewport').parentElement.id,
              panelParent: document.getElementById('panel').parentElement.id,
              tComp: document.getElementById('tComp').checked,
              tSus: document.getElementById('tSus').checked,
              tDef: document.getElementById('tDef').checked,
              tSusDisabled: document.getElementById('tSus').disabled,
              hasGL: !!document.getElementById('c').getContext('webgl2'),
              scrollTop: document.getElementById('pane-variant').scrollTop,
              hostTop: Math.round(document.getElementById('v3dHost').getBoundingClientRect().top)
            }))()""")

            # 借出状态的变体页截图（就地 3D 长什么样）
            variant_png = a.out.replace(".png", "_variant.png")
            await cdp.shot(variant_png)

            # 切回形变页：DOM 归还 + 图层回到 S2–S3
            rail_probe = await ev("""(() => {
              const b = document.querySelector('#rail button[data-tab="defect"]');
              return { exists: !!b, disabled: b?.disabled || false, tip: b?.dataset.tip || null };
            })()""")
            await ev("document.querySelector('#rail button[data-tab=\"defect\"]').click()")
            await asyncio.sleep(1.2)
            back = await ev("""(() => ({
              tab: new URLSearchParams(location.search).get('tab'),
              hostHidden: document.getElementById('v3dHost').hidden,
              viewportParent: document.getElementById('viewport').parentElement.id,
              panelParent: document.getElementById('panel').parentElement.id,
              tComp: document.getElementById('tComp').checked,
              tSus: document.getElementById('tSus').checked,
              tDef: document.getElementById('tDef').checked,
              tSeam: document.getElementById('tSeam').checked
            }))()""")

            await cdp.shot(a.out)
            return {"ready": True, "borrowed": ok2, "railProbe": rail_probe, "before": before,
                    "afterClick": after, "afterBackToDefect": back,
                    "shotVariant": variant_png, "shotBack": a.out}

    result = asyncio.run(run())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    good = (result.get("borrowed") and
            (result.get("afterClick") or {}).get("tab") == "variant" and
            (result.get("afterClick") or {}).get("tComp") and
            (result.get("afterBackToDefect") or {}).get("viewportParent") in ("pane-defect", "dViewStage") and
            (result.get("afterBackToDefect") or {}).get("tDef"))
    print("VERDICT:", "PASS" if good else "FAIL")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
