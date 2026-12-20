"""验证变体页重做（C 白模面板 / A 四版同看 / B 全版矩阵）。

用法：python _rigcheck/variant_redesign_check.py [--asset <资产目录名>] [--serve-port 8205]
只读浏览器交互，截图落 reports/variant_redesign_*.png，JSON 结果打 stdout。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

import asyncio
import os, sys, json, argparse
from urllib.parse import quote
from rigcheck_util import emit_json
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from tools.viewer.cdp_harness import cdp_session, HERE   # 样板单源见 docs/221
from tools.part import target_pick  # 默认查哪一件从 status.json 派生（docs/1017）
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default=target_pick.pick("first_multi_outfit"))
    ap.add_argument("--serve-port", type=int, default=8205)
    ap.add_argument("--json", default=None, help="结果 JSON 落盘路径（含 verdict；stdout 照旧）")
    ap.add_argument("--cdp-port", type=int, default=9226)
    a = ap.parse_args()

    async def run():
        async with cdp_session(a.serve_port, a.cdp_port, prefix="vr") as cdp:
            ev = cdp.ev

            async def shot(name):
                return await cdp.shot(os.path.join(str(reports_root()), "variant_redesign_" + name + ".png"))

            await cdp.emulate()   # 锁视口，保证截图尺寸与断言一致
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=variant")
            ok = await cdp.wait("!!window.__viewerReady && !!document.querySelector('#variantGrid .vcard')", 30)
            if not ok:
                # R28-F12：只报「未就绪」分不清 app.js 没加载（连接被拒）与渲染没跑出来。
                diag = await ev("""(() => ({
                  viewerReady: !!window.__viewerReady, hasV: !!window.__V,
                  readyState: document.readyState,
                  scriptCount: document.scripts.length,
                  vcard: document.querySelectorAll('#variantGrid .vcard').length
                }))()""")
                return {"ready": False, "error": "variant 页未就绪", "diag": diag}
            errs = await ev("(window.__vlog ? window.__vlog() : [])") or []

            # B：全版矩阵（无需勾选）
            b = await ev("""(() => {
              const mx = document.querySelector('table.mx');
              return {
                checkboxCount: document.querySelectorAll('#variantGrid .vchk').length,
                matrixExists: !!mx,
                cols: mx ? mx.querySelectorAll('thead th').length : 0,
                rows: mx ? mx.querySelectorAll('tbody tr').length : 0,
                cells: mx ? mx.querySelectorAll('td.mx-cell').length : 0,
                colored: mx ? mx.querySelectorAll('td.mx-cell.ok,td.mx-cell.warn,td.mx-cell.bad').length : 0,
                advice: !!document.body.innerText.includes('下一步建议')
              };
            })()""")
            await ev("document.getElementById('variantDiff').scrollIntoView({block:'start'})")
            await asyncio.sleep(0.3)
            shot_b = await shot("matrix")

            # C：单版白模面板（点第一张卡；161 前已取消独立 3D 按钮，点卡即进 3D tab）
            await ev("document.querySelector('#variantGrid .vcard')?.click()")
            okc = await cdp.wait("!document.getElementById('v3dHost').hidden && "
                                 "!!document.getElementById('vPanel') && "
                                 "document.getElementById('viewport').parentElement.id === 'v3dHost'", 25)
            c = await ev("""(() => ({
              hostHidden: document.getElementById('v3dHost').hidden,
              panelExists: !!document.getElementById('vPanel'),
              panelParent: document.getElementById('vPanel')?.parentElement.id,
              viewportParent: document.getElementById('viewport').parentElement.id,
              vToggles: document.querySelectorAll('#vtoggles input').length,
              vModes: document.querySelectorAll('#vModes .vmode').length,
              vModeOn: document.querySelector('#vModes .vmode.on')?.dataset.mode || null,
              defectPanelParent: document.getElementById('panel').parentElement.id,
              summary: document.getElementById('v3dSummary').innerText.slice(0,80)
            }))()""")
            await ev("document.getElementById('v3dHost').scrollIntoView({block:'start'})")
            await asyncio.sleep(0.3)
            shot_c = await shot("single_panel")

            # A：四版同看
            await ev("document.getElementById('quadBtn').click()")
            oka = await cdp.wait("document.getElementById('viewport').classList.contains('quad-on')", 30, 0.5)
            aa = await ev("""(() => ({
              quadOn: document.getElementById('viewport').classList.contains('quad-on'),
              labels: document.querySelectorAll('#quadLabels .qlabel').length,
              labelText: document.getElementById('quadLabels').innerText.slice(0,120),
              btn: document.getElementById('quadBtn').textContent,
              summary: document.getElementById('v3dSummary').innerText.slice(0,60)
            }))()""")
            await ev("document.getElementById('v3dHost').scrollIntoView({block:'start'})")
            await asyncio.sleep(0.3)
            shota = await shot("quad")
            # 退出
            await ev("document.getElementById('quadBtn').click()")
            await asyncio.sleep(0.4)
            off = await ev("!document.getElementById('viewport').classList.contains('quad-on')")

            errs2 = await ev("(window.__vlog ? window.__vlog() : [])") or []
            return {"ready": True, "B_matrix": b, "B_shot": shot_b,
                    "C_ok": okc, "C_panel": c, "C_shot": shot_c,
                    "A_ok": oka, "A_state": aa, "A_shot": shota, "A_exit": off,
                    "errors": (errs2[len(errs):] if isinstance(errs2, list) else [])}

    result = asyncio.run(run())
    # R38-F72：`.get(k, {})` 只保护「键缺失」，不保护「键值为 None」——页面未就绪时
    # `await ev(...)` 返回 None（cdp.ev 默认 on_error="value"）⇒ 再 .get 抛 AttributeError，
    # 判 FAIL 的路径反成裸异常、连 VERDICT 都打不出。统一先归一再判。
    b = result.get("B_matrix") or {}
    c = result.get("C_panel") or {}
    a = result.get("A_state") or {}
    good = (b.get("matrixExists") and
            not b.get("checkboxCount") and
            result.get("C_ok") and c.get("vToggles") == 2 and
            c.get("vModes") == 5 and
            c.get("defectPanelParent") in ("pane-defect", "dViewStage") and
            result.get("A_ok") and a.get("labels", 0) >= 2 and
            result.get("A_exit"))
    # 判定算完才落盘：stdout 的 VERDICT 是另起一行打的，JSON 里也得有它——
    # 否则 `--json` 出来的文件「没有结论」，读的人还得自己重算一遍。
    result["verdict"] = "PASS" if good else "FAIL"
    emit_json(result, a.json)
    print("VERDICT:", result["verdict"])
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
