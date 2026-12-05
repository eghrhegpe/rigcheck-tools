"""验证渲染落点单一事实源（docs/158）：封面主图=3D 分色、设计基准降角标、清单字段完整。

用法：python _rigcheck/render_registry_check.py [--asset 千恋万花-丛雨] [--serve-port 8207]
只读浏览器交互，截图落 reports/render_registry_*.png，JSON 结果打 stdout。
"""
import asyncio
import os, sys, json, argparse
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp_harness import cdp_session, http_json, HERE   # 样板单源见 docs/221
from rigcheck_util import ensure_utf8_stdio, emit_json   # docs/143 修复 #6
ensure_utf8_stdio()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default="千恋万花-丛雨")
    ap.add_argument("--serve-port", type=int, default=8207)
    ap.add_argument("--cdp-port", type=int, default=9229)
    ap.add_argument("--json", default=None, help="结果 JSON 落盘路径（给了就写；stdout 照旧）")
    a = ap.parse_args()

    async def run():
        async with cdp_session(a.serve_port, a.cdp_port, prefix="rr") as cdp:
            ev = cdp.ev

            async def shot(name):
                return await cdp.shot(os.path.join(HERE, "reports", "render_registry_" + name + ".png"))

            await cdp.emulate()
            # 角标「设计基准」按当前服装取立绘（159）：默认服装常服无 art 时角标整段不渲染，
            # 而 basis_is_art 判的是「有基准图时它是立绘而非 _parts 分色」——在无 art 的服装下测必空。
            # 2026-12-02 起深链固定 ?outfit=和服（有登记基准立绘）；非 B1 重构回归（fe0d666 旧脚本同挂）。
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=overview&outfit={quote('和服')}")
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
            errs = await ev("(window.__vlog ? window.__vlog() : [])") or []

            checks = {
                "renders_api": len(roles) >= 6 and "design_basis" in roles and "cover" in roles,
                "cover_is_3d": bool(hero["mainSrc"] and "_parts" in hero["mainSrc"] and "front" in hero["mainSrc"]),
                "cover_matches_registry": bool(cover and hero["mainSrc"] and hero["mainSrc"].endswith(cover["url"])),
                "basis_is_art": bool(hero["basisShown"] and hero["basisSrc"] and "_parts" not in hero["basisSrc"]),
                "ledger_follows": ledger["coverCount"] >= 1 and ledger["hasVariantAttr"],
                "no_js_errors": len(errs) == 0,
            }
            return {"hero": hero, "ledger": ledger, "roles": roles,
                    "coverRegistry": cover["url"] if cover else None,
                    "errors": errs[:5], "checks": checks,
                    "verdict": "PASS" if all(checks.values()) else "FAIL",
                    "shots": [shota, shotl]}

    r = asyncio.run(run())
    emit_json(r, a.json)
    return 0 if r.get("verdict") == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
