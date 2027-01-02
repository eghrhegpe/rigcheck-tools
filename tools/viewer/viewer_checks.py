"""查看器静态契约、JS 测试和 TypeScript 检查。"""
from __future__ import annotations
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__)))))
from paths_hash import REPO_ROOT, TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, write_json, run_capture  # noqa: E402

import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from rigcheck_tools import TOOLS

HERE = TOOL_REPO_ROOT


_RE_JS_FETCH = re.compile(r"""fetch\(\s*['"][^'"]*?/api/([a-z0-9\-]+)""")
# 194：前端也经 cachedJson('表','键','/api/x?…') 与模板串间接取数（obj-three/refimgs/critique 都是），
# 只认 `fetch(` 会把它们在「后端未被前端调用」里误报，更要命的是拼错的 URL 静默漏判。
# 名字后面允许 `?` 或直接闭合引号（覆盖 '/api/x' 、"/api/x" 、`/api/x?dir=` 三种写法）。
_RE_JS_API_LITERAL = re.compile(r"""['"`]/api/([a-z0-9\-]+)(?=[?'"`])""")
_RE_PY_ROUTE = re.compile(r"""p == ["']/api/([a-z0-9\-]+)["']""")
# 12-05 把 8 个 POST 端点搬进 `_POST_ROUTES` 字典派发后，只扫 `p == '/api/x'` 的旧正则
# 会把它们全判成「前端调用但后端没有」——契约闸自己先瞎了。字典键 + `_post_*` 值一起认。
_RE_PY_ROUTE_DICT = re.compile(r"""["']/api/([a-z0-9\-]+)["']\s*:\s*_post_""")
# 12-18：GET 端点也搬进 `_GET_ROUTES` 字典（a107c155 表驱动收敛），值是字符串 `'_get_xxx'`；
# 只认 `p == '/api/x'` 会把 15 个 GET 端点全判成「后端无此端点」。字典键 + `'_get_*'` 值一起认。
_RE_PY_ROUTE_GET_DICT = re.compile(r"""["']/api/([a-z0-9\-]+)["']\s*:\s*["']_get_""")
_RE_TESTID = re.compile(r"""data-testid=["']([^"']+)["']|setAttribute\(\s*['"]data-testid['"]\s*,\s*['"]([^"']+)['"]""")
_RE_URLPARAM = re.compile(r"""\b[qp]\.(?:get|set|delete)\(['"]([a-z0-9_]+)['"]""")


def _testids(text: str) -> list:
    """抽出页面里出现的全部 data-testid（两种写法都算：
    HTML 字面量 data-testid="x" 与 DOM API setAttribute('data-testid','x')）。"""
    return [(m.group(1) or m.group(2)) for m in _RE_TESTID.finditer(text)]


def _viewer_js_text() -> str:
    """查看器前端 JS 全部来源合并文本（app.js + defect_viewer/js/*.js）。
    拆分批次（2026-11-30，docs/166 后续）把代码外提进 js/ 子模块后，
    契约闸的 grep 面必须跟着覆盖全源——否则代码一搬就误判红。
    testid 字面量/生成点、URL 参数读写、fetch 端点、__V 与 snapshot、
    a11y 键盘与 js_patterns 五类证据都按「恰好出现在任一源」认定。"""
    d = HERE / "defect_viewer"
    parts = []
    if (d / "app.js").exists():
        parts.append((d / "app.js").read_text(encoding="utf-8", errors="replace"))
    for p in sorted((d / "js").glob("*.js")):
        parts.append(p.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts)


def _run_viewer_contract() -> int:
    """查看器前后端契约闸门（R13-F10）：前端 fetch 的 /api/* 必须都在 viewer_serve 里实现。
    缺端点=前端静默拿到 404/undefined（R12-F5 的「源码有、跑起来没有」同族）；
    后端多出来的端点只告警，不判红。"""
    py = HERE / TOOLS["viewer_serve"]["file"]
    js_all = _viewer_js_text()
    if not (js_all and py.exists()):
        print("[SKIP] 查看器文件缺失（defect_viewer js 源/viewer_serve.py）")
        return 0
    used = set(_RE_JS_FETCH.findall(js_all)) | set(_RE_JS_API_LITERAL.findall(js_all))
    pytext = py.read_text(encoding="utf-8", errors="replace")
    impl = (set(_RE_PY_ROUTE.findall(pytext)) | set(_RE_PY_ROUTE_DICT.findall(pytext))
            | set(_RE_PY_ROUTE_GET_DICT.findall(pytext)))
    missing = sorted(used - impl)
    # 动态消费的端点：前端不硬编码 /api/x 字面量，而是用后端下发的 URL（见 app.js
    # _variantCheapPreview 读 preview_url）。静态正则看不见，登记在这里避免误报闲置。
    idle_exempt = {"mesh-preview": "前端经后端下发的 preview_url 间接调用（app.js _variantCheapPreview）"}
    idle = sorted(set(impl - used) - set(idle_exempt))
    print(f"  前端 fetch {len(used)} 个 /api/*，后端实现 {len(impl)} 个")
    if idle:
        print(f"  · 后端未被前端调用：{', '.join(idle)}（只告警）")
    if missing:
        print(f"  × 前端调用但后端无此端点：{', '.join(missing)} → 改 viewer_serve 或删调用")
        return 1
    print("  ✅ 端点集合对齐")
    return 0


def _run_viewer_js_syntax() -> int:
    """查看器 JS 语法闸门：按 **ESM 目标** 校验 app.js 与 js/*.js（147 §五 B12）。

    为什么非要模块目标：`node --check defect_viewer/app.js` 按 CommonJS 解析，**ES module 的
    顶层重复绑定不会报错**——而那一类坏正好是「整站空白、界面无报错」：import 进来的名字与
    本文件顶层同名函数并存时，模块实例化直接中断（2026-12-01 实测：cache.js 导出的 `loadJson`
    撞上 app.js:55 的顶层 `loadJson`，变体页/UV/分件/参考图全空，tab_insights 从 5/5 掉到 0/5）。

    2026-12-07：原来每个文件起一次 `node --check`（35 次进程 ≈1.6s）。改成**一次 node 调用**，
    用 `vm.SourceTextModule` 逐份编译（只编译不执行、不 link，缺模块与顶层 await 都不会误红）。
    判定等价已做负例验证：顶层重复绑定 / 语法错 / 同文件同名函数 三例两种方式都报红，
    缺模块与顶层 await 两种都放行。
    """
    node = shutil.which("node") or shutil.which("node.exe")
    d = HERE / "defect_viewer"
    jdir = d / "js"
    files = [d / "app.js"] + (sorted(jdir.glob("*.js")) if jdir.is_dir() else [])
    files = [p for p in files if p.exists()]
    if not files:
        print("[SKIP] 找不到 defect_viewer JS 源")
        return 0
    if node is None:
        print("[SKIP] 本机无 node，跳过 ESM 语法校验（改动前后请手工按 .mjs 目标 check）")
        return 0

    script = """
import fs from "node:fs";
import vm from "node:vm";
const files = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const out = [];
for (const f of files) {
  try { new vm.SourceTextModule(fs.readFileSync(f, "utf8"), { identifier: f }); out.push([f, null]); }
  catch (e) { out.push([f, (e.name || "Error") + ": " + (e.message || "")]); }
}
console.log(JSON.stringify(out));
"""
    bad = []
    with tempfile.TemporaryDirectory() as td:
        sp = Path(td) / "esm_check.mjs"
        pp = Path(td) / "files.json"
        sp.write_text(script, encoding="utf-8")
        write_json(pp, [str(p) for p in files], ensure_ascii=True)
        r = run_capture([node, "--experimental-vm-modules", str(sp), str(pp)], encoding="utf-8", errors="replace")
        try:
            rows = json.loads((r.stdout or "").strip().splitlines()[-1])
        except (ValueError, IndexError):
            # 老 node 没有 vm.SourceTextModule → 退回逐文件 --check（慢但口径不变）
            rows = []
            for p in files:
                tmp = Path(td) / (p.stem + ".mjs")
                tmp.write_bytes(p.read_bytes())
                rr = run_capture([node, "--check", str(tmp)], encoding="utf-8", errors="replace")
                rows.append([str(p), None if rr.returncode == 0 else (rr.stderr or rr.stdout or "")])
        by_file = {Path(f).resolve(): msg for f, msg in rows}
        for p in files:
            msg = by_file.get(p.resolve())
            if msg:
                head = [l for l in str(msg).splitlines() if l.strip()][:3]
                bad.append((p.relative_to(HERE).as_posix(), head))

    for name, head in bad:
        print(f"  × {name} 不是合法 ES 模块：")
        for l in head:
            print(f"      {l[:160]}")
    print(f"  toollint/js-syntax：{len(files)} 个 JS 源 / ESM check 失败 {len(bad)}")
    if bad:
        print("    （顶层同名 = 模块实例化中断，页面全空且无报错；改名或走 import 别名，别只看不跑）")
        return 1
    return 0


def _run_viewer_js_tests() -> int:
    """查看器 JS 单测闸门（R38-F32）：node 直跑 `defect_viewer/js/*.test.mjs`。

    为什么要这道闸：`js/match.test.mjs` 自 2026-12-02 就在仓里（锁 matchAssetDefect 的四条
    复现路径），但**没有任何命令会跑它**——只靠人记得敲的测试和没有测试是同一件事，
    正是 R38 第十七批在打的「假覆盖」（报告在盘≠覆盖在跑）。
    色阶外提（`util.sevHex`）之所以值，前提也是它的单测真进闸：否则「抽出来可测」
    只是把闭包换成一个更没人看的文件。

    单测自报「N 通过 / M 失败」并以退出码收口，这里只按退出码判、把断言数汇总打印。
    本机无 node 时 SKIP 不判红（与 viewer_js_syntax 同口径）。
    """
    node = shutil.which("node") or shutil.which("node.exe")
    jdir = HERE / "defect_viewer" / "js"
    files = sorted(jdir.glob("*.test.mjs")) if jdir.is_dir() else []
    if not files:
        print("[SKIP] defect_viewer/js 下没有 *.test.mjs")
        return 0
    if node is None:
        print("[SKIP] 本机无 node，跳过查看器 JS 单测（手工：node defect_viewer/js/<x>.test.mjs）")
        return 0
    bad, n_pass = [], 0

    def _one(p):
        try:
            r = run_capture([node, str(p)], encoding="utf-8", errors="replace", timeout=120, cwd=str(REPO_ROOT))
            return (p, r.returncode, (r.stdout or "") + (r.stderr or ""))
        except subprocess.TimeoutExpired:
            return (p, 1, "超时 >120s")

    # 19 个测试件各起一次 node（1.4s 里大半是启动）；并发 4 条，输出按文件名顺序收集
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as ex:
        rows = list(ex.map(_one, files))
    for p, rc, out in rows:
        # 两种收尾口径都认：match.test.mjs 的英文「N pass / M fail」与中文「N 通过 / M 失败」
        m = re.search(r"(\d+)\s*(?:通过|pass)\s*/\s*(\d+)\s*(?:失败|fail)", out)
        if m:
            n_pass += int(m.group(1))
        if rc != 0:
            tail = [l for l in out.splitlines() if l.strip()][-4:]
            bad.append((p.name, tail))
    for name, tail in bad:
        print(f"  × {name} 失败：")
        for l in tail:
            print(f"      {l[:160]}")
    print(f"  toollint/viewer-js-tests：{len(files)} 个测试件 / {n_pass} 项断言 / 失败 {len(bad)}")
    return 1 if bad else 0


def _run_viewer_three_version() -> int:
    """three 版本单源：`defect_viewer/THREE_VERSION` 是 CI 与本机 vendor 的共同锁。

    2026-12-07 前本机 vendor 是 r161、CI 拉 0.187.0：页面在本地绿、CI 在另一版绿，
    两边都可能看不见对方的 API 漂移。现在版本号只写在 THREE_VERSION；CI 读它装包，
    本闸读 vendor 文件头 REVISION 对拍。缺 vendor 是环境未装（同 viewer_contract
    --boot-only 口径，SKIP 不判红），版本不一致才是真红。
    """
    d = HERE / "defect_viewer"
    vf = d / "THREE_VERSION"
    if not vf.exists():
        print("  × 缺 defect_viewer/THREE_VERSION（three 版本无单一来源）")
        return 1
    expected = vf.read_text(encoding="utf-8").strip()
    vendor = d / "vendor"
    rev = None
    for fn in ("three.core.js", "three.module.js"):
        p = vendor / fn
        if not p.exists():
            continue
        head = p.read_text(encoding="utf-8", errors="replace")[:65536]
        m = re.search(r"const REVISION\s*=\s*['\"](\d+)['\"]", head)
        if m:
            rev = m.group(1)
            break
    if rev is None:
        print(f"  [SKIP] vendor/three 未安装（锁 {expected}）；CI 会在前端依赖步装好")
        return 0
    # npm 的 three@0.187.0 → REVISION '187' 是中段，不是末段 0
    want = expected.split(".")[1] if re.fullmatch(r"\d+\.\d+\.\d+", expected) else expected.lstrip("r")
    if rev != want:
        print(f"  × three 版本漂移：THREE_VERSION={expected}（期望 r{want}） vs vendor REVISION=r{rev}")
        return 1
    print(f"  toollint/viewer-three-version：THREE_VERSION={expected} · vendor r{rev} ✓")
    return 0


def _find_tsc() -> list | None:
    """找 tsc：PATH 上的独立安装优先，其次走 npx（本仓无 package.json/node_modules）。"""
    tsc = shutil.which("tsc")
    if tsc:
        return [tsc]
    npx = shutil.which("npx")
    if npx:
        return [npx, "-y", "-p", "typescript@7", "tsc"]
    return None


def _run_viewer_tscheck() -> int:
    """查看器 js/ 类型检查（2026-12-04）：`tsc --checkJs` 只覆盖 `js/**`，app.js 与 vendor 不入范围。

    为什么不查 app.js：实测 2026-12-04，app.js 258KB / 255 条，其中 226 条是
    `dataset`/`checked`/`value` on Element 这类 DOM 类型缺省，17 条是 `let setAsset = () => {}`
    零参占位符；全量开 checkJs 的净效果是让人学会无视红字，与「假绿」是同一种病。
    js/ 那 11 个模块 106KB 只有 3 条，加类型是净收益——而且拆分越往后，新模块自动受检。

    本仓不装 node_modules：仓库里只有 tsconfig.json 与 js/globals.d.ts 两个源文件，
    tsc 由 npx 从本机缓存拉起（首次约 3s，之后秒级）。本机无 tsc/npx 时 SKIP，不判红。
    """
    cfg = HERE / "defect_viewer" / "tsconfig.json"
    if not cfg.exists():
        print("[SKIP] 没有 defect_viewer/tsconfig.json")
        return 0
    cmd = _find_tsc()
    if cmd is None:
        print("[SKIP] 本机无 tsc/npx，跳过 js/ 类型检查")
        print("    （手工跑：npx -y -p typescript@7 tsc -p _rigcheck/defect_viewer/tsconfig.json）")
        return 0
    try:
        r = run_capture(cmd + ["-p", str(cfg), "--pretty", "false"], cwd=str(REPO_ROOT), encoding="utf-8", errors="replace", timeout=180)
    except subprocess.TimeoutExpired:
        print("[SKIP] tsc 超时 >180s（首次拉包或网络慢），本次不判")
        return 0
    errs = [ln for ln in ((r.stdout or "") + (r.stderr or "")).splitlines() if "error TS" in ln]
    if not errs:
        n = len(list((HERE / "defect_viewer" / "js").glob("*.js")))
        print(f"  toollint/viewer-types：{n} 个 js/ 模块 / tsc --checkJs 0 错")
        return 0
    for ln in errs[:15]:
        print("  × " + ln.replace(str(REPO_ROOT) + "/", "")[:170])
    if len(errs) > 15:
        print(f"    …… 共 {len(errs)} 条，只列前 15")
    print(f"  toollint/viewer-types：{len(errs)} 条类型错误（改 JSDoc 标注或 js/globals.d.ts）")
    return 1


def _run_viewer_ai_contract() -> int:
    """查看器「AI 操作契约」闸门（152）：defect_viewer/contract.json 是清单的唯一存放处。

    判五件事，缺一即红：
      1. 清单里的静态 testid 在 index.html 中**恰好出现一次**（改名/漏打/重复都红）；
         例外：0 次时允许在 app.js 的 spec 数组里以字面量声明一次（`testid: 'vw-x'`），
         即「生成式静态」——164 起变体页 5 个 tab 由 V_TAB_SPECS 生成 DOM，字面量仍在代码里，
         运行时由 viewer_contract_check 按 static 清单逐个查活 DOM 兜住，契约强度不降；
      2. 清单里的动态 testid 在 app.js 中至少出现一次（生成代码删了就红）；
      3. 清单外的 testid（漂移）判红——契约的意义就是脚本敢照着写，漂了就等于契约失效；
      4. URL 参数双向对齐：清单里的要被读写，app.js 用到的不能是清单外的；
      5. window.__V 运行时 API（js_api 段）：成员在 `window.__V = {...}` 里定义、快照字段在
         snapshot() 里返回、全局量有写入点——运行时脚本靠它读数，改字段名不能只静默变 undefined。
    """
    cpath = HERE / "defect_viewer" / "contract.json"
    html = HERE / "defect_viewer" / "index.html"
    js = HERE / "defect_viewer" / "app.js"
    if not (cpath.exists() and html.exists() and js.exists()):
        print("[SKIP] 查看器契约文件缺失（contract.json / index.html / app.js）")
        return 0
    try:
        c = read_json(cpath)
    except Exception as e:
        print(f"  × contract.json 解析失败：{e}")
        return 1
    html_s = html.read_text(encoding="utf-8", errors="replace")
    # 拆分批次后证据可能在 js/ 子模块（spec 数组/快照/全局量），核对合并源（见 _viewer_js_text）
    js_s = _viewer_js_text()
    static = {k for k in c.get("static", {}) if not k.startswith("_")}
    dynamic = {k for k in c.get("dynamic", {}) if not k.startswith("_")}
    params = {k for k in c.get("url_params", {}) if not k.startswith("_")}
    problems = []

    html_ids = _testids(html_s)
    js_ids = _testids(js_s)
    # 静态 testid 的两条合法出处：写死在 index.html，或由 app.js 的 spec 数组生成（字面量声明一次）。
    # 「DOM 是生成的就当契约失效」是误判——脚本要的是这个 testid 一定在活 DOM 里，
    # 那件事由 viewer_contract_check 按 static 清单逐个查，比数源码字面量更硬。
    gen_static = []
    for tid in sorted(static):
        n = html_ids.count(tid)
        if n == 1:
            continue
        if n == 0:
            m = len(re.findall(r"testid\s*:\s*['\"]" + re.escape(tid) + r"['\"]", js_s))
            if m == 1:
                gen_static.append(tid)
                continue
            if m > 1:
                problems.append(f"静态 testid {tid} 在 app.js 的 spec 里声明了 {m} 次（应恰好 1 次）")
                continue
        problems.append(f"静态 testid {tid} 在 index.html 出现 {n} 次、app.js spec 声明 0 次"
                        f"（应恰好一处声明）")
    for tid in sorted(dynamic):
        if tid in js_ids:
            continue
        # 生成器把 testid 当参数传入时（outfit_scope.scopeNote(..., 'vw-x') 的模板里写的是
        # data-testid="${testid}"），具体字面量只出现在调用点、不在 data-testid= 位置——
        # 旧判据只认后者，把「有生成点」误判成「生成代码被删了」（doctor/viewer_ai_contract 的 4 条）。
        # 与「生成式静态」同口径：字面量恰好 1 处 = 有生成点；0 处 = 生成代码被删；>1 = 重复定义。
        n = len(re.findall(r"['\"]" + re.escape(tid) + r"['\"]", js_s))
        if n == 1:
            continue
        if n > 1:
            problems.append(f"动态 testid {tid} 在 js 里出现 {n} 次字面量（应恰好 1 处调用点）")
        else:
            problems.append(f"动态 testid {tid} 在 app.js 里没有生成点（生成代码被删了？）")
    for tid in sorted(set(html_ids) | set(js_ids)):
        if "${" in tid:
            continue   # 模板占位符（data-testid="${s.testid}"）：具体值由 spec 数组字面量逐个登记
        if tid not in static and tid not in dynamic:
            problems.append(f"testid {tid} 未登记进 contract.json（清单漂移）")
    used_params = set(_RE_URLPARAM.findall(js_s))
    for p in sorted(params - used_params):
        problems.append(f"URL 参数 {p} 登记在清单里但 app.js 没读写")
    for p in sorted(used_params - params):
        problems.append(f"URL 参数 {p} 被 app.js 使用但没登记进 contract.json")

    # 5) window.__V 运行时 API（160）：成员/快照字段/全局量三面静态核对
    js_api = c.get("js_api", {})
    members = {k for k in js_api.get("members", {}) if not k.startswith("_")}
    globals_ = {k for k in js_api.get("globals", {}) if not k.startswith("_")}
    snap_fields = {k for k in js_api.get("snapshot_fields", {}) if not k.startswith("_")}
    m_v = re.search(r"window\.__V\s*=\s*\{(.*?)\n\};", js_s, re.S)
    # 成员两种写法都认：`key: ...` 与 ES6 简写 `key,`
    v_members = set(re.findall(r"(?m)^  ([A-Za-z_$][\w$]*)\s*(?::|,)", m_v.group(1))) if m_v else set()
    for mem in sorted(members - v_members):
        problems.append(f"js_api 成员 {mem} 登记在清单里但 window.__V 里没定义")
    for mem in sorted(v_members - members):
        problems.append(f"window.__V.{mem} 未登记进 contract.json 的 js_api 段（清单漂移）")
    for g in sorted(globals_):
        if not re.search(rf"window\.{g}\b", js_s):
            problems.append(f"js_api 全局量 window.{g} 在 app.js 里没有写入点")
    m_snap = re.search(r"function snapshot\(\)\s*\{(.*?)\n\}", js_s, re.S)
    snap_body = m_snap.group(1) if m_snap else ""
    snap_keys = set(re.findall(r"(?m)^    ([A-Za-z_$][\w$]*)\s*:", snap_body))
    for f in sorted(snap_fields - snap_keys):
        problems.append(f"快照字段 {f} 登记在清单里但 snapshot() 没返回")
    for f in sorted(snap_keys - snap_fields):
        problems.append(f"snapshot() 返回字段 {f} 未登记进 contract.json（清单漂移）")

    gen_note = f"（其中 {len(gen_static)} 个由 app.js spec 生成：{', '.join(gen_static)}）" if gen_static else ""
    print(f"  契约清单：静态 {len(static)} · 动态 {len(dynamic)} · URL 参数 {len(params)}"
          f" · __V 成员 {len(members)} · 快照字段 {len(snap_fields)}")
    if gen_note:
        print(f"  · 生成式静态 testid{gen_note}")
    if problems:
        for p in problems:
            print(f"  × {p}")
        return 1
    print("  ✅ testid 集合、URL 参数与 window.__V API 都对齐清单")
    return 0


def _run_viewer_a11y_contract() -> int:
    """查看器无障碍契约闸门（154）：contract.json 的 a11y 段是清单的唯一存放处。

    判四件事：
      1. required_attrs：清单要求的 ARIA 属性在 index.html 的对应元素上**确实存在**（值也要对）；
      2. js_attrs：运行期才设的属性（aria-expanded 等）在 app.js 里**有写入点**；
      3. css_features：:focus-visible / prefers-reduced-motion / skip-link / visually-hidden
         这些底座在 index.html 内联样式或 viewer.css（拆分第三批外提）里**不能被删**；
      4. keyboard：声明支持的键名在 app.js 里**有处理**；
      5. js_patterns：行为类无障碍（形状冗余的接缝分支、option 角色、inert 同步）
         在 app.js 里**有对应代码**。

    只查静态面——真浏览器里的行为（焦点是否真的交还、Tab 是否真的被圈住）由
    viewer_a11y_check.py 验，两者互补。
    """
    cpath = HERE / "defect_viewer" / "contract.json"
    html = HERE / "defect_viewer" / "index.html"
    js = HERE / "defect_viewer" / "app.js"
    css = HERE / "defect_viewer" / "viewer.css"
    if not (cpath.exists() and html.exists() and js.exists()):
        print("[SKIP] 查看器无障碍契约文件缺失（contract.json / index.html / app.js）")
        return 0
    try:
        c = read_json(cpath)
    except Exception as e:
        print(f"  × contract.json 解析失败：{e}")
        return 1
    a11y = c.get("a11y", {})
    html_s = html.read_text(encoding="utf-8", errors="replace")
    # 拆分批次后键盘处理/行为片段可能随页面域进 js/ 子模块，核对合并源（见 _viewer_js_text）
    js_s = _viewer_js_text()
    # 拆分第三批（2026-11-30）：<style> 外提 viewer.css 后，CSS 底座可能在这份样式文件里
    # （index.html 若回体内联样式仍在 html_s，两边并查，不漏判）。
    css_s = css.read_text(encoding="utf-8", errors="replace") if css.exists() else ""
    problems = []

    # 取 index.html 里每个 data-testid 元素所在的整段标签（属性都在标签里）
    tags = {}
    for m in re.finditer(r"<[a-zA-Z][^>]*?data-testid=[\"']([^\"']+)[\"'][^>]*>", html_s):
        tags.setdefault(m.group(1), m.group(0))

    for tid, attrs in (a11y.get("required_attrs") or {}).items():
        tag = tags.get(tid)
        if not tag:
            problems.append(f"required_attrs：index.html 里找不到 data-testid={tid}")
            continue
        for a in attrs:
            name = a.split("=")[0]
            if (" " + name + "=") not in tag:
                problems.append(f"{tid} 缺属性 {name}")
            elif "=" in a:
                want = a.split("=", 1)[1]
                if (name + "=\"" + want + "\"") not in tag:
                    problems.append(f"{tid} 的 {name} 应为 {want}（实际 {tag}）")
    for tid, attrs in (a11y.get("js_attrs") or {}).items():
        for a in attrs:
            if f"setAttribute('{a}'" not in js_s and f'setAttribute("{a}"' not in js_s:
                problems.append(f"js_attrs：app.js 里没有 {a} 的写入点（{tid}）")
    for feat in a11y.get("css_features") or []:
        if feat not in html_s and feat not in css_s:
            problems.append(f"css_features：index.html / viewer.css 里找不到 {feat}")
    for key in a11y.get("keyboard") or []:
        if f"'{key}'" not in js_s and f'"{key}"' not in js_s:
            problems.append(f"keyboard：app.js 里没有 {key} 的处理")
    for tid, pats in (a11y.get("js_patterns") or {}).items():
        if tid.startswith("_"):
            continue
        for pat in pats:
            if pat not in js_s:
                problems.append(f"js_patterns：app.js 里没有 {pat}（{tid}）")

    n_attr = sum(len(v) for v in (a11y.get("required_attrs") or {}).values())
    n_pat = sum(len(v) for k, v in (a11y.get("js_patterns") or {}).items() if not k.startswith("_"))
    print(f"  无障碍契约：静态属性 {n_attr} 条 · 运行期属性 {len(a11y.get('js_attrs') or {})} 类 · "
          f"CSS 底座 {len(a11y.get('css_features') or [])} · 键盘 {len(a11y.get('keyboard') or [])} 键 · "
          f"代码片段 {n_pat}")
    if problems:
        for p in problems:
            print(f"  × {p}")
        return 1
    print("  ✅ ARIA 属性 / CSS 底座 / 键盘处理都对齐清单")
    return 0
