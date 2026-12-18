"""skirt_binding_identity.py — 三种身份分开算 + 绑定修订号（binding_revision）

    blender -b --factory-startup -P skirt/skirt_binding_identity.py -- <blend> --json out.json
    blender -b --factory-startup -P skirt/skirt_binding_identity.py -- <blend> --check lock.json

为什么分三种（评审要求）：
    Skeleton identity  骨名 / 层级 / 静置头尾位置        —— 改骨名或改层级才会变
    Geometry identity  网格名 / 顶点数 / 包围盒 / 顶点和  —— 改建模才变
    Weight identity    每件每组的权重质量（保留三位）      —— 改绑定就变
    binding_revision   由 weight identity + 修复策略派生   —— 让「用了哪一版绑定」可一句话回答

纪律：
    · skeleton 不变 ≠ 协议兼容。权重变过，姿态响应/跟随输入/穿透读数都要重测。
    · binding_revision 必须进工况身份块，不许只靠外层文件 sha256 间接表达。
"""

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import argparse
import hashlib
import json
import os
import sys


def _h(payload):
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def skeleton_identity(arm):
    rows = []
    for b in arm.data.bones:
        head = (arm.matrix_world @ b.matrix_local).to_translation()
        rows.append([b.name, b.parent.name if b.parent else None,
                     round(head.x, 4), round(head.y, 4), round(head.z, 4),
                     round(b.length, 4)])
    rows.sort()
    return _h(rows), len(rows)


def geometry_identity(objs):
    rows = []
    for o in objs:
        vs = o.data.vertices
        n = len(vs)
        if not n:
            rows.append([o.name, 0, None, None])
            continue
        wco = [o.matrix_world @ v.co for v in vs]
        bbox = [round(min(p[i] for p in wco), 4) for i in range(3)] + \
               [round(max(p[i] for p in wco), 4) for i in range(3)]
        s = [round(sum(p[i] for p in wco), 3) for i in range(3)]
        rows.append([o.name, n, bbox, s])
    rows.sort(key=lambda r: r[0])
    return _h(rows), sum(len(o.data.vertices) for o in objs)


def weight_identity(objs):
    """按「网格 → 组名 → 权重质量（三位小数）」编码；只认权重大于 0 的组。"""
    rows = []
    for o in objs:
        gname = {vg.index: vg.name for vg in o.vertex_groups}
        mass = {}
        for v in o.data.vertices:
            for g in v.groups:
                if g.weight <= 0:
                    continue
                nm = gname.get(g.group, "?")
                mass[nm] = mass.get(nm, 0.0) + g.weight
        rows.append([o.name, [[k, round(mass[k], 3)] for k in sorted(mass)]])
    rows.sort(key=lambda r: r[0])
    return _h(rows), len(rows)


def binding_revision(weight_id, policy):
    return _h({"weight_identity": weight_id, "policy": policy})


def describe(blend, policy="side_fix+trim4:protect_thigh"):
    import bpy
    bpy.ops.wm.open_mainfile(filepath=blend)
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    objs = [o for o in bpy.data.objects if o.type == "MESH"]
    sk, nb = skeleton_identity(arm)
    ge, nv = geometry_identity(objs)
    we, nm = weight_identity(objs)
    return {
        "schema": "skirt_binding_identity/1",
        "asset": os.path.basename(blend),
        "sha256": hashlib.sha256(open(blend, "rb").read()).hexdigest(),
        "skeleton": {"identity": sk, "bones": nb},
        "geometry": {"identity": ge, "vertices": nv, "meshes": nm},
        "weight": {"identity": we, "meshes": nm},
        "binding_revision": binding_revision(we, policy),
        "policy": policy,
        "note": "skeleton 不变不代表协议兼容；权重变过就必须重测读数",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--json")
    ap.add_argument("--check")
    ap.add_argument("--policy", default="side_fix+trim4:protect_thigh")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])

    doc = describe(a.blend, a.policy)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(json.dumps(doc, ensure_ascii=False, indent=1))

    rc = 0
    if a.check:
        lock = read_json(a.check)
        checks = {
            "sha256": (doc["sha256"], lock.get("sha256")),
            "skeleton_identity": (doc["skeleton"]["identity"], lock.get("skeleton_identity")),
            "geometry_identity": (doc["geometry"]["identity"], lock.get("geometry_identity")),
            "weight_identity": (doc["weight"]["identity"], lock.get("weight_identity")),
            "binding_revision": (doc["binding_revision"], lock.get("binding_revision")),
        }
        bad = {k: v for k, v in checks.items() if v[1] is not None and v[0] != v[1]}
        rc = 1 if bad else 0
        print("IDENTITY_CHECK %s" % json.dumps({"ok": not bad, "mismatch": bad,
                                                "expected": lock, "actual": {k: v[0] for k, v in checks.items()}},
                                               ensure_ascii=False))
        return rc
    print("IDENTITY %s" % json.dumps(doc, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())