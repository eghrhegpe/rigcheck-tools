"""tex_pack_textures.py — 把绑定工程的贴图打包进 blend（成品自包含，不再依赖资产仓布局）

**为什么存在**（2026-12-05 实测）：`rigcheck-dist` 的 19 个工程 blend 里，8 个引着生成源
的相对路径（`//../../生成源（tripo-p2）/智能网格/x.jpg`）。搬到 dist 后兄弟目录不存在，
`bpy.data.images[..].size == (0,0)`，Blender 按**洋红**渲——任何机器 clone 了 dist 也渲不出
贴图，除非旁边正好有一份 `rigcheck-assets`。打包把贴图塞进 blend，clone 即能渲。

**判据**：
  · 只包**能解析到文件**的图；解析不到的（Windows temp / 已删的 `_副本_副本` 版本）不猜，
    留缺并在报表里逐条报出来——打包不制造假绿；
  · 已经 packed 的图跳过，不重复膨胀；
  · `--apply` 重存后**回读校验**：图数量不变、能解析的图全部变成 packed，任一不满足即报失败。

**用法**（必须在 Blender 里跑，依赖 bpy）：
    blender -b --factory-startup --python _rigcheck/tex/tex_pack_textures.py -- --dry-run
    blender -b --factory-startup --python _rigcheck/tex/tex_pack_textures.py -- --apply
    blender -b --factory-startup --python _rigcheck/tex/tex_pack_textures.py -- --apply --only 丛雨

`--dry-run` 出「现体积 / 可打包体积 / 缺图数」三列，不动盘；`--apply` 原路径重存。
资产生效范围默认 `<repo>/rigcheck-dist`，可用 `RIGCHECK_DIST` 覆盖。
"""
import glob
import os
import sys

import bpy

import os as _os, sys as _sys
_SCRIPT_DIR = _os.path.dirname(_os.path.abspath(__file__))
_ROOT = _os.path.dirname(_SCRIPT_DIR)
for _p in (_ROOT, _SCRIPT_DIR):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
from riglib import argv_after_dashdash  # noqa: E402

HERE = _ROOT
from tools.viewer import render_common   # noqa: E402  （relink_missing_images：先接链再判断能不能包）

_SCRIPT_ROOTS = os.path.dirname(HERE)   # 主仓根


def _opt(argv, name):
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def _file_images():
    return [i for i in bpy.data.images if i.source == "FILE"]


def _resolvable(img) -> bool:
    p = bpy.path.abspath(img.filepath) if img.filepath else ""
    return bool(p) and os.path.isfile(p)


def census(blend: str) -> dict:
    """打开一个 blend，接链后统计：现体积 / 待打包张数与体积 / 缺图清单。"""
    bpy.ops.wm.open_mainfile(filepath=blend)
    before = os.path.getsize(blend)
    render_common.relink_missing_images(verbose=False)
    imgs = _file_images()
    todo = [i for i in imgs if not i.packed_file and _resolvable(i)]
    missing = [i.filepath for i in imgs if 0 in tuple(i.size)]
    mb = sum(os.path.getsize(bpy.path.abspath(i.filepath)) for i in todo) / 2 ** 20
    return {"blend": blend, "before": before / 2 ** 20, "todo": len(todo),
            "mb": mb, "missing": missing, "total": len(imgs)}


def apply_pack(blend: str) -> dict:
    """打包并原路径重存，回读校验。返回 {'ok': bool, 'after': MB, 'reason': str}。"""
    c = census(blend)
    if not c["todo"]:
        return {"ok": True, "after": c["before"], "reason": "无可打包图（已 packed 或缺件）"}
    n_before = len(_file_images())
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    # 回读校验：件数不变 + 能解析的图全部 packed（不许只写成功一半）
    bpy.ops.wm.open_mainfile(filepath=blend)
    imgs = _file_images()
    loose = [i.filepath for i in imgs if not i.packed_file and _resolvable(i)]
    if len(imgs) != n_before:
        return {"ok": False, "after": os.path.getsize(blend) / 2 ** 20,
                "reason": f"图数量变了 {n_before}→{len(imgs)}"}
    if loose:
        return {"ok": False, "after": os.path.getsize(blend) / 2 ** 20,
                "reason": f"{len(loose)} 张仍未被包（如 {loose[0]}）"}
    return {"ok": True, "after": os.path.getsize(blend) / 2 ** 20, "reason": ""}


def main(argv=None) -> int:
    argv = argv_after_dashdash() if argv is None else argv
    apply = "--apply" in argv
    only = _opt(argv, "--only")
    root = os.environ.get("RIGCHECK_DIST") or os.path.join(_SCRIPT_ROOTS, "rigcheck-dist")
    files = sorted(glob.glob(os.path.join(root, "**", "*.blend"), recursive=True))
    if only:
        files = [f for f in files if only in f]
    if not files:
        print(f"× 没有找到 blend（root={root}，only={only}）")
        return 1

    rows, bad, tot_before, tot_after = [], 0, 0.0, 0.0
    for f in files:
        c = census(f)
        rel = os.path.relpath(f, root)
        if apply and c["todo"]:
            r = apply_pack(f)
            after = r["after"]
            if not r["ok"]:
                bad += 1
                print(f"× {rel}：{r['reason']}")
        else:
            after = c["before"]
        if c["missing"]:
            for m in c["missing"]:
                print(f"  [缺] {rel} → {m}")
        rows.append((rel, c["before"], c["todo"], c["mb"], after))
        tot_before += c["before"]
        tot_after += after

    print(f"\n{'工程':52s}{'现MB':>8s}{'待包':>5s}{'贴图MB':>9s}{'重存后MB':>10s}")
    for rel, b, n, mb, a in rows:
        print(f"{rel[:50]:52s}{b:8.1f}{n:5d}{mb:9.1f}{a:10.1f}")
    print(f"\n合计 {len(rows)} 个工程：{tot_before:.0f} MB → {tot_after:.0f} MB"
          f"（{'已打包' if apply else 'dry-run，未动盘'}）")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
