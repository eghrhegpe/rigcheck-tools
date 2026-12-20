"""验证 167 三项「补进现有 tab」的运行时行为：预算汇总 / 跨关节跨度预警 / 边界边色阶。

用法：python _rigcheck/tools/gate/tab_insights_check.py [--asset <资产目录名>]
只读浏览器交互，截图落 _rigcheck/reports/tab_insights.png，结果 JSON 打 stdout。
12-04：预算归类到概览页「读数摘要」——A/B 在概览页验，C/D/E 回变体页。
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
from tools.viewer.cdp_harness import cdp_session, http_json, HERE   # 样板单源见 docs/221
from rigcheck_util import ensure_utf8_stdio, emit_json, py_argv  # docs/143 修复 #6（GBK 控制台 print ✓⚠→ 会抛）
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from tools.part import target_pick  # 默认查哪一件从 status.json 派生（docs/1017）
ensure_utf8_stdio()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default=target_pick.pick("first_multi_outfit"))
    ap.add_argument("--serve-port", type=int, default=8221)
    ap.add_argument("--cdp-port", type=int, default=9261)
    ap.add_argument("--json", default=None, help="结果 JSON 落盘路径（stdout 仍打人读的行）")
    a = ap.parse_args()

    checks = []

    async def run():
        # 本脚本的 serve 走 run.py serve（cwd=HERE），与其余脚本的 viewer_serve.py 不同
        async with cdp_session(a.serve_port, a.cdp_port, prefix="insights",
                               serve_cmd=py_argv("run.py", "serve", "--port", a.serve_port),
                               serve_cwd=HERE) as cdp:
            ev = cdp.ev
            base = f"http://127.0.0.1:{a.serve_port}"

            def check(name, ok, detail=""):
                checks.append({"name": name, "ok": bool(ok), "detail": detail})
                print(("  ✅ " if ok else "  × ") + name + (f" — {detail}" if detail else ""))

            await cdp.emulate()
            # 12-04：预算归到概览页读数摘要（不再是变体页）；A/B 在概览页验归属与读数
            await cdp.go(base + "/?asset=" + quote(a.asset) + "&tab=overview")
            ok = await cdp.wait("!!window.__viewerReady && !!document.getElementById('vBudget')", 30)
            budget = await ev("""(() => {
              const e=document.getElementById('vBudget');
              if(!e) return { hidden:true, txt:'', nums:[], inSummary:false };
              return { hidden:e.hidden, txt:e.textContent.replace(/\\s+/g,' ').trim(),
                       nums:[...e.querySelectorAll('.vb-grid b')].map(x=>x.textContent.trim()),
                       inSummary:!!e.closest('.home-lower') };
            })()""")
            check("A 预算汇总条渲染出四项读数（概览页读数摘要内）", ok and len(budget["nums"]) == 4
                  and "入场预算" in budget["txt"] and budget["inSummary"],
                  f"nums={budget['nums']}, inSummary={budget['inSummary']}")

            st = http_json(base + "/api/status")
            aa = next((x for x in st["assets"] if x["dir"] == a.asset), None)
            tri_txt = f"{aa['tri']:,}" if aa and aa.get("tri") else None
            check("B 预算三角面与 status.json 一致", bool(tri_txt) and tri_txt in budget["txt"],
                  f"expect={tri_txt}")

            # C/D/E 在变体页：通过标题栏 tab 切过去（不重开页面，保持同一会话）
            await ev("document.querySelector('[data-testid=vw-tab-variant]').click()")
            await cdp.wait("!!document.getElementById('variantGrid')", 15)
            await asyncio.sleep(0.6)
            # 切到分件预期 tab
            await ev("document.querySelector('[data-testid=vw-variant-tab-parts]').click()")
            await asyncio.sleep(1.2)
            # 列按表头名定位，不按位置：4c83726 在「顶点」前插了「处置」列，写死 children[7]/[3]
            # 曾因此错位（C/D 假红）。行认 tr[data-part]（隐式 tbody 也含表头行）。
            part = await ev("""(() => {
              const t=document.querySelector('#partBody table.pt');
              if(!t) return {err:'no table'};
              const h=[...t.querySelectorAll('th')].map(x=>x.textContent.trim());
              const iSpan=h.indexOf('跨度'), iBnd=h.indexOf('边界');
              const trs=[...t.querySelectorAll('tbody tr[data-part]')];
              const spans=trs.map(r=>r.children[iSpan]?.textContent.trim()||'');
              const bnds=trs.map(r=>r.children[iBnd]?.getAttribute('style')||'');
              const bndTitles=trs.map(r=>r.children[iBnd]?.getAttribute('title')||'');
              return { heads:h, n:trs.length, spans, bnds, bndTitles,
                       body:document.getElementById('partBody').textContent.replace(/\\s+/g,' ') };
            })()""")
            check("C 分件表有跨度列且标出长壳", "跨度" in part.get("heads", [])
                  and any("⚠" in s for s in part.get("spans", [])),
                  f"heads={part.get('heads')}, flagged={sum('⚠' in s for s in part.get('spans', []))}")
            check("D 边界边列有色阶且给出开壳预警",
                  any("color" in s for s in part.get("bnds", []))
                  and any("边界边/顶点" in x for x in part.get("bndTitles", [])),
                  f"colored={sum('color' in s for s in part.get('bnds', []))}")

            # 3D tab 的高度带模式指导栏
            await ev("document.querySelector('[data-testid=vw-variant-tab-3d]').click()")
            await asyncio.sleep(1.0)
            await ev("document.querySelector('[data-testid=vw-vmode-band]').click()")
            await asyncio.sleep(0.3)
            guide = await ev("document.getElementById('vGuide').textContent.replace(/\\s+/g,' ').trim()")
            check("E 高度带指导栏按跨度给处置", "跨 ≥3 身高带" in guide and "heat" in guide,
                  guide[:100])

            await cdp.shot(os.path.join(str(reports_root()), "tab_insights.png"))
            return checks

    checks = asyncio.run(run()) or checks
    bad = [c for c in checks if not c["ok"]]
    if a.json:
        # 这个脚本的 stdout 是人读的逐条清单，不是 JSON：落盘走 echo=False，别把
        # 两套格式混在同一路输出里（机器读文件、人读终端）。
        emit_json({"verdict": "PASS" if not bad else "FAIL", "checks": checks}, a.json, echo=False)
    print(f"\n[tab_insights_check] {len(checks)-len(bad)}/{len(checks)} PASS")
    for c in bad:
        print("  × " + c["name"] + " — " + c["detail"])
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
