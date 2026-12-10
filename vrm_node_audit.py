"""导出侧节点/链断言：读 .vrm/.glb 的 JSON，验零权重骨与 spring 链是否**真的**在文件里（四十四轮）

为什么不在 Blender 里看骨表：DCC 的 "Deform Bones Only" 只导出参与蒙皮的骨骼，
零权重骨有可能被导出器丢掉；Blender 骨表里有 ≠ 交付件里有。芭芭拉丢 spring 就是
「筛到 0 个还静默通过」发生在导出端的翻版，证据必须在导出之后。

用法（纯 Python，不开 Blender）: python _rigcheck/vrm_node_audit.py <file.vrm> --expect-bones a,b,c [--chain name=joint1,joint2,...] [--json out.json]
  缺任一骨 → NODE-MISSING；链不存在 / joints 为空 / colliderGroups 空 → CHAIN-BAD；全部命中 → OK
退出码：0 全过；2 有失配（便于 gate 串联）
"""
import argparse
import json
import struct
import sys


def load_gltf_json(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"glTF":
        raise SystemExit("NOT-GLB %s" % path)
    _magic, _ver, _len = struct.unpack_from("<III", data, 0)
    off, out = 12, None
    while off < len(data):
        clen, ctype = struct.unpack_from("<II", data, off)
        if ctype == 0x4E4F534A:
            out = json.loads(data[off + 8: off + 8 + clen].decode("utf-8"))
            break
        off += 8 + clen
    if out is None:
        raise SystemExit("NO-JSON-CHUNK")
    return out


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--expect-bones", default="")
    ap.add_argument("--chain", action="append", default=[])
    ap.add_argument("--json", default="")
    ap.add_argument("--min-meshes", type=int, default=0,
                    help="件数下限：导出器默认只导顶点最多的一件，半份文件也会节点齐全（四十八轮实测 1/20）")
    a = ap.parse_args(argv)
    g = load_gltf_json(a.file)
    names = [n.get("name", "") for n in g.get("nodes", [])]
    miss = [b for b in [x for x in a.expect_bones.split(",") if x] if b not in names]
    n_meshes = len(g.get("meshes") or [])
    verts = 0
    for m in g.get("meshes") or []:
        for pr in m.get("primitives") or []:
            acc = (g.get("accessors") or [])[pr.get("attributes", {}).get("POSITION", -1)] if pr.get("attributes") else None
            if acc:
                verts += int(acc.get("count") or 0)
    rep = {"file": a.file, "nodes": len(names), "meshes": n_meshes, "verts": verts,
           "missing_bones": miss, "chains": {}}
    bad = []
    if a.min_meshes and n_meshes < a.min_meshes:
        bad.append("MESH-MISSING %d/%d" % (n_meshes, a.min_meshes))
    if miss:
        bad.append("NODE-MISSING %d %s" % (len(miss), miss[:8]))
    sb = g.get("extensions", {}).get("VRMC_springBone", {})
    springs = sb.get("springs", [])
    parent_of = {}
    for i, n in enumerate(g.get("nodes", [])):
        for c in n.get("children", []):
            parent_of[c] = i
    for spec in a.chain:
        cname, joints = spec.split("=", 1)
        want = [j for j in joints.split(",") if j]
        hit = None
        for sp in springs:
            jn = []
            for j in sp.get("joints", []):
                nid = (j or {}).get("node") if isinstance(j, dict) else j
                jn.append(names[nid] if isinstance(nid, int) and nid < len(names) else str(nid))
            if jn[:len(want)] == want:
                hit = sp
                break
        ok_j = hit is not None and len(hit.get("joints", [])) == len(want)
        # joints 必须是**逐级祖先链**：分支（兄弟）塞进一条链在 three-vrm 里能跑，换运行时可能整个人丢掉。
        if ok_j:
            ids = [j.get("node") if isinstance(j, dict) else j for j in hit.get("joints", [])]
            for x, y in zip(ids, ids[1:]):
                if parent_of.get(y) != x:
                    ok_j = False
                    break
        ok_c = hit is not None and len(hit.get("colliderGroups", [])) > 0
        rep["chains"][cname] = {"joints_ok": ok_j, "colliders_nonempty": ok_c,
                                "joints": (len(hit.get("joints", [])) if hit else 0)}
        if not ok_j:
            bad.append("CHAIN-JOINTS %s" % cname)
        if not ok_c:
            bad.append("CHAIN-COLLIDERS %s" % cname)
    print("VNODES nodes=%d meshes=%d verts=%d missing=%d" % (len(names), n_meshes, verts, len(miss)))
    for c, v in rep["chains"].items():
        print("VNODES chain %-14s joints=%d colliders=%s" % (c, v["joints"], v["colliders_nonempty"]))
    print("VNODES RESULT", "OK" if not bad else "FAIL " + " | ".join(bad))
    if a.json:
        open(a.json, "w").write(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if not bad else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
