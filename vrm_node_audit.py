"""导出侧节点/链断言：读 .vrm/.glb 的 JSON，验零权重骨与 spring 链是否**真的**在文件里（四十四轮）

为什么不在 Blender 里看骨表：DCC 的 "Deform Bones Only" 只导出参与蒙皮的骨骼，
零权重骨有可能被导出器丢掉；Blender 骨表里有 ≠ 交付件里有。芭芭拉丢 spring 就是
「筛到 0 个还静默通过」发生在导出端的翻版，证据必须在导出之后。

用法（纯 Python，不开 Blender）: python _rigcheck/vrm_node_audit.py <file.vrm> --expect-bones a,b,c [--chain name=joint1,joint2,...] [--json out.json]
  缺任一骨 → NODE-MISSING；链不存在 / joints 为空 / colliderGroups 空 → CHAIN-BAD；全部命中 → OK
退出码：0 全过；2 有失配（便于 gate 串联）
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
from rigcheck_util import exit_cli  # noqa: E402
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


def load_glb_full(path):
    """(gltf_json, bin_chunk)——承重断言要读 JOINTS_0/WEIGHTS_0。"""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"glTF":
        raise SystemExit("NOT-GLB %s" % path)
    off, js, bn = 12, None, None
    while off < len(data):
        clen, ctype = struct.unpack_from("<II", data, off)
        body = data[off + 8: off + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(body.decode("utf-8"))
        elif ctype == 0x004E4942:
            bn = body
        off += 8 + clen
    if js is None:
        raise SystemExit("NO-JSON-CHUNK")
    return js, bn


def audit_humanoid_weights(path):
    """按文件自己的 humanoid 映射查「子树承重」，返回 (rows, bad)。

    为什么要能在导出件上复判（2026-12-10）：inject 时的承重体检只保护"新写的文件"，
    已经交付出去的 `.vrm` 一旦 humanoid 落到空骨，动画不动却没人发现——判据必须两处入口同一口径。
    """
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
    import vrm_inject as vi
    g, bn = load_glb_full(path)
    counts = vi._dominant_counts(g, bn)
    hb = (((g.get("extensions") or {}).get("VRMC_vrm") or {}).get("humanoid") or {}).get("humanBones") or {}
    names = [n.get("name", "") for n in g.get("nodes", [])]
    rows, bad = [], []
    for sem, slot in hb.items():
        idx = slot.get("node")
        if not isinstance(idx, int):
            continue
        sub = vi._subtree(g, idx)
        w = sum(counts.get(i, 0) for i in sub)
        rows.append({"semantic": sem, "bone": names[idx] if idx < len(names) else "", "subtree_dom": w})
        if w == 0:
            bad.append("HUMANOID-EMPTY %s=%s" % (sem, names[idx] if idx < len(names) else idx))
    return rows, bad


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--expect-bones", default="")
    ap.add_argument("--chain", action="append", default=[])
    ap.add_argument("--json", default="")
    ap.add_argument("--weights", action="store_true",
                    help="按文件自己的 humanoid 映射查子树承重（空骨 → HUMANOID-EMPTY）")
    ap.add_argument("--allow-empty", default="",
                    help="允许为空的语义槽（逗号分隔，如 leftHand,rightHand）：放过也留 ALLOWED 行")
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
            attrs = pr.get("attributes") or {}
            acc = (g.get("accessors") or [])[attrs["POSITION"]] if "POSITION" in attrs else None
            if acc:
                verts += int(acc.get("count") or 0)
    rep = {"file": a.file, "nodes": len(names), "meshes": n_meshes, "verts": verts,
           "missing_bones": miss, "chains": {}}
    bad = []
    if a.min_meshes and n_meshes < a.min_meshes:
        bad.append("MESH-MISSING %d/%d" % (n_meshes, a.min_meshes))
    if miss:
        bad.append("NODE-MISSING %d %s" % (len(miss), miss[:8]))
    sb = (g.get("extensions") or {}).get("VRMC_springBone") or {}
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
    if a.weights:
        rows, wbad = audit_humanoid_weights(a.file)
        allow = {x for x in a.allow_empty.split(",") if x}
        hard = [b for b in wbad if b.split()[1].split("=")[0] not in allow]
        for b in wbad:
            sem = b.split()[1].split("=")[0]
            print("VNODES %s%s" % (b, "（已登记 allow）" if sem in allow else ""))
        rep["humanoid"] = {"bones": len(rows), "empty": [b for b in wbad],
                           "empty_allowed": sorted(allow)}
        bad.extend(hard)
    print("VNODES nodes=%d meshes=%d verts=%d missing=%d" % (len(names), n_meshes, verts, len(miss)))
    for c, v in rep["chains"].items():
        print("VNODES chain %-14s joints=%d colliders=%s" % (c, v["joints"], v["colliders_nonempty"]))
    print("VNODES RESULT", "OK" if not bad else "FAIL " + " | ".join(bad))
    if a.json:
        write_json(a.json, rep, indent=2)
    return 0 if not bad else 2


if __name__ == "__main__":
    sys.exit(exit_cli(main, sys.argv[1:]))
