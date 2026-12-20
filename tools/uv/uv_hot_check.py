"""验证 UV 热区定位（165）：身高带投影、报告切换、点选详情、指导文案、空态隐藏。

用法：python _rigcheck/uv_hot_check.py [--asset 千恋万花-丛雨] [--serve-port 9000]
只读浏览器交互，截图落 _rigcheck/reports/uv_hot_*.png，结果 JSON 打 stdout。

退出码：0 PASS / 1 FAIL（业务不过）/ 2 UNKNOWN（F 段没量到——页面未就绪或 JS 异常，
不是"面板没隐藏"；R38-F74 原把这种环境超时判成业务假红）。
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import asyncio
import os, sys, json, argparse
from urllib.parse import quote

from tools.viewer.cdp_harness import cdp_session, HERE   # 样板单源见 docs/221
from rigcheck_util import ensure_utf8_stdio   # docs/143 修复 #6（GBK 控制台 print ✓⚠→ 会抛）
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
ensure_utf8_stdio()


def judge_empty_state(env_ready, sample):
    """F 段判据：无热区读数资产（蕾娜）必须隐藏面板 —— 返回 (ok, detail, env_blocked)。

    env_blocked=True 表示**没拿到业务读数**（等就绪超时 / 取值 JS 异常 / 谓词过了但脚本内
    ready=false），属环境问题，不能算"面板该隐藏却没隐藏"的业务 FAIL（R38-F69/F74）。
    要求 sample 是 dict，是因为 `cdp.ev` 在 JS 抛错时返回 None（默认 on_error="value"），
    旧代码直接 `empty["ready"]` → TypeError: 'NoneType' is not subscriptable。
    """
    if not env_ready:
        return False, "页面未就绪（等 __viewerReady 超时：环境/首载问题，不是面板行为）", True
    if not isinstance(sample, dict):
        return False, f"取值不是 dict（{type(sample).__name__}）", True
    if "__error__" in sample:
        return False, "取值 JS 异常：" + str(sample["__error__"])[:160], True
    if not sample.get("ready"):
        return False, ("谓词过了但脚本内 ready=false：" +
                       json.dumps(sample, ensure_ascii=False)[:160]), True
    hidden = bool(sample.get("hidden"))
    return hidden, json.dumps(sample, ensure_ascii=False), False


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

            png = os.path.join(str(reports_root()), "uv_hot.png")
            await cdp.shot(png)

            # 空态：无 UV 读数的资产应隐藏热区面板（蕾娜 reports=0）
            # R38-F69/F74：原 `sleep(2.5)` 不等就绪 + 取值直接下标（JS 抛错时 ev 返回 None
            # → TypeError 崩、连 VERDICT 都打不出，且"没就绪"被当"面板没隐藏"的假红）。
            await cdp.go(f"http://127.0.0.1:{a.serve_port}/?asset={quote('千恋万花-蕾娜')}&tab=uv")
            f_ready = await cdp.wait("!!window.__viewerReady", 30)
            f_sample = None
            if f_ready:
                f_sample = await ev("""(() => ({
                  ready: !!window.__viewerReady,
                  hidden: document.getElementById('uvHot').hidden
                }))()""", on_error="dict")
            ok_f, detail_f, env_blocked = judge_empty_state(f_ready, f_sample)
            check("F 无热区读数资产隐藏面板", ok_f, detail_f)

            failed = [c for c in checks if not c["ok"]]
            if not failed:
                verdict = "PASS"
            elif env_blocked and len(failed) == 1:
                verdict = "UNKNOWN"     # 没量到 ≠ 业务不过（R38-F74）
            else:
                verdict = "FAIL"
            return {"checks": checks, "verdict": verdict}

    result = asyncio.run(run())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("VERDICT:", result["verdict"])
    return {"PASS": 0, "FAIL": 1}.get(result["verdict"], 2)


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
