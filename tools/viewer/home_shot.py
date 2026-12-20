"""无头渲染资产控制台首页 → PNG（不弹 GUI、不靠人点选）。

为什么存在：控制台首页 defect_viewer 是纯 API 驱动的 SPA（app.js 顶是
`await _statP`，整页 UI 挂在 /api/status fetch 之后）。Edge 的
`--screenshot --virtual-time-budget` 快进定时器但**不等真实网络**，
永远截在「加载中/空态」——这是工具硬限制，不是项目缺陷。
正解是 CDP：起 headless Edge 带 --remote-debugging-port，轮询到
gasset.value == 目标资产（= fetch 已回 + 深链已选中 + renderHome 已跑）
再 captureScreenshot。深链走根路径 `/?asset=`，依赖 viewer_serve 的
302 保留 query（2026-11-30 修）。

依赖 websockets（本机已装）；缺了就提示，不强塞进 stdlib 编排器。
    python _rigcheck/home_shot.py --asset 千恋万花-丛雨 [--out x.png] [--tab overview]
"""
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import asyncio
import os, sys, time, json, argparse
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tools.viewer.cdp_harness import cdp_session, HERE   # 样板单源见 docs/221
from rigcheck_util import ensure_utf8_stdio, read_json  # noqa: E402
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
ensure_utf8_stdio()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", required=True, help="资产目录名（status.json 的 dir）")
    ap.add_argument("--tab", default="overview", help="首页阶段轴：overview/refimg/defect/...")
    ap.add_argument("--q", default="", metavar="K=V[&K=V]",
                    help="追加到深链的额外查询参数（194：?tab=ledger&sec=crit 这类子页深链）")
    ap.add_argument("--out", default="", help="PNG 落点，默认 reports/home_shot/<资产>_<tab>.png")
    ap.add_argument("--viewport", default="", metavar="WxH",
                    help="CSS 视口，如 1280x720；默认取 CDP_VIEWPORT 或 1500x1150。"
                         "系统缩放 125%% 的真实浏览器约 1280x720，出对照图请显式传本参数")
    ap.add_argument("--serve-port", type=int, default=8199)
    ap.add_argument("--cdp-port", type=int, default=9222)
    a = ap.parse_args()
    from tools.viewer.cdp_harness import parse_viewport
    vw, vh = parse_viewport(a.viewport or os.environ.get("CDP_VIEWPORT", ""))
    # R38-F73：默认名原为 home_shot_<资产>.png（不含 tab），同资产切 --tab=ledger 与
    # overview 会互相覆盖；且落 reports/ 根级 → 触发 toollint 规则 14 冻结名单（新增即红）。
    # 改为 reports/home_shot/<资产>_<tab>.png：文件名区分 tab + 落专用子目录（目录即归属）。
    out = a.out or os.path.join(str(reports_root()), "home_shot", f"{a.asset}_{a.tab}.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)

    async def run():
        async with cdp_session(a.serve_port, a.cdp_port, prefix="home",
                               viewport=(vw, vh)) as cdp:
            # 走根路径深链：/?asset=... 经 302（已修保留 query）落到 index.html?asset=...
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab={a.tab}"
                         + (("&" + a.q.lstrip("&")) if a.q else ""))
            ok = False; t0 = time.time()
            # 147 B3：选择器从 contract.json dom_ids 段取（不再裸写）。
            # 注意 dom_ids 的**值是 testid**（a11y/contract 靠 {k:k} 反查 id，本件不同）：
            # 6cd38f5 之后 gasset 的值已是 "vw-asset-select"，getElementById 恒 null → 本脚本曾恒 False。
            # 按 data-testid 属性查才是这份清单的正确用法。
            _tid = (read_json(os.path.join(HERE, "defect_viewer", "contract.json")).get("dom_ids") or {}).get("gasset", "vw-asset-select")
            while time.time() - t0 < 25:
                try:
                    if await cdp.ev("var e=document.querySelector('[data-testid=\"%s\"]');e?e.value:''" % _tid) == a.asset:
                        ok = True; break
                except Exception:
                    pass
                await asyncio.sleep(0.5)
            await asyncio.sleep(2.0)   # 立绘 img 加载
            await cdp.shot(out)
            return ok

    ok = asyncio.run(run())
    print(f"[home_shot] 选中生效={ok}  视口={vw}x{vh}  图={out}  {os.path.getsize(out)} bytes")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
