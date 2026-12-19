"""tex_relink.py — 贴图补链 + 打包（换机/移位/清目录后的第一件事）

场景：blend 里的图片路径要么是 `//贴图/x.png`（相对原 blend），要么被写成
`//../home/.../x.png` 这种**双斜杠 + 绝对残片**；blend 一换位置全成死链，glTF 导出
整片丢图（`TEXLINK|blend_images=N|glb_images=0`），成品变纯色而结构闸照样绿。

做法：按**文件名**在给定根目录里找同名文件，重指 + reload + pack；找不到的逐条报
`TEXMISS`（不静默跳过）。`--dry-run` 只报不改。

用法:
  blender -b in.blend --python tex_relink.py -- in.blend out.blend --root <素材根> [--dry-run]
  （`--root` 可多次给；默认取 blend 所在目录）
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys
from pathlib import Path

import bpy

EXT = (".png", ".bmp", ".jpg", ".jpeg", ".tga", ".webp", ".exr")


def main(argv):
    src, out = argv[0], argv[1]
    roots, dry = [], False
    i = 2
    while i < len(argv):
        if argv[i] == "--root":
            roots.append(Path(argv[i + 1]))
            i += 2
            continue
        if argv[i] == "--dry-run":
            dry = True
            i += 1
            continue
        i += 1
    bpy.ops.wm.open_mainfile(filepath=src)
    if not roots:
        roots = [Path(bpy.data.filepath).resolve().parent]
    pool = {}
    for r in roots:
        if r.is_file():
            pool.setdefault(r.name, r)
            continue
        for p in r.rglob("*"):
            if p.is_file() and p.suffix.lower() in EXT:
                pool.setdefault(p.name, p)          # 先到先得：同名多处时按 --root 顺序
    fixed = missing = ok = 0
    for im in bpy.data.images:
        if im.source != 'FILE':
            continue
        cur = bpy.path.abspath(im.filepath)
        if cur and Path(cur).exists():
            ok += 1
            continue
        cand = pool.get(Path(im.filepath).name)
        if cand is None:
            missing += 1
            print("TEXMISS %s %s" % (im.name, im.filepath))
            continue
        print("TEXFIX %s -> %s" % (im.name, cand))
        fixed += 1
        if dry:
            continue
        im.filepath = str(cand)
        im.reload()
    if not dry:
        for im in bpy.data.images:
            if im.source == 'FILE' and Path(bpy.path.abspath(im.filepath)).exists():
                im.pack()
        bpy.ops.wm.save_as_mainfile(filepath=out)
    print("TEXRELINK ok=%d fixed=%d missing=%d packed=%s roots=%s"
          % (ok, fixed, missing, "no" if dry else "yes", [str(r) for r in roots]))
    return 0


if __name__ == "__main__":
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    raise SystemExit(main(a))
