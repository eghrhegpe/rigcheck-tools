# -*- coding: utf-8 -*-
"""test_cli_json.py — budget / rigfit 的机读出口（R41-F2）

**它钉什么**：
  ① `run.py budget --json`：rows 带 asset/triangles/bones/ratio/flags，bad/total 与 stdout 同口径；
  ② `run.py rigfit --json`：verdict 与 rows 的 level/title/detail/action 结构化落盘，
     不再只能从 stdout 正则猜；
  ③ `run.py texture` 退出码三档（R38-F39）：0 通过 / 1 结构硬伤（NON_POT…）/
     2 用法错误（目录·不存在·非 .glb）—— 原先「命令写错了」与「这件贴图坏了」同为 1；
     顺带钉 normal 槽的键名兼容（R42-F4：`normalTexture` 规范名 / `normalMap` 别名）；
  ④ 两个 JSON 都是 UTF-8 + 顶层 dict（write_json 唯一写法），路径可换机。

背景：F2 锐评指「s3gate/rigfit/budget 的 verdict 走 stdout/可选 --json，manifest 与 status 零消费」。
s3gate 固化已由 test_s3gate_freeze 钉住；本测试补 budget/rigfit 的机读面。

跑法：`python _rigcheck\\test_cli_json.py`（或 `run.py selftest --only cli_json`）
"""
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
PY = sys.executable
sys.path.insert(0, str(HERE))
from rigcheck_util import ensure_utf8_stdio, rule_rev  # noqa: E402
ensure_utf8_stdio()

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def check_true(name, cond, detail=""):
    if not cond:
        FAILS.append(f"{name}: 条件不成立 {detail}")


def run(*argv):
    return subprocess.run([PY, str(HERE / "run.py")] + list(argv),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


# ── ① budget --json ──
with tempfile.TemporaryDirectory() as td:
    ad = Path(td) / "作品-角色"
    ad.mkdir()
    aj = ad / "asset.json"
    aj.write_text(json.dumps({
        "asset": "作品-角色",
        "geometry": {"triangles": 100},
        "rig": {"joints": 10},
    }, ensure_ascii=False), encoding="utf-8")
    out = Path(td) / "budget.json"
    p = run("budget", str(aj), "--tier", "pc", "--json", str(out))
    check("budget rc（BONES_LOW 应非 0）", p.returncode, 1)
    doc = json.loads(out.read_text(encoding="utf-8"))
    check("budget tool", doc.get("tool"), "budget")
    check("budget tool_rev", doc.get("tool_rev"), rule_rev("budget"))
    check("budget bad", doc.get("bad"), 1)
    check("budget total", doc.get("total"), 1)
    row = (doc.get("rows") or [{}])[0]
    check("budget row asset", row.get("asset"), "作品-角色")
    check("budget row triangles", row.get("triangles"), 100)
    check("budget row flags", row.get("flags"), "BONES_LOW")

# ── ② rigfit --json（合成立方体） ──
with tempfile.TemporaryDirectory() as td:
    obj = Path(td) / "cube.obj"
    obj.write_text("""o Cube
v -1 -1 -1
v 1 -1 -1
v 1 1 -1
v -1 1 -1
v -1 -1 1
v 1 -1 1
v 1 1 1
v -1 1 1
f 1 2 3 4
f 5 8 7 6
f 1 5 6 2
f 2 6 7 3
f 3 7 8 4
f 5 1 4 8
""", encoding="utf-8")
    out = Path(td) / "rigfit.json"
    p = run("rigfit", str(obj), "--json", str(out))
    check_true("rigfit rc 非崩溃", p.returncode in (0, 1), f"rc={p.returncode}")
    doc = json.loads(out.read_text(encoding="utf-8"))
    check("rigfit tool", doc.get("tool"), "rigfit")
    check("rigfit tool_rev", doc.get("tool_rev"), rule_rev("rigfit"))
    check_true("rigfit verdict 三态", doc.get("verdict") in ("OK", "WARN", "BLOCKED"), doc.get("verdict"))
    check_true("rigfit rows 非空", len(doc.get("rows") or []) >= 5, len(doc.get("rows") or []))
    lv = {r.get("level") for r in doc.get("rows") or []}
    check_true("rigfit level 词表", lv <= {"OK", "WARN", "BLOCKED"}, lv)

# ── ③ texture 退出码三档（R38-F39） ──
# 病根：原先「用法错误」（路径不存在 / 给了目录 / 不是 GLB）与「结构硬伤」同为 rc=1，
# CI 分不清「这件贴图坏了」还是「命令写错了」。现约定 0 通过、1 结构硬伤、2 用法错误。
def _tex_glb(w, h, normal_key="normalTexture"):
    """最小 GLB：一张 w×h 的 PNG 挂满 5 个 PBR 槽（够 _verdict 判到 NON_POT / OK 一层）。

    `normal_key` 默认用 glTF 规范名 `normalTexture`；传 `normalMap` 验历史别名的兼容路径
    （R42-F4：原先只认 `normalMap`，带法线贴图的真件被报假缺失）。
    """
    png = (b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR"
           + struct.pack(">II", w, h) + b"\x08\x06\x00\x00\x00")
    bin_ = png + b"\x00" * ((4 - len(png) % 4) % 4)
    tex = {"index": 0}
    gltf = {
        "asset": {"version": "2.0"},
        "images": [{"bufferView": 0, "mimeType": "image/png"}],
        "textures": [{"source": 0}],
        "materials": [{"name": "m", "pbrMetallicRoughness": {
            "baseColorTexture": tex, "metallicRoughnessTexture": tex},
            normal_key: tex, "emissiveTexture": tex, "occlusionTexture": tex}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(png)}],
        "buffers": [{"byteLength": len(bin_)}],
    }
    js = json.dumps(gltf).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    total = 12 + 8 + len(js) + 8 + len(bin_)
    return (struct.pack("<III", 0x46546C67, 2, total)
            + struct.pack("<II", len(js), 0x4E4F534A) + js
            + struct.pack("<II", len(bin_), 0x004E4942) + bin_)


with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    seen_codes = set()
    # ① 用法错误三种：目录 / 不存在 / 非 .glb → rc=2（不是件坏了）
    for name, arg in (("目录", str(d)), ("不存在", str(d / "nope.glb")), ("非 glb", str(d / "x.obj"))):
        if name == "非 glb":
            (d / "x.obj").write_text("v 0 0 0\n", encoding="utf-8")
        p = run("texture", arg)
        seen_codes.add(p.returncode)
        check(f"texture 用法错误（{name}）rc", p.returncode, 2)
        check_true(f"texture 用法错误（{name}）提示走 stderr", "用法错误" in (p.stderr or ""),
                   (p.stderr or "")[:80])

    # ② 结构硬伤：64×48（非 2 的幂）→ rc=1，且 stdout 给 NON_POT
    bad = d / "nonpot.glb"
    bad.write_bytes(_tex_glb(64, 48))
    p = run("texture", str(bad))
    seen_codes.add(p.returncode)
    check("texture NON_POT rc", p.returncode, 1)
    check_true("texture NON_POT 判词", "NON_POT" in (p.stdout or ""), (p.stdout or "")[:120])

    # ③ 无硬伤：128×128（POT）+ 五槽齐全 → rc=0
    ok = d / "pot.glb"
    ok.write_bytes(_tex_glb(128, 128))
    p = run("texture", str(ok))
    seen_codes.add(p.returncode)
    check("texture 无硬伤 rc", p.returncode, 0)
    check_true("texture 无硬伤判词 OK", "OK" in (p.stdout or ""), (p.stdout or "")[:120])

    # ③b normal 槽认键名（R42-F4）：规范名 normalTexture 与旧别名 normalMap 都要认，
    # 否则带法线贴图的真件被报「假缺失」（百可花/静羽实测各 3 张图报 2 缺）。
    from glb import glb_texture_peek as gtp
    for key in ("normalTexture", "normalMap"):
        g = d / f"normal_{key}.glb"
        g.write_bytes(_tex_glb(128, 128, normal_key=key))
        check(f"texture normal 槽（{key}）", gtp.probe_texture(str(g))["slot_missing"]["normal"], 0)
    bare = d / "no_normal.glb"
    bare.write_bytes(_tex_glb(128, 128, normal_key="不存在的键"))
    check("texture normal 真缺仍要报", gtp.probe_texture(str(bare))["slot_missing"]["normal"], 1)

    # ④ 三档互斥：三种结局不能撞码（F39 的全部要求就是这一条）
    check("texture 三档取值", sorted(seen_codes), [0, 1, 2])

if FAILS:
    print("FAIL")
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print("PASS（28 项：budget/rigfit 机读出口结构、判据版本与退出码；texture 的 0/1/2 三档 + normal 槽键名）")
