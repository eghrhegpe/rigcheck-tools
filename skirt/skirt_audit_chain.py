"""逐帧形变连续性审计：速度 / 加速度 / 法线角变化（世界空间，裙件）。

用法:
  blender -b <blend> --factory-startup -P skirt/skirt_audit_chain.py -- <tag>
仓根运行默认写工具仓 .work/skirt-audit/；其他 cwd 保持原位。

输出: audit_<tag>.json，并打印 CUT 附近的逐帧极值。
  vel_mm   : 该帧相对上一帧的顶点最大位移
  acc_mm   : 二阶差分模长（p(t+1)-2p(t)+p(t-1)）的顶点最大值
  nrm_deg  : 顶点法线在相邻帧之间的最大夹角
全部按顶点在**该帧**的索引对齐（无拓扑变化，索引稳定）。
"""
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from paths import experiment_output_path  # noqa: E402
from proc_io import write_json  # noqa: E402
import json
import sys

import bpy
import numpy as np

TAG = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "x"
OBJS = [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
FR = list(range(1, 61))

dg = bpy.context.evaluated_depsgraph_get()


def grab(f):
    bpy.context.scene.frame_set(f)
    dgl = bpy.context.evaluated_depsgraph_get()
    P, N = [], []
    for n in OBJS:
        ob = bpy.data.objects[n]
        ev = ob.evaluated_get(dgl)
        me = ev.to_mesh()
        mw = ev.matrix_world
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        co = co @ np.array(mw.to_3x3()).T + np.array(mw.translation)
        nn = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("normal", nn)
        nn = nn.reshape(-1, 3)
        nn = nn @ np.array(mw.to_3x3()).T
        P.append(co)
        N.append(nn)
        ev.to_mesh_clear()
    return np.vstack(P), np.vstack(N)


seq = {f: grab(f) for f in FR}

rows = []
for i, f in enumerate(FR):
    p, n = seq[f]
    if i == 0:
        rows.append({"f": f, "vel_mm": 0.0, "acc_mm": 0.0, "nrm_deg": 0.0, "nv": int(len(p))})
        continue
    pm = seq[FR[i - 1]][0]
    vel = np.linalg.norm(p - pm, axis=1).max() * 1000.0
    nm = seq[FR[i - 1]][1]
    a = nm / (np.linalg.norm(nm, axis=1, keepdims=True) + 1e-9)
    b = n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-9)
    cosv = np.clip((a * b).sum(1), -1, 1)
    nrm = np.degrees(np.arccos(cosv)).max()
    if i == 1:
        acc = 0.0
    else:
        pmm = seq[FR[i - 2]][0]
        acc = np.linalg.norm(p - 2 * pm + pmm, axis=1).max() * 1000.0
    rows.append({"f": f, "vel_mm": float(vel), "acc_mm": float(acc), "nrm_deg": float(nrm), "nv": int(len(p))})

output = experiment_output_path("audit_%s.json" % TAG, "skirt-audit", tool_root=_RIGCHECK_ROOT)
write_json(output, rows, indent=1, ensure_ascii=True)
print("AUDIT", TAG, "nv", rows[0]["nv"])
for r in rows:
    if 24 <= r["f"] <= 34:
        print("CUT f%02d vel=%.2f acc=%.2f nrm=%.2f" % (r["f"], r["vel_mm"], r["acc_mm"], r["nrm_deg"]))
v = np.array([r["vel_mm"] for r in rows])
a2 = np.array([r["acc_mm"] for r in rows])
print("AUDIT_SUM vel_max=%.2f@f%d  acc_max=%.2f@f%d  nrm_max=%.2f@f%d"
      % (v.max(), int(v.argmax()) + 1, a2.max(), int(a2.argmax()) + 1,
         max(r["nrm_deg"] for r in rows), int(np.argmax([r["nrm_deg"] for r in rows])) + 1))
