"""spring_inject.py — 给已注入 VRMC_vrm 的 GLB 补 VRMC_springBone（纯 Python，零 Blender）。

口径（ADR §二十.208）：
* 发链从 GLB 节点拓扑反推：名字 `h<链>_<节>`，父节点不是发骨者为链根，单子链向下 =
  一节；出现分叉时另起新链并告警（本资产 29 链 / 64 节，无分叉）。
* 每节写满 VRM 1.0 要求的 5 个字段：stiffness / gravityPower / gravityDir / dragForce /
  hitRadius。刚度沿链递减（根硬梢软），阻尼恒定，重力朝 -Y。
* 写回后自检：扩展存在、链数/节数与拓扑一致、逐节 node 反查名字与链序吻合。

跑法：
    python -m spring_inject <in.vrm.glb> <out.vrm.glb> [--preset soft|mid|stiff]
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import read_json  # noqa: E402

JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942
HAIR_RE = re.compile(r"^h\d+_\d+$")
SKIRT_RE = re.compile(r"^SKIRT-(\d+)-(\d+)$")

# 预设：(根刚度, 梢刚度, dragForce, gravityPower, hitRadius)
PRESETS = {
    "soft":  (1.2, 0.7, 0.45, 0.20, 0.010),
    "mid":   (1.8, 1.0, 0.55, 0.18, 0.010),
    "stiff": (2.6, 1.6, 0.70, 0.15, 0.010),
}


def read_glb(path):
    b = open(path, "rb").read()
    if len(b) < 20 or b[:4] != b"glTF":
        raise SystemExit("不是 GLB：%s" % path)
    total = struct.unpack("<I", b[8:12])[0]
    off, js, bin_ = 12, None, b""
    while off < total:
        clen, ctype = struct.unpack("<II", b[off:off + 8])
        payload = b[off + 8:off + 8 + clen]
        if ctype == JSON_CHUNK:
            js = json.loads(payload.decode("utf-8"))
        elif ctype == BIN_CHUNK:
            bin_ = payload
        off += 8 + clen
    return js, bin_


def write_glb(path, js, bin_):
    txt = json.dumps(js, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    while len(txt) % 4:                      # JSON 段必须 4 字节对齐
        txt += b" "
    chunks = struct.pack("<II", len(txt), JSON_CHUNK) + txt
    if bin_:
        pad = (-len(bin_)) % 4               # BIN 段用 0 补齐
        body = bin_ + b"\x00" * pad
        chunks += struct.pack("<II", len(body), BIN_CHUNK) + body
    out = b"glTF" + struct.pack("<II", 2, 12 + len(chunks)) + chunks
    open(path, "wb").write(out)
    return len(out)


def node_world_matrices(nodes):
    """从 glTF TRS 算每个节点的世界矩阵（4x4，列主序行向量约定：先缩放旋转平移）。"""
    import math

    def mat_mul(a, b):
        return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]

    def trs(n):
        t = n.get("translation") or [0, 0, 0]
        q = n.get("rotation") or [0, 0, 0, 1]
        s = n.get("scale") or [1, 1, 1]
        if "matrix" in n:
            m = n["matrix"]
            return [[m[0], m[4], m[8], m[12]], [m[1], m[5], m[9], m[13]],
                    [m[2], m[6], m[10], m[14]], [m[3], m[7], m[11], m[15]]]
        x, y, z, w = q
        r = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 0],
             [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), 0],
             [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), 0],
             [0, 0, 0, 1]]
        for i in range(3):
            for j in range(3):
                r[i][j] *= s[j]
            r[i][3] = t[i]
        return r

    parent = {}
    for i, n in enumerate(nodes):
        for c in n.get("children") or []:
            parent[c] = i
    cache = {}

    def world(i):
        if i in cache:
            return cache[i]
        m = trs(nodes[i])
        if i in parent:
            m = mat_mul(world(parent[i]), m)
        cache[i] = m
        return m

    return world


def world_to_local(world_fn, idx, p):
    m = world_fn(idx)
    # 只做刚体逆（骨节点不缩放）：R^T * (p - t)
    t = [m[0][3], m[1][3], m[2][3]]
    d = [p[0] - t[0], p[1] - t[1], p[2] - t[2]]
    return [sum(m[k][i] * d[k] for k in range(3)) for i in range(3)]


def build_skirt_chains(nodes, segs=3):
    """裙链：SKIRT-<i>-0..n 由 SKIRT-ROOT 挂出；按 i 分组、按 -<s> 数字升序成链。"""
    idx_by_name = {n.get("name"): i for i, n in enumerate(nodes) if n.get("name")}
    groups = {}
    for nm, i in idx_by_name.items():
        m = SKIRT_RE.match(nm or "")
        if m:
            groups.setdefault(int(m.group(1)), []).append((int(m.group(2)), i))
    chains = []
    for ci in sorted(groups):
        chains.append([i for _s, i in sorted(groups[ci])])
    return chains


def build_chains(nodes):
    """返回 [[node_index,...], ...]，从根到梢。"""
    parent = {}
    for i, n in enumerate(nodes):
        for c in n.get("children") or []:
            parent[c] = i
    hair = {i for i, n in enumerate(nodes) if HAIR_RE.match(n.get("name") or "")}
    roots = sorted(i for i in hair if parent.get(i) not in hair)
    chains, warn = [], []
    for r in roots:
        cur, ch = r, [r]
        while True:
            kids = [c for c in (nodes[cur].get("children") or []) if c in hair]
            if not kids:
                break
            if len(kids) > 1:
                warn.append("分叉：%s 有 %d 个发子骨" % (nodes[cur].get("name"), len(kids)))
                break
            cur = kids[0]
            ch.append(cur)
        chains.append(ch)
    return chains, warn


def build_colliders(nodes, name2i, spec):
    """把世界坐标的碰撞体规格转成 VRM 的节点局部坐标。spec 里的 unit=blender_zup 时
    先做 Z-up→Y-up（(x,y,z)→(x,z,-y)）。返回 (colliders, colliderGroups, groupIndex)。"""
    world = node_world_matrices(nodes)
    conv = (lambda p: [p[0], p[2], -p[1]]) if spec.get("unit") == "blender_zup" \
        else (lambda p: list(p))
    colliders, groups = [], []
    for c in spec.get("colliders") or []:
        node = c["node"]
        if node not in name2i:
            raise SystemExit("× 碰撞体节点不存在：%s" % node)
        idx = name2i[node]
        if c["type"] == "sphere":
            ctr = conv(c["center"])
            r = c["radius"]
            colliders.append({"node": idx, "shape": {
                "sphere": {"offset": [round(x, 5) for x in world_to_local(world, idx, ctr)],
                           "radius": round(r, 5)}}})
        elif c["type"] == "capsule":
            a, b = conv(c["a"]), conv(c["b"])
            r = c["radius"]
            off = world_to_local(world, idx, a)
            tail = world_to_local(world, idx, b)
            colliders.append({"node": idx, "shape": {
                "capsule": {"offset": [round(x, 5) for x in off],
                            "tail": [round(x, 5) for x in tail],
                            "radius": round(r, 5)}}})
        else:
            raise SystemExit("× 未支持的碰撞体类型：%s" % c["type"])
        groups.append({"name": "cg_%s" % node, "colliders": [len(colliders) - 1]})
    for i, g in enumerate(groups):
        g["name"] = "cg_%d" % i
    return colliders, groups


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()  # 管道/GBK 控制台下 print ⚠ 不抛 UnicodeEncodeError
    ap = argparse.ArgumentParser(prog="spring_inject.py")
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--preset", default="mid", choices=sorted(PRESETS))
    ap.add_argument("--skirt", action="store_true", help="同时给 SKIRT-<i>-<s> 裙链注入 spring")
    ap.add_argument("--skirt-stiff", default="0.8,0.5,0.10",
                    help="裙链逐节刚度（默认 0.8,0.5,0.10，ADR 二十.191 口径）")
    ap.add_argument("--colliders", default="",
                    help="碰撞体规格 JSON（世界坐标；unit=blender_zup 时自动转 Y-up）")
    a = ap.parse_args(argv)

    js, bin_ = read_glb(a.src)
    nodes = js.get("nodes") or []
    ext = js.get("extensions")
    if not isinstance(ext, dict):
        ext = {}
        js["extensions"] = ext
    if "VRMC_vrm" not in ext:
        raise SystemExit("× 没找到 VRMC_vrm，先跑 vrm_patch.py 再注 spring")
    ext.pop("VRMC_springBone", None)          # 幂等：重跑不叠加

    chains, warn = build_chains(nodes)
    skirt_chains = build_skirt_chains(nodes) if a.skirt else []
    name2i = {n.get("name"): i for i, n in enumerate(nodes) if n.get("name")}
    colliders, collider_groups, collider_applies = [], [], []
    if a.colliders:
        spec = read_json(a.colliders)
        colliders, collider_groups = build_colliders(nodes, name2i, spec)
        n_arm = sum(1 for c in spec.get("colliders") or [] if c.get("applies_to") == "skirt")
        collider_applies = ["skirt"] * n_arm + ["all"] * (len(collider_groups) - n_arm)
    s_root, s_tip, drag, gpow, hrad = PRESETS[a.preset]
    skirt_stiff = [float(x) for x in a.skirt_stiff.split(",")] if a.skirt else []
    springs = []
    for ch in chains + skirt_chains:
        is_skirt = ch in skirt_chains
        n = len(ch)
        joints = []
        for k, idx in enumerate(ch):
            t = k / max(1, n - 1)
            if is_skirt and skirt_stiff:
                j = min(len(skirt_stiff) - 1, int(round(t * (len(skirt_stiff) - 1))))
                st = skirt_stiff[j]
            else:
                st = s_root + (s_tip - s_root) * t
            joints.append({
                "node": idx,
                "stiffness": round(st, 3),
                "gravityPower": gpow,
                "gravityDir": [0, -1, 0],
                "dragForce": drag,
                "hitRadius": 0.02 if is_skirt else hrad,
            })
        grp = [g for g in range(len(collider_groups))
               if collider_applies[g] in (("skirt",) if is_skirt else ("hair", "all"))] \
            if collider_groups else []
        if not is_skirt and not collider_groups:
            grp = []
        springs.append({
            "name": ("skirt_%s" % (nodes[ch[0]].get("name") or ch[0])) if is_skirt
                    else ("hair_%s" % (nodes[ch[0]].get("name") or ch[0])),
            "joints": joints,
            "colliderGroups": grp,
        })
    ext["VRMC_springBone"] = {
        # VRM 1.0 的扩展版本字段叫 specVersion（与 VRMC_vrm 一致）；
        # three-vrm 只认这个键，写成 specificationVersion 会静默不建 joint（2026-12-11 实测）。
        "specVersion": "1.0",
        "colliders": colliders,
        "colliderGroups": collider_groups,
        "springs": springs,
    }
    used = list(js.get("extensionsUsed") or [])
    if "VRMC_springBone" not in used:
        used.append("VRMC_springBone")
        js["extensionsUsed"] = used

    size = write_glb(a.dst, js, bin_)

    # ── 回读自检 ───────────────────────────────────────────────
    js2, _ = read_glb(a.dst)
    sb = (js2.get("extensions") or {}).get("VRMC_springBone")
    assert sb, "扩展没写进去"
    assert sb["specVersion"] == "1.0"
    assert len(sb["springs"]) == len(chains) + len(skirt_chains), "链数不符：%d vs %d" % (
        len(sb["springs"]), len(chains) + len(skirt_chains))
    joint_total = 0
    for src_ch, sp in zip(chains + skirt_chains, sb["springs"]):
        assert len(sp["joints"]) == len(src_ch), "链 %s 节数不符" % sp["name"]
        for want, j in zip(src_ch, sp["joints"]):
            assert js2["nodes"][j["node"]]["name"] == nodes[want]["name"], "链序不吻合"
            joint_total += 1
    assert len(sb["colliders"]) == len(colliders), "collider 数不符"
    print("SI preset=%s chains=%d joints=%d colliders=%d groups=%d size=%dB check=OK"
          % (a.preset, len(springs), joint_total, len(colliders), len(collider_groups), size))
    if warn:
        print("⚠ " + "；".join(warn))
    return 0


if __name__ == "__main__":
    sys.exit(main())
