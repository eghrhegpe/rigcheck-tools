"""glb_tex_dump.py — 从内嵌贴图的 GLB 里把 PBR 图导出来（纯 python，不开 Blender）

    python glb_tex_dump.py x.glb --outdir /tmp/tex

为什么有（docs/810）：有些件的贴图只存在于原始 GLB 内部（实测鞍马小春：
`生成源（tripo3d-p2）/智能网格/鞍马小春-带贴图.glb`，没有任何独立 jpg）。
这类件找不到「贴图生成*」包，但贴图并没丢——只是嵌在 glb 的 BIN chunk 里。

按 glTF 材质槽导出，命名固定：
    basecolor.{jpg|png}   ← pbrMetallicRoughness.baseColorTexture
    normal.{jpg|png}      ← normalTexture
    mr.{png}              ← pbrMetallicRoughness.metallicRoughnessTexture（G=rough B=metal 合成图）

退出码：0 成功 / 2 没有可导的贴图。
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import json
import struct
import sys
from pathlib import Path

MIME_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def parse_glb(path: Path):
    b = path.read_bytes()
    if b[:4] != b"glTF":
        raise SystemExit(2)
    off, js, bin_ = 12, None, b""
    while off < len(b):
        ln, ty = struct.unpack_from("<II", b, off)
        chunk = b[off + 8: off + 8 + ln]
        if ty == 0x4E4F534A:
            js = json.loads(chunk)
        elif ty == 0x004E4942:
            bin_ = chunk
        off += 8 + ln
    return js, bin_


def _image_bytes(g, bin_, img_index):
    img = g["images"][img_index]
    if "bufferView" not in img:
        return None, None
    bv = g["bufferViews"][img["bufferView"]]
    start = bv.get("byteOffset", 0)
    return bin_[start:start + bv["byteLength"]], img.get("mimeType", "image/png")


def main() -> int:
    argv = sys.argv[1:]
    if not argv:
        print("用法：glb_tex_dump.py x.glb --outdir DIR")
        return 2
    src = Path(argv[0])
    outdir = Path(argv[argv.index("--outdir") + 1]) if "--outdir" in argv else src.parent
    outdir.mkdir(parents=True, exist_ok=True)

    g, bin_ = parse_glb(src)
    if not g.get("materials"):
        print("× 没有材质")
        return 2
    slots = {}
    for m in g["materials"]:
        pbr = m.get("pbrMetallicRoughness", {})
        if "baseColorTexture" in pbr:
            slots.setdefault("basecolor", pbr["baseColorTexture"]["index"])
        if "metallicRoughnessTexture" in pbr:
            slots.setdefault("mr", pbr["metallicRoughnessTexture"]["index"])
        if "normalTexture" in m:
            slots.setdefault("normal", m["normalTexture"]["index"])
    if not slots:
        print("× 材质里没有任何 texture 引用")
        return 2

    textures = g.get("textures", [])
    wrote = 0
    for name, ti in slots.items():
        src_img = textures[ti].get("source")
        if src_img is None:
            continue
        data, mime = _image_bytes(g, bin_, src_img)
        if not data:
            continue
        ext = MIME_EXT.get(mime, "png")
        dest = outdir / f"{name}.{ext}"
        dest.write_bytes(data)
        print(f"TEXDUMP {name:<10} {len(data) / 1024:.0f}KB  {dest.name}")
        wrote += 1
    print(f"TEXDUMP_SUMMARY wrote={wrote}")
    return 0 if wrote else 2


if __name__ == "__main__":
    sys.exit(main())
