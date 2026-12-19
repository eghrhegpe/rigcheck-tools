"""tex_link.py — 把 tripo 原生 PBR 四通道接回 blend 材质，并打包（避免再次失联）

    blender -b x.blend -P tex_link.py -- --basecolor a.jpg --normal n.jpg \
        --rough r.jpg --metal m.jpg --out /tmp/x.blend

为什么有（docs/809）：blend 里只有一个 TEX_IMAGE 直连 Base Color，
normal / roughness / metallic 从来没进去过；而 tripo 原生的「贴图生成*」包里四张齐全。
重导 GLB 之前先把它们接上，GLB 才带 PBR（否则 images=1、无 normalTexture）。

做法（尽量不破坏原材质）：
  1. 找 Principled BSDF；没有就建一个并接 Material Output。
  2. basecolor：复用已有的 TEX_IMAGE（若已是同一张图就只改路径），否则新建，接 Base Color。
  3. normal：新建 TEX_IMAGE + Normal Map，colorspace=Non-Color。
  4. roughness / metallic：各新建 TEX_IMAGE，colorspace=Non-Color，接对应输入。
  5. 所有图 `pack()` 进 blend —— 这是关键：外部 jpg 一丢就是 0×0 白模。
  6. 只保存到 --out（不动输入）。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from core.cli import payload as _argv  # noqa: E402

import sys

import bpy


def _principled(mat):
    if not mat.use_nodes:
        mat.use_nodes = True
    nt = mat.node_tree
    for n in nt.nodes:
        if n.type == "BSDF_PRINCIPLED":
            return n, nt
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out is None:
        out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return bsdf, nt


def _tex(nt, path, colorspace="sRGB", label=""):
    img = bpy.data.images.load(path, check_existing=True)
    img.colorspace_settings.name = colorspace
    node = nt.nodes.new("ShaderNodeTexImage")
    node.image = img
    node.label = label or img.name
    node.location = (-600, -260 * (len([n for n in nt.nodes if n.type == "TEX_IMAGE"]) - 1))
    return node, img


def main() -> int:
    argv = _argv()
    opt = {}
    i = 0
    while i < len(argv):
        k = argv[i]
        if k.startswith("--") and i + 1 < len(argv):
            opt[k[2:]] = argv[i + 1]
            i += 2
        else:
            i += 1
    out = opt.get("out")
    if not out:
        print("× 必须给 --out")
        return 2
    if not bpy.data.materials:
        print("× 场景里没有材质")
        return 2

    packed = 0
    for mat in bpy.data.materials:
        bsdf, nt = _principled(mat)
        # basecolor：若已有 TEX_IMAGE 直连 Base Color，改它的图
        old = next((l.from_node for l in nt.links
                    if l.to_node == bsdf and l.to_socket.name == "Base Color"
                    and l.from_node.type == "TEX_IMAGE"), None)
        if opt.get("basecolor"):
            if old is not None:
                node = old
                node.image = bpy.data.images.load(opt["basecolor"], check_existing=True)
            else:
                node, _ = _tex(nt, opt["basecolor"], "sRGB", "basecolor")
                nt.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])
            node.image.colorspace_settings.name = "sRGB"
            print(f"  basecolor → {mat.name}（{node.image.name}）")
        if opt.get("normal"):
            n, _ = _tex(nt, opt["normal"], "Non-Color", "normal")
            nm = nt.nodes.new("ShaderNodeNormalMap")
            nt.links.new(n.outputs["Color"], nm.inputs["Color"])
            nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
            print(f"  normal    → {mat.name}（+Normal Map）")
        if opt.get("rough"):
            n, _ = _tex(nt, opt["rough"], "Non-Color", "roughness")
            nt.links.new(n.outputs["Color"], bsdf.inputs["Roughness"])
            print(f"  roughness → {mat.name}")
        if opt.get("metal"):
            n, _ = _tex(nt, opt["metal"], "Non-Color", "metallic")
            nt.links.new(n.outputs["Color"], bsdf.inputs["Metallic"])
            print(f"  metallic  → {mat.name}")
        if opt.get("mr"):
            # glTF 的 metallicRoughness 是合成图：G=roughness, B=metallic
            n, _ = _tex(nt, opt["mr"], "Non-Color", "metallicRoughness")
            sep = nt.nodes.new("ShaderNodeSeparateColor")
            nt.links.new(n.outputs["Color"], sep.inputs["Color"])
            nt.links.new(sep.outputs["Green"], bsdf.inputs["Roughness"])
            nt.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])
            print(f"  mr(G/B)   → {mat.name}（Separate Color）")

    # 先把「图已失联」的 TEX_IMAGE 节点摘掉：它们连着只会让材质一半通道指向空图，
    # 导出时等于没贴图。摘掉后该通道回落到材质默认值——不会比原来更差。
    unusable = {i.name for i in bpy.data.images
                if i.type != "RENDER_RESULT" and i.packed_file is None
                and (not i.size or i.size[0] == 0)}
    pruned = 0
    for m in bpy.data.materials:
        if not m.use_nodes:
            continue
        for n in list(m.node_tree.nodes):
            if n.type == "TEX_IMAGE" and n.image and n.image.name in unusable:
                print(f"  - 摘掉失联节点 {m.name} ← {n.image.name}")
                m.node_tree.nodes.remove(n)
                pruned += 1

    # 清掉「没人引用 + 图也已失联」的残留（典型：被替换下来的 tripo_rgb_*.jpg，0×0）
    used = set()
    for m in bpy.data.materials:
        if m.use_nodes:
            for n in m.node_tree.nodes:
                if n.type == "TEX_IMAGE" and n.image:
                    used.add(n.image.name)
    for img in list(bpy.data.images):
        if img.name in ("Render Result", "Viewer Node") or img.name in used:
            continue
        if img.packed_file is None and (not img.size or img.size[0] == 0):
            print(f"  - 移除失联残留 {img.name}")
            bpy.data.images.remove(img)

    for img in bpy.data.images:
        if img.name in ("Render Result", "Viewer Node"):
            continue
        if img.packed_file is None:
            try:
                img.pack()
                packed += 1
            except Exception as e:  # noqa: BLE001
                print(f"  ! 打包失败 {img.name}: {e}")
    print(f"TEXLINK materials={len(bpy.data.materials)} images={len(bpy.data.images)} "
          f"packed={packed} pruned={pruned}")

    bpy.ops.wm.save_as_mainfile(filepath=out)
    print(f"save → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
