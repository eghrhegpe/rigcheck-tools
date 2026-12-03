"""验证 UV 热区定位（165）：身高带投影、报告切换、点选详情、指导文案、空态隐藏。

用法：python _rigcheck/uv_hot_check.py [--asset 千恋万花-丛雨] [--serve-port 9000]
只读浏览器交互，截图落 _rigcheck/reports/uv_hot_*.png，结果 JSON 打 stdout。
"""
import asyncio
import os, sys, json, argparse
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp_harness import cdp_session, HERE   # 样板单源见 docs/221
from rigcheck_util import ensure_utf8_stdio   # docs/143 修复 #6（GBK 控制台 print ✓⚠→ 会抛）
ensure_utf8_stdio()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default="千恋万花-丛雨")
    ap.add_argument("--serve-port", type=int, default=9000)
    ap.add_argument("--cdp-port", type=int, default=9251)
    a = ap.parse_args()

    async def run():
        # 本脚本不自起 serve，指到 --serve-port（默认 9000）上已在跑的控制台
        async with cdp_session(a.serve_port, a.cdp_port, with_serve=False, prefix="uvhot") as cdp:
            ev = cdp.ev
            checks = []
            def check(name, ok, detail=""):
                checks.append({"name": name, "ok": bool(ok), "detail": detail})
                print(("  ✅ " if ok else "  × ") + name + (f" — {detail}" if detail else ""))

            await cdp.emulate()
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=uv")
            ok = await cdp.wait("!!window.__viewerReady && !document.getElementById('uvHot').hidden "
                                "&& document.querySelectorAll('[data-testid=vw-uv-hot-pt]').length > 0", 30)
            n_pts = await ev("document.querySelectorAll('[data-testid=vw-uv-hot-pt]').length")
            check("A UV 页热区面板渲染出投影点", ok, f"ready={ok}, pts={n_pts}")

            shell = await ev("""(() => ({
              hidden: document.getElementById('uvHot').hidden,
              srcBtns: document.querySelectorAll('[data-testid=vw-uv-hot-srcbtn]').length,
              pts: document.querySelectorAll('[data-testid=vw-uv-hot-pt]').length,
              src: document.getElementById('uvHotSrc').textContent.trim(),
              detail: document.getElementById('uvHotDetail').textContent.trim(),
              tip: document.querySelector('#uvHotDetail .uv-hot-tip')?.textContent.trim() || ''
            }))()""")
            check("B 默认报告有 src 标注与详情", shell["srcBtns"] >= 1 and shell["pts"] >= 3
                  and "中位" in shell["src"] and "选中热区" in shell["detail"],
                  f"srcBtns={shell['srcBtns']} pts={shell['pts']}")
            # C 的关键词跟着 139 五轮的三问处置文案改：旧列表（平涂/取色/部位/扩 UV）
            # 对应的是「拿 verdict 串正则猜」那版措辞，现在文案出自 UV_DISPOSE[code]，
            # 判据不变——必须同时给出**部位**与**处置**。
            DISPOSE_KW = ("平涂", "取色", "扩 UV", "留档", "known_limits", "单图集",
                          "draw call", "不受限", "重跑", "回生成端")
            BAND_KW = ("脚", "腿", "臀", "胸", "腰", "颈", "肩", "头", "顶")
            check("C 指导文案含部位与处置", any(k in shell["tip"] for k in DISPOSE_KW)
                  and any(k in shell["tip"] for k in BAND_KW), shell["tip"][:90])

            # 点第二个投影点 → 详情切换
            before = shell["detail"]
            await ev("document.querySelectorAll('[data-testid=vw-uv-hot-pt]')[1].click()")
            await asyncio.sleep(0.4)
            picked = await ev("""(() => ({
              detail: document.getElementById('uvHotDetail').textContent.trim(),
              onIdx: [...document.querySelectorAll('[data-testid=vw-uv-hot-pt]')]
                     .findIndex(e => e.classList.contains('on'))
            }))()""")
            check("D 点选热区切换详情与高亮", picked["onIdx"] == 1 and picked["detail"] != before,
                  f"onIdx={picked['onIdx']}")

            # 多报告切换（丛雨有 textured + sym_animated 两份）
            if shell["srcBtns"] >= 2:
                await ev("document.querySelectorAll('[data-testid=vw-uv-hot-srcbtn]')[1].click()")
                await asyncio.sleep(0.4)
                switched = await ev("""(() => ({
                  src: document.getElementById('uvHotSrc').textContent.trim(),
                  pts: document.querySelectorAll('[data-testid=vw-uv-hot-pt]').length,
                  on: document.querySelectorAll('[data-testid=vw-uv-hot-srcbtn].on').length
                }))()""")
                check("E 切换报告更新热区", switched["on"] == 1 and switched["pts"] >= 3,
                      switched["src"][:70])
            else:
                check("E 切换报告更新热区", True, "单报告资产，跳过")

            png = os.path.join(HERE, "reports", "uv_hot.png")
            await cdp.shot(png)

            # 空态：无 UV 读数的资产应隐藏热区面板（蕾娜 reports=0）
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote('千恋万花-蕾娜')}&tab=uv")
            await asyncio.sleep(2.5)
            empty = await ev("""(() => ({
              ready: !!window.__viewerReady,
              hidden: document.getElementById('uvHot').hidden
            }))()""")
            check("F 无热区读数资产隐藏面板", empty["ready"] and empty["hidden"],
                  json.dumps(empty, ensure_ascii=False))

            return {"checks": checks, "verdict": "PASS" if all(c["ok"] for c in checks) else "FAIL"}

    result = asyncio.run(run())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("VERDICT:", result["verdict"])
    return 0 if result["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
