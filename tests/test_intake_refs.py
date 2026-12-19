# AI生成
"""test_intake_refs — genintake._fix_refs 的改名同步回归测试（2026-12-02）

**背景**：genintake 入库时给成员文件加 `-vN` 前缀，随后要同步 OBJ 的 `mtllib` 与 MTL 的贴图引用。
旧实现只认 `^(mtllib|map_*)\\s+(\\S+)`，即「关键字后第一个 token 就是文件名」。Tripo 的 normal 恰恰不这么写：

    map_Bump -bm 1.000000 xxx_normal.jpg     ← 第一个 token 是 -bm
    bump     -bm 1.000000 xxx_normal.jpg     ← 同上，且关键字不在 map_* 白名单里
    norm     xxx_normal.jpg                  ← 关键字不是 map_*

于是文件名不改、引用指向旧名 → **normal 静默丢失**（Blender 导入器认 `bump`/`map_Bump`）。
2026-12-02 六包（芳乃校服 / 战舰独角兽 / 碧蓝幸福乐章3 / 芦花 / 茉子校服 / 丛雨和服）100% 复现，
共 11 处死引用手工补齐；莲水手服包因 normal 只挂在 `map_Bump` 上，属于「必然踩」。

**本测试钉住四件事**：
1. 带 `-bm <值>` 选项的贴图行要改到真正的文件名 token 上，选项本身不动；
2. `norm` / `bump`（非 map_* 关键字）也在同步范围内；
3. `newmtl` / `usemtl` 的材质槽名不许被当成文件名误改（它们与贴图同名时最容易误伤）；
4. 行首缩进、CRLF、未命中映射的行原样保留。

用法：
    python _rigcheck\\test_intake_refs.py      # 退出码 0 = 全过
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio      # noqa: E402
ensure_utf8_stdio()
from tools.asset.genintake import _fix_refs        # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

MAP = {
    "莲-水手服三角面_副本_basecolor.jpg": "lian-ss-v1_basecolor.jpg",
    "莲-水手服三角面_副本_normal.jpg": "lian-ss-v1_normal.jpg",
    "莲-水手服三角面_副本_roughness.jpg": "lian-ss-v1_roughness.jpg",
    "莲-水手服三角面_副本_metallic.jpg": "lian-ss-v1_metallic.jpg",
    "tripo_convert_16802e21.mtl": "lian-ss-v1.mtl",
}

MTL = """\
# File produced by Beijing VAST-AIGC Content

newmtl tripo_52f7349e_8143_4397_865e_d36175f3605d
Kd 0.80000001 0.80000001 0.80000001
illum 1
map_Kd 莲-水手服三角面_副本_basecolor.jpg
map_Kn 莲-水手服三角面_副本_normal.jpg
norm 莲-水手服三角面_副本_normal.jpg
map_Bump -bm 1.000000 莲-水手服三角面_副本_normal.jpg
bump -bm 1.000000 莲-水手服三角面_副本_normal.jpg
map_Pr 莲-水手服三角面_副本_roughness.jpg
map_Pm 莲-水手服三角面_副本_metallic.jpg
usemtl tripo_52f7349e_8143_4397_865e_d36175f3605d
"""

OBJ = """\
mtllib tripo_convert_16802e21.mtl
o root
v 0.1 0.2 0.3
f 1/1
"""

OLD = "莲-水手服三角面_副本"


def check(name, got, want):
    if got != want:
        print(f"FAIL {name}\n  期望: {want!r}\n  实得: {got!r}")
        return 1
    print(f"ok   {name}")
    return 0


def main() -> int:
    bad = 0
    fixed = _fix_refs(MTL, MAP)

    # 1) 所有贴图行都落到新名，且旧名在结果里彻底消失
    bad += check("MTL 无旧名残留", OLD in fixed, False)
    for key in ("map_Kd", "map_Kn", "norm", "map_Pr", "map_Pm"):
        line = next(ln for ln in fixed.splitlines() if ln.startswith(key))
        bad += check(f"{key} 指向新名", line.split()[-1].startswith("lian-ss-v1_"), True)

    # 2) 带 -bm 的两行：选项值不动、文件名换掉
    for key in ("map_Bump", "bump"):
        line = next(ln for ln in fixed.splitlines() if ln.startswith(key))
        toks = line.split()
        bad += check(f"{key} 保留 -bm 选项", toks[1:3], ["-bm", "1.000000"])
        bad += check(f"{key} 文件名已同步", toks[3], "lian-ss-v1_normal.jpg")

    # 3) 材质槽名误伤防线：newmtl/usemtl 原样
    bad += check("newmtl 未被误改",
                 "newmtl tripo_52f7349e_8143_4397_865e_d36175f3605d" in fixed, True)
    bad += check("usemtl 未被误改",
                 "usemtl tripo_52f7349e_8143_4397_865e_d36175f3605d" in fixed, True)
    bad += check("非贴图行原样", "Kd 0.80000001 0.80000001 0.80000001" in fixed, True)

    # 4) OBJ 的 mtllib 同步 + 未命中行不动
    fixed_obj = _fix_refs(OBJ, MAP)
    bad += check("mtllib 已同步", fixed_obj.splitlines()[0], "mtllib lian-ss-v1.mtl")
    bad += check("v/f 行原样", fixed_obj.splitlines()[2:], OBJ.splitlines()[2:])

    # 5) CRLF 与缩进保持
    crlf = _fix_refs("  map_Kd 莲-水手服三角面_副本_basecolor.jpg\r\n", MAP)
    bad += check("CRLF+缩进保持", crlf, "  map_Kd lian-ss-v1_basecolor.jpg\r\n")

    print(f"\ntest_intake_refs：{'全过' if not bad else str(bad) + ' 项失败'}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
