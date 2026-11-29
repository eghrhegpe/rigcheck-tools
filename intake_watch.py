"""intake_watch.py — 下载目录进门分析器（2026-11-29, docs/122 通用件补位）

监听下载目录, 新模型文件落地后自动跑「进门三件套 + 风险分判」, 输出无脑可读的报告。
定位: 不是渲染器(AGENTS 禁重建 HTML viewer), 是把 run.py brief/shots 的「主动查」
变成「落地即报」。zip 先解包再分析(docs/121 教训1: 包名会骗人)。

用法:
  python _rigcheck/intake_watch.py                 # 单次扫描默认下载目录
  python _rigcheck/intake_watch.py --dir <path> --state <json>   # 轮询模式(配 cron)
  python _rigcheck/intake_watch.py --file <x.glb>  # 单文件即席分析

报告落 _rigcheck/reports/intake/<时间戳>_<文件名>.txt, 风险行以 ⚠ 标记。
快速层纯 Python(glb_gate/glb_uv_peek/obj_peek/uv_peek); FBX 纯 Python 读不了(114),
只提示需 blender 深检; 深检层(shots/rigfit)不在此自动跑, 报告尾部给现成命令。
"""
import argparse, json, os, subprocess, sys, tempfile, zipfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rigcheck_util  # noqa: E402  （岛数闸门阈值唯一来源）

HERE = os.path.dirname(os.path.abspath(__file__))
REPORTS = os.path.join(HERE, "reports", "intake")
PY = sys.executable

def run_probe(script, *args):
    r = subprocess.run([PY, os.path.join(HERE, script), *args],
                       capture_output=True, text=True, timeout=300)
    return (r.stdout + r.stderr).strip()

def analyze_glb(p):
    out = []
    g = run_probe("glb_gate.py", p)
    out.append(g if g else "(glb_gate 无输出)")
    u = run_probe("glb_uv_peek.py", p)
    out.append(u if u else "(glb_uv_peek 无输出)")
    return out

def analyze_obj(p):
    out = [run_probe("obj_peek.py", p), run_probe("uv_peek.py", p)]
    return [x for x in out if x]

def analyze_zip(p):
    d = tempfile.mkdtemp(prefix="intake_")
    try:
        with zipfile.ZipFile(p) as z:
            z.extractall(d)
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
    按 602/119 白模无 UV 是**正常形态**（贴图等生成端），不是风险；
    旧版与红灯同形，把新资产流程卡死在进门第一步（141 P2）。
    注意：uv_peek/glb_uv_peek 自身的「禁止进贴图阶段」措辞不改——那是 S5 闸门语义；
    本函数是 S0/S1 进门语义，消费方（viewer /api/intake）以本分类为准。"""
    flags, neutral = [], []
    for ln in text.splitlines():
        low = ln.lower()
        if "uv_islands=" in low:
            try: n=int(ln.split("uv_islands=")[1].split()[0])
            except Exception: continue
            if n > rigcheck_util.UV_ISLAND_GATE: flags.append(f"⚠ 岛数 {n} > 200: 禁采样型取色/反投 (AGENTS 岛数闸门)")
        if "无 uv" in low or "vt=0" in low or "uv" in low and "零" in low:
            neutral.append("· 零 UV：白模形态正常（贴图等生成端 602/119）；进 S5 才要求 UV")
        if "no-weights" in low or "no skin" in low: flags.append("⚠ 绑定异常")
        if "fail" in low and "0" not in ln: flags.append("⚠ gate 有 FAIL 项")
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
        fh.write(f"  python _rigcheck/run.py shots --glb {path}\n")
        fh.write(f"  python _rigcheck/run.py rigfit {path}\n")
    print(f"[intake] {name}: {len(flags)} 风险 → {rp}")
    for f in sorted(set(flags)): print("   ", f)
    for n in sorted(set(neutral)): print("   ", n)
    return rp

def scan(watch, state_p):
    state = json.load(open(state_p, encoding="utf-8")) if os.path.exists(state_p) else {}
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
    json.dump(state, open(state_p, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"[intake] 扫描 {watch}: 新增 {len(fresh)} 件")

if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir"); ap.add_argument("--file"); ap.add_argument("--state",
        default=os.path.join(HERE, "reports", "intake_state.json"))
    ap.add_argument("--loop", type=int, default=0, metavar="SEC",
                    help="常驻模式: 每隔 SEC 秒轮询一次 (与 cron 二选一)")
    a = ap.parse_args()
    if a.file:
        process(a.file)
    else:
        watch = a.dir or os.path.join(os.path.expanduser("~"), "Downloads")
        if a.loop:
            print(f"[intake] 常驻监听 {watch}, 每 {a.loop}s 轮询, Ctrl+C 停止")
            while True:
                try: scan(watch, a.state)
                except Exception as e: print(f"[intake] 轮询异常(继续): {e}")
                time.sleep(a.loop)
        else:
            scan(watch, a.state)
