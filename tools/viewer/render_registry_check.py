"""验证渲染落点单一事实源（docs/158）：封面主图=3D 分色、设计基准降角标、清单字段完整。

用法：python _rigcheck/render_registry_check.py [--asset <资产目录名>] [--serve-port 8207]
只读浏览器交互，截图落 reports/render_registry_*.png，JSON 结果打 stdout。
"""
# path bootstrap: repo root + script dir (moved into tools/viewer)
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
from rigcheck_util import ensure_utf8_stdio, emit_json   # docs/143 修复 #6
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from tools.part import target_pick  # 默认查哪一件从 status.json 派生（docs/1017）
ensure_utf8_stdio()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default=target_pick.pick("first_multi_outfit"))
    ap.add_argument("--serve-port", type=int, default=8207)
    ap.add_argument("--cdp-port", type=int, default=9229)
    ap.add_argument("--json", default=None, help="结果 JSON 落盘路径（给了就写；stdout 照旧）")
    a = ap.parse_args()

    async def run():
        async with cdp_session(a.serve_port, a.cdp_port, prefix="rr") as cdp:
            ev = cdp.ev

            async def shot(name):
                return await cdp.shot(os.path.join(str(reports_root()), "render_registry_" + name + ".png"))

            await cdp.emulate()
            # 深链服装名从 status 派生（12-05：服饰改名 和服→私服 等，写死的名字会让整条
            # 检查指向一个不存在的服装，红得莫名其妙）。取「有登记立绘」的第一套：
            # 这条检查要测的正是「角标取到立绘而不是 _parts 分色」，无 art 的服装测不了。
            _st = http_json(f"http://127.0.0.1:{a.serve_port}/api/status?force=1", timeout=120)
            _ass = next((x for x in _st.get("assets", []) if x["dir"] == a.asset), {})
            _arts = [o["name"] for o in _ass.get("outfits", []) if o.get("has_art")]
            art_outfit = _arts[0] if _arts else None
            if not art_outfit:
                return {"verdict": "FAIL", "reason": f"{a.asset} 没有任何登记了立绘的服装，测不了角标"}
            # 角标「设计基准」按当前服装取立绘（159）：默认服装常服无 art 时角标整段不渲染，
            # 而 basis_is_art 判的是「有基准图时它是立绘而非 _parts 分色」——在无 art 的服装下测必空。
            # 2026-12-02 起深链固定 ?outfit=和服（有登记基准立绘）；非 B1 重构回归（fe0d666 旧脚本同挂）。
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=overview&outfit={quote(art_outfit)}")
            ok = await cdp.wait("!!window.__viewerReady && !!document.querySelector('.hero-visual img')", 30)
            if not ok:
                return {"ready": False, "error": "overview 页 3D 封面未就绪"}

            hero = await ev("""(() => {
              const main = document.querySelector('.hero-visual > img');
              const basis = document.querySelector('.hero-basis');
              const bi = basis && basis.querySelector('img');
              return {
                mainSrc: main ? decodeURI(main.getAttribute('src')) : null,
                mainAlt: main ? main.alt : null,
                basisShown: !!(basis && bi && bi.offsetWidth > 0),
                basisSrc: bi ? decodeURI(bi.getAttribute('src')) : null,
                basisLabel: basis ? basis.textContent.trim() : null,
              };
            })()""")
            shota = await shot("hero")

            # 台账缩略图：切到台账页，卡片首图应同为 3D 分色
            await ev("document.querySelector('#rail button[data-tab=ledger]').click()")
            await asyncio.sleep(0.8)
            ledger = await ev("""(() => {
              const imgs = [...document.querySelectorAll('.acard img.art')];
              const one = imgs.find(i => i.getAttribute('src') && i.getAttribute('src').includes('_parts'));
              return { total: imgs.length, coverCount: imgs.filter(i => decodeURI(i.src||'').includes('_parts')).length,
                       sample: one ? decodeURI(one.getAttribute('src')) : null,
                       hasVariantAttr: imgs.some(i => i.hasAttribute('data-variant')) };
            })()""")
            shotl = await shot("ledger")

            api = http_json(f"http://127.0.0.1:{a.serve_port}/api/status")
            asset = next((x for x in api["assets"] if x["dir"] == a.asset), None)
            roles = [r["role"] for r in (asset or {}).get("renders", [])]
            cover = next((r for r in (asset or {}).get("renders", []) if r["role"] == "cover"), None)
            # 登记里的 cover 可能是「登记了但图不存在」（url=None / available=false）——
            # 原来直接 endswith(cover["url"])，一遇 None 就 TypeError 崩掉，连 checks 都出不来。
            cover_url = (cover or {}).get("url")
            errs = await ev("(window.__vlog ? window.__vlog() : [])") or []

            checks = {
                "renders_api": len(roles) >= 6 and "design_basis" in roles and "cover" in roles,
                "cover_is_3d": bool(hero["mainSrc"] and "_parts" in hero["mainSrc"] and "front" in hero["mainSrc"]),
                "cover_matches_registry": bool(cover_url and hero["mainSrc"]
                                               and hero["mainSrc"].endswith(cover_url)),
                "basis_is_art": bool(hero["basisShown"] and hero["basisSrc"] and "_parts" not in hero["basisSrc"]),
                "ledger_follows": ledger["coverCount"] >= 1 and ledger["hasVariantAttr"],
                "no_js_errors": len(errs) == 0,
            }
            return {"hero": hero, "ledger": ledger, "roles": roles,
                    "coverRegistry": cover_url,
                    "coverRegistered": bool(cover), "coverAvailable": bool((cover or {}).get("available")),
                    "errors": errs[:5], "checks": checks,
                    "verdict": "PASS" if all(checks.values()) else "FAIL",
                    "shots": [shota, shotl]}

    r = asyncio.run(run())
    emit_json(r, a.json)
    return 0 if r.get("verdict") == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
