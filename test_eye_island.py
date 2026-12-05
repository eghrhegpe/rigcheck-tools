# AI生成
"""test_eye_island — eye_island_probe 的回归测试（2026-12-05，REV 1）

**钉住三件事**（合成 GLB，不依赖真树资产）：
1. 眼睛画在脸件上（眼带里只有脸件自己）→ `EYE_PAINTED_NO_ISLAND`；
2. 眼带里有一件独立命名眼件、占面积够、UV 是小矩形 → `EYE_PARTS_PRESENT`；
3. 命名眼件是「摊满 atlas 的碎片」（UV 跨度 ~1）→ 不算数，仍判 `EYE_PAINTED_NO_ISLAND`；
   这是小春那件 `iris_*` 的真实形状（60–72 顶点、UV 跨度 0.88–0.98），
   不算住就会把"碎片当眼球"给出假 PASS。

另有一条**现状快照**（存在才跑）：本机小春 obj-8K 拆件 GLB 必须判 `EYE_PAINTED_NO_ISLAND`。
它是这一整轮"闭眼只能盖卡片"结论的机器化留痕，资产重做后这条会红，那时才该改。

跑法：
    python _rigcheck/test_eye_island.py      # 退出码 0 = 全过
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rigcheck_util import ensure_utf8_stdio      # noqa: E402

ensure_utf8_stdio()
import eye_island_probe as ep                     # noqa: E402

REAL = (Path(__file__).resolve().parents[1] / "rigcheck-binding" / "千恋万花-鞍马小春"
        / "绑定过程（obj-8K）" / "bind_koharu_obj8k_split.glb")


def build_glb(path: Path, parts):
    """最小可读 GLB：每件一个 mesh/node，POSITION(VEC3) + TEXCOORD_0(VEC2) + indices。"""
    binb = bytearray()
    views, accs, meshes, nodes = [], [], [], []

    def push(raw: bytes) -> int:
        while len(binb) % 4:
            binb.append(0)
        off = len(binb)
        binb.extend(raw)
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(raw)})
        return len(views) - 1

    for name, tris in parts:
        pos, uv, idx = [], [], []
        for t in tris:
            for i in range(3):
                pos.extend(t[i])
                uv.extend(t[3 + i])
            idx.extend([len(idx), len(idx) + 1, len(idx) + 2])
        bv_p = push(b"".join(struct.pack("<3f", *pos[k:k + 3]) for k in range(0, len(pos), 3)))
        bv_u = push(b"".join(struct.pack("<2f", *uv[k:k + 2]) for k in range(0, len(uv), 2)))
        bv_i = push(b"".join(struct.pack("<H", v) for v in idx))
        accs.append({"bufferView": bv_p, "componentType": 5126, "count": len(pos) // 3, "type": "VEC3"})
        accs.append({"bufferView": bv_u, "componentType": 5126, "count": len(uv) // 2, "type": "VEC2"})
        accs.append({"bufferView": bv_i, "componentType": 5123, "count": len(idx), "type": "SCALAR"})
        n = len(accs)
        meshes.append({"name": name, "primitives": [
            {"attributes": {"POSITION": n - 3, "TEXCOORD_0": n - 2}, "indices": n - 1}]})
        nodes.append({"name": name, "mesh": len(meshes) - 1})

    js = {"asset": {"version": "2.0"}, "scene": 0,
          "scenes": [{"nodes": list(range(len(nodes)))}],
          "nodes": nodes, "meshes": meshes,
          "accessors": accs, "bufferViews": views,
          "buffers": [{"byteLength": len(binb)}]}
    while len(binb) % 4:
        binb.append(0)
    jraw = json.dumps(js).encode("utf-8")
    jraw += b" " * ((4 - len(jraw) % 4) % 4)
    body = (struct.pack("<I", len(jraw)) + b"JSON" + jraw
            + struct.pack("<I", len(binb)) + b"BIN\x00" + bytes(binb))
    path.write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)


def quad(x0, x1, y0, y1, z, u0, u1, v0, v1):
    """朝 −Z 的矩形，拆两个三角形。"""
    p = [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
    uv = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    return [(p[0], p[1], p[2], uv[0], uv[1], uv[2]),
            (p[0], p[2], p[3], uv[0], uv[2], uv[3])]


def body_only():
    """身高 1.7：脸面在 y 1.45–1.65（眼带 1.462–1.632 全覆盖），躯干在带外。"""
    return [("body", quad(-0.15, 0.15, 0.0, 1.45, 0.0, 0.0, 1.0, 0.0, 1.0)
             + quad(-0.15, 0.15, 1.45, 1.65, 0.0, 0.0, 1.0, 0.0, 1.0))]


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def t_painted(d: Path):
    p = d / "painted.glb"
    build_glb(p, body_only())
    r = ep.probe(p)
    assert r["verdict"] == "EYE_PAINTED_NO_ISLAND", r["verdict"]
    assert any(f["code"] == "EYE_PAINTED_NO_ISLAND" for f in r["findings"])


@case
def t_parts_present(d: Path):
    p = d / "parts.glb"
    parts = body_only()
    # 眼部件：落在眼带中央，UV 是 0.2×0.2 的小矩形，面积约为脸面的 1/3
    parts.append(("iris_L", quad(0.02, 0.10, 1.50, 1.58, -0.01, 0.40, 0.60, 0.40, 0.60)))
    build_glb(p, parts)
    r = ep.probe(p)
    assert r["verdict"] == "EYE_PARTS_PRESENT", r["verdict"]


@case
def t_junk_fragment(d: Path):
    p = d / "junk.glb"
    parts = body_only()
    # 碎片：UV 摊满 atlas（跨度 ~1），形状再像眼睛也不算
    parts.append(("iris_L", quad(0.02, 0.10, 1.50, 1.58, -0.01, 0.01, 0.97, 0.02, 0.99)))
    build_glb(p, parts)
    r = ep.probe(p)
    assert r["verdict"] == "EYE_PAINTED_NO_ISLAND", r["verdict"]
    row = r["readings"][0]["eye_parts"][0]
    assert row["counts"] is False and row["uv_span"][0] > 0.9, row


@case
def t_card_not_eye(d: Path):
    p = d / "card.glb"
    parts = body_only()
    # 补丁卡片（名字带 eyelid）即使占满眼带也不算眼睛几何
    parts.append(("eyelid_L", quad(0.02, 0.10, 1.50, 1.58, -0.02, 0.30, 0.32, 0.30, 0.32)))
    build_glb(p, parts)
    r = ep.probe(p)
    assert r["verdict"] == "EYE_PAINTED_NO_ISLAND", r["verdict"]


@case
def t_snapshot_koharu(d: Path):
    if not REAL.is_file():
        print("  跳过（本机没有小春 obj-8K 拆件 GLB）")
        return
    r = ep.probe(REAL)
    assert r["verdict"] == "EYE_PAINTED_NO_ISLAND", r["verdict"]
    parts = {p["name"] for p in r["readings"][0]["eye_parts"]}
    assert "iris_L" in parts and "iris_R" in parts, parts


def main() -> int:
    bad = 0
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        for fn in CASES:
            try:
                fn(d)
                print(f"  PASS {fn.__name__}")
            except AssertionError as e:
                bad += 1
                print(f"  FAIL {fn.__name__}: {e}")
    print(f"{len(CASES) - bad}/{len(CASES)} 过")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
