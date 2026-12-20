#!/usr/bin/env python
"""pmx_peek — 裸 Python 读 PMX（MMD）模型，不开 Blender。

回答一个具体问题：MMD 生态的模型拿来做对照，格式挡不挡路。答案是数值化的：
顶点/三角面/骨/表情/材质/物理刚体，以及**权重类型分布**（BDEF1 单骨 / BDEF2 / BDEF4 /
SDEF / QDEF）——最后这项才决定它能不能当"好权重"的参照。

用法：
  python _rigcheck/pmx_peek.py x.pmx                  # 单个，打印
  python _rigcheck/pmx_peek.py x.pmx --tex            # 加材质/贴图/UV 岛/壳明细
  python _rigcheck/pmx_peek.py --scan <dir> --json r.json   # 扫目录，出汇总
  python _rigcheck/pmx_peek.py --scan <dir> --tex --json r.json  # 贴图/UV 普查
  python _rigcheck/pmx_peek.py --scan <dir> --limit 30      # 抽样

口径说明：
- PMX 单位不是米。MMD 里 20 单位 ≈ 158 cm，故 1 单位 ≈ 0.08 m（mmd_tools 默认 scale=0.08）。
  高度同时给单位与换算后的 cm，换算值是估计，不是测量。
- 面/骨比 = 三角面 / 骨数，用于和 002-ASSET_STANDARD.md 的分带（500/2000/10000）直接对比。
- 中途解析失败不编数：抛 PmxError，调用方记 error，不算进汇总。
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 族目录：上提一层
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import write_json  # noqa: E402
from core.image_header import png_dimensions  # noqa: E402
from core.topo import UnionFind, lazy_union_find  # noqa: E402  并查集原语真源（与 uv_peek/uv_conncomp 同源）

WEIGHT_NAMES = {0: "BDEF1", 1: "BDEF2", 2: "BDEF4", 3: "SDEF", 4: "QDEF"}
MORPH_NAMES = {
    0: "group", 1: "vertex", 2: "bone", 3: "uv", 4: "uv1", 5: "uv2",
    6: "uv3", 7: "material", 8: "flip", 9: "impulse", 10: "impulse_vertex",
}
# PMX 骨 flag 位（位序来自 felixjones/pmx21.md 的 Bone Flags 表；bit5 = IK 是实测踩过的坑，
# 写成 0x0080 会让每个 IK 骨少读 20+ 字节，后面整段骨名变成乱码）
F_TAIL_INDEX = 0x0001     # bit0：尾巴是骨索引（否则是 vec3 偏移）
F_IK = 0x0020             # bit5
F_GRANT_ROT = 0x0100      # bit8：继承旋转
F_GRANT_TRANS = 0x0200    # bit9：继承移动
F_GRANT = F_GRANT_ROT | F_GRANT_TRANS
F_AXIS = 0x0400           # bit10
F_LOCAL_AXIS = 0x0800     # bit11
F_PHYSICS = 0x1000        # bit12：物理后演算（无附加数据）
F_EXTERNAL_PARENT = 0x2000  # bit13


TRACE = bool(os.environ.get("PMX_TRACE"))


def _t(label, r):
    if TRACE:
        print(f"  [{r.p:>9}] {label}", file=sys.stderr)


class PmxError(Exception):
    pass


class _R:
    """顺序读缓冲区。PMX 是自描述的定长/带长度前缀结构，不需要走一遍 AST。"""

    __slots__ = ("b", "p")

    def __init__(self, data: bytes):
        self.b = data
        self.p = 0

    def _take(self, n: int) -> bytes:
        p = self.p
        if p + n > len(self.b):
            raise PmxError(f"越界：需要 {n} 字节，剩余 {len(self.b) - p}")
        self.p = p + n
        return self.b[p:p + n]

    def u1(self) -> int:
        v = self.b[self.p]
        self.p += 1
        return v

    def i1(self) -> int:
        v = struct.unpack_from("<b", self.b, self.p)[0]
        self.p += 1
        return v

    def u2(self) -> int:
        v = struct.unpack_from("<H", self.b, self.p)[0]
        self.p += 2
        return v

    def i4(self) -> int:
        if self.p + 4 > len(self.b):
            raise PmxError("越界：int32")
        v = struct.unpack_from("<i", self.b, self.p)[0]
        self.p += 4
        return v

    def f(self) -> float:
        v = struct.unpack_from("<f", self.b, self.p)[0]
        self.p += 4
        return v

    def floats(self, n: int) -> tuple:
        v = struct.unpack_from("<%df" % n, self.b, self.p)
        self.p += 4 * n
        return v

    def skip(self, n: int) -> None:
        if self.p + n > len(self.b):
            raise PmxError(f"越界：跳过 {n} 字节，剩余 {len(self.b) - self.p}")
        self.p += n

    def text(self, utf16: bool) -> str:
        n = self.i4()
        if n <= 0:
            return ""
        raw = self._take(n)
        return raw.decode("utf-16-le" if utf16 else "utf-8", "replace")

    def index(self, size: int) -> int:
        """PMX 索引：1/2/4 字节，全 1 表示 -1（无引用）。"""
        if size == 1:
            v = self.u1()
            return -1 if v == 0xFF else v
        if size == 2:
            v = self.u2()
            return -1 if v == 0xFFFF else v
        v = self.i4()
        return v


def _morph_head_ok(r: "_R", utf16: bool) -> bool:
    """看一眼这个位置像不像下一条表情记录（名字/面板/类型/数量都在合理范围）。"""
    save = r.p
    try:
        for _ in range(2):
            n = r.i4()
            if not (0 <= n <= 400):
                return False
            r.skip(n)
        panel = r.u1()
        mtype = r.u1()
        count = r.i4()
        return panel <= 4 and mtype <= 10 and 0 <= count <= 2_000_000
    except PmxError:
        return False
    finally:
        r.p = save


def _img_size(p: Path):
    """读常见贴图头拿 (宽, 高)；认不出回 None（不改图、不依赖 Pillow）。"""
    try:
        with open(p, "rb") as f:
            head = f.read(32)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                return png_dimensions(head)
            if head[:2] == b"\xff\xd8":          # JPEG：扫到 SOF 段
                f.seek(2)
                while True:
                    b = f.read(1)
                    if not b:
                        return None
                    if b != b"\xff":
                        continue
                    m = f.read(1)
                    while m == b"\xff":
                        m = f.read(1)
                    if not m:
                        return None
                    code = m[0]
                    if code in (0xD8, 0xD9) or 0xD0 <= code <= 0xD7:
                        continue
                    ln = f.read(2)
                    if len(ln) < 2:
                        return None
                    seg = int.from_bytes(ln, "big")
                    if 0xC0 <= code <= 0xC3 or 0xC5 <= code <= 0xC7 \
                            or 0xC9 <= code <= 0xCB or 0xCD <= code <= 0xCF:
                        d = f.read(5)
                        if len(d) < 5:
                            return None
                        return int.from_bytes(d[3:5], "big"), int.from_bytes(d[1:3], "big")
                    f.seek(max(seg - 2, 0), 1)
            if head[:2] == b"BM" and len(head) >= 26:
                return (abs(int.from_bytes(head[18:22], "little", signed=True)),
                        abs(int.from_bytes(head[22:26], "little", signed=True)))
            if head[:4] == b"DDS ":
                return (int.from_bytes(head[16:20], "little"),
                        int.from_bytes(head[12:16], "little"))
            # TGA 无 magic；用「图像类型 1/2/3/9/10/11 + 尺寸合理」兜底
            if len(head) >= 18 and head[2] in (1, 2, 3, 9, 10, 11):
                w = int.from_bytes(head[12:14], "little")
                h = int.from_bytes(head[14:16], "little")
                if 0 < w <= 16384 and 0 < h <= 16384:
                    return w, h
    except OSError:
        return None
    return None


def _pos_ids(verts):
    """顶点位置 → (每顶点量化 id, 不同位置数)。`round(...,4)` 的**唯一**构造点。

    两个节点域共用这张表：3D 壳的节点是位置 id，UV 岛键的第一个分量也是位置 id。
    早先两处各建一份 posmap，改一处量化位数就会让两域静默错位（壳数/岛数都不报错，只是变错）。
    """
    posmap = {}
    ids = []
    for x, y, z in verts:
        k = (round(x, 4), round(y, 4), round(z, 4))
        r = posmap.get(k)
        if r is None:
            r = len(posmap)
            posmap[k] = r
        ids.append(r)
    return ids, len(posmap)


def _uv_keys(verts, uvs, pos_ids=None):
    """每个顶点的 UV 角键 = (3D 焊后位置 id, round(u,4), round(v,4))。

    PMX 顶点同时存位置/法线/UV，硬边与 UV 缝都会复制顶点——只用顶点索引会
    把硬边也数成 UV 岛。用「位置 + UV」做键，与 OBJ 侧 uv_peek 的焊后口径同义。
    位置 id 由 `_pos_ids` 统一给（不在这里另建一份量化表）。
    """
    if pos_ids is None:
        pos_ids, _ = _pos_ids(verts)
    return [(pid, round(u, 4), round(v, 4)) for pid, (u, v) in zip(pos_ids, uvs)]


def _uv_islands_range(faces, start: int, end: int, keys) -> int:
    """face 数组 [start,end) 内的 UV 岛数（keys 由 _uv_keys 给出）。"""
    find, union, count = lazy_union_find()

    end = min(end, len(faces))
    for i in range(max(start, 0), end - 2, 3):
        union(keys[faces[i]], keys[faces[i + 1]])
        union(keys[faces[i + 1]], keys[faces[i + 2]])
    return count()


def _uv_shell_stats(verts, uvs, faces, pos_ids=None) -> dict:
    """焊后 3D 壳与 UV 岛的联合统计：岛数、壳数、每壳几个岛。

    **两个独立的关系，不是同一关系的两阶段**（审计 2026-12-15）：
      · 3D 壳：节点 = 量化位置 id（全表预分配），不看 UV。
      · UV 岛：节点 = `_uv_keys` 的 (位置 id, round4 u, round4 v)，键懒建；既看 UV 也看位置身份。
    两者互不读写代表元，只在末尾 `shell_islands[sh].add(il)` 处做联合统计。
    两域都只统计**被面引用**的根（未引用顶点不计入），与旧实现逐位一致。
    输出契约 E1：只有基数/直方图/比值、无编号——面序反转/打乱/面内旋转实测四项全等。

    - 一壳多岛 = 同一块连续表面被 UV 缝切成多片；这是「UV 碎」的量化口径。
    """
    if pos_ids is None:
        pos_ids, n_pos = _pos_ids(verts)
    else:
        n_pos = max(pos_ids) + 1 if pos_ids else 0
    uv_keys = _uv_keys(verts, uvs, pos_ids)

    shell_uf = UnionFind(n_pos, root_of_a=True)   # ra→rb，与旧实现同向（只影响根编号，不影响计数）
    find_u, union_u, _ = lazy_union_find()

    for i in range(0, len(faces) - 2, 3):
        a, b, c = faces[i], faces[i + 1], faces[i + 2]
        shell_uf.union(pos_ids[a], pos_ids[b])
        shell_uf.union(pos_ids[b], pos_ids[c])
        union_u(uv_keys[a], uv_keys[b])
        union_u(uv_keys[b], uv_keys[c])

    used_shell = {shell_uf.find(pos_ids[v]) for v in faces}
    used_island = {find_u(uv_keys[v]) for v in faces}
    shell_islands = {}
    for i in range(0, len(faces) - 2, 3):
        sh = shell_uf.find(pos_ids[faces[i]])
        il = find_u(uv_keys[faces[i]])
        shell_islands.setdefault(sh, set()).add(il)
    bins = {"1": 0, "2-4": 0, ">=5": 0}
    for isls in shell_islands.values():
        n = len(isls)
        bins["1" if n == 1 else "2-4" if n <= 4 else ">=5"] += 1
    shells = len(used_shell)
    islands = len(used_island)
    return {
        "islands": islands,
        "shells": shells,
        "shell_island_bins": bins,
        "single_island_shell_pct": round(100.0 * bins["1"] / shells, 1) if shells else None,
    }


def _analyze_textures(path: Path, verts, uvs, faces, tex_paths, mat_tris, mat_tex) -> dict:
    """贴图与 UV 形态统计（--tex 用）：材质/贴图对应、尺寸、岛数/壳数。"""
    base = path.parent
    pos_ids, _ = _pos_ids(verts)
    uv_keys = _uv_keys(verts, uvs, pos_ids)
    starts = []
    acc = 0
    for n in mat_tris:
        starts.append(acc * 3)
        acc += n

    islands_by_mat = [
        _uv_islands_range(faces, st, st + n * 3, uv_keys) if n else 0
        for st, n in zip(starts, mat_tris)
    ]
    uv_total = sum(islands_by_mat)
    shell_stat = _uv_shell_stats(verts, uvs, faces, pos_ids)
    uv_global = shell_stat["islands"]
    shells = shell_stat["shells"]

    used, missing, invalid, no_tex = {}, [], 0, 0
    for mi, ti in enumerate(mat_tex):
        if ti is None or ti < 0:
            no_tex += 1
            continue
        if ti >= len(tex_paths):
            invalid += 1
            continue
        s = tex_paths[ti]
        rec = used.setdefault(s, {"materials": 0, "tris": 0})
        rec["materials"] += 1
        rec["tris"] += mat_tris[mi]

    rows = []
    for s, rec in used.items():
        p = Path(s.replace("\\", "/"))
        p = p if p.is_absolute() else base / p
        wh = _img_size(p) if p.is_file() else None
        if not p.is_file():
            missing.append(s)
        rows.append({
            "path": s.replace("\\", "/"),
            "materials": rec["materials"],
            "tris": rec["tris"],
            "w": wh[0] if wh else None,
            "h": wh[1] if wh else None,
            "bytes": p.stat().st_size if p.is_file() else None,
        })

    sizes = [max(r["w"], r["h"]) for r in rows if r["w"] and r["h"]]
    bins = {"<=512": 0, "1024": 0, "2048": 0, "4096": 0, ">4096": 0}
    for s in sizes:
        if s <= 512:
            bins["<=512"] += 1
        elif s <= 1024:
            bins["1024"] += 1
        elif s <= 2048:
            bins["2048"] += 1
        elif s <= 4096:
            bins["4096"] += 1
        else:
            bins[">4096"] += 1

    mats_with_tex = len(mat_tex) - no_tex - invalid
    shared = sum(1 for r in rows if r["materials"] >= 2)
    tex_mat_bins = {"1": 0, "2-4": 0, ">=5": 0}
    for r in rows:
        m = r["materials"]
        tex_mat_bins["1" if m == 1 else "2-4" if m <= 4 else ">=5"] += 1
    mat_isl_bins = {"1": 0, "2-4": 0, ">=5": 0}
    for k in islands_by_mat:
        mat_isl_bins["1" if k == 1 else "2-4" if k <= 4 else ">=5"] += 1
    img_ext = {".png", ".jpg", ".jpeg", ".bmp", ".tga", ".dds", ".webp"}
    on_disk = 0
    if base.is_dir():
        for root, dirs, files in os.walk(base):
            rel = os.path.relpath(root, base)
            if rel != "." and rel.count(os.sep) >= 1:
                dirs[:] = []      # 只看 PMX 同目录 + 一层子目录
            on_disk += sum(1 for f in files if os.path.splitext(f)[1].lower() in img_ext)

    return {
        "materials": len(mat_tris),
        "materials_with_texture": mats_with_tex,
        "materials_no_texture": no_tex,
        "material_texture_invalid": invalid,
        "textures_declared": len(tex_paths),
        "textures_used_unique": len(rows),
        "textures_shared": shared,
        "texture_material_bins": tex_mat_bins,
        "max_materials_per_texture": max((r["materials"] for r in rows), default=0),
        "textures_missing": missing,
        "images_on_disk": on_disk,
        "texture_size_bins": bins,
        "texture_px_max": max(sizes, default=None),
        "texture_bytes_sum": sum(r["bytes"] or 0 for r in rows),
        "uv_islands_total": uv_global,
        "uv_islands_material_sum": uv_total,
        "uv_islands_by_material": islands_by_mat,
        "material_island_bins": mat_isl_bins,
        "welded_shells": shells,
        "shell_island_bins": shell_stat["shell_island_bins"],
        "single_island_shell_pct": shell_stat["single_island_shell_pct"],
        "islands_per_shell": round(uv_global / shells, 2) if shells else None,
        "islands_per_material": round(uv_total / len(mat_tris), 2) if mat_tris else None,
        "textures": rows,
    }


def parse(path: Path, detail: bool = False, *, material_detail: bool = False) -> dict:
    detail = detail or material_detail
    """读 PMX。detail=True 时额外保留顶点/UV/面/材质贴图映射，供 --tex 统计。

    默认 False 与旧口径完全一致（只多花 8 字节读 UV，不保留）；--scan 的汇总字段不变。
    """
    data = path.read_bytes()
    if data[:4] != b"PMX ":
        raise PmxError(f"magic 不是 'PMX '，实际 {data[:4]!r}")
    r = _R(data)
    r.skip(4)
    version = r.f()
    if version >= 2.2:
        raise PmxError(f"版本 {version} 高于已知的 2.1")

    # 全局设置是「1 字节计数 + 计数字节定序值」，不是 type/size/value 三元组。
    # 实测 197 个文件：08 00 00|03|04 02 01 01 02 01 01|02 → 编码/附加UV/各级索引宽度。
    gcount = r.u1()
    vals = [r.u1() for _ in range(gcount)]
    if gcount != 8:
        raise PmxError(f"全局设置 {gcount} 项（预期 8），不是已知的 PMX 2.0/2.1 布局")
    utf16 = vals[0] == 0
    add_uv, i_vert, i_tex, i_mat, i_bone, i_morph = vals[1], vals[2], vals[3], vals[4], vals[5], vals[6]
    for name_, v in (("vertex", i_vert), ("texture", i_tex), ("material", i_mat),
                     ("bone", i_bone), ("morph", i_morph)):
        if v not in (1, 2, 4):
            raise PmxError(f"{name_} 索引宽度 {v} 非法")

    name = r.text(utf16)
    name_en = r.text(utf16)
    r.text(utf16)
    r.text(utf16)

    # ---- 顶点：位置/法线/UV/附加UV/权重/边缘缩放 ----
    vcount = r.i4()
    if vcount < 0:
        raise PmxError(f"顶点数为负 {vcount}")
    wtypes = {k: 0 for k in WEIGHT_NAMES}
    bmin = [1e30, 1e30, 1e30]
    bmax = [-1e30, -1e30, -1e30]
    verts = [] if detail else None
    uvs = [] if detail else None
    for _ in range(vcount):
        x, y, z = r.floats(3)
        if x < bmin[0]:
            bmin[0] = x
        if y < bmin[1]:
            bmin[1] = y
        if z < bmin[2]:
            bmin[2] = z
        if x > bmax[0]:
            bmax[0] = x
        if y > bmax[1]:
            bmax[1] = y
        if y > bmax[1]:
            bmax[1] = y
        if z > bmax[2]:
            bmax[2] = z
        r.skip(12)                         # normal
        u, v = r.floats(2)                 # uv（PMX 顶点只存一套主 UV）
        if detail:
            verts.append((x, y, z))
            uvs.append((u, v))
        r.skip(16 * add_uv)                # 附加 UV
        wt = r.u1()
        if wt not in WEIGHT_NAMES:
            raise PmxError(f"权重类型 {wt} 未定义（顶点 {_ + 1}）")
        wtypes[wt] += 1
        ib = lambda: r.index(i_bone)
        if wt == 0:                        # BDEF1
            ib()
        elif wt == 1:                      # BDEF2
            ib(); ib(); r.f()
        elif wt == 2:                      # BDEF4
            ib(); ib(); ib(); ib(); r.floats(4)
        elif wt == 3:                      # SDEF
            ib(); ib(); r.f(); r.floats(9)
        else:                              # QDEF
            ib(); ib(); ib(); ib(); r.floats(4)
        r.f()                              # edge scale

    _t(f"verts={vcount}", r)
    # ---- 面 ----
    icount = r.i4()
    if icount < 0:
        raise PmxError(f"索引数为负 {icount}")
    faces = [] if detail else None
    if detail:
        for _ in range(icount):
            faces.append(r.index(i_vert))
    else:
        r.skip(icount * i_vert)
    tris = icount // 3

    _t(f"faces idx={icount}", r)
    # ---- 贴图 ----
    tcount = r.i4()
    tex_paths = [] if detail else None
    for _ in range(tcount):
        s = r.text(utf16)
        if detail:
            tex_paths.append(s)

    _t(f"textures={tcount}", r)
    # ---- 材质 ----
    mcount = r.i4()
    mat_tris = []
    mat_names = []
    mat_tex = [] if detail else None
    for _ in range(mcount):
        mat_names.append(r.text(utf16))
        r.text(utf16)
        r.floats(4 + 3)                    # diffuse, specular
        r.f()                              # specularity
        r.floats(3)                        # ambient
        r.skip(1)                          # draw flag
        r.floats(4 + 1)                    # edge color, edge size
        tex_idx = r.index(i_tex)           # 材质主贴图
        r.index(i_tex)                     # sphere texture
        r.u1()                             # sphere mode
        shared_toon = r.u1()
        if shared_toon == 1:
            r.u1()
        else:
            r.index(i_tex)
        r.text(utf16)                      # memo
        surf = r.i4()
        mat_tris.append(surf // 3)
        if detail:
            mat_tex.append(tex_idx)

    _t(f"materials={mcount}", r)
    # ---- 骨 ----
    bcount = r.i4()
    flags = {"ik": 0, "grant": 0, "physics": 0, "tail_offset": 0, "axis": 0, "local_axis": 0}
    bone_names = []
    bone_detail = [] if detail else None
    for _ in range(bcount):
        bn = r.text(utf16)
        bone_names.append(bn)
        r.text(utf16)
        bpos = r.floats(3)                 # position（PMX 单位，Y 上）
        bparent = r.index(i_bone)
        r.i4()                             # layer
        flag = r.u2()
        btail = None
        btail_idx = None
        if flag & F_IK:
            flags["ik"] += 1
        if flag & F_GRANT:
            flags["grant"] += 1
        if flag & F_PHYSICS:
            flags["physics"] += 1
        if flag & F_AXIS:
            flags["axis"] += 1
        if flag & F_LOCAL_AXIS:
            flags["local_axis"] += 1
        if flag & F_TAIL_INDEX:
            btail_idx = r.index(i_bone)
        else:
            flags["tail_offset"] += 1
            btail = r.floats(3)            # 尾巴是相对偏移（PMX 单位）
        if flag & F_GRANT:
            r.index(i_bone)
            r.f()
        if flag & F_AXIS:
            r.floats(3)
        if flag & F_LOCAL_AXIS:
            r.floats(6)
        if flag & F_EXTERNAL_PARENT:
            r.i4()
        if flag & F_IK:
            r.index(i_bone)                # target
            r.i4()                         # loop
            r.f()                          # limit radian
            links = r.i4()
            for _ in range(max(links, 0)):
                r.index(i_bone)
                if r.u1() == 1:
                    r.floats(6)

        if detail:
            bone_detail.append(dict(name=bn, pos=[round(v, 5) for v in bpos],
                                    parent=bparent, tail_offset=(list(btail) if btail else None),
                                    tail_index=btail_idx,
                                    ik=bool(flag & F_IK)))
    _t(f"bones={bcount}", r)
    # ---- 表情 ----
    mocount = r.i4()
    morphs = {v: 0 for v in MORPH_NAMES.values()}
    morph_names = []
    fallbacks = 0
    for _ in range(mocount):
        morph_names.append(r.text(utf16))
        r.text(utf16)
        r.u1()                             # panel
        mtype = r.u1()
        if mtype not in MORPH_NAMES:
            raise PmxError(f"表情类型 {mtype} 未定义")
        n = r.i4()
        if n < 0:
            raise PmxError(f"表情偏移数为负 {n}")
        morphs[MORPH_NAMES[mtype]] += n
        # 每条偏移的字节宽度（都含前导 index）。UV 是 vec4、骨是 vec3+vec4 四元数，
        # 按「几个 float」当字节数写会各少 8~84 字节，攒到下一个表情名就炸。
        widths = {
            0: i_morph + 4,                    # group：组索引 + 权重
            1: i_vert + 12,                    # vertex：顶点 + vec3
            2: i_bone + 12 + 16,               # bone：骨 + vec3 平移 + vec4 旋转
            3: i_vert + 16, 4: i_vert + 16,    # uv / uv1：vec4
            5: i_vert + 16, 6: i_vert + 16,    # uv2 / uv3
            7: i_mat + 113,                    # material：色/边/贴图色 一堆配平
            8: i_morph + 1,                    # flip：组索引 + 1 字节
            9: i_vert + 12 + 12,               # impulse(rigid)：刚体 + 速度 + 扭矩
            10: i_vert + 12 + 12,              # impulse(vertex)
        }
        width = widths[mtype]
        if mtype in (7, 8):
            # 7=材质、8=flip。实测有导出器把材质形变写成 type 8（每条 114 字节，
            # 正好是「材质索引 + 113 字节配色」）。两条宽度都试一次，谁能让下一条
            # 表情记录读通就用谁；都会崩就报错，不猜。
            alts = [i_mat + 113, i_morph + 4]
            for cand in alts:
                probe = _R(r.b)
                probe.p = r.p + n * cand
                if _morph_head_ok(probe, utf16):
                    if cand != widths[mtype]:
                        fallbacks += 1
                    width = cand
                    break
        r.skip(n * width)
        if TRACE:
            print(f"  morph[{morph_names[-1][:24]}] type={mtype} n={n} width={width}", file=sys.stderr)

    _t(f"morphs={mocount}", r)
    # ---- 显示枠（要到刚体得先过它） ----
    dcount = r.i4()
    for _ in range(max(dcount, 0)):
        r.text(utf16)
        r.text(utf16)
        r.u1()                             # special
        n = r.i4()
        if n < 0:
            raise PmxError(f"显示元素数为负 {n}")
        for _ in range(n):
            kind = r.u1()
            r.index(i_bone if kind == 0 else i_morph)

    _t(f"frames={dcount}", r)
    # ---- 刚体 / 关节 ----
    rbcount = r.i4()
    for _ in range(max(rbcount, 0)):
        r.text(utf16)
        r.text(utf16)
        r.index(i_bone)
        r.skip(1 + 2 + 1 + 12 + 12 + 12 + 5 * 4 + 1)
    jcount = r.i4()

    # 结果自检：解析错位时最容易读出「1 个面 / 0 根骨」这种看着像成功的结果，
    # 与其把它算进分布，不如当场判失败。
    if vcount < 50 or tris < 100 or bcount < 5:
        raise PmxError(f"结果不可信（{vcount} 顶点 / {tris} 面 / {bcount} 骨），疑似错位")

    size_units = [bmax[i] - bmin[i] for i in range(3)]
    out = {
        "file": path.name,
        "version": round(version, 2),
        "encoding": "utf-16le" if utf16 else "utf-8",
        "name": name,
        "name_en": name_en,
        "verts": vcount,
        "tris": tris,
        "bones": bcount,
        "tris_per_bone": round(tris / bcount, 1) if bcount else None,
        "materials": mcount,
        "material_names": mat_names[:12],
        "morphs": mocount,
        "morph_kinds": {k: v for k, v in morphs.items() if v},
        "morph_width_fallbacks": fallbacks,
        "morph_names": morph_names[:20],
        "textures": tcount,
        "rigid_bodies": max(rbcount, 0),
        "joints": max(jcount, 0),
        "bone_flags": flags,
        "weights": {WEIGHT_NAMES[k]: n for k, n in wtypes.items()},
        "single_bone_pct": round(100.0 * wtypes[0] / vcount, 1) if vcount else None,
        "size_units": [round(s, 3) for s in size_units],
        "bbox_units": [[round(v, 3) for v in bmin], [round(v, 3) for v in bmax]],
        "height_cm_est": round(size_units[1] * 8.0, 1),
        "bytes": len(data),
        "parsed_bytes": r.p,
    }
    if detail:
        out["verts_xyz"] = verts
        # 2026-12-18：UV 对照用。PMX 顶点只存一套主 UV，`uvs` 与 `verts_xyz` 一一对应；
        # `faces` 是**平铺的顶点索引**（icount 项，每 3 项一个三角），不是三角列表——
        # 调用方按面切分，别当 [[a,b,c],...] 用。
        out["uvs"] = uvs
        out["faces_flat"] = faces
        out["bones_detail"] = bone_detail
        out["tex_stats"] = _analyze_textures(path, verts, uvs, faces, tex_paths, mat_tris, mat_tex)
        if material_detail:
            out["material_detail"] = [
                dict(name=name, tris=count, islands=islands, texture=texture)
                for name, count, islands, texture in zip(
                    mat_names, mat_tris, out["tex_stats"]["uv_islands_by_material"], mat_tex
                )
            ]
    return out


def fmt_row(d: dict) -> str:
    w = d["weights"]
    return (
        f"{d['tris']:>7} 面 {d['bones']:>4} 骨 {d['tris_per_bone']:>8.0f} 面/骨 "
        f"表情{d['morphs']:>3} 单骨{w['BDEF1']:>5}/{d['verts']:<6} "
        f"{d['single_bone_pct']:>5.1f}% IK{d['bone_flags']['ik']:>3} "
        f"刚体{d['rigid_bodies']:>4} {d['height_cm_est']:>6.1f}cm  {d['file'][:44]}"
    )


def print_tex_detail(d: dict) -> None:
    t = d["tex_stats"]
    print(f"{d['file']}  · {d['name']}")
    print(
        f"  材质 {t['materials']}（无贴图 {t['materials_no_texture']} / 坏索引 {t['material_texture_invalid']}）"
        f"  声明贴图 {t['textures_declared']}  实际使用 {t['textures_used_unique']}"
        f"  共享 {t['textures_shared']}  单张最多 {t['max_materials_per_texture']} 材质"
        f"  盘上图片 {t['images_on_disk']}"
    )
    print(
        f"  UV 岛 {t['uv_islands_total']}（材质内合计 {t['uv_islands_material_sum']}）"
        f"  焊后壳 {t['welded_shells']}  岛/壳 {t['islands_per_shell']}"
        f"  岛/材质 {t['islands_per_material']}"
    )
    print(
        "  壳按 UV 岛数 "
        + "  ".join(f"{k}:{v}" for k, v in t["shell_island_bins"].items())
        + f"  单岛壳 {t['single_island_shell_pct']}%   材质按 UV 岛数 "
        + "  ".join(f"{k}:{v}" for k, v in t["material_island_bins"].items())
        + "   贴图按材质数 "
        + "  ".join(f"{k}:{v}" for k, v in t["texture_material_bins"].items())
    )
    bins = " ".join(f"{k}:{v}" for k, v in t["texture_size_bins"].items() if v)
    if bins:
        print(f"  贴图最大边 {bins}  最大 {t['texture_px_max']}px  合计 {t['texture_bytes_sum']/1048576:.1f}MB")
    if t["textures_missing"]:
        print(f"  ⚠ 缺贴图 {len(t['textures_missing'])}: {', '.join(t['textures_missing'][:6])}")
    if t["textures"]:
        print("  材质数 三角面  尺寸        KB  路径")
        for r in sorted(t["textures"], key=lambda x: (-x["materials"], -(x["bytes"] or 0))):
            wh = f"{r['w']}x{r['h']}" if r["w"] and r["h"] else "?"
            kb = f"{(r['bytes'] or 0)/1024:.0f}" if r["bytes"] is not None else "-"
            print(f"  {r['materials']:>4} {r['tris']:>7}  {wh:<11} {kb:>5}  {r['path']}")


def _median(xs):
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="裸 Python 读 PMX（MMD）模型统计")
    ap.add_argument("pmx", nargs="?", type=Path, help="单个 .pmx")
    ap.add_argument("--scan", type=Path, help="扫描目录下所有 .pmx")
    ap.add_argument("--limit", type=int, default=0, help="最多解析几个（0=全部）")
    ap.add_argument("--json", type=Path, help="把结果写成 JSON")
    ap.add_argument("--full", action="store_true", help="打印每个文件")
    ap.add_argument("--tex", action="store_true", help="读材质/贴图/UV 岛统计（比默认慢，仅 --tex 时读全量顶点面）")
    a = ap.parse_args(argv)

    targets = []
    if a.scan:
        targets = sorted(a.scan.rglob("*.pmx"))
        if a.limit:
            targets = targets[:a.limit]
    elif a.pmx:
        targets = [a.pmx]
    else:
        ap.print_help()
        return 2

    ok, bad = [], []
    for i, f in enumerate(targets, 1):
        try:
            d = parse(f, detail=a.tex)
            d["path"] = str(f)
            ok.append(d)
            if a.tex and not a.scan:
                print_tex_detail(d)
            elif a.full or not a.scan:
                print(fmt_row(d))
        except Exception as e:  # 读不动就如实记，不编数
            bad.append({"path": str(f), "error": f"{type(e).__name__}: {e}"})
            print(f"  ERR  {f.name[:48]}  {type(e).__name__}: {e}", file=sys.stderr)
        if a.scan and not a.full and i % 20 == 0:
            print(f"  ... {i}/{len(targets)}", file=sys.stderr)

    if a.scan and ok:
        n = len(ok)
        tp = sorted(d["tris"] for d in ok)
        bp = sorted(d["bones"] for d in ok)
        rp = sorted(d["tris_per_bone"] for d in ok)
        sb = sorted(d["single_bone_pct"] for d in ok)
        print()
        print(f"样本 {n} 个（失败 {len(bad)}）")
        print(f"  三角面   min {tp[0]:,}  中位 {tp[n//2]:,}  max {tp[-1]:,}  合计 {sum(tp):,}")
        print(f"  骨数     min {bp[0]}      中位 {bp[n//2]}      max {bp[-1]}")
        print(f"  面/骨比  min {rp[0]:.0f}   中位 {rp[n//2]:.0f}    max {rp[-1]:.0f}")
        print(f"  单骨占比 中位 {sb[n//2]:.1f}%   min {sb[0]:.1f}%  max {sb[-1]:.1f}%")
        tot = {}
        for d in ok:
            for k, v in d["weights"].items():
                tot[k] = tot.get(k, 0) + v
        s = sum(tot.values()) or 1
        print("  权重类型 " + "  ".join(f"{k} {100*v/s:.1f}%" for k, v in tot.items()))
        export = sum(1 for d in ok if d["morphs"] > 0)
        phys = sum(1 for d in ok if d["rigid_bodies"] > 0)
        ik = sum(1 for d in ok if d["bone_flags"]["ik"] > 0)
        print(f"  带表情 {export}/{n}   带刚体物理 {phys}/{n}   带 IK {ik}/{n}")

    if a.scan and a.tex and ok:
        ts = [d["tex_stats"] for d in ok if "tex_stats" in d]
        if ts:
            mats = [t["materials"] for t in ts]
            per_mat = [t["islands_per_material"] for t in ts if t["islands_per_material"] is not None]
            per_shell = [t["islands_per_shell"] for t in ts if t["islands_per_shell"] is not None]
            single_shell = [t["single_island_shell_pct"] for t in ts if t["single_island_shell_pct"] is not None]
            shared_models = sum(1 for t in ts if t["textures_shared"] > 0)
            one_tex_models = sum(1 for t in ts if t["max_materials_per_texture"] <= 1)
            no_tex_mats = sum(t["materials_no_texture"] for t in ts)
            all_mats = sum(mats)
            used = [t["textures_used_unique"] for t in ts]
            bins = {"<=512": 0, "1024": 0, "2048": 0, "4096": 0, ">4096": 0}
            for t in ts:
                for k, v in t["texture_size_bins"].items():
                    bins[k] += v
            missing = sum(len(t["textures_missing"]) for t in ts)
            print()
            print(f"贴图/UV 统计（{len(ts)} 个模型）")
            print(f"  材质/模型 中位 {_median(mats)}  min {min(mats)}  max {max(mats)}  合计 {all_mats:,}")
            print(f"  使用贴图/模型 中位 {_median(used)}  min {min(used)}  max {max(used)}")
            print(f"  一材质一张贴图的模型 {one_tex_models}/{len(ts)}   有共享贴图的模型 {shared_models}/{len(ts)}")
            print(f"  无贴图材质 {no_tex_mats:,}/{all_mats:,} = {100*no_tex_mats/max(all_mats,1):.1f}%")
            print(f"  UV 岛/材质 中位 {_median(per_mat)}  min {min(per_mat)}  max {max(per_mat)}")
            print(f"  UV 岛/焊后壳 中位 {_median(per_shell)}  min {min(per_shell)}  max {max(per_shell)}")
            print(f"  单岛壳占比 中位 {_median(single_shell)}%  min {min(single_shell)}%  max {max(single_shell)}%")
            print(f"  贴图尺寸 bin（张） " + "  ".join(f"{k}:{v}" for k, v in bins.items() if v))
            print(f"  缺贴图引用 {missing}")

    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        write_json(a.json, {"ok": ok, "failed": bad}, indent=1)
        print(f"JSON → {a.json}")
    return 0 if ok else 1


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, str(TOOL_REPO_ROOT))   # -I 会把脚本目录一并摘掉；族目录上提一层
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
