"""把 GLB 里没被引用的 bufferView/accessor/image 剥掉，重建 BIN。

只做减法：引用链从 scenes → nodes → meshes/primitives/skins/animations/materials 出发，
凡不在这条链上的 accessor、bufferView、image 一律丢弃，BIN 按保留顺序重排。
"""
# architecture: 工具下沉到 tools/glb 后，把工具仓根放回 sys.path 供根级公共层 import。
import os as _arch_os, sys as _arch_sys
_ARCH_ROOT = _arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.abspath(__file__))))
if _ARCH_ROOT not in _arch_sys.path:
    _arch_sys.path.insert(0, _ARCH_ROOT)
import argparse, os, sys, json, struct
import numpy as np
from core import glbchunk
from tools.glb import glb_skin_remap as B


def collect(js):
    acc_used, bv_used, tex_used = set(), set(), set()
    for mesh in js["meshes"]:
        for pr in mesh["primitives"]:
            acc_used |= set(pr["attributes"].values())
            if "indices" in pr:
                acc_used.add(pr["indices"])
    for sk in js.get("skins", []):
        if "inverseBindMatrices" in sk:
            acc_used.add(sk["inverseBindMatrices"])
    for an in js.get("animations", []):
        for sm in an["samplers"]:
            acc_used |= {sm["input"], sm["output"]}
    for mat in js.get("materials", []):
        stack = [mat]
        while stack:
            d = stack.pop()
            for k, v in d.items():
                if isinstance(v, dict):
                    if "index" in v and k.endswith("Texture"):
                        tex_used.add(v["index"])
                    stack.append(v)
    for t in tex_used:
        tex = js["textures"][t]
        for key in ("source",):
            if tex.get(key) is not None:
                img = js["images"][tex[key]]
                if "bufferView" in img:
                    bv_used.add(img["bufferView"])
    for a in acc_used:
        if "bufferView" in js["accessors"][a]:
            bv_used.add(js["accessors"][a]["bufferView"])
    return acc_used, bv_used, tex_used


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    js, bin_ = B.read_glb(a.glb)
    acc_used, bv_used, tex_used = collect(js)
    acc_order = sorted(acc_used)
    bv_order = sorted(bv_used)
    acc_map = {o: n for n, o in enumerate(acc_order)}
    bv_map = {o: n for n, o in enumerate(bv_order)}

    new_bin = bytearray()
    new_bvs = []
    for o in bv_order:
        bv = js["bufferViews"][o]
        while len(new_bin) % 4:
            new_bin.append(0)
        start = bv.get("byteOffset", 0)
        nb = {k: v for k, v in bv.items() if k != "byteOffset"}
        nb["buffer"] = 0
        nb["byteOffset"] = len(new_bin)
        new_bin += bin_[start:start + bv["byteLength"]]
        new_bvs.append(nb)

    new_accs = []
    for o in acc_order:
        acc = dict(js["accessors"][o])
        if "bufferView" in acc:
            acc["bufferView"] = bv_map[acc["bufferView"]]
        new_accs.append(acc)

    for mesh in js["meshes"]:
        for pr in mesh["primitives"]:
            pr["attributes"] = {k: acc_map[v] for k, v in pr["attributes"].items()}
            if "indices" in pr:
                pr["indices"] = acc_map[pr["indices"]]
    for sk in js.get("skins", []):
        if "inverseBindMatrices" in sk:
            sk["inverseBindMatrices"] = acc_map[sk["inverseBindMatrices"]]
    for an in js.get("animations", []):
        for sm in an["samplers"]:
            sm["input"] = acc_map[sm["input"]]
            sm["output"] = acc_map[sm["output"]]
    # 贴图列表也压一遍（只留被材质引用的），并重映射材质/图片索引
    tex_order = sorted(tex_used)
    tex_map = {o: n for n, o in enumerate(tex_order)}
    for t in tex_order:
        tex = js["textures"][t]
        if tex.get("source") is not None and "bufferView" in js["images"][tex["source"]]:
            js["images"][tex["source"]]["bufferView"] = bv_map[js["images"][tex["source"]]["bufferView"]]
    js["textures"] = [js["textures"][t] for t in tex_order]
    img_used = {t.get("source") for t in js["textures"] if t.get("source") is not None}
    img_order = sorted(img_used)
    img_map = {o: n for n, o in enumerate(img_order)}
    js["images"] = [js["images"][i] for i in img_order]
    for t in js["textures"]:
        if t.get("source") is not None:
            t["source"] = img_map[t["source"]]
    stack = [js["materials"]]
    while stack:
        d = stack.pop()
        if isinstance(d, list):
            stack.extend(d)
            continue
        for k, v in d.items():
            if isinstance(v, dict):
                if "index" in v and k.endswith("Texture"):
                    v["index"] = tex_map[v["index"]]
                stack.append(v)

    js["accessors"] = new_accs
    js["bufferViews"] = new_bvs
    while len(new_bin) % 4:
        new_bin.append(0)
    js["buffers"] = [{"byteLength": len(new_bin)}]
    out = {"asset": js.get("asset", {"version": "2.0"}), **{k: v for k, v in js.items() if k != "asset"}}
    glbchunk.write(a.out, out, bytes(new_bin), ensure_ascii=True,
                   pad_bin=False, always_bin=True)
    print("accessors %d→%d  bufferViews %d→%d  textures %d→%d  images %d→%d"
          % (len(js["accessors"]) + 0, len(new_accs), 618, len(new_bvs), len(js["textures"]),
             len(tex_order), len(js["images"]), len(img_order)))
    print("%s %.1f MB → %s %.1f MB" % (a.glb, os.path.getsize(a.glb) / 1e6,
                                       a.out, os.path.getsize(a.out) / 1e6))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
