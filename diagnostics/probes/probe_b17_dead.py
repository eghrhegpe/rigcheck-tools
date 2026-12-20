"""probe_b17_dead — 批17：两处 `return` 之后的死代码删掉，行为必须一字不变。

Blender 起：`-b --factory-startup -P probe_b17_dead.py`
① `hair_cloth_ref.pick_tip`：现搭合成发件（真发束 600 顶点 + 六片 20 顶点碎渣），
   旧体（HEAD，带 12 行死代码）与新体对同一网格必须返回同一顶点；
   同时算出"死代码那套口径"（hairB_04 权重最大）会挑哪个——必须不同，
   否则"死代码是被换掉的旧口径"这个说法就是编的。
② `hair_pen_shot.main`：删的是 `return 0` 之后的 28 行，用 AST 不可达性断言，
   并确认拼表仍走 tools/viewer/make_pen_sheet.py（子进程），不是那 28 行。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

import ast
import io
import os
import subprocess
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

fail = []
n = 0


def chk(tag, ok, detail=""):
    global n
    n += 1
    if not ok:
        fail.append("%s %s" % (tag, detail))


def old_src(path, name):
    s = run_capture(["git", "show", "HEAD:" + path], check=True, cwd=HERE).stdout
    t = ast.parse(s)
    fn = next(x for x in ast.walk(t) if isinstance(x, ast.FunctionDef) and x.name == name)
    return ast.get_source_segment(s, fn)


def build_hair(big=600, small=6, small_n=20):
    """合成发件：一条 600 顶点的真发束（低处）+ 6 片 20 顶点碎渣（更低处）。"""
    verts, faces = [], []
    # 真发束：一排两行的长条，z 从 1.0 降到 0.60
    for i in range(big):
        x = (i % 20) * 0.01
        y = (i // 20) * 0.01
        z = 1.0 - 0.40 * (i / float(big))
        verts.append((x, y, z))
    for i in range(big - 1):
        faces.append((i, i + 1, i + 21))
    off = len(verts)
    for k in range(small):          # 碎渣：z 一律 0.10 更低
        base = len(verts)
        for j in range(small_n):
            verts.append((1.0 + k * 0.1 + (j % 5) * 0.01, (j // 5) * 0.01, 0.10))
        for j in range(small_n - 5):
            faces.append((base + j, base + j + 1, base + j + 5))
    me = bpy.data.meshes.new("synth_hair")
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new("synth_hair", me)
    bpy.context.scene.collection.objects.link(ob)

    gB4 = ob.vertex_groups.new(name="hairB_04")
    gA = ob.vertex_groups.new(name="hairA_01")
    # 真发束里 600..: 前 400 顶点给 hairB_04（权重从 0.10 递增），末 200 给 hairA
    for i in range(big):
        if i < 400:
            gB4.add([i], 0.90 - 0.001 * i, "REPLACE")   # 权重峰值在最顶(i=0)，与"z 最低"(i=399) 故意错开
        else:
            gA.add([i], 0.9, "REPLACE")
    for i in range(big, len(verts)):
        gA.add([i], 0.5, "REPLACE")
    return ob


def run_pick(src, ob):
    g = {}
    exec(compile(src, "old_pick_tip", "exec"), g)
    return g["pick_tip"](ob)


def dead_spec(ob):
    """死代码那 12 行想干的事：hairB_0*4 里权重最大的顶点。"""
    names = {vg.name: vg.index for vg in ob.vertex_groups}
    want = [names[k] for k in names if k.startswith("hairB_0") and k.endswith("4")]
    if not want:
        want = [names[k] for k in names if k.startswith("hairB")]
    best, bw = None, -1.0
    for v in ob.data.vertices:
        for g in v.groups:
            if g.group in want and g.weight > bw:
                best, bw = v.index, g.weight
    return best


ob = build_hair()
old_src_txt = old_src("hair_cloth_ref.py", "pick_tip")
sys.path.insert(0, HERE)
from hair import hair_cloth_ref as HCR    # noqa: E402

a = run_pick(old_src_txt, ob)
b = HCR.pick_tip(ob)
chk("pick_tip.equal", a == b, "old=%r new=%r" % (a, b))
d = dead_spec(ob)
chk("dead_spec.different", d != b, "dead=%r live=%r" % (d, b))
# 不筛碎片会挑到 z=0.10 的碎渣——"为什么必须先筛大碎片"的现场证据
loose = min(range(len(ob.data.vertices)), key=lambda i: ob.data.vertices[i].co.z)
chk("loose.different", loose != b, "loose=%r live=%r" % (loose, b))
print("不筛大碎片会挑 %d（z=%.3f，碎渣）" % (loose, ob.data.vertices[loose].co.z))
print("pick_tip old=%d new=%d  死代码口径=%d  z_old=%.4f z_new=%.4f"
      % (a, b, d, ob.data.vertices[a].co.z, ob.data.vertices[b].co.z))

# ② hair_pen_shot：删掉的必须是 return 之后的部分
s = io.open(os.path.join(HERE, "hair/hair_pen_shot.py"), encoding="utf-8").read()
t = ast.parse(s)
mainfn = next(x for x in ast.walk(t) if isinstance(x, ast.FunctionDef) and x.name == "main")
rets = [i for i, b in enumerate(mainfn.body) if isinstance(b, (ast.Return, ast.Raise))]
chk("pen.no_dead_after_return", rets and rets[-1] == len(mainfn.body) - 1,
    "return at %r of %d stmts" % (rets, len(mainfn.body)))
chk("pen.sheet_via_helper", "tools/viewer/make_pen_sheet.py" in s and os.path.exists(
    os.path.join(HERE, "tools/viewer/make_pen_sheet.py")), "拼表仍走 helper")
chk("pen.no_pil_left", "ImageFont" not in s, "内联 PIL 拼表已无残留")

print("FAILS %d / %d" % (len(fail), n))
for f in fail:
    print("  ", f)
print("RESULT", "PASS" if not fail else "FAIL")
