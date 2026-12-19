# 摘自 rigcheck-binding/千恋万花-常陆茉子/绑定过程石山/anim_v1/diagnostics/probes/probe_glb.py（绑定区清空，2026-12-10 抽入工具仓）
"""diagnostics/probes/probe_glb.py — 纯 Python 解析 GLB，查动画轨道真相（不经 Blender）
问题：NLA 导出的动画是否非 identity？轨道 target node 是否 == skin joints？
"""
# path bootstrap: repo root + script dir (moved into diagnostics/probes)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from tools.glb import glbchunk  # noqa: E402
import struct
import sys

def load_glb_json(path):
    return glbchunk.load(path)[0]

def read_accessor(g, idx, path):
    acc = g["accessors"][idx]
    bv = g["bufferViews"][acc["bufferView"]]
    with open(path, "rb") as f:
        data = f.read()
    boff = 20  # 12 header + 8 chunk0 len/type ... recompute properly below
    # find BIN chunk start
    jl = struct.unpack_from("<I", data, 12)[0]
    bin_off = 20 + 8 + jl
    start = bin_off + bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    n = acc["count"]
    comp = acc["componentType"]
    ctype = {5121: "B", 5123: "H", 5125: "I", 5126: "f"}[comp]
    nc = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[acc["type"]]
    sz = struct.calcsize(ctype)
    vals = struct.unpack_from(f"<{n*nc}{ctype}", data, start)
    return [list(vals[i*nc:(i+1)*nc]) for i in range(n)]


def main():
    P = _argv()[0]
    g = load_glb_json(P)
    skins = g.get("skins", [])
    joints = set()
    for s in skins:
        for j in s["joints"]:
            joints.add(g["nodes"][j]["name"])
    print(f"skin joints: {len(joints)}")
    anims = g.get("animations", [])
    print(f"animations: {len(anims)}")
    for a in anims:
        tgt_nodes = set()
        for ch in a["channels"]:
            tgt_nodes.add(g["nodes"][ch["target"]["node"]]["name"])
        inn = tgt_nodes & joints
        print(f"  '{a['name']}': {len(a['channels'])} channels, targets {len(tgt_nodes)} nodes, "
              f"命中 skin joints: {len(inn)}")
        if inn:
            print(f"     e.g. {sorted(inn)[:5]}")
        # 采样一条 rotation 轨道看是否 identity
        for ch in a["channels"][:1]:
            smp = a["samplers"][ch["sampler"]]
            out = read_accessor(g, smp["output"], P)
            # rotation quat identity = [0,0,0,1]
            nonid = sum(1 for v in out if not (abs(v[0])<1e-4 and abs(v[1])<1e-4 and abs(v[2])<1e-4 and abs(v[3]-1)<1e-3))
            print(f"     sampler0 {ch['target']['path']} out={len(out)} vals, non-identity={nonid}, first={out[0]}")


if __name__ == "__main__":
    main()
