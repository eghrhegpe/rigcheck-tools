"""把重打包（新 UV）搬进绑定件：按 xatlas vmapping 重映射顶点属性，保留骨骼/动画/蒙皮。

原理：xatlas 返回 vmapping（新顶点 → 原顶点）。所以新网格的 JOINTS_0/WEIGHTS_0 就是原数组在
vmapping 上取一遍，skeleton / inverseBindMatrices / 动画（作用在节点 TRS 上）原样保留。

只读原件：写入前就拒绝 --out 指向输入文件（同 realpath / 同 inode），产物是独立 GLB。
fail-closed：多网格/多 primitive、TANGENT、JOINTS_1/WEIGHTS_1、morph targets 一律拒跑，
不再静默只处理 primitives[0] 或错用 materials[0]（2026-12-19 锐评整改 P0）。
"""
import argparse
import json
import os
import struct
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from PIL import Image

import glbchunk  # noqa: E402
import rebake_probe as rb  # noqa: E402
from rebake_probe import bake, fidelity  # noqa: E402
from xatlas_pack import atlas_generate  # noqa: E402
from paths_hash import sha256_file as _sha256_file  # noqa: E402


def sha256(p):
    return _sha256_file(p)


COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def read_glb(path):
    return glbchunk.load(path)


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

    def add(self, arr, target=None, typesize=None, normalized=False):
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
        if normalized:
            acc_["normalized"] = True
        self.js["accessors"].append(acc_)
        return len(self.js["accessors"]) - 1

    def write(self, path, images=None):
        self.js["buffers"] = [{"byteLength": len(self.bin)}]
        glbchunk.write(path, self.js, bytes(self.bin), ensure_ascii=True,
                       pad_bin=False, always_bin=True)


def guard_out_path(glb, out):
    """产物路径保护（写入前调用）：--out 指向输入文件（realpath / inode）直接拒跑。"""
    if not out:
        raise ValueError("缺少 --out 产物路径")
    og, oo = os.path.realpath(glb), os.path.realpath(out)
    if os.path.normcase(og) == os.path.normcase(oo):
        raise ValueError(f"--out 指向输入原件（会覆盖）：{out}；请给独立产物路径")
    if os.path.exists(glb) and os.path.exists(out):
        try:
            if os.path.samefile(glb, out):
                raise ValueError(f"--out 与输入原件是同一文件（硬链接/同 inode）：{out}")
        except OSError:
            pass
    return os.path.abspath(out)


REQUIRED_ATTRS = ("POSITION", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0")
FORBIDDEN_ATTRS = ("TANGENT", "JOINTS_1", "WEIGHTS_1")


def scene_prim(js):
    """结构与支持范围校验（fail-closed）；返回唯一 primitive。"""
    meshes = js.get("meshes") or []
    if len(meshes) != 1:
        raise ValueError(f"只支持单网格 GLB（实际 {len(meshes)} 个 mesh）；多件请先合并再重映射")
    prims = meshes[0].get("primitives") or []
    if len(prims) != 1:
        raise ValueError(f"只支持单 primitive（实际 {len(prims)} 个）；多材质分片请先合并")
    prim = prims[0]
    attrs = prim.get("attributes") or {}
    for k in REQUIRED_ATTRS:
        if k not in attrs:
            raise ValueError(f"缺少属性 {k}（本工具只处理已绑定网格：需要 {', '.join(REQUIRED_ATTRS)}）")
    for k in FORBIDDEN_ATTRS:
        if k in attrs:
            raise ValueError(f"含不支持的属性 {k}：TANGENT 需按新 UV 重算，多组 JOINTS/WEIGHTS 未支持")
    if prim.get("targets"):
        raise ValueError("含 morph targets（未支持重映射）")
    if not (js.get("skins") or []):
        raise ValueError("没有 skins（本工具只处理已蒙皮的绑定 GLB）")
    mats = js.get("materials") or []
    mi = prim.get("material", 0 if mats else None)
    if mi is not None and not (0 <= mi < len(mats)):
        raise ValueError(f"primitive.material 索引 {mi} 越界（materials={len(mats)}）")
    return prim


def decode_weights(W, acc_dict):
    """WEIGHTS_0 → float32。glTF 允许 normalized ubyte/ushort 权重（0..255 / 0..65535），
    直接求和会把权重和读成 255 而不是 1。"""
    if acc_dict.get("normalized"):
        scale = {5121: 255.0, 5123: 65535.0}.get(acc_dict.get("componentType"))
        if scale:
            return np.asarray(W, dtype=np.float32) / scale
    return np.asarray(W, dtype=np.float32)


def main(argv=None):
    ap = argparse.ArgumentParser(description="重打包 + 绑权重映射（不覆盖原件）")
    ap.add_argument("--glb", default=rb.DEFAULT)
    ap.add_argument("--res", type=int, default=2048)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)

    out = a.out or os.path.join(os.path.dirname(a.glb), f"_repack_{a.res}",
                                "lian_repack2048_rigged.glb")
    guard_out_path(a.glb, out)           # 先于任何读/写：原件保护不是事后报警
    before = sha256(a.glb)
    js, bin_ = read_glb(a.glb)
    prim = scene_prim(js)
    attrs = prim["attributes"]
    POS = acc(js, bin_, attrs["POSITION"]).astype(np.float64)
    NRM = acc(js, bin_, attrs["NORMAL"]).astype(np.float64) if "NORMAL" in attrs else None
    UV = acc(js, bin_, attrs["TEXCOORD_0"]).astype(np.float64)
    J = acc(js, bin_, attrs["JOINTS_0"])
    W = decode_weights(acc(js, bin_, attrs["WEIGHTS_0"]), js["accessors"][attrs["WEIGHTS_0"]])
    IDX = acc(js, bin_, prim["indices"]).astype(np.uint32).ravel()
    _skip = ("POSITION", "NORMAL", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0")
    _extra = {}
    for _k, _ai in attrs.items():
        if _k in _skip:
            continue
        _arr = acc(js, bin_, _ai)
        if _arr.shape[0] != len(POS):
            raise ValueError(f"属性 {_k} 顶点数 {_arr.shape[0]} != POSITION {len(POS)}（非逐顶点属性未支持）")
        _extra[_k] = (_arr, bool(js["accessors"][_ai].get("normalized")))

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
    for _k, (_arr, _norm) in _extra.items():
        attrs[_k] = w.add(_arr[vm], 34962, normalized=_norm or None)
    prim["indices"] = w.add(idx, 34963)
    uv_face_old = UV[vm][idx].reshape(-1, 3, 2)
    uv_face_new = uvn[idx].reshape(-1, 3, 2)

    # 三张图都得换布局：baseColor 换了 UV 不换图 = 全错；normal / metallicRoughness
    # 同样按旧 UV 布局，不换就是"用新 UV 采样旧布局"，法线会乱。
    mat = js["materials"][prim.get("material", 0)] if js.get("materials") else {}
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

    # ── 写前验收：任何一条不过就拒写，不留半截/坏产物 ──
    if len(uvn) != len(vm):
        raise ValueError("UV 顶点数 %d != 顶点数 %d" % (len(uvn), len(vm)))
    Wn = np.asarray(W, dtype=np.float64)[vm].sum(1)
    nj = len(js["skins"][0]["joints"])
    Jv = J[vm]
    if len(Jv) and int(Jv.max()) >= nj:
        raise ValueError("关节索引上限 %d >= 骨数 %d（蒙皮越界）" % (int(Jv.max()), nj))
    if len(Wn) and (not np.isfinite(Wn).all() or float(Wn.max()) > 4.0 + 1e-3 or float(Wn.min()) < 0.0):
        raise ValueError("权重和越界（min %.3f max %.3f，应为 [0, 4]）" % (float(Wn.min()), float(Wn.max())))
    if len(Wn) and float((Wn <= 0).sum()):
        print("WARN 有 %d 个顶点权重和为 0（原件的绑定洞，重映射不掩盖）" % int((Wn <= 0).sum()))
    if sha256(a.glb) != before:
        raise RuntimeError("写入前原件 sha256 已变（并发被改？）")

    # 原子写：先写 .tmp → 回读校验 → os.replace
    tmp = out + ".tmp"
    w.write(tmp)
    js2, bin2 = read_glb(tmp)
    if acc(js2, bin2, js2["meshes"][0]["primitives"][0]["attributes"]["POSITION"]).shape[0] != len(vm):
        os.remove(tmp)
        raise RuntimeError("回读校验失败：产物顶点数与预期不符")
    os.replace(tmp, out)
    after = sha256(a.glb)
    assert before == after, "原件被改动"

    print("新件 顶点 %d 面 %d  权重和 p50 %.3f  min %.3f max %.3f  关节上限 %d (骨数 %d)" %
          (len(vm), len(idx) // 3, float(np.median(Wn)), Wn.min(), Wn.max(),
           int(Jv.max()) if len(Jv) else -1, nj))
    print("原件 sha256 未变:", before[:12])
    print("产出", out, "%.1f MB" % (os.path.getsize(out) / 1e6))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
