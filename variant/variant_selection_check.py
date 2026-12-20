"""验证「选版线索图表」在真浏览器里渲染的是落盘读数，不是前端现算。

    python _rigcheck\variant_selection_check.py [--asset ...] [--gen ...] [--serve-port ...]

只读 CDP 交互；截图落 reports/variant_selection_check.png，结果 JSON 打 stdout。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

import argparse
import asyncio
import json
import os
import sys
from urllib.parse import quote
from tools.viewer.cdp_harness import cdp_session, HERE   # 样板单源见 docs/221
from rigcheck_util import emit_json
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from tools.part import target_pick  # 默认查哪一件从 status.json 派生（docs/1017）


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default=target_pick.pick("max_parts"))
    ap.add_argument("--gen", default="居家服·tripo3d-p2")
    ap.add_argument("--outfit", default="居家服")
    ap.add_argument("--serve-port", type=int, default=8212)
    ap.add_argument("--cdp-port", type=int, default=9233)
    ap.add_argument("--json", default=None, help="结果 JSON 落盘路径（给了就写；stdout 照旧）")
    a = ap.parse_args(argv)

    async def run():
        async with cdp_session(a.serve_port, a.cdp_port, prefix="sel") as cdp:
            # 本页判据靠异常即失败；awaitPromise 保持旧口径 False
            async def ev(expr):
                return await cdp.ev(expr, await_promise=False, on_error="raise")

            # 走根路径（viewer_serve 302 到 index.html 并保留 query，docs/150）。
            # 首次导航偶发 readiness 竞态（status 缓存未热），重试最多 3 次——
            # 每轮都重新 navigate，而不是在旧执行上下文里干等。
            url = (f"http://127.0.0.1:{a.serve_port}/"
                   f"?asset={quote(a.asset)}&tab=variant&vtab=data"
                   f"&outfit={quote(a.outfit)}&gen={quote(a.gen)}")
            ok = False
            for _ in range(3):
                await cdp.go(url)
                await asyncio.sleep(1.0)
                ok = await cdp.wait("!!(window.__viewerReady && window.__V) && "
                                    "!!document.querySelector('[data-testid=\"vw-variant-selection-row\"]')",
                                    10)
                if ok:
                    break
            if not ok:
                dbg = {"pass": False, "error": "选版图表行未出现",
                       "href": await ev("location.href"),
                       "ready": await ev("!!window.__viewerReady"),
                       "rows": await ev("document.querySelectorAll('[data-testid=\"vw-variant-selection-row\"]').length"),
                       "vlog": await ev("typeof window.__vlog === 'function' ? JSON.stringify(window.__vlog()) : ''")}
                p = os.path.join(str(reports_root()), "variant_selection_fail.png")
                await cdp.shot(p)
                dbg["screenshot"] = p
                return dbg
            got = await ev("""(() => {
              const rows = [...document.querySelectorAll('[data-testid="vw-variant-selection-row"]')];
              return {
                title: document.querySelector('#variantSelectionTitle')?.innerText || '',
                baseline: document.querySelector('.sel-baseline')?.innerText || '',
                caveat: document.querySelector('.sel-foot')?.innerText || '',
                rows: rows.length,
                names: rows.slice(0, 4).map(r => r.dataset.name),
                firstRank: rows[0]?.innerText.split('\\n')[0] || '',
                bars: rows.slice(0, 4).map(r => r.querySelector('.sel-bar')?.style.width || ''),
                errors: (typeof window.__vlog === 'function' ? window.__vlog() : []).filter(x => x.ok === false)
              };
            })()""")
            await ev("document.getElementById('variantSelection').scrollIntoView({block:'start'})")
            await asyncio.sleep(0.3)
            p = os.path.join(str(reports_root()), "variant_selection_check.png")
            await cdp.shot(p)
            got["screenshot"] = p
            got["pass"] = bool(got["rows"] >= 4 and "候选基准版" in got["baseline"]
                               and "v4" in got["names"][0] and not got["errors"])
            return got

    try:
        result = asyncio.run(run())
    except SystemExit as e:   # 旧口径：serve/CDP 未就绪返回 JSON（退出码仍 1），不外泄成裸 stderr
        result = {"pass": False, "error": str(e.code)}
    emit_json(result, a.json)
    return 0 if result.get("pass") else 1


if __name__ == "__main__":
    sys.exit(main())
