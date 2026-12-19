"""UV 岛浏览器 / 点选器（§二十.156）。

解决的不是"缺功能"，是**静默失败**：连通块给出 33 块、数字不报错，但袖与躯干焊在一块，
结果荒谬却长得像正常结果。所以要么能点，要么被提醒。

本脚本做三件事：
  1. 打印全部 UV 岛的编号清单（id 按 side 分组、组内按顶点数降序 → L01 是左侧最大岛）
  2. 渲染带编号的取景图（正视图 + 顶视图），颜色按岛区分 → 看图报号即可点选
  3. 把清单写成 JSON，后续 `rig_from_uvisland.py --sleeve L07,R07 --hand L03,R03` 直接引用

阈值猜色只是"提示色"，不是结论；猜不出会打 warn，不会假装成功。

用法:
  blender -b --factory-startup -P island_pick.py -- <in.glb> [--render <dir>] [--json <out.json>]
                                                  [--min-n 300] [--island L07,R07]
"""
import bpy, sys, os, json
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import write_json  # noqa: E402

A = _argv()
src = A[0]
rdir = A[A.index("--render") + 1] if "--render" in A else None
jout = A[A.index("--json") + 1] if "--json" in A else None
dump = A[A.index("--dump") + 1] if "--dump" in A else None
min_n = int(A[A.index("--min-n") + 1]) if "--min-n" in A else 300
sel = A[A.index("--island") + 1] if "--island" in A else None

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.uv_island import islands, guess_roles, auto_select, pick  # noqa

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
o = [x for x in bpy.data.objects if x.type == "MESH"][0]
lst, fr = islands(o.data, o.matrix_world)
roles = guess_roles(lst)
for r in lst:
    r["role"] = roles.get(r["id"], "")
sl, hd, warn = auto_select(lst)

print("PICK islands=%d verts=%d H=%.4f" % (len(lst), len(o.data.vertices), fr["H"]))
for r in lst:
    if r["n"] >= min_n or r.get("role"):
        print("PICK %-4s n=%-5d d=[%.3f,%.3f] v=[%.3f,%.3f] thick=%.3f %s" % (
            r["id"], r["n"], r["dmin"], r["dmax"], r["vmin"], r["vmax"], r["vthick"],
            r.get("role") or "-"))
print("PICK guess sleeve=%s hand=%s" % (",".join(r["id"] for r in sl) or "none",
                                        ",".join(r["id"] for r in hd) or "none"))
if warn:
    print("PICK WARN " + " ".join(warn))
if sel:
    ch, miss = pick(lst, sel)
    print("PICK selected=%s missing=%s" % (",".join(r["id"] for r in ch) or "none",
                                           ",".join(miss) or "none"))

if jout:
    os.makedirs(os.path.dirname(os.path.abspath(jout)), exist_ok=True)
    write_json(jout, dict(source=os.path.basename(src), H=round(fr['H'], 4), axes=dict(up=fr['up'], lat=fr['lat'], dep=fr['dep']), verts=len(o.data.vertices), islands=len(lst), warn=warn, guess_sleeve=[r['id'] for r in sl], guess_hand=[r['id'] for r in hd], items=[{k: v for k, v in r.items() if k not in ('verts', 'root')} for r in lst]), indent=1)
    print("PICK json " + jout)

if dump:
    # matplotlib 不在 Blender 自带 Python 里：这里只导出数据，由 island_plot.py 出图
    import numpy as np
    M = o.matrix_world
    pts = [M @ v.co for v in o.data.vertices]
    order = [r["id"] for r in lst]
    k_of = {rid: k for k, rid in enumerate(order)}
    per = np.full(len(pts), -1, dtype="i4")
    for r in lst:
        for i in r["verts"]:
            per[i] = k_of[r["id"]]
    pos = np.array([[p.x, p.y, p.z] for p in pts], dtype="f4")
    os.makedirs(os.path.dirname(os.path.abspath(dump)), exist_ok=True)
    np.savez_compressed(dump, pos=pos, per=per, ids=np.array(order),
                        up=fr["up"], lat=fr["lat"], dep=fr["dep"],
                        lo=fr["lo"], H=fr["H"], min_n=min_n)
    print("PICK dump " + dump)
