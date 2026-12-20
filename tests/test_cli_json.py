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

背景：F2 锐评指「g1gate/rigfit/budget 的 verdict 走 stdout/可选 --json，manifest 与 status 零消费」。
g1gate 固化已由 test_g1gate_freeze 钉住；本测试补 budget/rigfit 的机读面。

跑法：`python _rigcheck\\test_cli_json.py`（或 `run.py selftest --only cli_json`）
"""
import json
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
PY = sys.executable
sys.path.insert(0, str(HERE))
from tools.glb.glbchunk import encode_bytes, load_bytes  # noqa: E402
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
def _png(w, h, value):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\0" + bytes([value, 0, 0, 255]) * w) * h))
            + chunk(b"IEND", b""))


def _tex_glb(w, h, normal_key="normalTexture", *, embedded=1, external=False, unreadable=False):
    """真实 PNG 嵌入 GLB：不同图像可同尺寸，多个 texture/槽位可复用同一图像。"""
    images, views = [], []
    bin_ = bytearray()
    for i in range(embedded):
        png = b"\x89PNG\r\n\x1a\n" if unreadable and i == 0 else _png(w, h, i + 1)
        images.append({"bufferView": i, "mimeType": "image/png"})
        views.append({"buffer": 0, "byteOffset": len(bin_), "byteLength": len(png)})
        bin_ += png + b"\0" * (-len(png) % 4)
    textures = [{"source": 0}, {"source": 0}] + [{"source": i} for i in range(1, embedded)]
    if external:
        textures.append({"source": len(images)})
        images.append({"uri": "unread.png"})
    tex = {"index": 0}
    gltf = {
        "asset": {"version": "2.0"},
        "images": images,
        "textures": textures,
        "materials": [{"name": "m", "pbrMetallicRoughness": {
            "baseColorTexture": tex, "metallicRoughnessTexture": {"index": 1}},
            normal_key: tex, "emissiveTexture": tex, "occlusionTexture": {"index": len(textures) - 1}}],
        "bufferViews": views,
        "buffers": [{"byteLength": len(bin_)}],
    }
    for values, kind, bounds in (
            ((0, 0, 0, 1, 0, 0, 0, 1, 0), "VEC3", {"min": [0, 0, 0], "max": [1, 1, 0]}),
            ((0, 0, 1, 0, 0, 1), "VEC2", {})):
        data = struct.pack(f"<{len(values)}f", *values)
        gltf.setdefault("accessors", []).append(
            {"bufferView": len(views), "componentType": 5126, "type": kind, "count": 3, **bounds})
        views.append({"buffer": 0, "byteOffset": len(bin_), "byteLength": len(data)})
        bin_ += data
    gltf["buffers"][0]["byteLength"] = len(bin_)
    gltf["meshes"] = [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "material": 0}]}]
    gltf.update(scene=0, scenes=[{"nodes": [0]}], nodes=[{"mesh": 0}])
    return encode_bytes(gltf, bytes(bin_))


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
    from tools.glb import glb_texture_peek as gtp
    for key in ("normalTexture", "normalMap"):
        g = d / f"normal_{key}.glb"
        g.write_bytes(_tex_glb(128, 128, normal_key=key))
        check(f"texture normal 槽（{key}）", gtp.probe_texture(str(g))["slot_missing"]["normal"], 0)
    bare = d / "no_normal.glb"
    bare.write_bytes(_tex_glb(128, 128, normal_key="不存在的键"))
    check("texture normal 真缺仍要报", gtp.probe_texture(str(bare))["slot_missing"]["normal"], 1)

    # ④ 不同图像同尺寸要分开计；重复 texture/槽位不增加计数。
    same_size = d / "same_size.glb"
    same_size.write_bytes(_tex_glb(1024, 1024, embedded=2))
    out, raw = d / "texture.json", d / "raw.json"
    p = run("texture", str(same_size), "--tex-max", "512", "--out", str(out))
    check("双贴图 rc", p.returncode, 0)
    r = json.loads(out.read_text(encoding="utf-8"))
    check("双贴图 texel", r["total_texels"], 2 * 1024**2)
    check("双贴图 RGBA8 MiB", r["vram_mb"], 8.0)
    check("尺寸列表仍去重", r["unique_sizes"], [{"w": 1024, "h": 1024, "pot": True}])
    check("超限仍按尺寸种类", r.pop("tex_oversize", None),
          {"cap": 512, "max_side": 1024, "n_sizes": 1})
    q = subprocess.run([PY, str(HERE / "tools/glb/glb_texture_peek.py"), str(same_size), "--json", str(raw)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("独立入口 rc", q.returncode, 0)
    check("双入口共用同份读数", json.loads(raw.read_text(encoding="utf-8")), r)

    mixed = d / "external.glb"
    mixed.write_bytes(_tex_glb(1024, 1024, external=True))
    p = run("texture", str(mixed), "--out", str(out))
    r = json.loads(out.read_text(encoding="utf-8"))
    check("反复引用一个内嵌图 + 外链", (r["total_texels"], r["vram_mb"]), (1024**2, 4.0))
    check("外链原判词/rc/影响槽位", (r["verdict"], p.returncode, r["slot_external"]["occlusion"]),
          ("EXTERNAL_IMG", 1, 1))

    for name, side, n, malformed, pot, tex_rc, tex_verdict in (
            ("pot", 64, 1, False, True, 0, "OK"),
            ("unknown", 64, 1, True, None, 2, "IMAGE_SIZE_UNKNOWN"),
            ("pot-and-unknown", 64, 2, True, None, 2, "IMAGE_SIZE_UNKNOWN"),
            ("nonpot-and-unknown", 48, 2, True, False, 1, "NON_POT")):
        path = d / f"{name}.glb"
        path.write_bytes(_tex_glb(64, side, embedded=n, unreadable=malformed))
        p = run("texture", str(path), "--out", str(out))
        report = json.loads(out.read_text(encoding="utf-8"))
        check(name + " texture POT/rc/code/count",
              (report["pot_ok"], p.returncode, report["verdict"], report.get("unknown_size_images")),
              (pot, tex_rc, tex_verdict, int(malformed)))
        check(name + " texture known texels", report["total_texels"], 64 * side * (n - int(malformed)))
        p = subprocess.run([PY, str(HERE / "tools/glb/glb_uv_peek.py"), str(path), "--json", str(raw)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        check(name + " UV CLI", p.returncode, 0)
        uv = json.loads(raw.read_text(encoding="utf-8"))
        check(name + " UV POT/count/结构", (uv["pot_ok"], uv.get("unknown_size_textures"), uv["uv_islands"]),
              (pot, 2 if malformed else 0, 1))
        check(name + " UV 成本轨", uv["check_cost"]["code"], tex_verdict)
        if malformed and n == 1:
            check(name + " UV 未冒充未贴图", uv["check_quality"]["code"], "IMAGE_SIZE_UNKNOWN")

    # 不触碰像素/几何，只更改引用或 BIN 元数据。
    for name, invalid in (
            ("负索引", lambda g: g["images"][0].update(bufferView=-1)),
            ("越界索引", lambda g: g["images"][0].update(bufferView=999)),
            ("布尔索引", lambda g: g["images"][0].update(bufferView=True)),
            ("非内嵌 buffer", lambda g: g["bufferViews"][0].update(buffer=1)),
            ("负偏移", lambda g: g["bufferViews"][0].update(byteOffset=-1)),
            ("布尔长度", lambda g: g["bufferViews"][0].update(byteLength=True)),
            ("实际边界", lambda g: g["bufferViews"][0].update(byteLength=g["buffers"][0]["byteLength"] + 1)),
            ("声明边界", lambda g: g["buffers"][0].update(byteLength=(g["bufferViews"][1]["byteOffset"]
                                                          + g["bufferViews"][1]["byteLength"] - 1)))):
        # 两张正常贴图能保证错读别的 image 时真的得到可识别尺寸。
        g, blob = load_bytes(_tex_glb(64, 64, embedded=2))
        # 最后一个视图也指向一张有效图，旧 Python 负索引会误读成功。
        g["bufferViews"].append(g["bufferViews"][1].copy())
        invalid(g)
        bad_view = d / "bad-view.glb"
        bad_view.write_bytes(encode_bytes(g, blob))
        out.unlink(missing_ok=True)
        p = run("texture", str(bad_view), "--out", str(out))
        check(name + " 退出码", p.returncode, 2)
        check_true(name + " JSON 已落盘", out.is_file(), p.stderr[-160:])
        if out.is_file():
            r = json.loads(out.read_text(encoding="utf-8"))
            check(name + " 不借图、不计为外链",
                  (r["total_texels"], r["external_images"], r["unknown_size_images"], r["verdict"]),
                  (64**2, 0, 1, "IMAGE_SIZE_UNKNOWN"))

    # 两级引用都不能把错误类型或坏索引借给同级正常槽。
    for tier in ("slot", "source"):
        for value in (-1, True, 0.0, [], 99, None):
            g, blob = load_bytes(_tex_glb(64, 64, embedded=2))
            if tier == "slot":
                g["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["index"] = value
            else:
                g["textures"][0]["source"] = value
            bad_view.write_bytes(encode_bytes(g, blob))
            p = run("texture", str(bad_view), "--out", str(out))
            r = json.loads(out.read_text(encoding="utf-8"))
            slot = r["materials"][0]["slots"]
            label = f"{tier}/{value!r}"
            check(label, (p.returncode, r["verdict"], r["slot_external"]["baseColor"]),
                  (1, "BROKEN_TEXTURE_REF", 0))
            check(label + " 坏槽仍声明", (slot["baseColor"]["present"], slot["baseColor"]["w"]),
                  (True, 0))
            check(label + " 正常同级槽保留", slot["metalRough"]["w"], 64)

    for fallback, want in ((False, (2, "TEXTURE_SOURCE_UNVERIFIED")), (True, (2, "IMAGE_SIZE_UNKNOWN"))):
        g, blob = load_bytes(_tex_glb(64, 64, embedded=2))
        key = "KHR_texture_basisu"
        g["extensionsUsed"] = [key]
        if not fallback:
            g["extensionsRequired"] = [key]
            g["textures"][0].pop("source")
        g["textures"][0]["extensions"] = {key: {"source": 1}}
        g["images"][1]["mimeType"] = "image/ktx2"  # 只测声明和索引，不宣称可解码。
        g["bufferViews"][1]["byteLength"] = 8
        bad_view.write_bytes(encode_bytes(g, blob))
        p = run("texture", str(bad_view), "--out", str(out))
        r = json.loads(out.read_text(encoding="utf-8"))
        check(f"扩展来源 fallback={fallback}", (p.returncode, r["verdict"]), want)
        check("扩展不得掩盖可读的 fallback", r["materials"][0]["slots"]["baseColor"]["w"], 64 if fallback else 0)

    # ⑤ 三档互斥：三种结局不能撞码（F39 的全部要求就是这一条）
    check("texture 三档取值", sorted(seen_codes), [0, 1, 2])

if FAILS:
    print("FAIL")
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print("PASS（budget/rigfit 机读出口结构、判据版本与退出码；texture 的退出码、normal 槽与同尺寸多图）")
