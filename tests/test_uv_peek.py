# AI生成
"""test_uv_peek — uv_peek 的「岛数双口径 + 未焊误报」回归测试（2026-12-02，UV_TOOL_REV 4）

**背景**：rev2 的 `island_inflated` 用 `weld_shells < islands//2 and (dup>=20% or
islands/shells>=10)` 判「未焊件」。壳/岛比不是焊接判据——已焊件一壳多岛是 UV 缝的正常
形态。茉子 v1su 焊后实测 278 岛/26 壳（10.7×）、dup_vert=0.0%，旧逻辑却输出
「未焊件：岛数含焊接碎片…重合顶点 0.0%」的自相矛盾判词；v3 焊后 432 岛/42 壳同理。

**本测试钉住四件事**：
1. 已焊、单壳、每面独立 UV 的网格（300 岛）**不得**被判「未焊件」；
2. 真·同坐标重复顶点且 UV 连续的网格：原始 2 岛 / 焊后 1 岛，dup=25% → 判「未焊件岛数虚高」；
3. 判闸门用焊后口径（`uv_islands_welded`），JSON 同时带原始 `uv_islands`；
4. Blender 重导出 MTL 的 `map_Ns`/`map_refl` 必须计入 textures_found（旧清单漏认 → 4 件套报 2）。

合成用例不依赖真树资产，跑法：
    python _rigcheck\\test_uv_peek.py       # 退出码 0 = 全过
"""
from __future__ import annotations
import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio      # noqa: E402
ensure_utf8_stdio()
import uv_peek                                    # noqa: E402


def write_obj(base: Path, name: str, verts, uvs, faces, mtl: dict | None = None):
    """最小 OBJ 写手；faces = [[(v_idx, vt_idx), ...], ...]，索引 1-based。"""
    lines = []
    if mtl:
        lines.append("mtllib test.mtl")
        (base / "test.mtl").write_text("\n".join(mtl["lines"]) + "\n", encoding="utf-8")
        for fn in mtl.get("files", []):
            (base / fn).write_text("x", encoding="utf-8")
    lines += [f"v {x} {y} {z}" for x, y, z in verts]
    lines += [f"vt {u} {v}" for u, v in uvs]
    lines += [f"f {' '.join(f'{vi}/{ti}' for vi, ti in f)}" for f in faces]
    p = base / name
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def run_peek(path: Path):
    jp = path.with_suffix(".json")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        uv_peek.main(str(path), json_out=str(jp))
    return json.loads(jp.read_text(encoding="utf-8")), buf.getvalue()


def strip_strip(n=300):
    """单壳 3D 条带 + 每面独立 UV 小方块 → n 个 UV 岛，0 重合顶点。

    3D 上相邻面共享顶点（一个连通壳）；UV 每面各占一格且不留缝 → 每面自成一岛。
    这正是「已焊件岛数 >200 但岛/壳比很大」的形态，旧逻辑会误报未焊。
    """
    verts, uvs, faces = [], [], []
    for i in range(n + 1):
        verts += [(i, 0, 0), (i, 1, 0)]
    for i in range(n):
        b, t = 2 * i + 1, 2 * i + 2          # 本格左下 / 左上
        bn, tn = b + 1, t + 1                # 下一格（与相邻面共享顶点）
        bv = len(uvs)
        u = float(i)
        uvs += [(u, 0), (u + 0.9, 0), (u + 0.9, 1), (u, 1)]
        faces.append([(b, bv + 1), (bn, bv + 2), (tn, bv + 3), (t, bv + 4)])
    return verts, uvs, faces


def dup_edge():
    """两块四边面共享一条 3D 边，但共享边顶点复制成两套；UV 跨面连续。"""
    verts = [(-1, 0, 0), (0, 0, 0), (0, 1, 0), (-1, 1, 0),
             (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
    uvs = [(0, 0), (1, 0), (1, 1), (0, 1), (2, 0), (2, 1)]
    faces = [[(1, 1), (2, 2), (3, 3), (4, 4)],
             [(5, 2), (6, 5), (7, 6), (8, 3)]]
    return verts, uvs, faces


def main():
    fails = []
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)

        # ① 已焊单壳 + 300 个 UV 岛：不得判「未焊件」，岛数保持 300
        p = write_obj(base, "welded_seams.obj", *strip_strip(300))
        d, out = run_peek(p)
        if d["uv_islands"] != 300 or d["uv_islands_welded"] != 300:
            fails.append(f"① 岛数应为 300/300，实得 {d['uv_islands']}/{d['uv_islands_welded']}")
        if d["dup_vert_pct"] != 0.0:
            fails.append(f"① dup_vert_pct 应为 0.0，实得 {d['dup_vert_pct']}")
        if d["weld_hint"] or "未焊件" in out:
            fails.append("① 已焊件被误判为未焊件（rev2 回归）")
        if ">200" not in out:
            fails.append("① 判词应保留 >200 岛闸门提示")
        if d["tool_rev"] != uv_peek.UV_TOOL_REV:
            fails.append(f"① tool_rev 应为 {uv_peek.UV_TOOL_REV}，实得 {d['tool_rev']}")

        # ② 真·重复顶点 + UV 连续：原始 2 岛 → 焊后 1 岛，dup 25%，判未焊虚高
        p = write_obj(base, "dup_edge.obj", *dup_edge())
        d, out = run_peek(p)
        if d["uv_islands"] != 2 or d["uv_islands_welded"] != 1:
            fails.append(f"② 岛数应为 原始2/焊后1，实得 {d['uv_islands']}/{d['uv_islands_welded']}")
        if d["dup_vert_pct"] != 25.0:
            fails.append(f"② dup_vert_pct 应为 25.0，实得 {d['dup_vert_pct']}")
        if not d["weld_hint"] or "未焊件" not in out:
            fails.append("② 真未焊件未被识别")
        if "焊后口径" not in out:
            fails.append("② 判词应说明按焊后口径判闸门")

        # ③ Blender 重导出键名：map_Kd + map_Ns + map_refl 都算贴图
        mtl = {"lines": ["newmtl m", "map_Kd basecolor.png", "map_Ns roughness.png",
                         "map_refl metallic.png"],
               "files": ["basecolor.png", "roughness.png", "metallic.png"]}
        p = write_obj(base, "mtl_keys.obj", *dup_edge(), mtl=mtl)
        d, _ = run_peek(p)
        if d["textures_found"] != 3 or d["tex_missing"]:
            fails.append(f"③ textures_found 应为 3 且无缺失，实得 {d['textures_found']} / {d['tex_missing']}")

    if fails:
        print("FAIL test_uv_peek:")
        for f in fails:
            print("  - " + f)
        return 1
    print("PASS test_uv_peek（3 组）")
    return 0


if __name__ == "__main__":
    sys.exit(main())