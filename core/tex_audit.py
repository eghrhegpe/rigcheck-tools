"""tex_audit.py — 贴图库存审计：每套服装到底有几套贴图、哪个版本、多少分辨率、通道齐不齐

**为什么有**（2026-12-14）：目录名已经不能当判据了。同一批资产里贴图有六种存法：

    A 智能网格/ 内与 obj 同名          Tripo 原生导出（丛雨刀服 v4、莲三角面 T-pose）
    B 贴图生成（2Kpbr）/（4Kpbr）/…   单独出图包（多数）
    C 贴图 / 贴图生成                  裸名，看不出分辨率（百可花 8K、芳乃寝衣装 2K+4K 混）
    D 生成源（混元3d-*/）               texture_pbr_*.png 平铺在源根（蕾娜、所长、静羽）
    E *-2k.glb                        贴图内嵌在 GLB 里，树里一张图都没有（小春制服 v2）
    F 贴图修复（沟槽padding）/ 4Kpbr-v1su  实验或修复变体

按目录名数「有没有贴图生成」，A/E 两类会被判成"零贴图"——按名字数还会把 8Kpbr 里
混着的 4096 当成 8K（茉子制服、芦花私服），把 v2 的贴图配给 v4 的网格（百可花和服）
看不出来。所以本工具只认**实际字节**：mtl 的 map_Kd/Kn/Pr/Pm + 图像文件头 + GLB 的
material→texture→image 链，一条都不靠命名约定。

判词（红 = 这套服装现在拿不出可交付的贴图）：
    NO_TEXTURE        四通道一张都没有
    INCOMPLETE        有图但凑不齐 basecolor/normal/roughness/metallic
    VERSION_MISMATCH  贴图版本与网格版本无交集（百可花 v2 贴图 / v4 网格）
  黄 = 事实登记，不拦交付：
    LABEL_MISMATCH    目录标注分辨率与实际不符（8Kpbr 里是 4096；2K 目录里是 4096）
    CROSS_OUTFIT      包内文件名指向本资产另一套服装（芳乃私服/4Kpbr 里是居家服）
    EMBEDDED_ONLY     贴图只在 GLB 内，取用前要先抽出
    NAKED_NAME        目录名不含分辨率标注
    NO_VERSION_TOKEN  贴图文件名没有 vN，无法与网格对版本

退出码（与项目契约一致）：0 全绿 / 1 有红项 / 2 用法错误。

用法：
    python _rigcheck/tex_audit.py --root rigcheck-assets --json _rigcheck/reports/textures.json
    python _rigcheck/run.py texaudit --json _rigcheck/reports/textures.json --md
"""
from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
from pathlib import Path

from core.image_header import png_dimensions  # noqa: E402
from proc_io import read_json  # noqa: E402
from core import glbchunk  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, repo_rel, write_json, default_asset_root, REPO_ROOT, TOOL_REPO_ROOT  # noqa: E402

REV = "texaudit=3"

IMG_EXT = {".jpg", ".jpeg", ".png", ".tga", ".exr", ".bmp", ".webp"}
MESH_EXT = {".obj", ".fbx", ".glb", ".blend"}
SKIP_DIRS = {".git", ".work", "__pycache__", "参考图", "设定集", "选稿池"}
OUTFIT_SKIP = {"参考图", "设定集", "选稿池", "meta"}
# Tripo convert 会在包内再放一份 .fbm 副本，它是同一批字节，重复计会把 22 套算成 40 套
DROP_DIRS = (".fbm",)
# 网格版本只认这些目录：贴图包里常附带一件同版本 obj，把它算进网格会让百可花的
# v2 贴图"看起来"配得上 v2 网格（实际网格是 v1/v3/v4，v2 只是贴图自带的那件）
MESH_DIRS = ("智能网格", "三角面T-pose", "高精度", "转换")

# 服装别名在 configs/tex_audit_aliases.json（写死在代码里改名会静默失效）
def _load_aliases():
    p = TOOL_REPO_ROOT / "configs" / "tex_audit_aliases.json"
    try:
        raw = read_json(p)
    except (OSError, ValueError):
        return {}
    return {k: tuple(v) for k, v in raw.items() if not k.startswith("_") and isinstance(v, list)}


OUTFIT_ALIAS = _load_aliases()

CHANNELS = ("basecolor", "normal", "roughness", "metallic")
CH_PAT = (
    ("basecolor", re.compile(r"(basecolor|albedo|diffuse|_kd$|_rgb|base_color)", re.I)),
    ("normal", re.compile(r"(normal|_nrm$|_kn$|_bump)", re.I)),
    ("roughness", re.compile(r"(roughness|_pr$|_rough)", re.I)),
    ("metallic", re.compile(r"(metallic|_pm$|_metal)", re.I)),
    ("occlusion", re.compile(r"(ambient|occlusion|_ao$)", re.I)),
    ("emissive", re.compile(r"(emissive|emission)", re.I)),
)
CH_STRIP = re.compile(
    r"[_\-](basecolor|albedo|diffuse|normal|nrm|metallic|metal|roughness|rough|ao|occlusion|emissive|emission|rgb|kd|kn|pr|pm|bump|tripo|convert)[_\-]?.*$",
    re.I,
)
VER = re.compile(r"v(\d+)(su)?", re.I)
RES_LABEL = re.compile(r"(\d)K", re.I)
# tex_normalize 的标签语法：贴图生成（2Kpbr-基色4K-沟槽padding）
CH_CN = {"基色": "basecolor", "法线": "normal", "粗糙": "roughness", "金属": "metallic"}
RES_EXTRA = re.compile(r"(基色|法线|粗糙|金属)(\d)K")


# ---------------------------------------------------------------- 图像尺寸


def _jpeg_size(b: bytes):
    if len(b) < 4 or b[:2] != b"\xff\xd8":
        return None
    i = 2
    n = len(b)
    while i < n - 9:
        if b[i] != 0xFF:
            i += 1
            continue
        m = b[i + 1]
        if m in (0xD8, 0xD9) or 0xD0 <= m <= 0xD7 or m == 0xFF:
            i += 2
            continue
        seglen = struct.unpack(">H", b[i + 2:i + 4])[0]
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return (w, h)
        i += 2 + max(seglen, 2)
    return None


def _tga_size(b: bytes):
    if len(b) >= 18 and b[:1] in (b"\x00", b"\x01", b"\x02", b"\x0a"):
        w, h = struct.unpack("<HH", b[12:16])
        if w and h:
            return (w, h)
    return None


def _webp_size(b: bytes):
    """只读 RIFF/WebP 块头；支持 VP8X（扩展）、VP8L（无损）、VP8（有损）。"""
    if len(b) < 25 or b[:4] != b"RIFF" or b[8:12] != b"WEBP":
        return None
    chunk = b[12:16]
    if chunk == b"VP8X":
        if len(b) < 30:
            return None
        w = 1 + int.from_bytes(b[24:27], "little")
        h = 1 + int.from_bytes(b[27:30], "little")
        return (w, h)
    if chunk == b"VP8L":
        if b[20] != 0x2F:
            return None
        bits = int.from_bytes(b[21:25], "little")
        w = (bits & 0x3FFF) + 1
        h = ((bits >> 14) & 0x3FFF) + 1
        return (w, h)
    if chunk == b"VP8 ":
        if len(b) < 30 or b[23:26] != b"\x9d\x01\x2a":
            return None
        w = int.from_bytes(b[26:28], "little") & 0x3FFF
        h = int.from_bytes(b[28:30], "little") & 0x3FFF
        return (w, h) if w and h else None
    return None


def image_size(path: Path):
    """只读文件头，不加载整图。支持 PNG / JPEG / TGA / WebP；其余返回 None。"""
    try:
        with open(path, "rb") as f:
            head = f.read(65536)
    except OSError:
        return None
    return png_dimensions(head) or _jpeg_size(head) or _tga_size(head) or _webp_size(head)


def _size_of_bytes(b: bytes):
    head = b[:65536]
    return png_dimensions(head) or _jpeg_size(head) or _webp_size(head)


# ---------------------------------------------------------------- GLB


def glb_parts(path: Path, budget: int = 200 * 1024 * 1024):
    """返回 (json_dict, bin_bytes)；不是 GLB 或过大 → None。"""
    try:
        if path.stat().st_size > budget:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) < 12 or data[:4] != b"glTF":
        return None
    doc, binchunk = None, None
    for ctype, body in glbchunk.iter_chunks(data):
        if ctype == glbchunk.CHUNK_JSON:
            try:
                doc = json.loads(body)
            except ValueError:
                return None
        elif ctype == glbchunk.CHUNK_BIN:
            binchunk = body
    if doc is None:
        return None
    return doc, binchunk


def glb_textures(path: Path):
    """GLB 内嵌贴图：channel → (w,h)，按 material 的贴图槽解析。"""
    parts = glb_parts(path)
    if not parts:
        return None
    doc, binchunk = parts
    images = doc.get("images") or []
    textures = doc.get("textures") or []

    chans = {}
    for mat in doc.get("materials") or []:
        pbr = mat.get("pbrMetallicRoughness") or {}
        pairs = [
            ("basecolor", (pbr.get("baseColorTexture") or {}).get("index")),
            ("normal", (mat.get("normalTexture") or {}).get("index")),
            ("metallic", (pbr.get("metallicRoughnessTexture") or {}).get("index")),
            ("roughness", (pbr.get("metallicRoughnessTexture") or {}).get("index")),
        ]
        for chan, ti in pairs:
            if chan in chans or ti is None:
                continue
            tex = glbchunk.object_at(textures, ti)
            src = tex.get("source")
            if src is None:
                continue
            blob = glbchunk.embedded_image_bytes(doc, binchunk, glbchunk.object_at(images, src))
            sz = _size_of_bytes(blob) if blob is not None else None
            chans[chan] = {"w": sz[0], "h": sz[1]} if sz else {"w": 0, "h": 0}
    return chans


# ---------------------------------------------------------------- MTL


MTL_MAP = {"map_kd": "basecolor", "map_ka": None, "map_kn": "normal",
           "map_bump": "normal", "bump": "normal", "map_pr": "roughness",
           "map_pm": "metallic", "map_d": None, "map_ke": "emissive",
           "map_ao": "occlusion"}


def parse_mtl(path: Path):
    """mtl 的贴图槽：{channel: 图像绝对路径}。multimap 语法不支持（Tripo 不产出）。"""
    out = {}
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return out
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) < 2:
            continue
        key = parts[0].lower()
        chan = MTL_MAP.get(key)
        if chan is None:
            continue
        name = " ".join(parts[1:]).strip()
        if name.startswith("-"):          # map_Bump -bm 0.5 x.jpg
            name = parts[-1]
        p = (path.parent / name.replace("\\", "/")).resolve()
        out.setdefault(chan, {})
        if p.exists():
            sz = image_size(p)
            out[chan] = {"path": str(p), "w": sz[0] if sz else 0, "h": sz[1] if sz else 0}
        else:
            out[chan] = {"path": str(p), "w": 0, "h": 0, "missing": True}
    return out


# ---------------------------------------------------------------- 扫描


def _channel_of(stem: str):
    for chan, pat in CH_PAT:
        if pat.search(stem):
            return chan
    return None


def _item_key(stem: str):
    m = CH_STRIP.search(stem)
    return stem[:m.start()].rstrip("_-") if m else stem


def _versions(names):
    toks = set()
    for n in names:
        for m in VER.finditer(n):
            toks.add("v" + m.group(1))
    return sorted(toks)


def _base_key(key: str) -> str:
    """去掉版本与分辨率标记后的件名前缀：常陆茉子-校服4-v1 → 常陆茉子-校服4。"""
    k = re.sub(r"[_\-]v\d+(su)?$", "", key, flags=re.I)
    k = re.sub(r"[_\-]?\d+k$", "", k, flags=re.I)
    return k.strip("_- ")


def _mesh_versions_for(pack_key: str, mesh_names):
    """只跟「同一件」的网格比版本。件的判定靠前缀包含，不靠全局版本并集——
    茉子制服同时有 校服1–4 和 全身-v5…v9 两批，全局比会把 校服4-v1 判成过期。"""
    base = _base_key(pack_key)
    if len(base) < 3:
        return []
    hit = [n for n in mesh_names if base in Path(n).stem]
    return _versions(hit) if hit else _versions(mesh_names)


def _res_label(dirname: str):
    m = RES_LABEL.search(dirname)
    return int(m.group(1)) * 1024 if m else None


def _droppable(dirname: str) -> bool:
    return dirname in SKIP_DIRS or dirname.endswith(DROP_DIRS)


def scan_outfit(outfit_dir: Path, sibling_outfits):
    """一套服装 → (packs, 网格版本)。packs 是「同一目录 + 同一 item key」的一组四通道。"""
    packs = []
    mesh_names, glb_by_dir, mesh_uv = [], {}, {}

    for root, dirs, files in os.walk(outfit_dir):
        dirs[:] = [d for d in dirs if not _droppable(d)]
        r = Path(root)
        in_mesh = any(part in MESH_DIRS for part in r.relative_to(outfit_dir).parts)
        for f in files:
            ext = Path(f).suffix.lower()
            if ext not in MESH_EXT:
                continue
            if in_mesh:
                mesh_names.append(f)
                if ext == ".obj":
                    mesh_uv[f] = _uv_sig(r / f)
            if ext == ".glb":
                glb_by_dir.setdefault(str(r), []).append(r / f)

    # A/B/C/D：散图 + mtl
    loose = {}
    for root, dirs, files in os.walk(outfit_dir):
        dirs[:] = [d for d in dirs if not _droppable(d)]
        r = Path(root)
        mtls = []
        for f in files:
            ext = Path(f).suffix.lower()
            if ext == ".mtl":
                mtls.append(r / f)
            elif ext in IMG_EXT:
                stem = Path(f).stem
                chan = _channel_of(stem)
                if not chan:
                    continue
                key = (str(r), _item_key(stem))
                loose.setdefault(key, {"dir": r, "channels": {}, "names": []})
                loose[key]["channels"].setdefault(chan, []).append(r / f)
                loose[key]["names"].append(f)
        for mtl in mtls:
            chans = parse_mtl(mtl)
            chans = {c: i for c, i in chans.items() if Path(i["path"]).parent == r}
            if not chans:
                continue
            key = (str(r), mtl.stem)
            loose.setdefault(key, {"dir": r, "channels": {}, "names": []})
            for chan, info in chans.items():
                p = Path(info["path"])
                loose[key]["channels"][chan] = [p]
                loose[key]["names"].append(p.name)

    for (d, key), rec in loose.items():
        channels = {}
        for chan, files in rec["channels"].items():
            best = files[0]
            sz = None
            for f in files:
                sz = image_size(f)
                if sz:
                    best = f
                    break
            channels[chan] = {
                "file": best.name,
                "dir": os.path.relpath(str(rec["dir"]), str(outfit_dir)),
                "w": sz[0] if sz else 0,
                "h": sz[1] if sz else 0,
            }
        packs.append(_make_pack(outfit_dir, rec["dir"], key, channels, sibling_outfits))

    # E：GLB 内嵌。同一目录多个 glb 只取通道最全的那件，其余计数；小于 256px 的当缩略图跳过
    for d, files in glb_by_dir.items():
        cands = []
        for g in sorted(files):
            chans = glb_textures(g)
            if not chans:
                continue
            side = max((max(v["w"], v["h"]) for v in chans.values()), default=0)
            if side and side < 256:
                continue
            cands.append((g, chans))
        if not cands:
            continue
        cands.sort(key=lambda t: -len(t[1]))
        g, chans = cands[0]
        channels = {}
        for chan, sz in chans.items():
            channels[chan] = {"file": g.name, "dir": os.path.relpath(str(g.parent), str(outfit_dir)),
                              "w": sz["w"], "h": sz["h"]}
        pk = _make_pack(outfit_dir, g.parent, g.stem, channels, sibling_outfits)
        pk["form"] = "glb_embedded"
        pk["glb_extra"] = [c[0].name for c in cands[1:]]
        packs.append(pk)

    return packs, mesh_names, mesh_uv


# ---------------------------------------------------------------- 身份：名字 vs 内容
# 为什么（2026-12-14 芳乃私服）：`贴图生成（4Kpbr）/` 里那件名叫「居家服-v4_4K」，
# 文件名说它是寝衣装，但逐顶点比对 / 基色签名 / 历史 A/B 都说它是私服。
# 名字只是**命名意图**，不是身份；判身份必须看内容。所以 CROSS_OUTFIT 不再一步定案，
# 先验内容：与自身网格同 → NAME_MISMATCH（名字撒谎，内容对）；与对家网格同 → CROSS_OUTFIT（真错放）；
# 两边都不像 → IDENTITY_UNKNOWN（证据不足，留着别猜）。

def _obj_sig(path: Path):
    """(顶点数, bbox)。bbox 取 0.1mm 三位小数，避开浮点抖动。"""
    n = 0
    lo = [1e9, 1e9, 1e9]
    hi = [-1e9, -1e9, -1e9]
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if line.startswith("v "):
                    parts = line.split()
                    if len(parts) < 4:
                        continue
                    n += 1
                    for i in range(3):
                        x = float(parts[1 + i])
                        if x < lo[i]:
                            lo[i] = x
                        if x > hi[i]:
                            hi[i] = x
    except OSError:
        return None
    if not n:
        return None
    return (n, tuple(round(x, 3) for x in lo + hi))


def _glb_sig(path: Path):
    """glTF 的 POSITION accessor 自带 min/max，不用解 BIN。"""
    try:
        with open(path, "rb") as f:
            doc = glbchunk.read_stream_json(f)[0]
    except Exception:
        return None
    lo = [1e9] * 3
    hi = [-1e9] * 3
    seen = 0
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            idx = (prim.get("attributes") or {}).get("POSITION")
            if idx is None or idx >= len(doc.get("accessors", [])):
                continue
            acc = doc["accessors"][idx]
            mn, mx = acc.get("min"), acc.get("max")
            if not mn or not mx:
                continue
            seen = max(seen, acc.get("count", 0))
            for i in range(3):
                lo[i] = min(lo[i], mn[i])
                hi[i] = max(hi[i], mx[i])
    if not seen:
        return None
    return (None, tuple(round(x, 3) for x in lo + hi))    # glb 的 count 是索引级，不与 obj 顶点数比


def _sig(path: Path):
    ext = path.suffix.lower()
    if ext == ".obj":
        return _obj_sig(path)
    if ext == ".glb":
        return _glb_sig(path)
    return None


def _bbox_close(a, b, tol=0.0025):
    """只看 bbox，容差 2mm（4K/2K 导出的顶点合并方式不同，顶点数会差一倍）。"""
    if not a or not b:
        return False
    return all(abs(x - y) <= tol for x, y in zip(a[1], b[1]))


def _dir_sigs(d: Path, skip_texture_packs: bool = True):
    """一件服装自身的网格签名。贴图包里附带的 obj/glb 不算自身网格——
    否则「拿包里的件和自身比」永远相等，等于没验（2026-12-14 实测踩到）。"""
    out = []
    for q in sorted(d.rglob("*")):
        if skip_texture_packs and any(part.startswith("贴图") for part in q.parts):
            continue
        if q.suffix.lower() in (".obj", ".glb") and not any(s in str(q) for s in SKIP_DIRS):
            sg = _sig(q)
            if sg:
                out.append((q, sg))
    return out


def _uv_sig(path: Path):
    """UV 是否存在的硬证据：vt 行数 + UV bbox。没 UV 的网格根本谈不上套贴图。"""
    vt, us, vs = 0, [], []
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if line.startswith("vt "):
                    parts = line.split()
                    if len(parts) >= 3:
                        vt += 1
                        us.append(float(parts[1]))
                        vs.append(float(parts[2]))
    except OSError:
        return None
    if not vt:
        return None
    return {"vt": vt, "bbox": [round(min(us), 3), round(max(us), 3), round(min(vs), 3), round(max(vs), 3)]}


def _pack_uv(pack_dir: Path, key: str = ""):
    """包自带那件的 UV。贴图目录里通常没有 obj（Tripo 把 obj 放在同源别的目录），
    所以要回到 `生成源（…）/` 一层找件名对得上的 obj——否则永远读到 None，判据形同虚设。"""
    cand = []
    if pack_dir.is_dir():
        cand += sorted(pack_dir.glob("*.obj"))
    gen = None
    for q in [pack_dir, *pack_dir.parents]:
        if q.name.startswith("生成源"):
            gen = q
            break
    if gen:
        # 这里不排除「贴图*」目录：百可花-v2.obj 就躺在 贴图/ 里，排除掉就永远读不到 UV
        cand += sorted(gen.rglob("*.obj"))
    base = _base_key(key) if key else ""
    for q in cand:
        if base and base not in q.stem.replace("-", "").replace("_", ""):
            continue
        sg = _uv_sig(q)
        if sg:
            return sg
    for q in cand:
        sg = _uv_sig(q)
        if sg:
            return sg
    return None


def _pack_sig(pack_dir: Path):
    return _dir_sigs(pack_dir, skip_texture_packs=False)


def _make_pack(outfit_dir: Path, pack_dir: Path, key: str, channels, sibling_outfits):
    rel = os.path.relpath(str(pack_dir), str(outfit_dir))
    comps = rel.split(os.sep)
    if any(c.startswith("贴图") for c in comps):
        form = "pack"
    elif any(any(m in c for m in MESH_DIRS) or c.endswith("T-pose") for c in comps):
        form = "native"
    elif "混元" in rel:
        form = "hunyuan"
    else:
        form = "other"

    src_names = [c["file"] for c in channels.values()]
    sizes = sorted({max(c["w"], c["h"]) for c in channels.values() if c["w"]})
    ver = _versions([key] + src_names)
    label = _res_label(next((c for c in comps if c.startswith("贴图")), ""))
    if label is None and form == "native":
        label = None

    flags, cross = [], None
    if form == "pack" and label is None:
        flags.append("NAKED_NAME")
    extras = {CH_CN.get(m.group(1), m.group(1)): int(m.group(2)) * 1024
              for m in RES_EXTRA.finditer(next((c for c in comps if c.startswith("贴图")), ""))}
    if label and sizes:
        bad = []
        for chan, info in channels.items():
            if chan not in CHANNELS:
                continue
            side = max(info["w"], info["h"])
            want = extras.get(chan, label)
            if side and side != want:
                bad.append(f"{chan}={side}")
        if bad:
            flags.append("LABEL_MISMATCH")
    if not ver:
        flags.append("NO_VERSION_TOKEN")
    for other in sibling_outfits:
        if not other or other == outfit_dir.name:
            continue
        names = (other,) + OUTFIT_ALIAS.get(other, ())
        if any(n in key for n in names):
            flags.append("CROSS_OUTFIT")
            cross = other
            break

    return {
        "key": key,
        "form": form,
        "dir": rel,
        "channels": channels,
        "missing": [c for c in CHANNELS if c not in channels],
        "size_px": sizes,
        "res_label": label,
        "versions": ver,
        "flags": flags,
        "cross_named": cross,
        "complete": not [c for c in CHANNELS if c not in channels],
    }


def audit_root(root: Path, only=None):
    assets = []
    for adir in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        if only and adir.name not in only:
            continue
        outfits = [d for d in sorted(adir.iterdir())
                   if d.is_dir() and not d.name.startswith(".") and d.name not in OUTFIT_SKIP]
        sib = [d.name for d in outfits]
        own_sigs = {}           # outfit 名 → 自身网格签名（懒算，只在需要验身份时用）
        rows = []
        for odir in outfits:
            packs, mesh_names, mesh_uv = scan_outfit(odir, sib)
            reds, yellows = [], []
            complete = [p for p in packs if p["complete"]]
            loose = [p for p in complete if p["form"] != "glb_embedded"]
            use = loose or complete
            if not packs:
                reds.append({"code": "NO_TEXTURE", "msg": "四通道一张都没有"})
            elif not complete:
                reds.append({"code": "INCOMPLETE", "msg": "有图但凑不齐四通道（只到基色）"})
            seen_mismatch = set()
            for p in use:
                if p["form"] == "hunyuan" or "混元" in p["key"]:
                    continue        # 混元源自带贴图，网格不是 Tripo 网格，版本不可比
                mv = _mesh_versions_for(p["key"], mesh_names)
                if p["versions"] and mv and not set(p["versions"]) & set(mv):
                    sig = (tuple(p["versions"]), tuple(mv))
                    if sig in seen_mismatch:
                        continue
                    seen_mismatch.add(sig)
                    pack_uv = _pack_uv(odir / p["dir"], p["key"]) if (odir / p["dir"]).is_dir() else None
                    others_uv = [mesh_uv.get(n) for n in mesh_names]
                    if pack_uv and not any(others_uv):
                        # 贴图配的那件自带 UV，其余世代一根 vt 都没有 → 不是版本错配，是「没 UV 就套不上」
                        yellows.append({"code": "MESH_NO_UV", "pack": p["dir"],
                                        "msg": (f"贴图 {p['versions']} 只为 {p['key']}（vt={pack_uv['vt']}）展过 UV；"
                                                f"网格 {mv} 无 UV，套不上——先展 UV 或只用贴图自带那件")})
                    else:
                        reds.append({"code": "VERSION_MISMATCH",
                                     "msg": f"贴图 {p['versions']} 与网格 {mv}（{p['key']}）无交集"})
            # 名字说你是别人——先验内容，再定罪（2026-12-14 芳乃私服）
            for p in packs:
                if "CROSS_OUTFIT" not in p["flags"]:
                    continue
                def _sigs(name):
                    if name not in own_sigs:
                        d = adir / name
                        own_sigs[name] = _dir_sigs(d) if d.is_dir() else []
                    return own_sigs[name]
                pack_sigs = _pack_sig(odir / p["dir"]) if (odir / p["dir"]).is_dir() else []
                hit_self = any(_bbox_close(ps, os_sig) for _, ps in pack_sigs for _, os_sig in _sigs(odir.name))
                hit_other = any(_bbox_close(ps, os_sig) for _, ps in pack_sigs
                                for _, os_sig in _sigs(p["cross_named"])) if p["cross_named"] else False
                if hit_self and hit_other:
                    p["identity"] = "ambiguous"
                    p["flags"] = [f for f in p["flags"] if f != "CROSS_OUTFIT"] + ["IDENTITY_AMBIGUOUS"]
                elif hit_self and not hit_other:
                    p["identity"] = "content_matches_self"
                    p["flags"] = [f for f in p["flags"] if f != "CROSS_OUTFIT"] + ["NAME_MISMATCH"]
                elif hit_other:
                    p["identity"] = "content_matches_other"
                else:
                    p["identity"] = "unverified"
                    p["flags"] = [f for f in p["flags"] if f != "CROSS_OUTFIT"] + ["IDENTITY_UNKNOWN"]

            for p in packs:
                for f in p["flags"]:
                    if f == "NO_VERSION_TOKEN" and p["form"] == "glb_embedded":
                        continue        # GLB 内嵌本来就没有文件名版本，单独记在 embedded_only
                    yellows.append({"code": f, "pack": p["dir"], "msg": _flag_msg(f, p)})
            if complete and not loose:
                yellows.append({"code": "EMBEDDED_ONLY", "pack": use[0]["dir"],
                                "msg": "贴图只在 GLB 内，用前要先抽出（无散图、无 mtl）"})
            rows.append({
                "outfit": odir.name,
                "mesh_versions": _versions(mesh_names),
                "packs": packs,
                "red": reds,
                "yellow": yellows,
                "status": "RED" if reds else ("YELLOW" if yellows else "OK"),
            })
        assets.append({"asset": adir.name, "outfits": rows})
    summary = {"outfits": 0, "OK": 0, "YELLOW": 0, "RED": 0, "identity_review": [],
               "no_texture": [], "incomplete": [], "version_mismatch": []}
    for a in assets:
        for o in a["outfits"]:
            summary["outfits"] += 1
            summary[o["status"]] += 1
            key = f"{a['asset']}/{o['outfit']}"
            if any(p.get("identity") in ("unverified", "content_matches_self", "ambiguous") for p in o["packs"]):
                summary["identity_review"].append(key)
            for r in o["red"]:
                c = r["code"].lower()
                summary[{"no_texture": "no_texture", "incomplete": "incomplete",
                         "version_mismatch": "version_mismatch"}[c]].append(key)
    return {"rev": REV, "root": repo_rel(root), "scope": "filtered" if only else "full",
            "assets": assets, "summary": summary}


def report_red_keys(doc, root):
    """仅可比较同资产根、同判据版本的全量审计。"""
    if (doc["root"] != repo_rel(root) or doc["rev"] != REV or doc["scope"] != "full"):
        raise ValueError("资产根、判据版本或审计范围不符")
    assets = doc["assets"]
    if not isinstance(assets, list) or any(not isinstance(a["outfits"], list) for a in assets):
        raise ValueError("审计明细不是资产/服装列表")
    keys = set()
    outfits = red_outfits = 0
    for asset in assets:
        for outfit in asset["outfits"]:
            outfits += 1
            red = outfit["red"]
            if (not isinstance(red, list) or outfit["status"] not in ("OK", "YELLOW", "RED")
                    or bool(red) != (outfit["status"] == "RED")):
                raise ValueError("服装红项不完整")
            red_outfits += bool(red)
            for issue in red:
                key = (asset["asset"], outfit["outfit"], issue["code"])
                if not all(isinstance(k, str) and k.strip() for k in key):
                    raise ValueError("红项缺资产、服装或判词")
                keys.add(key)
    if doc["summary"]["outfits"] != outfits or doc["summary"]["RED"] != red_outfits:
        raise ValueError("审计总计与明细不符")
    return keys


def _flag_msg(flag, pack):
    return {
        "LABEL_MISMATCH": f"标注 {pack['res_label']}px，实际 {pack['size_px']}",
        "CROSS_OUTFIT": f"文件名指向本资产另一套服装（{pack['key']}），且内容确实是对家的网格",
        "NAME_MISMATCH": f"文件名指向另一套服装（{pack['key']}），但内容与自己网格一致——名字撒谎，内容可用（改名前别当身份）",
        "IDENTITY_UNKNOWN": f"文件名指向另一套服装（{pack['key']}），内容与两边都对不上——证据不足，先人工复核",
        "IDENTITY_AMBIGUOUS": f"文件名指向另一套服装（{pack['key']}），bbox 与两边都落在容差内——bbox 不是指纹，别二选一，逐顶点比",
        "MESH_NO_UV": "网格无 UV：贴图套不上，不存在「版本错配」这回事",
        "NAKED_NAME": "目录名不含分辨率标注",
        "NO_VERSION_TOKEN": "贴图文件名无 vN，无法对版本",
    }.get(flag, flag)


# ---------------------------------------------------------------- 输出


def render_table(res) -> str:
    lines = []
    for a in res["assets"]:
        for o in a["outfits"]:
            packs = o["packs"]
            if not packs:
                lines.append(f"  RED   {a['asset']} / {o['outfit']}: NO_TEXTURE")
                continue
            for p in packs:
                ch = "".join(c[0].upper() if c in p["channels"] else "·" for c in CHANNELS)
                size = "/".join(str(s) for s in p["size_px"]) or "?"
                flag = " ".join(p["flags"])
                lines.append(f"  {'·' if p['complete'] else '!'}     {a['asset']} / {o['outfit']} "
                             f":: {p['dir']} [{p['form']}] {size}px {ch} {','.join(p['versions']) or '-'} {flag}")
            for r in o["red"]:
                lines.append(f"  RED   {a['asset']} / {o['outfit']}: {r['code']} — {r['msg']}")
    s = res["summary"]
    lines.append(f"  = 服装 {s['outfits']} 套：OK {s['OK']} / 黄 {s['YELLOW']} / 红 {s['RED']}")
    return "\n".join(lines)


def render_md(res) -> str:
    s = res["summary"]
    md = [f"# 贴图库存审计（{res['rev']}）", "",
          f"根：`{res['root']}`　服装 {s['outfits']} 套：**OK {s['OK']}** / 黄 {s['YELLOW']} / 红 {s['RED']}", ""]
    red_rows = [(a["asset"], o) for a in res["assets"] for o in a["outfits"] if o["status"] == "RED"]
    if red_rows:
        md += ["## 红项（现在拿不出可交付贴图）", "", "| 角色 | 服装 | 判词 | 细节 |", "|---|---|---|---|"]
        for asset, o in red_rows:
            for r in o["red"]:
                md.append(f"| {asset} | {o['outfit']} | {r['code']} | {r['msg']} |")
        md.append("")
    md += ["## 全部服装", "",
           "| 角色 | 服装 | 形态 | 目录 | 分辨率 | 通道 | 版本 | 标注 |",
           "|---|---|---|---|---|---|---|---|"]
    for a in res["assets"]:
        for o in a["outfits"]:
            if not o["packs"]:
                md.append(f"| {a['asset']} | {o['outfit']} | — | — | — | — | — | NO_TEXTURE |")
                continue
            for p in o["packs"]:
                ch = "".join(c[0].upper() if c in p["channels"] else "·" for c in CHANNELS)
                size = "/".join(str(x) for x in p["size_px"]) or "?"
                md.append(f"| {a['asset']} | {o['outfit']} | {p['form']} | `{p['dir']}` | {size} | {ch} "
                          f"| {','.join(p['versions']) or '-'} | {','.join(p['flags']) or '-'} |")
    md.append("")
    return "\n".join(md)


def _verify_pair(a: Path, b: Path) -> int:
    """逐顶点比：同顶点数才比坐标（0.1µm 级），否则退到 bbox。"""
    va, vb = _obj_verts(a), _obj_verts(b)
    if not va or not vb:
        print(f"× 读不到顶点：{a} / {b}", file=sys.stderr)
        return 2
    print(f"A {a.name}: {len(va)} v | B {b.name}: {len(vb)} v")
    for tag, q in (("A", a), ("B", b)):
        uv = _uv_sig(q)
        print(f"  {tag} UV: " + (f"vt={uv['vt']} bbox={uv['bbox']}" if uv else "无（套不上任何贴图）"))
    if len(va) == len(vb):
        import math
        mx = max(math.dist(p, q) for p, q in zip(va, vb))
        print(f"逐顶点最大偏差 {mx:.6f} m → {'同一件' if mx < 0.0001 else '不同件'}")
        return 0 if mx < 0.0001 else 1
    sa, sb = _obj_sig(a), _obj_sig(b)
    same = _bbox_close(sa, sb)
    print(f"顶点数不同，退 bbox：{'bbox 一致（可能是同一件的不同导出）' if same else 'bbox 不一致（不同件）'}")
    return 0 if same else 1


def _obj_verts(path: Path):
    out = []
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if line.startswith("v "):
                    parts = line.split()
                    if len(parts) >= 4:
                        out.append((float(parts[1]), float(parts[2]), float(parts[3])))
    except OSError:
        return []
    return out


def main(argv=None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="贴图库存审计：版本/分辨率/通道，只认字节不认目录名")
    ap.add_argument("--root", default=str(default_asset_root(REPO_ROOT)))
    ap.add_argument("--only", default="", help="只审计这些资产（逗号分隔）")
    ap.add_argument("--json", default="")
    ap.add_argument("--md", default="")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--verify-pair", nargs=2, metavar=("A", "B"),
                    help="两件网格是不是同一件：obj 逐顶点偏差 + bbox；用于「名字说 A、内容是 B」的身份争议")
    a = ap.parse_args(argv)

    if a.verify_pair:
        return _verify_pair(Path(a.verify_pair[0]), Path(a.verify_pair[1]))

    root = Path(a.root)
    if not root.is_dir():
        print(f"用法错误：找不到资产根 {root}", file=sys.stderr)
        return 2
    only = {s.strip() for s in a.only.split(",") if s.strip()} or None
    res = audit_root(root, only)
    if not a.quiet:
        print(render_table(res))
    if a.json:
        out = Path(a.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        write_json(out, res)
        print(f"  → {out}")
    if a.md:
        outm = Path(a.md)
        outm.parent.mkdir(parents=True, exist_ok=True)
        outm.write_text(render_md(res), encoding="utf-8")
        print(f"  → {outm}")
    return 1 if res["summary"]["RED"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
