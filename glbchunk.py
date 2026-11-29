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