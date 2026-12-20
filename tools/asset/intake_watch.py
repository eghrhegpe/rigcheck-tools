"""intake_watch.py — 下载目录进门分析器（2026-11-29, docs/122 通用件补位）

监听下载目录, 新模型文件落地后自动跑「进门三件套 + 风险分判」, 输出无脑可读的报告。
定位: **散件待认领的快速层**——文件还不知道属于哪个资产时用它先扫一眼（glb_gate/obj_peek/uv_peek）。
不是渲染器(AGENTS 禁重建 HTML viewer), 只做「落地即报」; **不进资产目录、不写 .work/variants、不判 rigfit/objface**。
**已知资产目录 + 一批生成变体要登记 → 走 `run.py genintake`（705）**，别用本工具（本工具报告落 reports/intake/，驱动不了 S0→S1）。
zip 解包与 genintake 共用 decode_name 口径(docs/121 教训1: 包名会骗人；705 §二: 归一防漂移)。

用法:
  python _rigcheck/run.py intake                       # 单次扫描默认下载目录（~/Downloads）
  python _rigcheck/run.py intake --dir <path> --loop 60 # 常驻轮询（与 cron 二选一）
  python _rigcheck/run.py intake --file <x.glb|zip>     # 单文件/zip 即席分析

报告落 _rigcheck/reports/intake/<时间戳>_<文件名>.txt, 风险行以 ⚠ 标记。
快速层纯 Python(glb_gate/glb_uv_peek/obj_peek/uv_peek); FBX 纯 Python 读不了(114),
只提示需 blender 深检; 深检层(shots/rigfit)不在此自动跑, 报告尾部给现成命令。
"""
import os as _path_boot_os, sys as _path_boot_sys  # noqa: E402
_path_boot_sys.path.insert(0, _path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import argparse, json, os, re, subprocess, sys, tempfile, zipfile, time

_ROOT = str(TOOL_REPO_ROOT)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from rigcheck_util import write_json, read_json, run_capture  # noqa: E402
from rigcheck_util import reports_root  # noqa: E402  报告根唯一事实源
import rigcheck_util  # noqa: E402  （岛数闸门阈值唯一来源）

HERE = _ROOT
REPORTS = str(reports_root() / "intake")
PY = sys.executable

def run_probe(script, *args):
    # text=True 不带 encoding 时按 **locale**（GBK）解码子进程 UTF-8 输出 → 读线程崩、stdout 变 None
    # （viewer_serve.py:58 同款坑，2026-12-01 经 run.py intake 实测踩中）。
    import registry
    r = run_capture([PY, str(registry.script_file(HERE, script)), *args], timeout=300, encoding="utf-8", errors="replace")
    return ((r.stdout or "") + (r.stderr or "")).strip()

def analyze_glb(p):
    out = []
    g = run_probe("glb_gate.py", p)
    out.append(g if g else "(glb_gate 无输出)")
    u = run_probe("glb_uv_peek.py", p)
    out.append(u if u else "(glb_uv_peek 无输出)")
    return out

def analyze_obj(p):
    out = [run_probe("diagnostics/probes/obj_peek.py", p), run_probe("uv_peek.py", p)]
    return [x for x in out if x]

def analyze_zip(p):
    d = tempfile.mkdtemp(prefix="intake_")
    try:
        # 121 防骗名统一口径（705）：成员名走 genintake.decode_name 复原（GBK→正常），
        # 旧版裸 extractall 让乱码名照旧落盘，与 genintake 解包两套写法会漂移。
        from tools.asset import genintake
        with zipfile.ZipFile(p) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                nm = os.path.basename(genintake.decode_name(info))
                tgt = os.path.join(d, nm)
                if not os.path.abspath(tgt).startswith(os.path.abspath(d) + os.sep):
                    continue  # zip-slip 防呆：只认目录内成员
                with z.open(info) as src, open(tgt, "wb") as fh:
                    fh.write(src.read())
        out = []
        for root, _, files in os.walk(d):
            for f in files:
                fp = os.path.join(root, f)
                if f.lower().endswith(".glb"): out.append(f"[zip内 {f}]"); out += analyze_glb(fp)
                elif f.lower().endswith(".obj"): out.append(f"[zip内 {f}]"); out += analyze_obj(fp)
                elif f.lower().endswith(".fbx"): out.append(f"[zip内 {f}] ⚠ FBX 纯Python读不了(114), 深检: blender -b --python-expr import_scene.fbx 后跑 stageb 预检; 教训121: FBX 里可能藏着 mesh+UV+贴图+动作, 别按文件名定性")
        return out or ["[zip] 无模型文件, 成员: " + ", ".join(os.listdir(d))]
    finally:
        pass  # 解包目录留档, 供后续人工/深检引用

def risk_lines(text):
    """返回 (flags, neutral)。142/E1f：零 UV 从 ⚠ 挪到 neutral——
    按 602/730 白模无 UV 是**正常形态**（单网格可走 G2 网页 UV 网页展 UV，拆分件直接 G2 网页贴图），不是风险；
    旧版与红灯同形，把新资产流程卡死在进门第一步（141 P2）。
    注意：uv_peek/glb_uv_peek 自身的「禁止进贴图阶段」措辞不改——那是 S5 闸门语义；
    本函数是 S0/S1 进门语义，消费方（viewer /api/intake）以本分类为准。"""
    flags, neutral = [], []
    fail_count = 0
    for ln in text.splitlines():
        low = ln.lower()
        if "uv_islands=" in low:
            try: n=int(ln.split("uv_islands=")[1].split()[0])
            except Exception: continue
            if n > rigcheck_util.UV_ISLAND_GATE: flags.append(f"⚠ 岛数 {n} > {rigcheck_util.UV_ISLAND_GATE}: 禁采样型取色/反投 (AGENTS 岛数闸门)")
        if "无 uv" in low or "vt=0" in low or "uv" in low and "零" in low:
            neutral.append("· 零 UV：白模形态正常（G2 贴图：单网格走网页展 UV（G2 网页 UV），拆分件走拆分补全→网页贴图（G2 拆分→补全→网页贴图）；602/730）；进 G2 才要求 UV")
        # 绑定异常：glb_gate 的 code 是 RIG_NO_SKIN / RIG_NO_WEIGHTS（下划线）。
        # 旧版匹配 "no-weights"/"no skin"（连字符/空格）永远命中不到 → 假绿灯（2026-12-01 复核）。
        if "rig_no_skin" in low or "rig_no_weights" in low:
            flags.append("⚠ 绑定异常（RIG_NO_SKIN 有权重无骨架 / RIG_NO_WEIGHTS 有 JOINTS 无 WEIGHTS）")
        # 汇总行 `... FAIL {n}`：只有 n>0 才算 FAIL。旧版 `"0" not in ln` 会被同行的 PASS 0 / WARN 0 击穿。
        m = re.search(r"fail\s+(\d+)", low)
        if m:
            fail_count = max(fail_count, int(m.group(1)))
    if fail_count > 0:
        flags.append(f"⚠ gate 有 {fail_count} 个 FAIL 项（详见报告 [FAIL] 段）")
    # 去重：绑定异常可能在「逐件行」与「[FAIL] 明细」两处重复命中，只报一次
    _seen = set(); flags = [x for x in flags if not (x in _seen or _seen.add(x))]
    return flags, neutral

def process(path):
    os.makedirs(REPORTS, exist_ok=True)
    ext = os.path.splitext(path)[1].lower()
    name = os.path.basename(path)
    if ext == ".glb": body = analyze_glb(path)
    elif ext == ".obj": body = analyze_obj(path)
    elif ext == ".zip": body = analyze_zip(path)
    elif ext == ".fbx":
        body = ["⚠ FBX 纯 Python 读不了 (docs/114), 快速层跳过。深检命令:",
                "  blender -b --factory-startup --python-expr \"import bpy;bpy.ops.import_scene.fbx(filepath=r'%s')\"" % path,
                "  教训121: zip/FBX 里可能藏着 mesh+UV+贴图+动作, 先开一眼再定性"]
    else: return None
    flags, neutral = risk_lines("\n".join(body))
    ts = time.strftime("%Y%m%d_%H%M%S")
    rp = os.path.join(REPORTS, f"{ts}_{name}.txt")
    with open(rp, "w", encoding="utf-8") as fh:
        fh.write(f"intake 进门分析: {path}\n{'='*60}\n")
        fh.write("\n".join(body) + "\n")
        if flags:
            fh.write("\n风险点:\n" + "\n".join(sorted(set(flags))) + "\n")
        if neutral:
            fh.write("\n说明(非风险):\n" + "\n".join(sorted(set(neutral))) + "\n")
        fh.write("\n深检命令(需要时):\n")
        if ext == ".zip":
            # 705 审计修正：旧版给 shots/rigfit {zip原路径}——两者都不吃 zip（件解在临时目录），命令必错。
            fh.write("  入库+登记（已知资产目录）: python _rigcheck/run.py genintake <资产目录> --zip \"%s\"\n" % path)
            fh.write("  归属未定时先人工认包，再走上一条；本报告的快速层读数不驱动 S0→S1。\n")
        else:
            fh.write(f"  python _rigcheck/run.py shots --glb {path}\n")
            fh.write(f"  python _rigcheck/run.py rigfit {path}\n")
    print(f"[intake] {name}: {len(flags)} 风险 → {rp}")
    for f in sorted(set(flags)): print("   ", f)
    for n in sorted(set(neutral)): print("   ", n)
    return rp

def scan(watch, state_p):
    state = read_json(state_p) if os.path.exists(state_p) else {}
    exts = (".glb", ".obj", ".zip", ".fbx")
    fresh = []
    for root, _, files in os.walk(watch):
        if "$RECYCLE" in root: continue
        for f in files:
            if f.lower().endswith(exts):
                p = os.path.join(root, f)
                mt = os.path.getmtime(p)
                if state.get(p, 0) < mt: fresh.append((p, mt))
    for p, mt in fresh:
        try: process(p)
        except Exception as e: print(f"[intake] {p} 失败: {e}")
        state[p] = mt
    write_json(state_p, state)
    print(f"[intake] 扫描 {watch}: 新增 {len(fresh)} 件")

def main(argv=None) -> int:
    """入口收编 run.py（705：run.py 命令表是唯一入口清单，本工具此前只能直跑脚本）。"""
    ap = argparse.ArgumentParser(prog="run.py intake")
    ap.add_argument("--dir"); ap.add_argument("--file"); ap.add_argument("--state",
        default=str(reports_root() / "intake_state.json"))
    ap.add_argument("--loop", type=int, default=0, metavar="SEC",
                    help="常驻模式: 每隔 SEC 秒轮询一次 (与 cron 二选一)")
    a = ap.parse_args(argv)
    if a.file:
        process(a.file)
        return 0
    watch = a.dir or os.path.join(os.path.expanduser("~"), "Downloads")
    if a.loop:
        print(f"[intake] 常驻监听 {watch}, 每 {a.loop}s 轮询, Ctrl+C 停止")
        while True:
            try:
                scan(watch, a.state)
            except Exception as e:
                print(f"[intake] 轮询异常(继续): {e}")
            time.sleep(a.loop)
    scan(watch, a.state)
    return 0

if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
