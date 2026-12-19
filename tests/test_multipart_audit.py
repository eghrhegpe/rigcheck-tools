# AI生成
"""test_multipart_audit — multipart_audit 的 L0 闸 + 逐件读数回归（2026-12-04 建）.

不用真资产：合成最小 GLB（两份部件、一份带 UV/32² 贴图、一份裸件），把「逐件 flags /
岛数 / draw call / L0 退出码」钉成断言。莲真件的 6,569 岛另有 docs/701 的实读数可对照，
这里只守住口径不漂。

用法: python _rigcheck\\test_multipart_audit.py    # 退出码 0 = 全过
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
ensure_utf8_stdio()
from multipart_audit import main as audit_main, probe_multipart, probe_obj  # noqa: E402


def png32(w=32, h=32) -> bytes:
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
            + struct.pack(">II5B", w, h, 8, 6, 0, 0, 0) + b"\x00" * 4)


def write_glb(path: Path, js: dict, binb: bytes = b"") -> None:
    jb = json.dumps(js, separators=(",", ":")).encode("utf-8")
    jb += b" " * ((-len(jb)) % 4)
    bb = binb + b"\x00" * ((-len(binb)) % 4)
    total = 12 + 8 + len(jb) + (8 + len(bb) if bb else 0)
    raw = struct.pack("<III", 0x46546C67, 2, total)
    raw += struct.pack("<II", len(jb), 0x4E4F534A) + jb
    if bb:
        raw += struct.pack("<II", len(bb), 0x004E4942) + bb
    path.write_bytes(raw)


def doc(with_uv: bool, with_tex: bool, bad_mat: bool = False, bad_idx: bool = False) -> tuple[dict, bytes]:
    """一份 2 部件 GLB：partA 单三角 + UV + 32² 贴图（可选），partB 裸三角。"""
    binb = bytearray()
    accessors, views = [], []

    def add_view(blob: bytes) -> int:
        off = len(binb)
        binb.extend(blob)
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(blob)})
        return len(views) - 1

    def add_acc(rows, typ: str, comp: int, target: int) -> int:
        flat = [v for row in rows for v in row]
        fmt = {5123: "H", 5126: "f"}[comp]
        bv = add_view(struct.pack("<" + fmt * len(flat), *flat))
        accessors.append({"bufferView": bv, "componentType": comp, "count": len(rows), "type": typ})
        return len(accessors) - 1

    pos = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    uv = [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)]
    idx = [(0,), (1,), (5 if bad_idx else 2,)]
    pa = add_acc(pos, "VEC3", 5126, 34962)
    ia = add_acc(idx, "SCALAR", 5123, 34963)
    pr_a = {"attributes": {"POSITION": pa}, "indices": ia, "material": 0}
    if with_uv:
        ua = add_acc(uv, "VEC2", 5126, 34962)
        pr_a["attributes"]["TEXCOORD_0"] = ua
    pb = add_acc([(2.0, 0.0, 0.0), (3.0, 0.0, 0.0), (2.0, 1.0, 0.0)], "VEC3", 5126, 34962)
    ib = add_acc([(0,), (1,), (2,)], "SCALAR", 5123, 34963)
    if with_tex:
        img = png32()
        iv = add_view(img)
        js = {
            "asset": {"version": "2.0"}, "scene": 0,
            "scenes": [{"nodes": [1, 2]}],
            "nodes": [{"name": "ROOT", "children": [1, 2]},
                      {"name": "tripo_part_A", "mesh": 0}, {"name": "tripo_part_B", "mesh": 1}],
            "meshes": [{"name": "m0", "primitives": [pr_a]},
                       {"name": "m1", "primitives": [{"attributes": {"POSITION": pb}, "indices": ib}]}],
            "materials": [{"name": "matA", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
            "textures": [{"source": 0}], "images": [{"bufferView": iv, "mimeType": "image/png"}],
            "accessors": accessors, "bufferViews": views,
            "buffers": [{"byteLength": len(binb)}],
        }
    else:
        js = {
            "asset": {"version": "2.0"}, "scene": 0,
            "scenes": [{"nodes": [1, 2]}],
            "nodes": [{"name": "ROOT", "children": [1, 2]},
                      {"name": "tripo_part_A", "mesh": 0}, {"name": "tripo_part_B", "mesh": 1}],
            "meshes": [{"name": "m0", "primitives": [pr_a]},
                       {"name": "m1", "primitives": [{"attributes": {"POSITION": pb}, "indices": ib}]}],
            "materials": [{"name": "matA"}], "accessors": accessors, "bufferViews": views,
            "buffers": [{"byteLength": len(binb)}],
        }
    if bad_mat:
        js["meshes"][0]["primitives"][0]["material"] = 99
    return js, bytes(binb)


def main() -> int:
    fail = 0
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        good = d / "good.glb"
        write_glb(good, *doc(with_uv=True, with_tex=True))
        r = probe_multipart(str(good))
        s = r["summary"]
        cases = [
            ("L0 合法", r["l0"]["ok"], True),
            ("两部件", s.get("n_parts"), 2),
            ("drawcall=primitive 数", s.get("n_drawcalls"), 2),
            ("逐件岛数=1", r["parts"][0].get("islands"), 1),
            ("有 UV 件数", s.get("n_uv_parts"), 1),
            ("有贴图件数", s.get("n_tex_parts"), 1),
            ("A 件小图命中", "TINY_TEX" in r["parts"][0]["flags"], True),
            ("B 件 NO_UV", "NO_UV" in r["parts"][1]["flags"], True),
            ("B 件 NO_TEX", "NO_TEX" in r["parts"][1]["flags"], True),
            ("裸件不计岛", r["parts"][1].get("islands"), 0),
            ("summary 自带 rev", s.get("rev"), "2026-12-19g"),
            ("summary 自带 file 溯源", s.get("file", "").endswith("good.glb"), True),
        ]
        for name, got, want in cases:
            ok = got == want
            fail += 0 if ok else 1
            print(f"  {'PASS' if ok else 'FAIL'}  {name}: {got!r} (期望 {want!r})")

        bad = d / "badmat.glb"
        write_glb(bad, *doc(with_uv=True, with_tex=True, bad_mat=True))
        rb = probe_multipart(str(bad))
        ok = (not rb["l0"]["ok"]
              and any(i["code"] == "MATERIAL_OOR" for i in rb["l0"]["issues"])
              and "L0_ERROR" in rb["codes"])
        fail += 0 if ok else 1
        print(f"  {'PASS' if ok else 'FAIL'}  材质引用越界 → L0_ERROR: {rb['codes']}")

        badidx = d / "badidx.glb"
        write_glb(badidx, *doc(with_uv=True, with_tex=True, bad_idx=True))
        ri = probe_multipart(str(badidx))
        ok = any(i["code"] == "INDEX_GE_VERTS" for i in ri["l0"]["issues"])
        fail += 0 if ok else 1
        print(f"  {'PASS' if ok else 'FAIL'}  索引≥顶点数 → INDEX_GE_VERTS: "
              f"{[i['code'] for i in ri['l0']['issues']]}")

        junk = d / "junk.glb"
        junk.write_bytes(b"not a glb at all")
        rj = probe_multipart(str(junk))
        ok = (not rj["l0"]["ok"] and rj["verdict_code"] == "L0_ERROR"
              and audit_main([str(junk), "--json", str(d / "junk.json")]) == 1)
        fail += 0 if ok else 1
        print(f"  {'PASS' if ok else 'FAIL'}  坏头→退出码1: {rj['verdict_code']}")

        ok = audit_main([str(good), "--json", str(d / "good.json")]) == 0
        fail += 0 if ok else 1
        print(f"  {'PASS' if ok else 'FAIL'}  合法件→退出码0")

        # OBJ 路：两个 o + 一个 mtl（一张在盘的 32² 图 + 一个断链贴图）
        od = d / "obj"
        od.mkdir()
        (od / "a.png").write_bytes(png32())
        (od / "m.mtl").write_text(
            "newmtl Material\nmap_Kd a.png\nmap_Ns gone.jpg\n", encoding="utf-8")
        (od / "x.obj").write_text(
            "mtllib m.mtl\nusemtl Material\n"
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\n"
            "o part_A\nf 1/1 2/2 3/3\n"
            "o part_B\nv 2 0 0\nv 3 0 0\nv 2 1 0\nvt 0 0\nvt 1 0\nvt 0 1\n"
            "f 4/4 5/5 6/6\n", encoding="utf-8")
        ro = probe_obj(str(od / "x.obj"))
        so = ro["summary"]
        obj_cases = [
            ("OBJ L0 抓断链贴图", any(i["code"] == "TEXTURE_MISSING" for i in ro["l0"]["issues"]), True),
            ("OBJ 两件", so.get("n_parts"), 2),
            ("OBJ 逐件岛数", [p["islands"] for p in ro["parts"]], [1, 1]),
            ("OBJ 小图件数(32²)", so.get("n_tiny_tex"), 2),
            ("OBJ 断链件数", so.get("n_external_tex"), 2),
            ("OBJ 判词含 MISSING_TEX_FILE", "MISSING_TEX_FILE" in ro["codes"], True),
            ("OBJ summary 自带 rev", so.get("rev"), "2026-12-19g"),
            ("OBJ summary 自带 file 溯源", so.get("file", "").endswith("x.obj"), True),
        ]
        for name, got, want in obj_cases:
            ok = got == want
            fail += 0 if ok else 1
            print(f"  {'PASS' if ok else 'FAIL'}  {name}: {got!r} (期望 {want!r})")

        # 相同图像前缀，同一套已测规则。OBJ 缺文件与 GLB 外链仍各报各的。
        obj_path = od / "x.obj"
        texture = od / "a.png"
        (od / "m.mtl").write_text("newmtl Material\nmap_Kd a.png\n", encoding="utf-8")
        for name, dims, want in (
                ("正常", (256, 256), set()),
                ("非POT", (256, 192), {"NON_POT"}),
                ("小POT", (128, 128), {"TINY_TEX"}),
                ("小非POT", (64, 48), {"NON_POT", "TINY_TEX"}),
                ("尺寸未知", None, {"IMAGE_SIZE_UNKNOWN"})):
            g, data = doc(with_uv=True, with_tex=True)
            view = g["bufferViews"][g["images"][0]["bufferView"]]
            off = view["byteOffset"]
            payload = png32(*dims) if dims else b"\x89PNG\r\n\x1a\n"
            data = data[:off] + payload
            view["byteLength"] = len(payload)
            g["buffers"][0]["byteLength"] = len(data)
            write_glb(good, g, data)
            texture.write_bytes(payload)
            for report in (probe_multipart(str(good)), probe_obj(str(obj_path))):
                a = report["parts"][0]
                counts = report["summary"]
                actual = set(a["flags"]) & {"NON_POT", "TINY_TEX", "IMAGE_SIZE_UNKNOWN"}
                ok = (report["l0"]["ok"] and actual == want and a["islands"] == 1
                      and counts["n_drawcalls"] == 2 and a["texels"] == (dims[0] * dims[1] if dims else 0)
                      and counts["n_external_tex"] == 0
                      and counts.get("n_unknown_size") == (0 if dims else counts["n_tex_parts"]))
                print(f"  {'PASS' if ok else 'FAIL'}  {name} [{report.get('format', 'glb')}]: {actual}")
                fail += not ok

        # 同一个部件同时有已证实的非 POT 与读不出的图，两个证据都保留。
        g, data = doc(with_uv=True, with_tex=True)
        view = g["bufferViews"][g["images"][0]["bufferView"]]
        image = png32(256, 192)
        data = data[:view["byteOffset"]] + image
        g["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": 8})
        g["images"].append({"bufferView": len(g["bufferViews"]) - 1, "mimeType": "image/png"})
        g["textures"].append({"source": 1})
        g["materials"][0]["normalTexture"] = {"index": 1}
        data += image[:8]
        g["buffers"][0]["byteLength"] = len(data)
        write_glb(good, g, data)
        texture.write_bytes(image)
        (od / "bad.png").write_bytes(image[:8])
        (od / "m.mtl").write_text("newmtl Material\nmap_Kd a.png\nmap_Bump bad.png\n", encoding="utf-8")
        for report in (probe_multipart(str(good)), probe_obj(str(obj_path))):
            ok = {"NON_POT", "IMAGE_SIZE_UNKNOWN"} <= set(report["parts"][0]["flags"])
            fail += not ok
            print(f"  {'PASS' if ok else 'FAIL'}  混合证据 [{report.get('format', 'glb')}]")

        # 外链不是小图或尺寸读取失败；OBJ 缺文件既有 L0 错误不降级。
        texture.unlink()
        g["materials"][0].pop("normalTexture")
        (od / "m.mtl").write_text("newmtl Material\nmap_Kd a.png\n", encoding="utf-8")
        g["images"][0] = {"uri": "a.png"}
        write_glb(good, g, data)
        for report, code in ((probe_multipart(str(good)), "EXTERNAL_TEX"),
                             (probe_obj(str(obj_path)), "MISSING_TEX_FILE")):
            flags = set(report["parts"][0]["flags"])
            ok = code in flags and not flags & {"NON_POT", "TINY_TEX", "IMAGE_SIZE_UNKNOWN"}
            fail += not ok
            print(f"  {'PASS' if ok else 'FAIL'}  {code} 保留: {flags}")

    print(f"multipart_audit: {'全部通过' if fail == 0 else f'{fail} 项失败'}")
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
