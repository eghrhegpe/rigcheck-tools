# AI生成
"""test_pmx_peek — pmx_peek 的贴图/UV 统计回归测试（2026-12-02，--tex）

钉住四件事：
1. 同一 3D 壳、UV 缝两侧顶点复制 → 2 个 UV 岛 / 1 个焊后壳；
2. 同壳同 UV 连续 → 1 岛，single_island_shell_pct=100；
3. PNG/TGA 头尺寸识别（不依赖 Pillow）；
4. `_analyze_textures` 的材质-贴图共享计数与 UV 岛归并。

合成用例不依赖真树资产，跑法：
    python _rigcheck\\test_pmx_peek.py       # 退出码 0 = 全过
"""
from __future__ import annotations

import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio      # noqa: E402
ensure_utf8_stdio()
from pmx import pmx_peek                          # noqa: E402  分层后真源在 pmx/


def _write_png(path: Path, w: int, h: int) -> None:
    head = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h)
    path.write_bytes(head + b"\x00" * 16)


def _write_tga(path: Path, w: int, h: int) -> None:
    # 18 字节 TGA 头：图像类型 2（未压缩真彩），宽高在小端 12/14 字节
    head = bytearray(18)
    head[2] = 2
    head[12:14] = struct.pack("<H", w)
    head[14:16] = struct.pack("<H", h)
    head[16] = 24
    path.write_bytes(bytes(head))


def main() -> int:
    fails = []
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)

        # ① 一壳两岛：两三角共享位置边，但共享边顶点复制 + UV 不连续
        verts = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)]
        uvs = [(0, 0), (1, 0), (0, 1), (0.5, 0.5), (0.6, 0.6), (0.7, 0.7)]
        faces = [0, 1, 2, 3, 4, 5]
        st = pmx_peek._uv_shell_stats(verts, uvs, faces)
        if (st["islands"], st["shells"]) != (2, 1):
            fails.append(f"① 应为 2 岛/1 壳，实得 {st['islands']}/{st['shells']}")
        if st["single_island_shell_pct"] != 0.0:
            fails.append(f"① 单岛壳应为 0%，实得 {st['single_island_shell_pct']}")

        # ② 一壳一岛：同 UV 连续
        verts2 = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)]
        uvs2 = [(0, 0), (1, 0), (0, 1), (1, 1)]
        st2 = pmx_peek._uv_shell_stats(verts2, uvs2, [0, 1, 2, 1, 3, 2])
        if (st2["islands"], st2["shells"], st2["single_island_shell_pct"]) != (1, 1, 100.0):
            fails.append(f"② 应为 1 岛/1 壳/100%，实得 {st2}")

        # ③ 图片头尺寸
        png = base / "a.png"
        _write_png(png, 64, 32)
        tga = base / "b.tga"
        _write_tga(tga, 1750, 1750)
        if pmx_peek._img_size(png) != (64, 32):
            fails.append(f"③ PNG 尺寸错：{pmx_peek._img_size(png)}")
        if pmx_peek._img_size(tga) != (1750, 1750):
            fails.append(f"③ TGA 尺寸错：{pmx_peek._img_size(tga)}")

        # ④ 材质-贴图统计：两个材质共享同一张 TGA
        texdir = base / "tex"
        texdir.mkdir()
        _write_tga(texdir / "a.tga", 32, 16)
        ts = pmx_peek._analyze_textures(
            base / "x.pmx", verts2, uvs2, [0, 1, 2, 1, 3, 2],
            ["tex/a.tga"], [1, 1], [0, 0],
        )
        if ts["textures_used_unique"] != 1 or ts["textures_shared"] != 1:
            fails.append(f"④ 共享贴图计数错：{ts['textures_used_unique']}/{ts['textures_shared']}")
        if ts["texture_material_bins"]["2-4"] != 1:
            fails.append(f"④ 材质数分箱错：{ts['texture_material_bins']}")
        if ts["textures"][0]["w"] != 32 or ts["textures"][0]["h"] != 16:
            fails.append(f"④ 贴图尺寸错：{ts['textures'][0]}")
        if ts["islands_per_shell"] != 1.0:
            fails.append(f"④ 岛/壳应为 1.0，实得 {ts['islands_per_shell']}")

    if fails:
        print("FAIL")
        for f in fails:
            print("  -", f)
        return 1
    print("PASS test_pmx_peek 4/4")
    return 0


if __name__ == "__main__":
    sys.exit(main())
