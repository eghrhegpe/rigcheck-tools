# AI生成
"""test_tex_audit.py — 贴图库存审计的判据契约

六条硬约束，每条对应一次真实踩过的坑：

1. **原生贴图不能被判成零贴图**：Tripo 把 basecolor/normal/roughness/metallic 放在
   `智能网格/` 里跟 obj 同名（丛雨刀服、莲三角面 T-pose）。按目录名数「贴图生成」会漏。
2. **GLB 内嵌贴图要能数到**：小春制服 v2 的 2K 贴图只在 `*-2k.glb` 里，树里一张图都没有。
3. **只有基色就是 INCOMPLETE**：GLB 里只有 baseColorTexture、metallic/roughness 是标量时，
   不是"四通道齐"。
4. **版本要按件比对，不按全局并集**：茉子制服同时存在 校服1–4 与 全身-v5…v9，
   全局比对会把 校服4-v1 误判成过期；百可花 v2 贴图配 v1/v3/v4 网格才是真错配。
5. **标注分辨率会撒谎**：`贴图生成（8Kpbr）` 里混着 4096（茉子制服、芦花私服）。
6. **别名要算跨服装**：芳乃私服里那包 4Kpbr 的文件名写的是"居家服"（=寝衣装）。
"""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "_rigcheck"))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from tex import tex_audit as T  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402

ensure_utf8_stdio()


def _png(w: int, h: int) -> bytes:
    ihdr = b"IHDR" + struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    chunk = struct.pack(">I", len(ihdr) - 4) + ihdr
    chunk += struct.pack(">I", zlib.crc32(ihdr) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk


def _write_png(path: Path, w=2048, h=2048):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_png(w, h))


def _write_glb(path: Path, side=2048):
    """四通道内嵌：baseColor / normal / metallicRoughness（后两者共用一张）。"""
    bufs, views, imgs = b"", [], []
    for _ in range(3):
        body = _png(side, side)
        views.append({"bufferView": None, "byteOffset": len(bufs), "byteLength": len(body)})
        bufs += body
        imgs.append({"bufferView": len(views) - 1, "mimeType": "image/png"})
    doc = {
        "asset": {"version": "2.0"},
        "bufferViews": [{"byteOffset": v["byteOffset"], "byteLength": v["byteLength"]} for v in views],
        "images": imgs,
        "textures": [{"source": 0}, {"source": 1}, {"source": 2}],
        "materials": [{
            "pbrMetallicRoughness": {"baseColorTexture": {"index": 0},
                                     "metallicRoughnessTexture": {"index": 2}},
            "normalTexture": {"index": 1},
        }],
    }
    js = json.dumps(doc).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    bufs += b"\x00" * ((4 - len(bufs) % 4) % 4)
    total = 12 + 8 + len(js) + 8 + len(bufs)
    out = b"glTF" + struct.pack("<II", 2, total)
    out += struct.pack("<I4s", len(js), b"JSON") + js
    out += struct.pack("<I4s", len(bufs), b"BIN\x00") + bufs
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out)


def _outfit(root: Path, asset: str, outfit: str) -> Path:
    d = root / asset / outfit
    d.mkdir(parents=True, exist_ok=True)
    return d


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    tmp = Path(tempfile.mkdtemp(prefix="texaudit_"))
    root = tmp / "rigcheck-assets"

    # 1) 原生：贴图躺在 智能网格/ 里，只有 mtl 能证明通道
    o = _outfit(root, "角色A", "刀服")
    for chan in ("basecolor", "normal", "roughness", "metallic"):
        _write_png(o / "生成源（tripo3d-p2）" / "智能网格" / f"A-刀服-v4_{chan}.jpg", 2048)
    (o / "生成源（tripo3d-p2）" / "智能网格" / "A-刀服-v4.mtl").write_text(
        "newmtl m\nmap_Kd A-刀服-v4_basecolor.jpg\nmap_Kn A-刀服-v4_normal.jpg\n"
        "map_Pr A-刀服-v4_roughness.jpg\nmap_Pm A-刀服-v4_metallic.jpg\n", encoding="utf-8")
    for v in (1, 2, 3, 4):
        (o / "生成源（tripo3d-p2）" / "智能网格" / f"A-刀服-v{v}.obj").write_text("o x\n", encoding="utf-8")
    res = T.audit_root(root)
    row = res["assets"][0]["outfits"][0]
    p = row["packs"][0]
    check(row["status"] == "OK", "原生贴图判 OK，不是 NO_TEXTURE")
    check(p["form"] == "native" and p["complete"], "form=native 且四通道齐")
    check(p["size_px"] == [2048], "分辨率从文件头读出 2048")

    # 2) 空服装
    _outfit(root, "角色B", "私服1").joinpath("生成源（tripo3d-p2）").mkdir(parents=True, exist_ok=True)
    res = T.audit_root(root, only={"角色B"})
    check(res["assets"][0]["outfits"][0]["red"][0]["code"] == "NO_TEXTURE", "空目录判 NO_TEXTURE")

    # 3) 标注撒谎：8Kpbr 里是 4096
    o = _outfit(root, "角色C", "制服")
    for chan in ("basecolor", "normal", "roughness", "metallic"):
        _write_png(o / "生成源（tripo3d-p2）" / "贴图生成（8Kpbr）" / f"C-校服-v8_{chan}.jpg", 4096)
    (o / "生成源（tripo3d-p2）" / "智能网格").mkdir(parents=True, exist_ok=True)
    (o / "生成源（tripo3d-p2）" / "智能网格" / "C-校服-v8.obj").write_text("o x\n", encoding="utf-8")
    res = T.audit_root(root, only={"角色C"})
    flags = res["assets"][0]["outfits"][0]["packs"][0]["flags"]
    check("LABEL_MISMATCH" in flags, "8K 标注 + 4096 实际 → LABEL_MISMATCH")

    # 4) 版本错配：v2 贴图 / v1,v3,v4 网格
    o = _outfit(root, "角色D", "和服")
    for v in (1, 3, 4):
        (o / "生成源（tripo3d-p2）" / "智能网格").mkdir(parents=True, exist_ok=True)
        (o / "生成源（tripo3d-p2）" / "智能网格" / f"D-和服-v{v}.obj").write_text("o x\n", encoding="utf-8")
    for chan in ("basecolor", "normal", "roughness", "metallic"):
        _write_png(o / "生成源（tripo3d-p2）" / "贴图" / f"D-和服-v2_{chan}.jpg", 8192)
    res = T.audit_root(root, only={"角色D"})
    row = res["assets"][0]["outfits"][0]
    check(any(r["code"] == "VERSION_MISMATCH" for r in row["red"]), "v2 贴图配 v1/v3/v4 网格 → VERSION_MISMATCH")

    # 4b) 同名件不带版本：不该判错配（茉子制服 校服4-v1 vs 校服4.obj）
    o = _outfit(root, "角色E", "制服")
    mesh = o / "生成源（tripo3d-p2）" / "智能网格"
    mesh.mkdir(parents=True, exist_ok=True)
    (mesh / "E-校服4.obj").write_text("o x\n", encoding="utf-8")
    (mesh / "E-全身-v9.obj").write_text("o x\n", encoding="utf-8")
    for chan in ("basecolor", "normal", "roughness", "metallic"):
        _write_png(o / "生成源（tripo3d-p2）" / "贴图生成（2Kpbr）" / f"E-校服4-v1_{chan}.jpg", 2048)
    res = T.audit_root(root, only={"角色E"})
    check(res["assets"][0]["outfits"][0]["status"] != "RED", "件名对得上、网格无版本号时不误判错配")

    # 5) GLB 内嵌四通道 → 完整 + EMBEDDED_ONLY
    o = _outfit(root, "角色F", "制服")
    g = o / "生成源（tripo3d-p2）" / "智能网格" / "全身" / "v2"
    _write_glb(g / "F-制服-v2-2k.glb", 2048)
    res = T.audit_root(root, only={"角色F"})
    row = res["assets"][0]["outfits"][0]
    check(row["status"] == "YELLOW", "GLB 内嵌四通道不判红")
    check(any(y["code"] == "EMBEDDED_ONLY" for y in row["yellow"]), "登记 EMBEDDED_ONLY")
    check(all(p["complete"] for p in row["packs"] if p["form"] == "glb_embedded"), "GLB 四通道解析成功")

    # 5b) GLB 只有基色 → INCOMPLETE（小春制服 v2 的真实形态）
    o = _outfit(root, "角色G", "制服")
    g = o / "生成源（tripo3d-p2）" / "智能网格" / "v2"
    base = _png(1024, 1024)
    doc = {"asset": {"version": "2.0"}, "bufferViews": [{"byteOffset": 0, "byteLength": len(base)}],
           "images": [{"bufferView": 0, "mimeType": "image/png"}], "textures": [{"source": 0}],
           "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0},
                                                   "metallicFactor": 0.0, "roughnessFactor": 0.9}}]}
    js = json.dumps(doc).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    total = 12 + 8 + len(js) + 8 + len(base)
    g.mkdir(parents=True, exist_ok=True)
    (g / "G-制服-v2-2k.glb").write_bytes(b"glTF" + struct.pack("<II", 2, total)
                                        + struct.pack("<I4s", len(js), b"JSON") + js
                                        + struct.pack("<I4s", len(base), b"BIN\x00") + base)
    res = T.audit_root(root, only={"角色G"})
    check(res["assets"][0]["outfits"][0]["red"][0]["code"] == "INCOMPLETE", "只有基色的 GLB → INCOMPLETE")

    # 6) 跨服装别名：名字说你是「居家服」（=寝衣装），内容才是判据（2026-12-14 芳乃私服）
    def _box_obj(path, half_x, half_z, n=4):
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = ["o x"]
        for i in range(n):
            sx = -half_x if i % 2 == 0 else half_x
            sz = -half_z if i < 2 else half_z
            lines.append(f"v {sx:.4f} 0.0 {sz:.4f}")
        lines.append("f 1 2 3")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 6a) 名字撒谎、内容是自己：名字「居家服」但网格与私服一致 → NAME_MISMATCH
    o = _outfit(root, "角色H", "寝衣装")
    _box_obj(o / "生成源（tripo3d-p2）" / "智能网格" / "H-寝衣装-v4.obj", 0.164, 0.395)
    o2 = _outfit(root, "角色H", "私服")
    _box_obj(o2 / "生成源（tripo3d-p2）" / "智能网格" / "H-私服-v4.obj", 0.150, 0.372)
    _box_obj(o2 / "生成源（tripo3d-p2）" / "贴图生成（4Kpbr）" / "H-居家服-v4-4k.obj", 0.150, 0.372)
    for chan in ("basecolor", "normal", "roughness", "metallic"):
        _write_png(o2 / "生成源（tripo3d-p2）" / "贴图生成（4Kpbr）" / f"H-居家服-v4_{chan}.jpg", 4096)
    res = T.audit_root(root, only={"角色H"})
    row = next(r for r in res["assets"][0]["outfits"] if r["outfit"] == "私服")
    p4k = next(p for p in row["packs"] if p["form"] == "pack" and "4Kpbr" in p["dir"])
    check(p4k["identity"] == "content_matches_self", "网格与自身一致 → content_matches_self")
    check(any(y["code"] == "NAME_MISMATCH" for y in row["yellow"]), "名字撒谎不判错放，改判 NAME_MISMATCH")

    # 6b) 内容真是对家：网格与寝衣装一致 → CROSS_OUTFIT
    _box_obj(o2 / "生成源（tripo3d-p2）" / "贴图生成（4Kpbr）" / "H-居家服-v4-4k.obj", 0.164, 0.395)
    res = T.audit_root(root, only={"角色H"})
    row = next(r for r in res["assets"][0]["outfits"] if r["outfit"] == "私服")
    check(any(y["code"] == "CROSS_OUTFIT" for y in row["yellow"]), "网格与对家一致 → CROSS_OUTFIT")

    # 6c) 两边都不像 → IDENTITY_UNKNOWN（证据不足不硬判）
    _box_obj(o2 / "生成源（tripo3d-p2）" / "贴图生成（4Kpbr）" / "H-居家服-v4-4k.obj", 0.200, 0.450)
    res = T.audit_root(root, only={"角色H"})
    row = next(r for r in res["assets"][0]["outfits"] if r["outfit"] == "私服")
    p4k = next(p for p in row["packs"] if p["form"] == "pack" and "4Kpbr" in p["dir"])
    check(p4k["identity"] == "unverified", "两边都不像 → unverified")
    check(any(y["code"] == "IDENTITY_UNKNOWN" for y in row["yellow"]), "证据不足报 IDENTITY_UNKNOWN")

    # 7) .fbm 副本不重复计
    o = _outfit(root, "角色I", "制服")
    for chan in ("basecolor", "normal", "roughness", "metallic"):
        _write_png(o / "生成源（tripo3d-p2）" / "贴图生成（2Kpbr）" / f"I-校服-v1_{chan}.jpg", 2048)
        _write_png(o / "生成源（tripo3d-p2）" / "贴图生成（2Kpbr）" / "tripo_convert_x.fbm" / f"I-校服-v1_{chan}.jpg", 2048)
    res = T.audit_root(root, only={"角色I"})
    check(len(res["assets"][0]["outfits"][0]["packs"]) == 1, ".fbm 副本只算一包")

    # 6d) 两边都落在容差内 → IDENTITY_AMBIGUOUS（bbox 不是指纹，不二选一）
    # 单独一套 角色M，避免前面 6a–6c 改写同一文件造成的顺序耦合
    mo = _outfit(root, "角色M", "寝衣装")
    mo2 = _outfit(root, "角色M", "私服")
    _box_obj(mo / "生成源（tripo3d-p2）" / "智能网格" / "M-寝衣装-v4.obj", 0.1515, 0.3735)
    _box_obj(mo2 / "生成源（tripo3d-p2）" / "智能网格" / "M-私服-v4.obj", 0.150, 0.372)
    _box_obj(mo2 / "生成源（tripo3d-p2）" / "贴图生成（4Kpbr）" / "M-居家服-v4-4k.obj", 0.150, 0.372)
    for chan in ("basecolor", "normal", "roughness", "metallic"):
        _write_png(mo2 / "生成源（tripo3d-p2）" / "贴图生成（4Kpbr）" / f"M-居家服-v4_{chan}.jpg", 4096)
    res = T.audit_root(root, only={"角色M"})
    row = next(r for r in res["assets"][0]["outfits"] if r["outfit"] == "私服")
    p4k = next(p for p in row["packs"] if p["form"] == "pack" and "4Kpbr" in p["dir"])
    check(p4k["identity"] == "ambiguous", "两边都在 2mm 内 → ambiguous")
    check(any(y["code"] == "IDENTITY_AMBIGUOUS" for y in row["yellow"]), "报 IDENTITY_AMBIGUOUS，要求逐顶点比")

    # 6e) 贴图自带件有 UV、其余网格没有 → MESH_NO_UV，不判版本错配（百可花真实形态）
    o = _outfit(root, "角色L", "和服")
    gen = o / "生成源（tripo3d-p2）"
    _box_obj(gen / "智能网格" / "L-和服-v1.obj", 0.299, 0.358, n=8)      # 无 vt 行
    _box_obj(gen / "智能网格" / "L-和服-v3.obj", 0.282, 0.375, n=8)
    uvlines = "o x\n" + "".join(f"v 0.0 0.0 0.0\nvt {i/10:.2f} {i/10:.2f}\n" for i in range(8)) + "f 1 2 3\n"
    uv_obj = gen / "贴图" / "L-和服-v2.obj"
    uv_obj.parent.mkdir(parents=True, exist_ok=True)
    uv_obj.write_text(uvlines, encoding="utf-8")
    for chan in ("basecolor", "normal", "roughness", "metallic"):
        _write_png(gen / "贴图生成（8Kpbr）" / f"L-和服-v2_{chan}.jpg", 8192)
    res = T.audit_root(root, only={"角色L"})
    row = res["assets"][0]["outfits"][0]
    check(row["status"] == "YELLOW", "无 UV 不判红（不是版本错配）")
    check(any(y["code"] == "MESH_NO_UV" for y in row["yellow"]), "报 MESH_NO_UV")
    check(not any(r["code"] == "VERSION_MISMATCH" for r in row["red"]), "不再判 VERSION_MISMATCH")

    # 7b) verify-pair：逐顶点判同一件（身份争议的复核入口）
    same_a = root / "角色K" / "a.obj"
    same_b = root / "角色K" / "b.obj"
    other = root / "角色K" / "c.obj"
    _box_obj(same_a, 0.150, 0.372)
    _box_obj(same_b, 0.150, 0.372)
    _box_obj(other, 0.200, 0.450)
    check(T._verify_pair(same_a, same_b) == 0, "verify-pair：同件 rc=0")
    check(T._verify_pair(same_a, other) == 1, "verify-pair：异件 rc=1")

    # 7c) WebP 头解析：无损/扩展/有损三种块 + 截断不崩
    def _webp_vp8x(w, h):
        return (b"RIFF" + (18).to_bytes(4, "little") + b"WEBP" + b"VP8X"
                + (10).to_bytes(4, "little") + b"\x00" * 4
                + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little"))

    def _webp_vp8l(w, h):
        bits = (w - 1) | ((h - 1) << 14)
        return (b"RIFF" + (14).to_bytes(4, "little") + b"WEBP" + b"VP8L"
                + (5).to_bytes(4, "little") + b"\x2f" + bits.to_bytes(4, "little"))

    def _webp_vp8(w, h):
        payload = b"\x00\x00\x00\x9d\x01\x2a" + (w & 0x3FFF).to_bytes(2, "little") + (h & 0x3FFF).to_bytes(2, "little")
        return b"RIFF" + (4 + len(payload)).to_bytes(4, "little") + b"WEBP" + b"VP8 " + len(payload).to_bytes(4, "little") + payload

    for label, blob, want in (
        ("VP8X 4096x2048", _webp_vp8x(4096, 2048), (4096, 2048)),
        ("VP8L 2048x1024", _webp_vp8l(2048, 1024), (2048, 1024)),
        ("VP8 1024x512", _webp_vp8(1024, 512), (1024, 512)),
        ("截断 WebP", _webp_vp8l(2048, 1024)[:22], None),
    ):
        wp = tmp / f"{label}.webp"
        wp.write_bytes(blob)
        got = T.image_size(wp)
        check(got == want, f"WebP 头解析 {label} -> {got}")

    # 8) 退出码：有红项 → 1
    rc = T.main(["--root", str(root), "--quiet"])
    check(rc == 1, "有红项时 rc=1")
    rc2 = T.main(["--root", str(root), "--only", "角色A", "--quiet"])
    check(rc2 == 0, "全绿时 rc=0")

    if bad:
        print(f"\nFAIL：{len(bad)} 条不成立")
        return 1
    print("\nPASS：原生/GLB 内嵌/标注撒谎/版本错配/别名/身份三判/副本 都能判")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
