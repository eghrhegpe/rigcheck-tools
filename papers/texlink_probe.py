"""贴图链接体检（只读）：交付 blend 里的图片是不是还找得到。

为什么要有：`asset.json` 只记 blend_sha，不记贴图。实测芦花两个 blend 的 image 都指向
`C:/Users/ZHUJIE~1/AppData/Local/Temp/animzip/...`（另一台机器的临时目录），本地 pack=False、
尺寸 0×0 —— 在这台机上重导 glb 会得到**零贴图**的成品。

输出每张图：路径、是否存在、是否已 pack、尺寸。
判词：LINK_OK / LINK_DEAD（有图断链）/ NO_IMAGE（根本没有 image 数据块）。

用法：blender -b <blend> -P texlink_probe.py
"""
import bpy, os, json

rows = []
for img in bpy.data.images:
    if img.source not in ("FILE", "SEQUENCE", "MOVIE"):
        continue
    path = bpy.path.abspath(img.filepath) if img.filepath else ""
    rows.append({"name": img.name, "path": path, "packed": bool(img.packed_file),
                 "exists": bool(path) and os.path.exists(path),
                 "size": [img.size[0], img.size[1]]})

used = []
for m in bpy.data.materials:
    if m.use_nodes and m.node_tree:
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image:
                used.append(n.image.name)

dead = [r for r in rows if not r["packed"] and not r["exists"]]
if not rows:
    verdict = "NO_IMAGE"
elif dead:
    verdict = "LINK_DEAD"
else:
    verdict = "LINK_OK"

print("TEX|" + json.dumps({"verdict": verdict, "images": len(rows), "dead": len(dead),
                           "used_by_material": sorted(set(used)), "rows": rows[:6]},
                          ensure_ascii=False))
