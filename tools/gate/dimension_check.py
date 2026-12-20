"""验证资产次级维度选择器（docs/159）：服装/生成源从 status 派生、切服装联动封面角标、
参考图推测图不串台、URL 深链可复现、台账主档仍 12 项不变。

用法：python _rigcheck/tools/gate/dimension_check.py
只读浏览器交互，截图落 reports/dimension_*.png，JSON 结果打 stdout。
"""
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import asyncio
import os, sys, time, json, argparse
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tools.viewer.cdp_harness import cdp_session, http_json, HERE   # 样板单源见 docs/221
from rigcheck_util import ensure_utf8_stdio, emit_json   # docs/143 修复 #6（GBK 控制台 print ✓⚠→ 会抛）
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from tools.part import target_pick  # 默认查哪一件从 status.json 派生（docs/1017）
ensure_utf8_stdio()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default=target_pick.pick("first_multi_outfit"))
    ap.add_argument("--multi-gen-asset", default=target_pick.pick("multi_gen_single_outfit"))
    ap.add_argument("--serve-port", type=int, default=8211)
    ap.add_argument("--cdp-port", type=int, default=9231)
    ap.add_argument("--json", default=None, help="结果 JSON 落盘路径（给了就写；stdout 照旧）")
    a = ap.parse_args()

    async def run():
        async with cdp_session(a.serve_port, a.cdp_port, prefix="dim") as cdp:
            ev = cdp.ev

            async def shot(name):
                return await cdp.shot(os.path.join(str(reports_root()), "dimension_" + name + ".png"))

            await cdp.emulate()
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=overview")
            ok = await cdp.wait("!!window.__viewerReady && !!document.querySelector('.hero-visual img')", 30)
            if not ok:
                return {"verdict": "FAIL", "reason": "页面未就绪"}

            # force=1 会同步重跑 run.py status（实测 11~12s），http_json 默认 3s 必超时 → 显式放宽
            status = http_json(f"http://127.0.0.1:{a.serve_port}/api/status?force=1", timeout=120)
            ass = next(x for x in status["assets"] if x["dir"] == a.asset)
            out_names = [o["name"] for o in ass.get("outfits", [])]
            # 服装名一律从 status 派生，不写字面量。12-05 那轮服饰改名（和服→私服 /
            # 校服→制服 / 居家服→寝間着 / 神刀服→刀服）之后，写字面量的检查会整段判红，
            # 而坏的其实是判据不是功能——改名不该让检查失效，该让它跟着数据变。
            # 「当前服装」不一定是 out_names[0]：改名后默认服装的 refs/art 指向了私服，
            # 页面首屏直接落在私服上（before.tag = 「私服 · 设计基准」）。所以一切以页面
            # 上 outfitSel 的实际值为准，不能拿清单首位去猜。
            # 选择器选项 = 按当前服装过滤后的生成源（app.js genOptions()：g.outfit 空或 == curOutfit）。
            # gen_names 必须等页面报出当前服装后再算——见下面 pick 之后。

            # ① 多服装资产：两个选择器出现且选项来自派生清单
            pick = await ev("""(() => {
              try {
                const o=document.getElementById('outfitSel'), g=document.getElementById('genSel');
                return { outfitShown: !document.getElementById('dimOutfitWrap').hidden,
                  genShown: !document.getElementById('dimGenWrap').hidden,
                  outfits: o ? [...o.options].map(x=>x.value) : [],
                  gens: g ? [...g.options].map(x=>x.value) : [],
                  sel: o ? o.value : null };
              } catch(e) { return {error:String(e)}; }
            })()""")
            geom = await ev("""(() => {
              try {
                const r = document.getElementById('dimPick').getBoundingClientRect();
                const s = document.getElementById('outfitSel').getBoundingClientRect();
                return { pickW: Math.round(r.width), pickH: Math.round(r.height),
                         selW: Math.round(s.width), selH: Math.round(s.height),
                         inView: r.top >= 0 && r.bottom <= innerHeight };
              } catch(e) { return {error:String(e)}; }
            })()""")
            multi_ok = (len(out_names) > 1 and pick["outfitShown"]
                        and pick["outfits"] == out_names
                        and geom.get("selW", 0) > 40 and geom.get("inView") is True)
            # 双分支覆盖：无 gen 的服装 → 选择器隐藏（本段）；「多源显示+选项匹配」分支由 ⑥ 鞍马小春覆盖
            cur = pick.get("sel")
            gen_names = [g["name"] for g in ass.get("generations", [])
                         if not g.get("outfit") or g.get("outfit") == cur]
            # 目标服装必须「自证」：art 就落在自己同名目录下，否则 ③ 的「不得串味」判据
            # 没有意义——改名过渡期 常服 的 art 仍指向 私服/，拿它当目标必红，而红的是数据不是功能。
            alt = next((o["name"] for o in ass.get("outfits", [])
                        if o.get("name") != cur and o.get("has_art")
                        and (o.get("art") or "").startswith(o["name"] + "/")), None) \
                or next((o["name"] for o in ass.get("outfits", [])
                         if o.get("name") != cur and o.get("has_art")), None) \
                or next((n for n in out_names if n != cur), None)
            gen_ok = ((len(gen_names) < 2 and not pick["genShown"])
                      or (len(gen_names) >= 2 and pick["genShown"] is True
                          and pick["gens"] == gen_names))

            # ② 切服装：角标文案与图片跟着变
            before = await ev("""(() => ({ tag: document.querySelector('.hero-basis span')?.textContent,
                src: document.querySelector('.hero-basis img')?.getAttribute('src') }))()""")
            # 用占位符替换，别在 f-string 里跟 JS 的 {} 打架
            js_switch = """(() => { const o=document.getElementById('outfitSel'); o.value='@@ALT@@';
                o.dispatchEvent(new Event('change',{bubbles:true})); })()""".replace("@@ALT@@", alt or "")
            await ev(js_switch)
            await asyncio.sleep(0.5)
            after = await ev("""(() => ({ tag: document.querySelector('.hero-basis span')?.textContent,
                src: document.querySelector('.hero-basis img')?.getAttribute('src'),
                url: location.search }))()""")
            # before 可能整段无角标：默认服装（常服）has_art=False 时 app.js 根本不渲染 .hero-basis，
            # returnByValue 会丢掉 undefined 键 → 必须 .get（2026-12-02 数据侧后移，非重构回归：
            # fe0d666 旧脚本在今日数据上崩在同一行）。判据不变：切到和服后角标出现且含「和服」。
            switch_ok = alt is not None and (alt in (after['tag'] or '')
                         and after['tag'] != before.get('tag')
                         and 'outfit=' in (after['url'] or ''))
            await shot("outfit_switch")

            # ③ 参考图页：页内服装 tab 行已删（docs/159），服装由页头选择器单一驱动；
            #    切到和服后显示的图必须全属和服，常服图不得串入。
            await ev("document.querySelector('#rail button[data-tab=refimg]').click()")
            await asyncio.sleep(0.6)
            ref = await ev("""(() => {
              const tabs=[...document.querySelectorAll('[data-outfit-tab]')].map(b=>b.dataset.outfitTab);
              const rels=[...document.querySelectorAll('.ref-figure figcaption span[title]')]
                .map(s=>s.getAttribute('title')||'');
              const imgs=[...document.querySelectorAll('.ref-figure img')].map(i=>{
                const b=i.getBoundingClientRect();
                return { alt:i.getAttribute('alt')||'', nw:i.naturalWidth, nh:i.naturalHeight,
                         w:Math.round(b.width), h:Math.round(b.height) };
              });
              return { tabs, nfigs: rels.length, rels, imgs,
                       sel: document.getElementById('outfitSel')?.value };
            })()""")
            ref_ok = (alt is not None and len(ref['tabs']) == 0 and ref['sel'] == alt
                      and ref['nfigs'] > 0 and all(alt in r for r in ref['rels'])
                      and not any(cur in r for r in ref['rels']))
            # 横版图（三视图 2048x1152）渲染比例应跟随原图，不被 170px 竖框压成细条
            sheet = next((i for i in ref['imgs'] if '三视图' in i['alt'] and i['nw'] > 0), None)
            ratio_ok = bool(sheet) and abs(sheet['w']/sheet['h'] - sheet['nw']/sheet['nh']) < 0.15
            await shot("refimg_clean")

            # ④ 深链复现：带 ?outfit=和服 重新加载，选择器与角标应回到和服
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=overview&outfit={quote(alt or '')}")
            await asyncio.sleep(1.2)
            deep = await ev("""(() => ({ sel: document.getElementById('outfitSel')?.value,
                tag: document.querySelector('.hero-basis span')?.textContent }))()""")
            deep_ok = alt is not None and deep['sel'] == alt and alt in (deep['tag'] or '')

            # ⑤ 台账主档不炸：仍 12 项
            await ev("document.querySelector('#rail button[data-tab=ledger]').click()")
            await asyncio.sleep(0.5)
            cards = await ev("document.querySelectorAll('.acard').length")
            ledger_ok = cards == len(status["assets"])

            # ⑥ 真实双生成源资产：选择器出现 + 选项来自派生清单 + 切换进 URL
            mg = next((x for x in status["assets"] if x["dir"] == a.multi_gen_asset), None)
            mg_names = [g["name"] for g in (mg or {}).get("generations", [])]
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.multi_gen_asset)}&tab=overview")
            await asyncio.sleep(1.2)
            mg_pick = await ev("""(() => {
              try { const g=document.getElementById('genSel');
                return { shown: !document.getElementById('dimGenWrap').hidden,
                  opts: g ? [...g.options].map(x=>x.value) : [] };
              } catch(e) { return {error:String(e)}; } })()""")
            if len(mg_names) > 1:
                await ev("""(() => { const g=document.getElementById('genSel');
                    g.value=g.options[1].value; g.dispatchEvent(new Event('change',{bubbles:true})); })()""")
                await asyncio.sleep(0.4)
            mg_url = await ev("location.search")
            mg_ok = (len(mg_names) > 1 and mg_pick.get("shown") is True
                     and mg_pick.get("opts") == mg_names and "gen=" in (mg_url or ""))
            await shot("multi_gen")

            # ⑦ 变体页按生成源过滤：两源各自登记自有变体（2026-12-01 起 GLB 也登记，tripo 不再是"无 .obj 变体"）
            await ev("document.querySelector('#rail button[data-tab=variant]').click()")
            await asyncio.sleep(1.0)
            v_hunyuan = await ev("""(() => ({ n: document.querySelectorAll('.vcard').length,
                note: (document.querySelector('#variantGrid .guide')?.textContent||'').trim().slice(0,80),
                names: [...document.querySelectorAll('.vcard .nm')].map(x=>x.textContent) }))()""")
            await ev("""(() => { const g=document.getElementById('genSel'); g.value='tripo3d-p2';
                g.dispatchEvent(new Event('change',{bubbles:true})); })()""")
            await asyncio.sleep(1.0)
            v_tripo = await ev("""(() => ({ n: document.querySelectorAll('.vcard').length,
                note: (document.querySelector('#variantGrid .guide')?.textContent||'').trim().slice(0,80),
                names: [...document.querySelectorAll('.vcard .nm')].map(x=>x.textContent) }))()""")
            # 判据换成结构性事实：两源各自有卡片，且卡片集合随生成源变化。
            # 原来判 guide 文案里有没有「生成源」「登记」——那段 guide 在 Blender 缺失时会被
            # 环境告警顶掉（实测 note = 「⚠ Blender 未找到…」），判据随环境抖动，测的不是过滤。
            v_ok = (v_hunyuan["n"] >= 1 and v_tripo["n"] >= 1
                    and sorted(v_hunyuan["names"]) != sorted(v_tripo["names"]))
            await shot("variant_filtered")

            errors = await ev("(window.__vlog?window.__vlog():[]).length")
            # v_ok 原来算完就丢——变体过滤真挂了 verdict 也照样 PASS（死判据）。
            verdict = "PASS" if all([multi_ok, gen_ok, switch_ok, ref_ok, ratio_ok, deep_ok,
                                     ledger_ok, mg_ok, v_ok, not errors]) else "FAIL"
            return {"verdict": verdict, "outfits": out_names, "gens": gen_names,
                    "picker": pick, "geom": geom, "before": before, "after": after, "ref": ref,
                    "deep": deep, "ledger_cards": cards, "errors": errors,
                    "multi_gen": {"names": mg_names, "picker": mg_pick, "url": mg_url},
                    "variant_filter": {"hunyuan": v_hunyuan, "tripo": v_tripo},
                    "checks": {"multi_outfit": multi_ok, "single_gen_hidden": gen_ok,
                               "switch_basis": switch_ok, "refimg_no_cross": ref_ok,
                               "landscape_ratio": ratio_ok,
                               "deeplink": deep_ok, "ledger_stable": ledger_ok,
                               "multi_gen": mg_ok, "variant_filter": v_ok}}

    result = asyncio.run(run())
    emit_json(result, a.json)


if __name__ == "__main__":
    main()
