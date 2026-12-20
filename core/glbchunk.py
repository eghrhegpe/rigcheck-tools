# AI生成
"""glbchunk.py — GLB 容器的唯一解析实现（L0，不 import bpy；numpy 仅在 accessor_np 中按需使用）

为什么有它：2026-11-29 重复度锐评（`docs/critiques/README.md` R9-F5）实测，
同一份「解 magic/version、遍历 chunk、取 JSON+BIN」在四个脚本里各写一遍：
glb_anim_peek.py:27 / glb_gate.py:47 / glb_uv_peek.py:18 / graft_summary.py:25。
四份实现意味着 chunk 边界/对齐/容错策略可以四份不同，读同一个文件可能得出不同结论。
容器格式是纯格式层，与判据无关——唯一实现收在 core.glbchunk（原 tools/glb/glbchunk.py 仅保留兼容转发）；判据（accessor 语义、闸门阈值）留在各自脚本。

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


def object_at(items, index):
    """按 glTF 对象索引取项；不接受 Python 的负索引或布尔索引。"""
    if isinstance(items, list) and type(index) is int and 0 <= index < len(items):
        item = items[index]
        return item if isinstance(item, dict) else {}
    return {}


def external_image(image):
    uri = image.get("uri")
    return "bufferView" not in image and isinstance(uri, str) and bool(uri) and not uri.lower().startswith("data:")


def embedded_image_bytes(js, binb, image):
    """只看 GLB 内嵌图的有效 BIN 范围；不借用填充、外部文件或支持未知编解码。"""
    view = object_at(js.get("bufferViews"), image.get("bufferView"))
    buffer = object_at(js.get("buffers"), view.get("buffer"))
    if type(view.get("buffer")) is not int or view["buffer"] != 0 or "uri" in buffer or "uri" in image:
        return None
    ext = view.get("extensions", {})
    if not isinstance(ext, dict) or {"EXT_meshopt_compression", "KHR_meshopt_compression"} & ext.keys():
        return None
    offset, length, declared = view.get("byteOffset", 0), view.get("byteLength"), buffer.get("byteLength")
    if (type(offset) is not int or type(length) is not int or type(declared) is not int
            or offset < 0 or length <= 0 or offset + length > min(declared, len(binb))):
        return None
    return memoryview(binb)[offset:offset + length]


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


_NP_DTYPE = {5120: "int8", 5121: "uint8", 5122: "int16",
             5123: "uint16", 5125: "uint32", 5126: "float32"}


def accessor_np(js, binc, idx):
    """accessor → 二维 numpy 视图 (count×n)。无 numpy / sparse / 容器结构非常规一律回 None，
    调用方退回 struct 慢路径——只加速批量扫描，不改任何读数语义。"""
    try:
        import numpy as _np
    except ImportError:
        return None
    a = js["accessors"][idx]
    if "sparse" in a or a.get("componentType") not in _NP_DTYPE:
        return None
    n = NUM_COMPONENTS.get(a.get("type"))
    if not n or "bufferView" not in a:
        return None
    bv = js["bufferViews"][a["bufferView"]]
    dt = _np.dtype(_NP_DTYPE[a["componentType"]]).newbyteorder("<")
    item = dt.itemsize
    base = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride") or item * n
    count = a.get("count", 0)
    if count <= 0 or base % item or base + (count - 1) * stride + item * n > len(binc):
        return None
    tail = _np.frombuffer(binc, dtype=dt)[base // item:]
    if stride == item * n:
        if tail.size < count * n:
            return None
        return tail[:count * n].reshape(count, n)
    return _np.lib.stride_tricks.as_strided(tail, shape=(count, n), strides=(stride, item))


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


class MeshoptCompressed(ValueError):
    """bufferView 级 meshopt 压缩：字节层读不到真数据，必须先归一化。

    为什么单独一个异常：`struct.unpack_from` 在压缩视图上只会抛 `struct.error`
    （"unpack requires a buffer of 12 bytes"），现场看不出是压缩，容易误判成文件坏。
    Tripo H3.5 的 glb 正是这种（card1 4/5 个 bufferView 压缩）。
    解法是 `_rigcheck/glb_unpack.py`（Blender import→export 无压缩 glb）或
    `run.py unpack`，不是在这里硬解。
    """


def compressed_views(js) -> list:
    return [i for i, bv in enumerate(js.get("bufferViews", []))
            if "EXT_meshopt_compression" in bv.get("extensions", {})]


def _refuse_compressed(js, path):
    views = compressed_views(js)
    if views:
        raise MeshoptCompressed(
            f"{path} 有 {len(views)}/{len(js.get('bufferViews', []))} 个 bufferView 用 "
            f"EXT_meshopt_compression；先跑 `run.py unpack`（或 blender --python glb_unpack.py）")


def encode_bytes(js, binc=b"", *, ensure_ascii=True, pad_bin=True, always_bin=False) -> bytes:
    """把 JSON 文档 + 可选 BIN 段拼成 GLB 2.0 字节（容器拼装唯一入口）。

    JSON 段按规范以空格补齐到 4 字节；BIN 段按需以 0 补齐。
    `always_bin=True` 保留空 BIN 块（旧 bind_remap/compact_glb 写出行为）；
    `pad_bin=False` 保留调用方已对齐的原始 BIN 字节（vrm_patch 回写行为）。
    """
    payload = json.dumps(js, ensure_ascii=ensure_ascii, separators=(",", ":")).encode("utf-8")
    payload += b" " * ((-len(payload)) % 4)
    body = struct.pack("<II", len(payload), CHUNK_JSON) + payload
    bin_bytes = bytes(binc or b"")
    if bin_bytes:
        if pad_bin:
            bin_bytes += b"\x00" * ((-len(bin_bytes)) % 4)
        body += struct.pack("<II", len(bin_bytes), CHUNK_BIN) + bin_bytes
    elif always_bin:
        body += struct.pack("<II", 0, CHUNK_BIN)
    return struct.pack("<III", MAGIC, 2, 12 + len(body)) + body


def write(path, js, binc=b"", *, ensure_ascii=True, pad_bin=True, always_bin=False) -> int:
    """写出 GLB 文件，返回字节数。"""
    blob = encode_bytes(js, binc, ensure_ascii=ensure_ascii, pad_bin=pad_bin, always_bin=always_bin)
    Path(path).write_bytes(blob)
    return len(blob)


class GlbStreamError(ValueError):
    """流式读取 GLB 头部/JSON 段时的容器格式错误（保留机器可判的 code）。"""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def read_stream_json(stream, *, max_json_bytes=None, decode_errors="strict"):
    """从已打开的二进制流读 GLB 头 + JSON 段，不读取 BIN（流式读取唯一入口）。

    返回 (doc, version, declared_total_length)。容器级格式问题抛 GlbStreamError
    并带 code：short_header / bad_magic / short_chunk_header /
    first_chunk_not_json / json_too_large / truncated_json。
    """
    head = stream.read(12)
    if len(head) < 12:
        raise GlbStreamError("short_header", "truncated glb header")
    magic, ver, total = struct.unpack("<III", head)
    if magic != MAGIC:
        raise GlbStreamError("bad_magic", "not glb")
    hdr = stream.read(8)
    if len(hdr) < 8:
        raise GlbStreamError("short_chunk_header", "truncated glb chunk header")
    clen, ctype = struct.unpack("<II", hdr)
    if ctype != CHUNK_JSON:
        raise GlbStreamError("first_chunk_not_json", "first chunk is not JSON")
    if max_json_bytes is not None and clen > max_json_bytes:
        raise GlbStreamError("json_too_large", "JSON chunk exceeds limit")
    data = stream.read(clen)
    if len(data) != clen:
        raise GlbStreamError("truncated_json", "truncated JSON chunk")
    return json.loads(data.decode("utf-8", decode_errors)), ver, total


def load_bytes(raw: bytes, path="<bytes>"):
    """同 `load`，直接从已读入字节解析（调用方已读文件/流时避免二次读盘）。"""
    if len(raw) < 12:
        raise ValueError("file too small")
    magic = struct.unpack_from("<I", raw, 0)[0]
    if magic != MAGIC:
        raise ValueError("not a GLB (bad magic)")
    js, binc = _split_chunks(raw)
    if js is None:
        raise ValueError("no JSON chunk")
    _refuse_compressed(js, path)
    return js, binc


def load(path):
    """宽松读：返回 (json_doc, bin_bytes)。只校验 magic，不校验长度与 version。"""
    return load_bytes(Path(path).read_bytes(), path)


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
    _refuse_compressed(js, path)
    return js, binc, len(raw)


_IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def _node_local(node):
    """node 的局部矩阵（列主序展开成 row-major 16 元组，与 glb_uv_peek 同口径）。"""
    m = node.get("matrix")
    if m:
        return [m[0], m[4], m[8], m[12], m[1], m[5], m[9], m[13],
                m[2], m[6], m[10], m[14], m[3], m[7], m[11], m[15]]
    s = node.get("scale", [1, 1, 1])
    q = node.get("rotation", [0, 0, 0, 1])       # [x,y,z,w]
    t = node.get("translation", [0, 0, 0])
    R = [
        1 - 2 * (q[1] ** 2 + q[2] ** 2), 2 * (q[0] * q[1] - q[2] * q[3]), 2 * (q[0] * q[2] + q[1] * q[3]),
        2 * (q[0] * q[1] + q[2] * q[3]), 1 - 2 * (q[0] ** 2 + q[2] ** 2), 2 * (q[1] * q[2] - q[0] * q[3]),
        2 * (q[0] * q[2] - q[1] * q[3]), 2 * (q[1] * q[2] + q[0] * q[3]), 1 - 2 * (q[0] ** 2 + q[1] ** 2),
    ]
    return [R[0] * s[0], R[1] * s[1], R[2] * s[2], t[0],
            R[3] * s[0], R[4] * s[1], R[5] * s[2], t[1],
            R[6] * s[0], R[7] * s[1], R[8] * s[2], t[2],
            0, 0, 0, 1]


def _mat_mul(a, b):
    return [sum(a[i * 4 + k] * b[k * 4 + j] for k in range(4)) for i in range(4) for j in range(4)]


def node_world_matrices(js):
    """各 node 的世界矩阵（跟 glTF 场景树累乘父变换）。返回 {node_index: 16 元组}。"""
    mats = {}

    def collect(ni, pm):
        nd = js["nodes"][ni]
        wm = _mat_mul(pm, _node_local(nd))
        mats[ni] = wm
        for c in nd.get("children", []):
            collect(c, wm)

    scenes = js.get("scenes", [{"nodes": [js.get("scene", 0)]}])
    for sc in scenes:
        for r in sc.get("nodes", []):
            collect(r, _IDENTITY)
    # 未被场景引用的 mesh 节点也补上（world = 局部）
    for ni, nd in enumerate(js.get("nodes", [])):
        if ni not in mats:
            mats[ni] = _node_local(nd)
    return mats


def mesh_primitives_world(js):
    """逐 mesh primitive 产出 (world_matrix, attributes, indices_accessor_idx|None)。

    拆件 GLB 各 mesh 带不同 node 变换，取点云/拓扑时必须按世界矩阵对齐（glb_uv_peek
    2026-11-28 实测：不乘世界矩阵会把不同件的重合点判成同一实体）。
    """
    mats = node_world_matrices(js)
    mesh_node = {}
    for ni, nd in enumerate(js.get("nodes", [])):
        if "mesh" in nd:
            mesh_node.setdefault(nd["mesh"], ni)
    for mi, mesh in enumerate(js.get("meshes", [])):
        wm = mats.get(mesh_node.get(mi), _IDENTITY)
        for pr in mesh.get("primitives", []):
            yield wm, pr.get("attributes", {}), pr.get("indices")


def mesh_cloud(path, require_tri=True):
    """GLB → 三角点云，返回 (nv, (xs, ys, zs), faces)。

    `faces` 是 **0-based 原始面**（绝不 +1，不按任何调用方契约偏移）。
    **绝不内置焊接**——焊不焊、怎么焊由调用方定（part_peek/obj_facing 各自跑自己的
    焊接映射，本函数只出裸点云 + 原始面，与两处旧实现的「焊后重建」解耦）。

    `require_tri=True`（默认）时执行「primitive mode != 4 (TRIANGLES) 就整块跳过」检查；
    `require_tri=False` 时不过滤 mode，任何 mode 的 primitive 都按 3 顶点一组三角化读出
    （仅当调用方明确知道源是纯三角时才关掉）。两处旧实现的口径差异：
      - part_peek.load_glb_mesh：**显式检查** `pr.get("mode", 4) != 4` 并跳过（= require_tri=True）；
      - obj_facing.load_glb_cloud：**只检查 POSITION 存在与否、不检查 mode**（= require_tri=False）。
    本函数把「跳过 mode != 4」这个口径收成 require_tri 一个开关；调用方按自己旧契约选。
    注意：obj_facing 旧契约不检查 mode，若其源里有 mode != 4 的 primitive，切到
    require_tri=True 会静默少读——对拍验收会抓住（这正是收窄口径的代价，需报告不掩盖）。

    POSITION 缺失（sparse）的 primitive 整块跳过（glb_gate 同口径，不静默给错数）；
    indices sparse 也跳过该块面但仍计 off（与两处旧实现逐位一致）。
    多 mesh/多 primitive 按 node 世界矩阵拼成一份云（拆件 GLB 各件带独立变换，必须对齐）。
    `xs/ys/zs` 是**纯 Python list**（不是 numpy——part_peek 既有契约是 list，
    tools/part/obj_three.py 的消费方不能被换成 ndarray）。
    """
    if path.lower().endswith(".gltf") and not path.lower().endswith(".glb"):
        raise ValueError("纯 Python 只读 .glb（.gltf + 外部 .bin 请用 Blender）")
    js, binc = load(path)
    mats = node_world_matrices(js)
    mesh_node = {}
    for ni, nd in enumerate(js.get("nodes", [])):
        if "mesh" in nd:
            mesh_node.setdefault(nd["mesh"], ni)
    xs, ys, zs, faces = [], [], [], []
    off = 0
    for mi, mesh in enumerate(js.get("meshes", [])):
        wm = mats.get(mesh_node.get(mi), _IDENTITY)
        for pr in mesh.get("primitives", []):
            if require_tri and pr.get("mode", 4) != 4:
                continue
            if "POSITION" not in pr.get("attributes", {}):
                continue
            pos = read_accessor(js, binc, pr["attributes"]["POSITION"])
            if pos is None:
                continue
            for (x, y, z) in pos:
                xs.append(wm[0] * x + wm[1] * y + wm[2] * z + wm[3])
                ys.append(wm[4] * x + wm[5] * y + wm[6] * z + wm[7])
                zs.append(wm[8] * x + wm[9] * y + wm[10] * z + wm[11])
            n0 = len(pos)
            ia = pr.get("indices")
            if ia is not None:
                rows = read_accessor(js, binc, ia)
                if rows is None:
                    off += n0
                    continue
                flat = [r[0] for r in rows]
                for k in range(0, len(flat) - 2, 3):
                    faces.append([off + flat[k], off + flat[k + 1], off + flat[k + 2]])
            else:
                for k in range(0, n0 - 2, 3):
                    faces.append([off + k, off + k + 1, off + k + 2])
            off += n0
    if not xs:
        raise ValueError("GLB 里没有可读的 POSITION 三角面")
    return len(xs), (xs, ys, zs), faces

def tri_count(doc: dict) -> int:
    """三角面总数：每个 primitive 的索引访问器 count // 3 求和（无 indices 的 primitive 不计）。

    单一实现：glb_gate.gate 的 `triangles` 与 docgen `_source_tri` 的 GLB 分支都走这里，
    阈值判据与文档读数不会各算各的（2026-12-20）。
    """
    total = 0
    accs = doc.get("accessors") or []
    for m in doc.get("meshes") or []:
        for prim in m.get("primitives") or []:
            if "indices" in prim:
                total += accs[prim["indices"]].get("count", 0) // 3
    return total
