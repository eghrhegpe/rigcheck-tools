# -*- coding: utf-8 -*-
"""第十批等价性探针：core.ik.bone_world_matrix、三处死代码清除。

三件事：
  1. `bone_world_matrix`（新）对 HEAD 的 `wmat`（旧）：真骨架上逐骨比 4×4 元素
  2. 静态：两个 IK 脚本里不再有本地 `wmat` 定义、不再引用 `rest_q`；审计器 `DEAD_CODE=0`
  3. `--e2e <rig.glb>`：walk / run 各跑 HEAD 版与新版本，比 stdout 与产物 glb 的 md5

用法：
  python3 probe_batch10_equiv.py                       # 静态（+ 有 bpy 时跑骨矩阵）
  $RIGCHECK_BLENDER -b -P probe_batch10_equiv.py -- /path/rig.glb    # + 骨矩阵
  $RIGCHECK_BLENDER -b -P probe_batch10_equiv.py -- /path/rig.glb --e2e   # + 端到端
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

from pathlib import Path
import hashlib
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from core.cli import payload as _argv  # noqa: E402
import registry  # noqa: E402
from core.verdict import emit  # noqa: E402
BASE = os.environ.get("BASE", "baee4f7~1")   # 第十批前（HEAD 已含新实现，基线必须钉住）
ARGV = _argv()
fails = []


def ck(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("  " + detail if detail else ""))
    if not ok:
        fails.append(name)


def old_src(path, startswith):
    txt = run_capture(["git", "show", f"{BASE}:{path}"], cwd=ROOT, check=True).stdout.splitlines()
    i = next(k for k, ln in enumerate(txt) if ln.startswith(startswith))
    ind = len(txt[i]) - len(txt[i].lstrip())
    j = i + 1
    while j < len(txt):
        ln = txt[j]
        if ln.strip() and (len(ln) - len(ln.lstrip())) <= ind:
            break
        j += 1
    import textwrap
    return textwrap.dedent("\n".join(txt[i:j]))


# ---------- 1) 骨矩阵 ----------
def probe_matrix(rig_path):
    if not rig_path:
        print("SKIP 骨矩阵（未给 rig）")
        return
    try:
        import bpy
    except ImportError:
        print("SKIP 骨矩阵（非 Blender 解释器）")
        return
    import numpy as np
    from core.ik import bone_world_matrix
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=rig_path)
    ao = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    src = old_src("anim_ik_walk.py", "def wmat(ao, name):")
    ns = {}
    exec(src, ns)
    worst, n = 0.0, 0
    for pb in ao.pose.bones:
        a = ns["wmat"](ao, pb.name)
        b = bone_world_matrix(ao, pb.name)
        for r in range(4):
            for c in range(4):
                worst = max(worst, abs(float(a[r][c]) - float(b[r][c])))
        n += 1
    ck("bone_world_matrix = 旧 wmat", worst == 0.0, f"{n} 骨 × 16 元素 maxΔ={worst:.1e}")


# ---------- 2) 静态 ----------
def probe_static():
    for f in ("anim_ik_run.py", "anim_ik_walk.py"):
        s = Path(registry.find_script(ROOT, f)).read_text(encoding="utf-8")
        ck(f"{f} 无本地 wmat 定义", "def wmat(" not in s)
        ck(f"{f} 无 rest_q 尸体", "rest_q" not in s)
        ck(f"{f} 从 core.ik 取 wmat", "bone_world_matrix as wmat" in s)
    s = Path(registry.find_script(ROOT, "viewer_serve.py")).read_text(encoding="utf-8")
    dup = re.findall(r'return fn\(self, req\)\n(?:.*\n){0,4}?\s*_oplog\("404 POST', s)
    ck("viewer_serve 无 return 之后的 404 副本", not dup)
    # 审计器视角
    out = run_capture([sys.executable, "infrastructure/inventory/script_audit.py"], cwd=ROOT).stdout
    m = re.search(r"DEAD_CODE .*?：(\d+)", out)
    ck("script_audit DEAD_CODE=0", bool(m) and m.group(1) == "0", m.group(0) if m else "未打印")


# ---------- 3) 端到端 ----------
def probe_e2e(rig_path):
    if "--e2e" not in ARGV or not rig_path:
        print("SKIP 端到端（未加 --e2e 或未给 rig）")
        return
    blender = os.environ.get("RIGCHECK_BLENDER")
    if not blender:
        print("SKIP 端到端（未设 RIGCHECK_BLENDER）")
        return
    tmp = tempfile.mkdtemp(prefix="b10_")
    with open(os.path.join(tmp, "pathfix.py"), "w", encoding="utf-8") as f:
        f.write("import sys\nsys.path.insert(0, %r)\n" % ROOT)   # 这个 rig 无 bootstrap，先上根"""
    for name in ("anim_ik_walk", "anim_ik_run"):
        old = os.path.join(ROOT, f"_b10old_{name}.py")     # 必须落回 _rigcheck 原地：脚本按 __file__ 找 core
        with open(old, "w", encoding="utf-8") as f:
            f.write(run_capture(["git", "show", f"{BASE}:{name}.py"], cwd=ROOT, check=True).stdout)
        res = {}
        try:
            for tag, script in (("old", old), ("new", os.path.join(ROOT, f"{name}.py"))):
                dst = os.path.join(tmp, f"{name}_{tag}.glb")
                p = run_capture([blender, "-b", "--python-exit-code", "1", "--factory-startup",
                                    "-P", os.path.join(tmp, "pathfix.py"), "-P", script,
                                    "--", rig_path, dst])
                with open(dst, "rb") as fh:
                    res[tag] = (hashlib.md5(fh.read()).hexdigest(),
                                norm(p.stdout + p.stderr, dst, tag))
        finally:
            os.unlink(old)
        ck(f"{name} 产物 glb md5 相同", res["old"][0] == res["new"][0], res["old"][0][:12])
        same = res["old"][1] == res["new"][1]
        ck(f"{name} stdout 相同（去时间戳/路径）", same)
        if not same:
            a, b = res["old"][1].splitlines(), res["new"][1].splitlines()
            for i, (x, y) in enumerate(zip(a, b)):
                if x != y:
                    print("   首个差异 #%d\n    old=%r\n    new=%r" % (i, x[:120], y[:120]))
                    break
            else:
                print("   长度不同 old=%d new=%d" % (len(a), len(b)))
    print("E2E_TMP", tmp)


def norm(txt, dst, tag):
    """去掉运行时间戳、输出文件名与 Blender 版本行——剩下的是读数与判决。"""
    txt = re.sub(r"^\d\d:\d\d(?::\d\d)?(?:\.\d+)?\s*\|?\s*", "", txt, flags=re.M)
    txt = txt.replace(os.path.basename(dst), "<OUT>")
    txt = re.sub(r"\bin [\d.]+ ?s\b", "in <T> s", txt)      # 导出耗时
    keep = [ln.rstrip() for ln in txt.splitlines()
            if ln.strip() and not re.match(r"^(Blender 5|Blender quit|glTF 2\.0|Info: Saved)", ln)]
    return "\n".join(keep)


if __name__ == "__main__":
    rig = next((a for a in ARGV if a.endswith((".glb", ".blend"))), None)
    probe_static()
    probe_matrix(rig)
    probe_e2e(rig)
    print("VERDICT", "PASS" if not fails else "FAIL", fails)          # 人读（老文本不动）
    raise SystemExit(emit("pass" if not fails else "fail", failed=fails))   # 机器读：末行 RESULT