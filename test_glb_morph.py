# AI生成
"""test_glb_morph — glb_morph_peek 的回归测试（2026-12-05，REV 1）

**背景**：面部形态键用的是后加的卡片件（`eyelid_*`/`lash_*` 带 `blink`，
`mouth_inner` 带 `open`/`smile`）。导出链上任何改名/丢 target/权重非 0 都会静默退化成
"点了没反应"，而结构闸门（glb_gate）只看 skin/joint/权重，管不到 morph。

**本测试钉住六件事**（全部用合成 GLB，不依赖真树资产）：
1. 预期件齐全且键名一致 → PASS；
2. 预期件缺失 → `MORPH_MISSING` FAIL；
3. 键名对不上（少一个键 / 拼错）→ `MORPH_NAME_MISMATCH` FAIL；
4. target 顶点数与基础几何不一致 → `MORPH_ACCESSOR_BAD` FAIL（引擎会静默丢弃）；
5. 默认 `mesh.weights` 非 0 → `MORPH_WEIGHT_NONZERO` FAIL（出厂就摆表情）；
6. 不在预期清单里但带键的件只给 WARN，不拦（以后补键不该红）；
7. 表情网络审计（`--coverage`，docs/1108 T4）：眼/眉/口三档归并、`OD_` 前缀算口、
   只有眼报「缺 2 档」、零形态键报「缺 3 档」——**结构 PASS ≠ 表情齐**。

跑法：
    python _rigcheck/test_glb_morph.py       # 退出码 0 = 全过
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rigcheck_util import ensure_utf8_stdio      # noqa: E402

ensure_utf8_stdio()
import glb_morph_peek as gm                       # noqa: E402


def build_glb(path: Path, meshes: list[dict], counts: dict[int, int] | None = None):
    """最小 GLB：只有 JSON chunk（探针不解 BIN，因此 accessor 只放 header 字段）。"""
    counts = counts or {}
    n_acc = max(4, (max(counts) + 1) if counts else 0)
    acc = [{"bufferView": 0, "componentType": 5126, "count": counts.get(i, 8), "type": "VEC3"}
           for i in range(n_acc)]
    j = {"asset": {"version": "2.0"}, "meshes": meshes, "accessors": acc}
    raw = json.dumps(j).encode("utf-8")
    raw += b" " * ((4 - len(raw) % 4) % 4)
    body = struct_pack(raw)
    path.write_bytes(b"glTF" + struct_pack_int(2) + struct_pack_int(len(body)) + body)


def struct_pack_int(v):
    return v.to_bytes(4, "little")


def struct_pack(raw: bytes) -> bytes:
    return struct_pack_int(len(raw)) + b"JSON" + raw


def mesh(name, base_n=8, keys=("blink",), weights=None, target_n=None):
    m = {
        "name": name,
        "primitives": [{
            "attributes": {"POSITION": 0},
            "targets": [{"POSITION": 1} for _ in keys],
        }],
        "extras": {"targetNames": list(keys)},
    }
    if weights is not None:
        m["weights"] = weights
    return m, (base_n, target_n if target_n is not None else base_n)


def accessors(sizes):
    out = []
    for n in sizes:
        out.append({"bufferView": 0, "componentType": 5126, "count": n, "type": "VEC3"})
    return out


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


EXPECT = {"eyelid_L": ["blink"], "mouth_inner": ["open", "smile"]}

@case
def t_coverage_full(d: Path):
    """三档齐全 + 口腔：键名跨件分散也要归并（上游件常把眼/口拆在 4~5 个 mesh 上）。"""
    rows = [{"name": "EyeWhite_L", "keys": ["EA_blink", "EA_blink_L"]},
            {"name": "Iris_L", "keys": ["EA_eye_smile"]},
            {"name": "Brow", "keys": ["EA_brow_sad"]},
            {"name": "mouth_retopo", "keys": ["OD_aa", "OD_ih"]},
            {"name": "tongue", "keys": ["OD_tongue_out"]}]
    c = gm.expression_coverage(rows)
    assert c["counts"] == {"眼": 3, "眉": 1, "口": 3}, c["counts"]
    assert c["oral"] is True, c
    assert c["verdict"] == "齐", c["verdict"]


@case
def t_coverage_eye_only(d: Path):
    """只有眼 → 缺 2 档且无口腔（这就是我们自家件的现状）。"""
    c = gm.expression_coverage([{"name": "Face", "keys": ["blink_L", "wink_R"]}])
    assert c["counts"]["眼"] == 2 and c["counts"]["口"] == 0, c["counts"]
    assert c["oral"] is False
    assert "缺 2 档" in c["verdict"] and "无口腔" in c["verdict"], c["verdict"]


@case
def t_coverage_empty(d: Path):
    """一个形态键都没有 → 缺 3 档（本仓多数交付件就是这样，探针却 PASS）。"""
    c = gm.expression_coverage([{"name": "body", "keys": []}])
    assert c["verdict"].startswith("缺 3 档"), c["verdict"]
    assert c["oral"] is False


@case
def t_coverage_od_prefix(d: Path):
    """`OD_` 前缀是口型族（上游 MMD 口径），没有 mouth 字样也必须计入「口」。"""
    c = gm.expression_coverage([{"name": "x", "keys": ["OD_ou", "OD_smile"]}])
    assert c["counts"]["口"] == 2, c["counts"]





@case
def t_ok(d: Path):
    m1, s1 = mesh("eyelid_L")
    m2, s2 = mesh("mouth_inner", keys=("open", "smile"))
    m3 = {"name": "body", "primitives": [{"attributes": {"POSITION": 0}}]}
    p = d / "ok.glb"
    build_glb(p, [m1, m2, m3])
    r = gm.probe_morphs(p, EXPECT)
    assert r["verdict"] == "PASS", r["findings"]
    assert not [f for f in r["findings"] if f["level"] == "FAIL"]


@case
def t_missing(d: Path):
    m1, _ = mesh("eyelid_L")
    p = d / "missing.glb"
    build_glb(p, [m1])
    r = gm.probe_morphs(p, EXPECT)
    assert any(f["code"] == "MORPH_MISSING" and f["mesh"] == "mouth_inner"
               for f in r["findings"]), r["findings"]


@case
def t_name_mismatch(d: Path):
    m1, _ = mesh("eyelid_L", keys=("blink_half",))
    m2, _ = mesh("mouth_inner", keys=("open", "smile"))
    p = d / "mismatch.glb"
    build_glb(p, [m1, m2])
    r = gm.probe_morphs(p, EXPECT)
    assert any(f["code"] == "MORPH_NAME_MISMATCH" and f["mesh"] == "eyelid_L"
               for f in r["findings"]), r["findings"]


@case
def t_accessor_bad(d: Path):
    m1, _ = mesh("eyelid_L", base_n=8, target_n=7)
    m2, _ = mesh("mouth_inner", keys=("open", "smile"))
    p = d / "acc.glb"
    # accessor 表：0=基础 8, 1=target 7（不一致），2=基础 8, 3/4=target 8
    build_glb(p, [m1, m2], counts={0: 8, 1: 7, 2: 8, 3: 8, 4: 8})
    r = gm.probe_morphs(p, EXPECT)
    assert any(f["code"] == "MORPH_ACCESSOR_BAD" for f in r["findings"]), r["findings"]


@case
def t_weight_nonzero(d: Path):
    m1, _ = mesh("eyelid_L", weights=[1.0])
    m2, _ = mesh("mouth_inner", keys=("open", "smile"), weights=[0.0, 0.0])
    p = d / "w.glb"
    build_glb(p, [m1, m2])
    r = gm.probe_morphs(p, EXPECT)
    assert any(f["code"] == "MORPH_WEIGHT_NONZERO" for f in r["findings"]), r["findings"]


@case
def t_extra_is_warn(d: Path):
    m1, _ = mesh("eyelid_L")
    m2, _ = mesh("mouth_inner", keys=("open", "smile"))
    m3, _ = mesh("mouth_extra", keys=("smile",))
    p = d / "extra.glb"
    build_glb(p, [m1, m2, m3])
    r = gm.probe_morphs(p, EXPECT)
    assert r["verdict"] == "PASS", r["findings"]
    assert any(f["code"] == "MORPH_EXTRA" and f["level"] == "WARN" for f in r["findings"])


def main() -> int:
    bad = 0
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        for fn in CASES:
            try:
                fn(d)
                print(f"  ok   {fn.__name__}")
            except AssertionError as e:
                bad += 1
                print(f"  FAIL {fn.__name__}: {e}")
    print(f"test_glb_morph: {len(CASES) - bad}/{len(CASES)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
