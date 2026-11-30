# AI生成
"""glbchunk.py — GLB 容器的唯一解析实现（纯 stdlib，不 import bpy / numpy）

为什么有它：2026-11-29 重复度锐评（`docs/critiques/README.md` R9-F5）实测，
同一份「解 magic/version、遍历 chunk、取 JSON+BIN」在四个脚本里各写一遍：
glb_anim_peek.py:27 / glb_gate.py:47 / glb_uv_peek.py:18 / graft_summary.py:25。
四份实现意味着 chunk 边界/对齐/容错策略可以四份不同，读同一个文件可能得出不同结论。
容器格式是纯格式层，与判据无关——收到这里；判据（accessor 语义、闸门阈值）留在各自脚本。

两个入口，语义不同，别混用：
- `load(path)`          宽松：只要 JSON chunk 在就读，不校验 declared length（读工具用）
- `parse_strict(path)`  严格：version==2 且 declared length == 文件长度（出库闸门用）
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

MAGIC = 0x46546C67        # b"glTF"
CHUNK_JSON = 0x4E4F534A   # b"JSON"
CHUNK_BIN = 0x004E4942    # b"BIN\0"

# accessor 分量格式表（R16-F7 收敛：此前 glb_gate / glb_anim_peek / glb_uv_peek
# 三份各写一遍，且 glb_uv_peek 的表缺 5122(h) 与 MAT*，遇对应 accessor 直接 KeyError）
COMPONENT_FORMAT = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2),
                    5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
NUM_COMPONENTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4,
                  "MAT2": 4, "MAT3": 9, "MAT4": 16}


def read_accessor(js, binc, idx):
    """把 accessor idx 读成 list[tuple]（每元素 n 个分量）；sparse 返回 None。

    三份手写实现（glb_gate.accessor_rows / glb_anim_peek.read_accessor /
    glb_uv_peek.acc）的收敛版：取三者的并集语义——byteStride 对齐（gate/anim_peek
    的正确行为，uv_peek 此前漏了）、sparse 显式返回 None 不静默给错数（gate 行为）。
    调用方自行决定 sparse 时跳过还是报错。
    """
    a = js["accessors"][idx]
    if "sparse" in a:
        return None
    fmt, csize = COMPONENT_FORMAT[a["componentType"]]
    n = NUM_COMPONENTS[a["type"]]
    bv = js["bufferViews"][a["bufferView"]]
    base = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride") or csize * n
    out = []
    for k in range(a["count"]):
        out.append(struct.unpack_from("<" + fmt * n, binc, base + k * stride))
    return out


def iter_chunks(data: bytes, start: int = 12):
    """按 GLB 规范遍历 chunk，产出 (ctype, payload)。chunk 头 8 字节，length 已含 padding。"""
    off = start
    n = len(data)
    while off + 8 <= n:
        clen, ctype = struct.unpack_from("<II", data, off)
        payload = data[off + 8: off + 8 + clen]
        yield ctype, payload
        off += 8 + clen
        if off % 4:                      # 非规范文件（length 不含 padding）时兜底对齐
            off += 4 - off % 4


def _split_chunks(data: bytes):
    js, binc = None, b""
    for ctype, payload in iter_chunks(data):
        if ctype == CHUNK_JSON:
            js = json.loads(payload.decode("utf-8"))
        elif ctype == CHUNK_BIN:
            binc = payload
    return js, binc


def load(path):
    """宽松读：返回 (json_doc, bin_bytes)。只校验 magic，不校验长度与 version。"""
    raw = Path(path).read_bytes()
    if len(raw) < 12:
        raise ValueError("file too small")
    magic = struct.unpack_from("<I", raw, 0)[0]
    if magic != MAGIC:
        raise ValueError("not a GLB (bad magic)")
    js, binc = _split_chunks(raw)
    if js is None:
        raise ValueError("no JSON chunk")
    return js, binc


def parse_strict(path):
    """严格读：返回 (json_doc, bin_bytes, file_len)。与 glb_gate.parse_glb 原语义一致。"""
    raw = Path(path).read_bytes()
    if len(raw) < 12:
        raise ValueError("file too small")
    magic, ver, length = struct.unpack_from("<III", raw, 0)
    if magic != MAGIC:
        raise ValueError("not a GLB (bad magic)")
    if ver != 2:
        raise ValueError(f"glTF version {ver}, expected 2")
    if length != len(raw):
        # 尾部多余/截断都能说明导出被中断
        raise ValueError(f"declared length {length} != actual {len(raw)}")
    js, binc = _split_chunks(raw[:length])
    if js is None:
        raise ValueError("no JSON chunk")
    return js, binc, len(raw)