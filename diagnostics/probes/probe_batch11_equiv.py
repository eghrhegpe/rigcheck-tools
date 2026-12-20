# -*- coding: utf-8 -*-
"""第十一批等价性探针：core.eval.rest_world_array、3 处 verts → vert_array。

这批是"同一行字面量抄了 11 遍"：
  rest 世界坐标   `np.array([[*(M @ v.co)][:3] for v in me.vertices], dtype=np.float64)`
  evaluated 世界坐标 `... for v in to_mesh().vertices ...`
两式的分子都是 mathutils 的 float32 矩阵乘，所以只有**逐元素同算法**才能 Δ=0；
换成 `xform(matrix_world, rest_coords(o))`（float64 乘）会有 ~1e-7 相对差。

用法：
  python3 probe_batch11_equiv.py                 # 静态
  $RIGCHECK_BLENDER -b -P probe_batch11_equiv.py -- <rig.glb|blend>   # + 真资产逐元素
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from pathlib import Path
import os
import sys

ROOT = str(TOOL_REPO_ROOT)
from core.cli import payload as _argv  # noqa: E402
from core.verdict import emit  # noqa: E402

ARGV = _argv()
fails = []


def ck(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("  " + detail if detail else ""))
    if not ok:
        fails.append(name)


REST_FILES = ("tools/uv/atlas_batch.py", "bind/bind_lab.py", "tools/rig/rig_clavicle_lab.py", "tools/weight/weight_influence_matrix.py",
              "tools/rig/rig_puff_lab.py", "rig_view.py", "mesh/mesh_shape_gate.py", "weight_arm.py")
EVAL_FILES = ("tools/rig/rig_clavicle_lab.py", "tools/rig/rig_puff_lab.py", "mesh/mesh_shape_gate.py")


def probe_static():
    for f in REST_FILES:
        s = Path(os.path.join(ROOT, f)).read_text(encoding="utf-8")
        ck(f + " 无 rest 世界坐标字面量", "[[*(" not in s)
        ck(f + " 从 core.eval 取 rest_world_array", "rest_world_array" in s)
    for f in EVAL_FILES:
        s = Path(os.path.join(ROOT, f)).read_text(encoding="utf-8")
        ck(f + " verts() 只剩一行委派", "def verts():\n    return vert_array(mesh, world=True)" in s)
        ck(f + " verts 不再自己 to_mesh", "for v in t.vertices" not in s)


def probe_real(path):
    if not path:
        print("SKIP 真资产（未给 rig）")
        return
    try:
        import bpy
    except ImportError:
        print("SKIP 真资产（非 Blender 解释器）")
        return
    import numpy as np
    from core.eval import rest_world_array, vert_array
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.endswith((".glb", ".gltf")):
        bpy.ops.import_scene.gltf(filepath=path)
    else:
        bpy.ops.wm.open_mainfile(filepath=path)
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    ck("资产里有网格", bool(meshes), "%d 件" % len(meshes))
    worst_rest = worst_eval = worst_mw = 0.0
    nv = 0
    for o in meshes:
        me = o.data
        Mw = o.matrix_world
        old_rest = np.array([[*(Mw @ v.co)][:3] for v in me.vertices], dtype=np.float64)
        new_rest = rest_world_array(o)
        ck("%s rest 形状" % o.name, old_rest.shape == new_rest.shape, str(new_rest.shape))
        worst_rest = max(worst_rest, float(np.max(np.abs(old_rest - new_rest))) if new_rest.size else 0.0)

        ev = o.evaluated_get(dg)
        t = ev.to_mesh()
        old_eval = np.array([[*(Mw @ v.co)][:3] for v in t.vertices], dtype=np.float64)
        ev.to_mesh_clear()
        new_eval = vert_array(o, world=True)
        ck("%s eval 形状" % o.name, old_eval.shape == new_eval.shape, str(new_eval.shape))
        worst_eval = max(worst_eval, float(np.max(np.abs(old_eval - new_eval))) if new_eval.size else 0.0)

        # evald 用的是 ev.matrix_world；这批字面量用的是 o.matrix_world。两者必须逐元素相同才谈得上等价
        A, B = o.matrix_world, ev.matrix_world if False else o.evaluated_get(dg).matrix_world
        worst_mw = max(worst_mw, max(abs(float(A[r][c]) - float(B[r][c])) for r in range(4) for c in range(4)))
        nv += len(me.vertices)
    ck("rest_world_array 逐元素相等", worst_rest == 0.0, "%d 顶点 maxΔ=%.1e" % (nv, worst_rest))
    ck("vert_array(world=True) 逐元素相等", worst_eval == 0.0, "maxΔ=%.1e" % worst_eval)
    ck("matrix_world 与 evaluated 一致", worst_mw == 0.0, "maxΔ=%.1e" % worst_mw)


if __name__ == "__main__":
    rig = next((a for a in ARGV if a.endswith((".glb", ".blend"))), None)
    probe_static()
    probe_real(rig)
    print("VERDICT", "PASS" if not fails else "FAIL", fails)          # 人读（老文本不动）
    raise SystemExit(emit("pass" if not fails else "fail", failed=fails))   # 机器读：末行 RESULT
