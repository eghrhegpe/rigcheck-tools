"""同源带骨骼件的关节实测（§二十.162）：只解析 glb JSON，不起 Blender。

用途：当目标件的上臂与躯干同壳、只能靠比例注入时，用**同源带骨骼版本**读真实骨长。
莲系列就是这种情况：`_带动作.glb` 有 42 joints，几何与 `_贴图.glb` 同源（54477 vs 54149 顶点）。

做法：递归累积 node 的 T/R/S（或 matrix）求 world 变换，取各 joint 的世界坐标，
直接算 肩→肘→腕 的链长，再除以身高得到占身高比。

用法: python3 glb_rig_probe.py <file.glb> [--height 0.9995] [--json out.json]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, json, struct, glob
import numpy as np
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）

A = sys.argv[1:]
path = A[0]
H = float(A[A.index("--height") + 1]) if "--height" in A else 0.9995
jout = A[A.index("--json") + 1] if "--json" in A else None


def read_json(p):
    with open(p, "rb") as f:
        magic, ver, total = struct.unpack("<4sII", f.read(12))
        off = 12
        while off < total:
            ln, ct = struct.unpack("<II", f.read(8))
            data = f.read(ln)
            if ct == 0x4E4F534A:
                return json.loads(data.decode("utf-8"))
            off += 8 + ln
    raise ValueError("no json")


def trs(n):
    if "matrix" in n:
        return np.array(n["matrix"], dtype=np.float64).reshape(4, 4).T
    T = np.array(n.get("translation", [0, 0, 0]), dtype=np.float64)
    q = np.array(n.get("rotation", [0, 0, 0, 1]), dtype=np.float64)
    S = np.array(n.get("scale", [1, 1, 1]), dtype=np.float64)
    x, y, z, w = q / (np.linalg.norm(q) or 1)
    R = np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]], dtype=np.float64)
    M = np.eye(4)
    M[:3, :3] = R * S
    M[:3, 3] = T
    return M


j = read_json(path)
nodes = j["nodes"]
parent = {}
for i, n in enumerate(nodes):
    for c in n.get("children", []):
        parent[c] = i
world = {}


def W(i):
    if i in world:
        return world[i]
    if i in parent:
        world[i] = W(parent[i]) @ trs(nodes[i])
    else:
        world[i] = trs(nodes[i])
    return world[i]


pos = {nodes[i].get("name", "node%d" % i): W(i)[:3, 3] for i in range(len(nodes))}
print("RIG nodes=%d named=%d" % (len(nodes), len(pos)))

want = ["L_Clavicle", "L_Upperarm", "L_Forearm", "L_Hand", "R_Clavicle", "R_Upperarm",
        "R_Forearm", "R_Hand", "Hip", "Pelvis", "Head"]
for k in want:
    if k in pos:
        p = pos[k]
        print("RIG %-12s %8.1f %8.1f %8.1f mm" % (k, p[0] * 1000, p[1] * 1000, p[2] * 1000))

out = {}
for side in ("L", "R"):
    keys = ["%s_%s" % (side, s) for s in ("Upperarm", "Forearm", "Hand")]
    if not all(k in pos for k in keys):
        print("RIG %s MISSING_JOINTS" % side)
        continue
    a, b, c = (pos[k] for k in keys)
    ua = float(np.linalg.norm(b - a))
    fa = float(np.linalg.norm(c - b))
    clav = pos.get("%s_Clavicle" % side)
    cl = float(np.linalg.norm(a - clav)) if clav is not None else None
    out[side] = dict(uarm_mm=round(ua * 1000, 1), fore_mm=round(fa * 1000, 1),
                     clav_mm=round((cl or 0) * 1000, 1),
                     uarm_pctH=round(ua / H * 100, 2), fore_pctH=round(fa / H * 100, 2))
    print("RIG %s upperarm=%.1fmm (%.2f%%H)  forearm=%.1fmm (%.2f%%H)  clavicle=%.1fmm" % (
        side, ua * 1000, ua / H * 100, fa * 1000, fa / H * 100, (cl or 0) * 1000))
    # 上臂方向：判断是否水平（T 姿态）
    dv = (b - a) / (np.linalg.norm(b - a) or 1)
    print("RIG %s upperarm_dir=[%.3f %.3f %.3f]  |dz|=%.3f" % (side, dv[0], dv[1], dv[2], abs(dv[2])))

# --- 用 POSITION accessor 的 min/max 求本件 bbox，再换算与 rig_from_shell 同口径的 d
_mn = np.array([1e9, 1e9, 1e9]); _mx = -_mn.copy()
for m in j.get("meshes", []):
    for pr in m.get("primitives", []):
        a = j["accessors"][pr["attributes"]["POSITION"]]
        if "min" in a and "max" in a:
            _mn = np.minimum(_mn, np.array(a["min"], dtype=np.float64))
            _mx = np.maximum(_mx, np.array(a["max"], dtype=np.float64))
spans = _mx - _mn
up = int(np.argmax(spans))
_rest = [i for i in range(3) if i != up]
lat = _rest[int(np.argmax([spans[i] for i in _rest]))]
Hm = float(spans[up]); cl = (float(_mx[lat]) + float(_mn[lat])) / 2
print("RIG bbox spans=%s up=%d lat=%d H=%.4f clat=%.4f" % (
    np.round(spans, 4).tolist(), up, lat, Hm, cl))

def dd(name):
    p = pos.get(name)
    if p is None:
        return None
    return abs(p[lat] - cl) / Hm

for side in ("L", "R"):
    sh, el, wr = (dd("%s_%s" % (side, k)) for k in ("Upperarm", "Forearm", "Hand"))
    if None in (sh, el, wr):
        continue
    print("RIG %s d: shoulder=%.4f elbow=%.4f wrist=%.4f" % (side, sh, el, wr))
    print("RIG %s 上臂占总臂(肩→腕)=%.1f%%  前臂=%.1f%%" % (
        side, (el - sh) / (wr - sh) * 100, (wr - el) / (wr - sh) * 100))
    out[side].update(d_shoulder=round(sh, 4), d_elbow=round(el, 4), d_wrist=round(wr, 4),
                     uarm_of_arm=round((el - sh) / (wr - sh), 4),
                     mesh_H=round(Hm, 4))

if jout:
    write_json(jout, out, indent=1)
    print("RIG json " + jout)
