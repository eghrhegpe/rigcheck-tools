#!/usr/bin/env python
"""pmx_peek — 裸 Python 读 PMX（MMD）模型，不开 Blender。

回答一个具体问题：MMD 生态的模型拿来做对照，格式挡不挡路。答案是数值化的：
顶点/三角面/骨/表情/材质/物理刚体，以及**权重类型分布**（BDEF1 单骨 / BDEF2 / BDEF4 /
SDEF / QDEF）——最后这项才决定它能不能当"好权重"的参照。

用法：
  python _rigcheck/pmx_peek.py x.pmx                  # 单个，打印
  python _rigcheck/pmx_peek.py --scan <dir> --json r.json   # 扫目录，出汇总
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


def parse(path: Path) -> dict:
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
        r.skip(12 + 8 + 16 * add_uv)      # normal, uv, 附加 UV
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
    r.skip(icount * i_vert)
    tris = icount // 3

    _t(f"faces idx={icount}", r)
    # ---- 贴图 ----
    tcount = r.i4()
    for _ in range(tcount):
        r.text(utf16)

    _t(f"textures={tcount}", r)
    # ---- 材质 ----
    mcount = r.i4()
    mat_tris = []
    mat_names = []
    for _ in range(mcount):
        mat_names.append(r.text(utf16))
        r.text(utf16)
        r.floats(4 + 3)                    # diffuse, specular
        r.f()                              # specularity
        r.floats(3)                        # ambient
        r.skip(1)                          # draw flag
        r.floats(4 + 1)                    # edge color, edge size
        r.index(i_tex)                     # texture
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

    _t(f"materials={mcount}", r)
    # ---- 骨 ----
    bcount = r.i4()
    flags = {"ik": 0, "grant": 0, "physics": 0, "tail_offset": 0, "axis": 0, "local_axis": 0}
    bone_names = []
    for _ in range(bcount):
        bone_names.append(r.text(utf16))
        r.text(utf16)
        r.floats(3)                        # position
        r.index(i_bone)                    # parent
        r.i4()                             # layer
        flag = r.u2()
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
            r.index(i_bone)
        else:
            flags["tail_offset"] += 1
            r.floats(3)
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
    return {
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
        "height_cm_est": round(size_units[1] * 8.0, 1),
        "bytes": len(data),
        "parsed_bytes": r.p,
    }


def fmt_row(d: dict) -> str:
    w = d["weights"]
    return (
        f"{d['tris']:>7} 面 {d['bones']:>4} 骨 {d['tris_per_bone']:>8.0f} 面/骨 "
        f"表情{d['morphs']:>3} 单骨{w['BDEF1']:>5}/{d['verts']:<6} "
        f"{d['single_bone_pct']:>5.1f}% IK{d['bone_flags']['ik']:>3} "
        f"刚体{d['rigid_bodies']:>4} {d['height_cm_est']:>6.1f}cm  {d['file'][:44]}"
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="裸 Python 读 PMX（MMD）模型统计")
    ap.add_argument("pmx", nargs="?", type=Path, help="单个 .pmx")
    ap.add_argument("--scan", type=Path, help="扫描目录下所有 .pmx")
    ap.add_argument("--limit", type=int, default=0, help="最多解析几个（0=全部）")
    ap.add_argument("--json", type=Path, help="把结果写成 JSON")
    ap.add_argument("--full", action="store_true", help="打印每个文件")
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
            d = parse(f)
            d["path"] = str(f)
            ok.append(d)
            if a.full or not a.scan:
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

    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(
            json.dumps({"ok": ok, "failed": bad}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        print(f"JSON → {a.json}")
    return 0 if ok else 1


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
