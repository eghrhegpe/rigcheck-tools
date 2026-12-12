"""把重打包（新 UV）搬进绑定件：按 xatlas vmapping 重映射顶点属性，保留骨骼/动画/蒙皮。

原理：xatlas 返回 vmapping（新顶点 → 原顶点）。所以新网格的 JOINTS_0/WEIGHTS_0 就是原数组在
vmapping 上取一遍，skeleton / inverseBindMatrices / 动画（作用在节点 TRS 上）原样保留。

只读原件：进出各算 sha256。产物是独立的 *_rigged.glb，不覆盖原文件。
"""
import argparse
import hashlib
import json
import os
import struct
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from PIL import Image

import rebake_probe as rb  # noqa: E402
from rebake_probe import bake, fidelity  # noqa: E402
from xatlas_pack import atlas_generate  # noqa: E402


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def read_glb(path):
    raw = open(path, "rb").read()
    jlen = struct.unpack("<I", raw[12:16])[0]
    js = json.loads(raw[20:20 + jlen])
    bin_off = 20 + jlen + 8
    return js, raw[bin_off:]


def acc(js, bin_, i):
    a = js["accessors"][i]
    bv = js["bufferViews"][a["bufferView"]]
    dt = COMP[a["componentType"]]
    n = NCOMP[a["type"]]
    cnt = a["count"]
    stride = bv.get("byteStride") or dt().itemsize * n
    base = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    buf = np.frombuffer(bin_, dtype=dt, count=(cnt - 1) * stride // dt().itemsize + n,
                        offset=base)
    if stride != dt().itemsize * n:
        buf = np.frombuffer(bin_[base:base + stride * (cnt - 1) + n * dt().itemsize], dtype=np.uint8)
        idx = np.arange(cnt)[:, None] * stride + np.arange(n * dt().itemsize)[None, :]
        buf = buf[idx].view(dt).reshape(cnt, n)
    return np.asarray(buf, dtype=np.float32 if dt == np.float32 else buf.dtype).reshape(cnt, n)


class Writer:
    def __init__(self, js, bin_):
        self.js = js
        self.bin = bytearray(bin_)

    def add(self, arr, target=None, typesize=None):
        arr = np.ascontiguousarray(arr)
        while len(self.bin) % 4:
            self.bin.append(0)
        off = len(self.bin)
        dt = arr.dtype
        self.bin += arr.tobytes()
        bv = {"buffer": 0, "byteOffset": off, "byteLength": arr.nbytes}
        if target:
            bv["target"] = target
        self.js["bufferViews"].append(bv)
        comp = {np.dtype("uint8"): 5121, np.dtype("uint16"): 5123, np.dtype("uint32"): 5125,
                np.dtype("float32"): 5126}[dt]
        acc_ = {"bufferView": len(self.js["bufferViews"]) - 1, "componentType": comp,
                "count": int(arr.shape[0]), "type": "SCALAR" if arr.ndim == 1 else
                f"VEC{arr.shape[1]}"}
        if arr.ndim > 1 and arr.shape[1] == 16:
            acc_["type"] = "MAT4"
        self.js["accessors"].append(acc_)
        return len(self.js["accessors"]) - 1

    def write(self, path, images=None):
        self.js["buffers"] = [{"byteLength": len(self.bin)}]
        js = json.dumps(self.js, separators=(",", ":")).encode()
        while len(js) % 4:
            js += b" "
        total = 12 + 8 + len(js) + 8 + len(self.bin)
        out = bytearray(b"glTF" + struct.pack("<II", 2, total))
        out += struct.pack("<I", len(js)) + b"JSON" + js
        out += struct.pack("<I", len(self.bin)) + b"BIN\x00" + self.bin
        open(path, "wb").write(bytes(out))


def main(argv=None):
    ap = argparse.ArgumentParser(description="重打包 + 绑权重映射（不覆盖原件）")
    ap.add_argument("--glb", default=rb.DEFAULT)
    ap.add_argument("--res", type=int, default=2048)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)

    before = sha256(a.glb)
    js, bin_ = read_glb(a.glb)
    prim = js["meshes"][0]["primitives"][0]
    attrs = prim["attributes"]
    POS = acc(js, bin_, attrs["POSITION"]).astype(np.float64)
    NRM = acc(js, bin_, attrs["NORMAL"]) if "NORMAL" in attrs else None
    UV = acc(js, bin_, attrs["TEXCOORD_0"]).astype(np.float64)
    J = acc(js, bin_, attrs["JOINTS_0"])
    W = acc(js, bin_, attrs["WEIGHTS_0"])
    IDX = acc(js, bin_, prim["indices"]).astype(np.uint32).ravel()

    print("原件 顶点 %d 面 %d 骨 %d 权重和 p50 %.3f 动画 %d" %
          (len(POS), len(IDX) // 3, len(js["skins"][0]["joints"]),
           float(np.median(W.sum(1)), ), len(js.get("animations", []))))

    vm, idx, uvb, _ = atlas_generate(POS.astype(np.float32), IDX.reshape(-1, 3).astype(np.uint32),
                                     resolution=a.res, padding=4, brute_force=False)
    vm = np.asarray(vm).ravel()
    idx = np.asarray(idx).astype(np.uint32).ravel()
    uvn = np.asarray(uvb, np.float64).reshape(-1, 2)   # 逐顶点，不能按面展开（否则 count 与 POSITION 不符）

    w = Writer(js, bin_)
    attrs["POSITION"] = w.add(POS[vm].astype(np.float32), 34962)
    if NRM is not None:
        n2 = NRM[vm] / (np.linalg.norm(NRM[vm], axis=1, keepdims=True) + 1e-9)
        attrs["NORMAL"] = w.add(n2.astype(np.float32), 34962)
    attrs["TEXCOORD_0"] = w.add(uvn.astype(np.float32), 34962)
    attrs["JOINTS_0"] = w.add(J[vm], 34962)
    attrs["WEIGHTS_0"] = w.add(W[vm], 34962)
    prim["indices"] = w.add(idx, 34963)
    uv_face_old = UV[vm][idx].reshape(-1, 3, 2)
    uv_face_new = uvn[idx].reshape(-1, 3, 2)

    # 三张图都得换布局：baseColor 换了 UV 不换图 = 全错；normal / metallicRoughness
    # 同样按旧 UV 布局，不换就是"用新 UV 采样旧布局"，法线会乱。
    mat = js["materials"][0]
    pmr = mat.get("pbrMetallicRoughness", {})
    roles = []
    if "baseColorTexture" in pmr:
        roles.append(("base", pmr["baseColorTexture"]))
    if "metallicRoughnessTexture" in pmr:
        roles.append(("mr", pmr["metallicRoughnessTexture"]))
    if "normalTexture" in mat:
        roles.append(("normal", mat["normalTexture"]))
    while len(w.bin) % 4:
        w.bin.append(0)
    for role, ref in roles:
        src_i = js["textures"][ref["index"]]["source"]
        bv0 = js["bufferViews"][js["images"][src_i]["bufferView"]]
        raw = bin_[bv0.get("byteOffset", 0): bv0.get("byteOffset", 0) + bv0["byteLength"]]
        img = np.asarray(Image.open(__import__("io").BytesIO(raw)).convert("RGB"))
        if role == "normal":
            v = img.astype(np.float32) / 127.5 - 1.0          # 解成向量再搬，最后重新归一化
            rep = np.zeros_like(v, np.uint8)
            for c in range(3):
                ch = np.clip((v[:, :, c] + 1) * 127.5, 0, 255).astype(np.uint8)
                ch3 = np.dstack([ch, ch, ch])
                ch_b, _ = bake(ch3, uv_face_old, uv_face_new, a.res)
                rep[:, :, c] = ch_b[:, :, 0]
            nv = rep.astype(np.float32) / 127.5 - 1.0
            nv /= (np.linalg.norm(nv, axis=2, keepdims=True) + 1e-6)
            rep = np.clip((nv + 1) * 127.5, 0, 255).astype(np.uint8)
            out_img = Image.fromarray(rep)
        else:
            b, _ = bake(img[:, :, ::-1].copy(), uv_face_old, uv_face_new, a.res)   # 内部按 BGR 处理
            out_img = Image.fromarray(b[:, :, ::-1])
        buf = __import__("io").BytesIO()
        out_img.save(buf, format="PNG")
        blob = buf.getvalue()
        off = len(w.bin)
        w.bin += blob
        w.js["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": len(blob)})
        w.js.setdefault("images", []).append({"bufferView": len(w.js["bufferViews"]) - 1,
                                              "mimeType": "image/png"})
        w.js.setdefault("textures", []).append({"sampler": 0, "source": len(w.js["images"]) - 1})
        ref["index"] = len(w.js["textures"]) - 1

    out = a.out or os.path.join(os.path.dirname(a.glb), f"_repack_{a.res}",
                                "lian_repack2048_rigged.glb")
    w.write(out)
    after = sha256(a.glb)
    assert before == after, "原件被改动"

    # 验证：新权重和、关节最大索引、法线长度
    Wn = W[vm].sum(1)
    assert len(uvn) == len(vm), "UV 顶点数 %d != 顶点数 %d" % (len(uvn), len(vm))
    print("新件 顶点 %d 面 %d  权重和 p50 %.3f  min %.3f max %.3f  关节上限 %d (骨数 %d)" %
          (len(vm), len(idx) // 3, float(np.median(Wn)), Wn.min(), Wn.max(),
           int(J[vm].max()), len(js["skins"][0]["joints"])))
    print("原件 sha256 未变:", before[:12])
    print("产出", out, "%.1f MB" % (os.path.getsize(out) / 1e6))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
