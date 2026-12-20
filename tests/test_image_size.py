# AI生成
"""test_image_size — glb_uv_peek.image_size 的贴图头解析回归测试（2026-12-01 建）

**背景**：docs/139 的「全资产 texel 普查」表后来被发现建立在错尺子上——`glb_uv_peek` 解 JPEG SOF 段时
在 `i+7` 连读两个 u16 当 (h, w)，而 SOF 布局是 `FF Cx | 段长(2) | precision(1) | 高(2) | 宽(2) | 分量数(1) | 分量表…`。
于是第一个数拿到的是**宽**、第二个数拿到「分量数<<8 | 首分量 id」= 三分量 RGB 的 **0x0301 = 769**，
真高整个丢掉。后果（15 份存量 UV 读数实测）：
- `tex_desc` 12/15 报成「769x真宽」（只有 PNG 件对）；
- viewer「2 的幂」列取首数判 769 → 系统性假警（小春三张其实全 4096² POT）；
- 密度公式 `sqrt(uva*tw*th/p3a)` 吃这个尺寸 → 方图低估 sqrt(769/真宽)（4096² 即 ×0.433）、小图方向不定；
- `total_texels` 同错（小春报 9.4M，真值 3×4096² = 50.3M）。

本测试把「尺寸解析」钉成断言，而不是靠肉眼扫一次报告：
非方图断 w≠h 两侧、RGB 断不出 769、单调图（ncomp=1）断另一组魔数不出现。

用法：
    python _rigcheck\\test_image_size.py        # 退出码 0 = 全过
"""
from __future__ import annotations
import os
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio      # noqa: E402
ensure_utf8_stdio()
from tools.glb.glb_uv_peek import image_size               # noqa: E402
from pmx.pmx_peek import _img_size as pmx_image_size  # noqa: E402
from run import _img_size as texstamp_image_size  # noqa: E402
from tex.tex_audit import image_size as audit_image_size  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def png(w: int, h: int) -> bytes:
    """最小合法 PNG：签名 + IHDR（宽@16、高@20）。"""
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
            + struct.pack(">II5B", w, h, 8, 6, 0, 0, 0) + b"\x00" * 4)


def jpeg(w: int, h: int, ncomp: int = 3, sof: int = 0xC0,
         pre: tuple = ((0xE0, 16), (0xDB, 67), (0xC4, 31))) -> bytes:
    """最小 JPEG 头：SOI + 若干带长度段 + SOF<sof>（precision/高/宽/分量数/分量表）。

    pre 里的段只为制造「SOF 不在 i=2」的真实场景——旧实现一旦跳过段就算错偏移，
    所以覆盖列表故意用 Tripo 实际会写的 APP0/DQT/DHT。
    """
    b = bytearray(b"\xff\xd8\xff")
    for m, ln in pre:
        b += bytes([m, ln >> 8, ln & 0xFF]) + b"\x00" * (ln - 2) + b"\xff"
    b += bytes([sof, 0x00, 0x11, 0x08]) + struct.pack(">HH", h, w) + bytes([ncomp])
    for i in range(ncomp):
        b += bytes([i + 1, 0x22 if i == 0 else 0x11, 0x00])
    return bytes(b)


CASES = [
    # (名称, 字节, 期望 (w,h))
    ("PNG 2048x2048", png(2048, 2048), (2048, 2048)),
    ("PNG 非方 1024x2048（w/h 别写反）", png(1024, 2048), (1024, 2048)),
    ("JPEG RGB 4096x4096（旧版报 769x4096）", jpeg(4096, 4096), (4096, 4096)),
    ("JPEG RGB 非方 768x1024", jpeg(768, 1024), (768, 1024)),
    ("JPEG 渐进 SOF2 2048x2048", jpeg(2048, 2048, sof=0xC2), (2048, 2048)),
    ("JPEG 逐行 SOF1 512x256", jpeg(512, 256, sof=0xC1), (512, 256)),
    ("JPEG 单色 ncomp=1（旧版魔数=0x0101=257）", jpeg(1024, 1024, ncomp=1), (1024, 1024)),
    ("JPEG 无前置段（SOF 紧跟 SOI）", jpeg(256, 256, pre=()), (256, 256)),
    ("WEBP/未知容器 → (0,0) 不猜", b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 40, (0, 0)),
    ("截断流 → (0,0) 不崩", jpeg(4096, 4096)[:20], (0, 0)),
    ("空字节 → (0,0)", b"", (0, 0)),
]

MAGIC_GUARD = (769, 257)   # (ncomp<<8|comp0id) 对 3 分量 / 1 分量的魔数值，任何一侧出现都算回归

def png_prefix_regression() -> int:
    good = png(96, 64)
    cases = {
        "PNG 24 字节尺寸前缀": (good[:24], (96, 64)),
        "PNG 8 字节截断": (good[:8], None),
        "PNG 23 字节截断": (good[:23], None),
        "PNG 非 IHDR 首块": (good[:12] + b"IDAT" + good[16:], None),
        "PNG IHDR 长度错误": (good[:8] + b"\0\0\0\x08" + good[12:], None),
        "PNG 零高": (png(96, 0), None),
        "PNG 宽度带高位": (png(2**31, 64), None),
        "PNG 最大合法宽度": (png(2**31 - 1, 64), (2**31 - 1, 64)),
    }
    fail = 0
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "header.png"
        for name, (blob, want) in cases.items():
            path.write_bytes(blob)
            for reader, source in ((image_size, blob), (texstamp_image_size, path),
                                   (pmx_image_size, path), (audit_image_size, path)):
                expected = (0, 0) if reader is image_size and want is None else want
                try:
                    got = reader(source)
                except struct.error as exc:
                    got = repr(exc)
                if got != expected:
                    print(f"  FAIL {name} [{reader.__module__}]: {got!r} != {expected!r}")
                    fail += 1
    return fail


def main() -> int:
    fail = png_prefix_regression()
    for name, blob, want in CASES:
        got = image_size(blob)
        ok = got == want
        if ok and (got[0] in MAGIC_GUARD or got[1] in MAGIC_GUARD):
            ok, got = False, got          # 数值撞上魔数也判失败（防「碰巧对」）
        print(f"  {'PASS' if ok else 'FAIL'}  {name:44s} -> {got[0]}x{got[1]}  期望 {want[0]}x{want[1]}")
        fail += 0 if ok else 1

    # 真件回归：交付 GLB 不在 git 里，缺文件就跳过（不算失败），在盘就必须解对
    root = Path(__file__).resolve().parent.parent
    glb = root / "千恋万花-鞍马小春" / "绑定成品" / "koharu_textured_pbr.glb"
    if glb.exists():
        import json as _json
        data = glb.read_bytes()
        js_len = struct.unpack_from("<I", data, 12)[0]
        js = _json.loads(data[20:20 + js_len])
        bin_off = 20 + js_len + 8          # JSON chunk 之后是 BIN chunk 头
        sizes = []
        for im in js.get("images", []):
            if "bufferView" not in im:
                continue
            bv = js["bufferViews"][im["bufferView"]]
            off = bin_off + bv.get("byteOffset", 0)
            sizes.append(image_size(data[off:off + bv["byteLength"]]))
        want = [(4096, 4096)] * len(sizes)
        ok = bool(sizes) and sizes == want
        print(f"  {'PASS' if ok else 'FAIL'}  真件 {glb.name} images -> {sizes}  期望 {want}")
        fail += 0 if ok else 1
    else:
        print(f"  SKIP  真件回归（{os.path.basename(glb)} 不在盘，GLB 不进库属正常）")

    print("test_image_size:", "ALL PASS" if not fail else f"{fail} FAIL")
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
