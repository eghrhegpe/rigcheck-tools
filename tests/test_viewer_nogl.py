# -*- coding: utf-8 -*-
"""test_viewer_nogl.py — 没有 WebGL 时页面必须"照常启动 + 说清楚"，不许白屏

背景（2026-12-06，docs/1049 §六）：app.js 在模块顶层 `new THREE.WebGLRenderer()`，
无 GPU（--disable-gpu / 远端容器 / 关硬件加速）时抛 `Error creating WebGL context`，
ES module 求值中止 → 整页只剩外壳，看着像"没数据"。修复两层：
  1) stage3d.createStage 兜住构造异常，返回 {renderer:null, unavailable} 桩；
  2) app.js 在无 renderer 时不建渲染循环、不碰 renderer，并在 3D 区挂常驻提示 + 弹一次 toast。

静态项任何时候都跑；端到端项要浏览器 + 真数据，用 RIGCHECK_LIVE=1 触发（约 20s）。
"""
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
FAIL, N = [], [0]


def ok(name, cond):
    N[0] += 1
    if not cond:
        FAIL.append(name)


stage = (HERE / "defect_viewer/js/stage3d.js").read_text(encoding="utf-8")
core = (HERE / "defect_viewer/js/stage_core.js").read_text(encoding="utf-8")
app = (HERE / "defect_viewer/app.js").read_text(encoding="utf-8")
css = (HERE / "defect_viewer/viewer.css").read_text(encoding="utf-8")

# V1 抽取后：构造兜底/DPR/上下文监视收进 stage_core.js。守卫跟着实现走——
# 静态项对两个文件都查，行为契约（返回桩、不抛、resize 守卫）不变。
guarded = stage + "\n" + core

# —— 1) stage3d：构造必须被 try/catch 包住，且返回带 unavailable 的桩
ok("createStage 兜住 WebGLRenderer 构造异常",
   "try {\n    renderer = new THREE.WebGLRenderer" in guarded and "} catch (e) {" in guarded)
ok("renderer 失败时留 null + 原因（不抛出去）",
   "let renderer = null, unavailable = '';" in guarded and "unavailable = String(" in guarded)
ok("返回体带上 unavailable（调用方/测试能读出为什么）",
   bool(re.search(r"return \{[^}]*unavailable[^}]*\}", guarded)))
ok("设施先建、renderer 后建（无 GL 也要有 scene 可 add）",
   guarded.index("new THREE.Scene()") < guarded.index("new THREE.WebGLRenderer("))
ok("resize 不裸调 renderer.setSize", "if (renderer) renderer.setSize(w, h, false);" in guarded)
# 只认「有 renderer 才设 DPR」，不钉写法（`if (renderer) { … }` 与单行守卫等价）
ok("设备像素比只在有 renderer 时设",
   bool(re.search(r"if \(renderer\)[^\n]*\{?\s*\n?\s*renderer\.setPixelRatio\(", guarded))
   or "if (renderer) renderer.setPixelRatio(" in guarded)

# —— 2) app.js：无 GL 路径不碰 renderer
ok("模块级拿不到 renderer 时置 noWebGL", "const noWebGL = !renderer;" in app)
ok("渲染循环只在有 renderer 时启动", "if (renderer) renderer.setAnimationLoop(_renderLoop);" in app)
ok("退出 4 模对比时不裸调 renderer", "if (renderer) renderer.setScissorTest(false);" in app)
ok("帧计数在无 GL 时给 0 而不是抛", "(renderer ? renderer.info.render.calls : 0)" in app)
ok("3D 区有常驻提示节点", "note.id = 'noglNotice'" in app)
ok("提示文字说明是环境无 3D、不是没数据",
   "没有 WebGL" in app and "看板、读数、台账照常可用" in app)
ok("另弹一次 toast（形变页没打开也能看见）", "toast('3D 视图不可用" in app)
ok("aria-label 不再说「加载中」",
   "3D 视图不可用：当前环境没有 WebGL（读数与看板不受影响）" in app)
ok("提示条有样式", ".nogl-note" in css)
ok("提示条配色是告警黄而非红（不是错误态）", "240, 198, 116" in css)

# —— 3) 反例：干净实现必须没有「顶层裸 new WebGLRenderer」
ok("stage3d 顶层不再裸建 renderer（反例）",
   "const renderer = new THREE.WebGLRenderer(" not in stage)
ok("stage_core 构造必须 try/catch 包住（反例）",
   "try {\n    renderer = new THREE.WebGLRenderer" in core)

if FAIL:
    print("FAIL %d/%d:" % (len(FAIL), N[0]))
    for f in FAIL:
        print("  -", f)
    sys.exit(1)
print("PASS %d 项（静态）" % N[0])

if os.environ.get("RIGCHECK_LIVE") == "1":
    env = dict(os.environ)
    env.pop("CDP_GL", None)
    env["CDP_NO_GL"] = "1"    # 关键：真关掉 WebGL（含软件回落）。只 "不开 CDP_GL" 不够——
                              # 默认 spawn 仍会追加 SwiftShader，实测 webgl2 照样 true
    env["RIGCHECK_BROWSER"] = env.get("RIGCHECK_BROWSER", "/usr/local/bin/chromium")
    p = subprocess.run([sys.executable, str(HERE / "tools/viewer/home_shot.py"), "--asset", "千恋万花-丛雨",
                        "--out", "/tmp/test_nogl.png", "--viewport", "1280x900",
                        "--serve-port", "8195", "--cdp-port", "9226"],
                       capture_output=True, text=True, env=env, timeout=180)
    out = p.stdout + p.stderr
    ok("无 GL 端到端：截图脚本成功", p.returncode == 0)
    ok("无 GL 端到端：页面启动（选中生效=True 需要 __statP 存在）", "选中生效=True" in out)
    ok("无 GL 端到端：出图不是空壳（>150KB）",
       os.path.isfile("/tmp/test_nogl.png") and os.path.getsize("/tmp/test_nogl.png") > 150_000)

    # 页面内自证：提示节点在、契约对象在、渲染循环没被启动（renderCalls 恒 0 不是"没画面"）
    import asyncio
    from tools.viewer.cdp_harness import cdp_session

    async def _probe():
        async with cdp_session(8195, 9226, prefix="nogl", viewport=(1280, 900)) as cdp:
            await cdp.go("http://127.0.0.1:8195/?tab=defect")
            # 模块顶是 `await _statP`（/api/status 可能要现刷，5s+），ready 必须轮询不能睡死
            import time as _t
            t0 = _t.time()
            while _t.time() - t0 < 40:
                if await cdp.ev("window.__viewerReady===true"):
                    break
                await asyncio.sleep(0.5)
            await asyncio.sleep(1.0)
            return {
                "notice": await cdp.ev("!!document.getElementById('noglNotice')"),
                "ready": await cdp.ev("window.__viewerReady===true"),
                "calls": await cdp.ev("window.__V?window.__V.renderCalls():-1"),
            }
    old_ngl = os.environ.get("CDP_NO_GL")
    os.environ["CDP_NO_GL"] = "1"    # 探针用当前进程 spawn，必须同样关 GL（env 副本只给了子进程）
    try:
        r = asyncio.run(_probe())
    except Exception as e:
        r = {"err": str(e)}
    finally:
        if old_ngl is None:
            os.environ.pop("CDP_NO_GL", None)
        else:
            os.environ["CDP_NO_GL"] = old_ngl
    ok("无 GL 端到端：3D 区出现常驻提示节点", r.get("notice") is True)
    ok("无 GL 端到端：页面 ready（SPA 起来，不是白屏）", r.get("ready") is True)
    ok("无 GL 端到端：渲染循环未启动（renderCalls=0 且不抛）", r.get("calls") == 0)
    if FAIL:
        print("FAIL(LIVE):", FAIL)
        sys.exit(1)
    print("PASS 端到端 3 项")
