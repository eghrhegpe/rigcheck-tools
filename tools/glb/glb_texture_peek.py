# AI生成
"""glb_texture_peek.py — GLB 侧贴图/材质结构检查（贴图审核第一刀，2026-12-01）.

用法: python _rigcheck/glb_texture_peek.py x.glb [--json 读数.json]
背景: 贴图审核的判据早写全（docs/210），但 A 组里「本该能机器读」的几项全无脚本——
本工具补的就是这块：PBR 槽位齐不齐、外链贴图闭合、尺寸/2的幂、材质数→draw call。
与 glb_uv_peek 分工：那边量 UV 结构（岛数/密度），这边量贴图与材质结构本身。

回答三问（别混成一个「贴图分」）：
1. **槽位**：每个材质的 PBR 槽位齐不齐（baseColor/normal/metallicRoughness/emissive/occlusion）
   → 生成端 --enable-pbr 出 4 张，进 GLB 只剩 3 张（metallic+roughness 打包 B/G 通道），
   normal/emissive 缺失 = 引擎里没凹凸/自发光。此前全仓 grep 零命中，纯靠人眼。
2. **闭合**：images 缺 bufferView = 未 pack 的外链贴图，读不到尺寸 → 静默算假 0 texel 密度。
   本工具显式报 external_images 计数与哪些槽位受影响（glb_uv_peek 现状是填 (0,0) 不报错）。
3. **成本**：材质数（≈draw call）、每张贴图尺寸与 2 的幂、按内嵌图像索引估算 RGBA8 基础层成本。
   复用 glb_uv_peek.image_size（PNG IHDR + JPEG SOF，含 2026-12-01a 偏移修正）与 POT 判定。

纯 Python 无依赖（json + struct 直读 GLB）。容器解析收敛到 glbchunk（R9-F5）。

REV 变更史：
- 2026-12-01a 首版：PBR 槽位普查 + 外链闭合 + 尺寸/POT/材质数/显存。
- 2026-12-19a texel 按内嵌图像索引计，不按尺寸合并；仍不含外链、mipmap 或引擎运行时成本。
- 2026-12-09a 读数补 `src_sha`（源 GLB 指纹，短 12）：契约 `src_sha* + *rev*` 双键，此前只有 rev。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

from core import glbchunk
import riglib
import os
import rigcheck_util  # noqa: E402
from core.image_header import pot_dimensions, pot_summary  # noqa: E402
from tools.glb.glb_uv_peek import image_size  # noqa: E402  （共用贴图尺寸解析）

rigcheck_util.ensure_utf8_stdio()

# 读数指纹：改解析/改判据必须 +1（同 glb_uv_peek 口径）
REV = "2026-12-19f"

# PBR 槽位清单：glTF 2.0 材质可挂的贴图槽位（按引擎语义分组）
PBR_SLOTS = [
    # slot_path 可以是单路径（list[str]），也可以是**候选路径列表**（list[list[str]]，取第一个命中的）。
    # R42-F4（第十九批顺带发现，见 `docs/739` §4.16）：normal 原先只认 `normalMap` —— 那是自家早期写法，
    # glTF 2.0 规范的键是 `normalTexture`。实测百可花/静羽各有 3 张图（含法线）却被报
    # `normal: 1` 缺失，读数与盘上不符。现规范名优先、旧名兼容。
    ("baseColor",   ["pbrMetallicRoughness", "baseColorTexture"],        "必选·颜色/底色"),
    ("metalRough",  ["pbrMetallicRoughness", "metallicRoughnessTexture"], "必选·B=metallic G=roughness"),
    ("normal",      [["normalTexture"], ["normalMap"]],  "可选·凹凸（缺=引擎无凹凸）"),
    ("emissive",    ["emissiveTexture"],                "可选·自发光（缺=引擎无自发光）"),
    ("occlusion",   ["occlusionTexture"],               "可选·环境光遮蔽"),
]


def load_glb(path):
    return riglib.load_glb_or_exit(path)


def _slot_at(mat, path):
    """按路径取材质上的贴图槽位 dict（如 {'index':0,...}），无则 None。

    `path` 可以是单路径 `["a","b"]`，也可以是候选列表 `[["a"],["b"]]`（取第一个命中的）。
    候选形式给「规范名 + 历史别名」用（见 `PBR_SLOTS` 的 normal 槽）。
    """
    paths = path if path and isinstance(path[0], list) else [path]
    for p in paths:
        cur = mat
        for k in p:
            if not isinstance(cur, dict) or k not in cur:
                cur = None
                break
            cur = cur[k]
        if isinstance(cur, dict):
            return cur
    return None


def _slot_image(textures, images, ti, required):
    """(核心图像索引, 不能证实读数的原因)；不假装支持扩展解码。"""
    tex = glbchunk.object_at(textures, ti)
    if "source" in tex:
        src = tex["source"]
        return (src, None) if glbchunk.object_at(images, src) else (None, "image_index")
    extensions = tex.get("extensions")
    if not isinstance(extensions, dict) or not extensions:
        return None, "image_source" if tex else "texture_index"
    known = {"KHR_texture_basisu", "EXT_texture_webp", "MSFT_texture_dds"} & extensions.keys()
    for name in known:
        binding = extensions[name]
        if (name in required and isinstance(binding, dict)
                and glbchunk.object_at(images, binding.get("source"))):
            return None, "extension_source"
    return (None, "extension_source") if extensions.keys() - known else (None, "extension_reference")


def probe_texture(path):
    """产出贴图/材质结构读数 dict（不打印，供 main 与测试复用）。"""
    js, binb = load_glb(path)
    images = js.get("images", [])
    textures = js.get("textures", [])
    materials = js.get("materials", [])

    # ── 解每张 image 的尺寸 + 是否外链 ────────────────────────────
    img_info = []   # image_idx -> {w, h, external, mime}
    external_count = total_texels = 0
    sizes = {}
    for im in images:
        external = glbchunk.external_image(im)
        external_count += external
        blob = glbchunk.embedded_image_bytes(js, binb, im)
        w, h = image_size(blob) if blob is not None else (0, 0)
        pot = pot_dimensions(w, h)
        img_info.append({"w": w, "h": h, "external": external, "mime": im.get("mimeType", ""), "pot": pot})
        if pot is not None:
            total_texels += w * h  # 每条 images[] 记录一次，尺寸列表才去重。
            if (w, h) not in sizes:
                sizes[w, h] = {"w": w, "h": h, "pot": pot}

    # ── 逐材质普查 PBR 槽位 ─────────────────────────────────────
    mat_rows = []
    slot_missing = {name: 0 for name, _, _ in PBR_SLOTS}
    slot_external = slot_missing.copy()
    bad_refs = unverified_refs = 0
    required = set(js.get("extensionsRequired") or ()) & set(js.get("extensionsUsed") or ())
    empty = {"w": 0, "h": 0, "external": False, "mime": "", "pot": None}
    for mi, m in enumerate(materials):
        row = {"mat_index": mi, "name": m.get("name", f"mat{mi}"), "slots": {}}
        for slot_name, slot_path, slot_desc in PBR_SLOTS:
            texref = _slot_at(m, slot_path)
            if texref is None:
                row["slots"][slot_name] = {"present": False, "desc": slot_desc}
                slot_missing[slot_name] += 1
                continue
            image_idx, reason = _slot_image(textures, images, texref.get("index"), required)
            info = img_info[image_idx] if image_idx is not None else empty
            slot = {"present": True, "desc": slot_desc, **info}
            if reason is not None:
                slot["reference_issue"] = reason
                unverified_refs += reason == "extension_source"
                bad_refs += reason != "extension_source"
            row["slots"][slot_name] = slot
            if info["external"]:
                slot_external[slot_name] += 1
        mat_rows.append(row)

    vram_mb = round(total_texels * 4 / 1024**2, 1)
    unique_sizes = list(sizes.values())
    pot_all, unread = pot_summary(r["pot"] for r in img_info)

    return {
        "rev": REV,
        "tool_rev": REV,   # 具名判据版本（R38-F8：裸 rev 不可归属）
        "src_sha": rigcheck_util.sha256_of(path, short=12),
        "file": os.path.basename(path),
        "n_materials": len(materials),
        "n_textures": len(textures),
        "n_images": len(images),
        "external_images": external_count,
        "unknown_size_images": unread - external_count,
        "broken_texture_refs": bad_refs,
        "unverified_texture_refs": unverified_refs,
        "slot_missing": slot_missing,
        "slot_external": slot_external,
        "materials": mat_rows,
        "unique_sizes": unique_sizes,
        "total_texels": total_texels,
        "vram_mb": vram_mb,
        "pot_ok": pot_all,
    }


def _verdict(r):
    """主判词：结构硬伤优先，与 glb_uv_peek 的优先级思路一致。
    NO_IMAGE > EXTERNAL_IMG > NON_POT > BROKEN_TEXTURE_REF > TEXTURE_SOURCE_UNVERIFIED > IMAGE_SIZE_UNKNOWN > PBR_INCOMPLETE > DRAWCALL_BAD > OK
    """
    if r["n_images"] == 0:
        return "NO_IMAGE"
    if r["external_images"] > 0:
        return "EXTERNAL_IMG"
    if r["pot_ok"] is False:
        return "NON_POT"
    if r.get("broken_texture_refs"):
        return "BROKEN_TEXTURE_REF"
    if r.get("unverified_texture_refs"):
        return "TEXTURE_SOURCE_UNVERIFIED"
    if r.get("unknown_size_images"):
        return "IMAGE_SIZE_UNKNOWN"
    # 项目交付约定检查显式贴图槽；glTF 本身允许用材质常量。
    if r["slot_missing"]["baseColor"] > 0 or r["slot_missing"]["metalRough"] > 0:
        return "PBR_INCOMPLETE"
    if r["n_materials"] > rigcheck_util.UV_DRAWCALL_BAD:
        return "DRAWCALL_BAD"
    if r["n_materials"] > rigcheck_util.UV_DRAWCALL_WARN:
        return "DRAWCALL_WARN"
    return "OK"


def print_texture_summary(r):
    """两个 CLI 共用的读数；调用者负责最终判词和退出码。"""
    print(f"== 贴图/材质结构检查 {r['file']} (rev {REV}) ==")
    print(f"  materials={r['n_materials']}  textures={r['n_textures']}  images={r['n_images']}"
          f"  external={r['external_images']}")
    if r["unique_sizes"]:
        sizes_desc = " ".join(f"{u['w']}x{u['h']}{'✓POT' if u['pot'] else '✗非2幂'}"
                              for u in r["unique_sizes"])
        print(f"  贴图尺寸: {sizes_desc}")
        print(f"  总 texel={r['total_texels']:,}  内嵌图 RGBA8 基础层≈{r['vram_mb']} MiB")
    if r.get("unknown_size_images"):
        print(f"  ⚠ {r['unknown_size_images']} 张图尺寸未验证，成本仅计已读尺寸。")
    # PBR 槽位普查（只报缺失/外链，齐的不逐条念）
    miss = {k: v for k, v in r["slot_missing"].items() if v > 0}
    ext = {k: v for k, v in r["slot_external"].items() if v > 0}
    if miss:
        print(f"  ⚠ PBR 槽位缺失: {miss}")
    if ext:
        print(f"  ⚠ 外链贴图（未 pack）影响槽位: {ext}")
    if r.get("broken_texture_refs") or r.get("unverified_texture_refs"):
        print(f"  ⚠ {r['broken_texture_refs']} 个槽位引用无效 / {r['unverified_texture_refs']} 个扩展来源未验证")
    elif not miss and not ext:
        print(f"  ✓ PBR 槽位齐全、无外链")


def main(path, json_out=None):
    r = probe_texture(path)
    r["verdict"] = _verdict(r)
    print_texture_summary(r)
    print(f"  主判词: {r['verdict']}")

    if json_out:
        rigcheck_util.write_json(json_out, r)
        print(f"  → 读数 {json_out}")
    return r


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="GLB 贴图/材质结构检查")
    ap.add_argument("glb")
    ap.add_argument("--json", dest="json_out", help="机读读数落盘路径")
    a = ap.parse_args()
    main(a.glb, a.json_out)
