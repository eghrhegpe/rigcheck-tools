# AI生成
"""shot_batch_backfill.py — 批量补 UV 热区底图（front/side/back/grid + facing sidecar）。

2026-12-05，docs/754 §二课题收口的纯数据侧：facing-aware 投影逻辑已落地
（_uv_hot_view 读 sidecar 选投影平面），但 9 件缺底图。本脚本批量调
shot_turnaround.py 渲底图+sidecar，渲完按读数 stem 重命名输出文件（应对
GLB 文件名≠读数 stem 的情形，如 朝武芳乃-私服-v4-2k vs -v4_2K）。

用法：
  python _rigcheck/shot/shot_batch_backfill.py           # dry-run 列待渲件
  python _rigcheck/shot/shot_batch_backfill.py --apply   # 真渲

**活跃性（2026-12-08 标注）**：一次性回填任务，9 件已于 2026-12-05 渲完；
当前**不是**活跃入口。若再跑 `--apply`，它会写 `tag=backfill` 的 legacy 行
（hits 里独立成一行），退役判据的「legacy 零调用」会因此卡住 —— 这是可见的，
不是静默的。真要长期跑就应迁到 spec 路径。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import registry  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, read_json, run_capture, default_asset_root, REPO_ROOT  # noqa: E402
from paths_hash import TOOL_REPO_ROOT, reports_root  # noqa: E402  报告根/工具仓根唯一事实源
HERE = TOOL_REPO_ROOT

ensure_utf8_stdio()

from core.blender_path import try_find, blender_argv  # noqa: E402  Blender 可执行文件发现的唯一实现（R9-F4，别硬编码安装路径）

SHOTS_DIR = reports_root()
ROOT_DEFAULT = REPO_ROOT  # 主仓根；平级布局（资源区在 ../rigcheck-assets）由 --root 指定


def _resolve_glb(root: Path, rel: str) -> Path:
    """ITEMS 的仓内相对路径 → `<root>/rigcheck-assets/<rel>`（物理件落点）。"""
    return default_asset_root(root) / rel


# 9 件可补（GLB 在盘、缺 front.png），来自 docs/754 §二的盘点。
# 路径为「rigcheck-assets/」下的仓内相对路径；由 --root 解析成物理路径。
ITEMS = [
    ("朝武芳乃-私服-v4-4k-pbr",
     "千恋万花-朝武芳乃/私服/生成源（tripo3d-p2）/贴图生成（4Kpbr）/朝武芳乃-私服-v4-4k.glb"),
    ("朝武芳乃-私服-v4-2k",
     "千恋万花-朝武芳乃/私服/生成源（tripo3d-p2）/贴图生成（2Kpbr）/朝武芳乃-私服-v4_2K.glb"),
    ("朝武芳乃-私服-v4-4k",
     "千恋万花-朝武芳乃/私服/生成源（tripo3d-p2）/贴图生成（4K）/朝武芳乃-私服-v4-4k.glb"),
    ("朝武芳乃-私服-v4_2K",
     "千恋万花-朝武芳乃/私服/生成源（tripo3d-p2）/贴图生成（2Kpbr）/朝武芳乃-私服-v4_2K.glb"),
    ("鞍马小春-带贴图",
     "千恋万花-鞍马小春/生成源（tripo3d-p2）/智能网格/鞍马小春-带贴图.glb"),
    ("莲-水手服三角面_带动作",
     "永不枯萎的世界与终焉之花-莲/生成源（tripo3d-p2）/原始/莲-水手服三角面_带动作.glb"),
    ("莲-水手服三角面_贴图",
     "永不枯萎的世界与终焉之花-莲/生成源（tripo3d-p2）/原始/莲-水手服三角面_贴图.glb"),
    ("独角兽_幸福乐章",
     "碧蓝航线-独角兽/幸福乐章/生成源（tripo3d-h3.1）/高精度/独角兽_幸福乐章.glb"),
    ("百可花-v2-拆件-贴图-动作",
     "闪耀星骑士-百可花/生成源（tripo3d-p2）/贴图/百可花-v2-拆件-贴图-动作.glb"),
]


def render_one(stem, glb, apply, blender) -> tuple[str, str]:
    """渲一件，返回 (status, detail)。status: OK/FAIL/SKIP"""
    outdir = str(SHOTS_DIR / ("shots_" + stem))
    glb_stem = os.path.splitext(os.path.basename(glb))[0]
    needs_rename = glb_stem != stem

    # 检查是否已有 front.png（跳过已渲的）
    front = os.path.join(outdir, stem + "_front.png")
    if os.path.isfile(front):
        return "SKIP", "已存在 front.png"

    if not apply:
        return "OK", f"dry-run（glb_stem={glb_stem}，{'需重命名' if needs_rename else '无需重命名'}）"

    # 渲：shot_turnaround 会按 GLB 文件名作 stem 写输出
    r = run_capture(blender_argv(blender, str(registry.find_script(HERE, "shot_turnaround.py")), "--glb", glb, "--outdir", outdir, exit_code="2", python_flag='--python'), timeout=120)
    if r.returncode != 0:
        # 抓关键错误行
        err_lines = [ln for ln in r.stderr.splitlines()
                     if "Error" in ln or "Traceback" in ln or "SHOT" in ln]
        return "FAIL", f"rc={r.returncode}: {'; '.join(err_lines[:3])}"

    # 检查实际输出文件
    written = os.listdir(outdir) if os.path.isdir(outdir) else []
    front_png = os.path.join(outdir, glb_stem + "_front.png")
    if not os.path.isfile(front_png):
        return "FAIL", f"shot_turnaround 未产出 {glb_stem}_front.png（目录: {written[:5]}）"

    # 这条路径也调用 shot_turnaround：不记账的话退役判据的「零调用」就只覆盖 cmd_shots
    try:
        import shot as _S
        _S.record_hit(glb, mode="eevee", outdir=outdir, tag="backfill", grid=False,
                      rendered_by=_S.render_token([str(registry.find_script(HERE, "shot_turnaround.py"))]))
    except Exception as _e:
        print(f"SPEC_HIT_SKIP {_e}")

    # 若 GLB 文件名≠读数 stem，重命名输出
    if needs_rename:
        for f in os.listdir(outdir):
            if f.startswith(glb_stem):
                old_fp = os.path.join(outdir, f)
                new_name = f.replace(glb_stem, stem, 1)
                new_fp = os.path.join(outdir, new_name)
                os.rename(old_fp, new_fp)

    # 读 sidecar 披露 facing 来源
    sidecar_fp = os.path.join(outdir, stem + "_facing.json")
    sidecar = read_json(sidecar_fp) if os.path.isfile(sidecar_fp) else {}
    facing_src = sidecar.get("source", "?")
    facing_axis = sidecar.get("blender_axis", "?")

    return "OK", f"{facing_axis} ({facing_src})" + (" [已重命名]" if needs_rename else "")


def main(argv=None):
    ap = argparse.ArgumentParser(description="批量补 UV 热区底图（dry-run 默认）")
    ap.add_argument("--apply", action="store_true", help="真正渲图（默认 dry-run）")
    ap.add_argument("--root", default=str(ROOT_DEFAULT),
                    help="主仓根（资源区仓在 <root>/rigcheck-assets 时；平级布局要传对）")
    a = ap.parse_args(argv)

    blender = try_find()
    if not blender:
        print("× 找不到 Blender（设 RIGCHECK_BLENDER 或进 PATH，blender_path.try_find）")
        return 1

    root = Path(a.root)
    glbs = [_resolve_glb(root, rel) for _stem, rel in ITEMS]

    print(f"批量补热区底图: {len(ITEMS)} 件（root={root}）"
          + ("（--apply 渲图）" if a.apply else "（dry-run）"))
    print()

    ok = fail = skip = 0
    low_conf = []
    for (stem, _rel), glb in zip(ITEMS, glbs):
        if not glb.is_file():
            print(f"  x {stem:<30} GLB 不存在: {glb}")
            fail += 1
            continue

        status, detail = render_one(stem, str(glb), a.apply, blender)
        mark = {"OK": "OK", "FAIL": "x ", "SKIP": "- "}[status]
        print(f"  {mark} {stem:<30} {detail}")

        if status == "OK":
            ok += 1
            if "default(" in detail or "AMBIGUOUS" in detail:
                low_conf.append(stem)
        elif status == "FAIL":
            fail += 1
        else:
            skip += 1

    print()
    print(f"完成: OK={ok} FAIL={fail} SKIP={skip}")
    if low_conf:
        print(f"\n警告: {len(low_conf)} 件 facing 判定可能不可靠（沿用惯例/AMBIGUOUS），需目检:")
        for s in low_conf:
            print(f"  - {s}")
        print("  目检方法: 看 front.png 是正脸还是侧/背面，若不对则用 shot_turnaround --front-axis 重渲")

    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
