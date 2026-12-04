# AI生成
"""batch_shots_backfill.py — 批量补 UV 热区底图（front/side/back/grid + facing sidecar）。

2026-12-05，docs/754 §二课题收口的纯数据侧：facing-aware 投影逻辑已落地
（_uv_hot_view 读 sidecar 选投影平面），但 9 件缺底图。本脚本批量调
shot_turnaround.py 渲底图+sidecar，渲完按读数 stem 重命名输出文件（应对
GLB 文件名≠读数 stem 的情形，如 朝武芳乃-私服-v4-2k vs -v4_2K）。

用法：
  python _rigcheck/batch_shots_backfill.py           # dry-run 列待渲件
  python _rigcheck/batch_shots_backfill.py --apply   # 真渲
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

# Blender 5.2 安装路径（本机实测，AGENTS 规定本机已有 blender）
BLENDER = r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
SHOT_SCRIPT = str(HERE / "shot_turnaround.py")

# 9 件可补（GLB 在盘、缺 front.png），来自上轮盘点
ITEMS = [
    ("朝武芳乃-居家服-v4_4K",
     r"D:\GameDev\assets-3d-model\rigcheck-assets\千恋万花-朝武芳乃\私服\生成源（tripo3d-p2）\贴图生成（4Kpbr）\朝武芳乃-居家服-v4_4K.glb"),
    ("朝武芳乃-私服-v4-2k",
     r"D:\GameDev\assets-3d-model\rigcheck-assets\千恋万花-朝武芳乃\私服\生成源（tripo3d-p2）\贴图生成（2Kpbr）\朝武芳乃-私服-v4_2K.glb"),
    ("朝武芳乃-私服-v4-4k",
     r"D:\GameDev\assets-3d-model\rigcheck-assets\千恋万花-朝武芳乃\私服\生成源（tripo3d-p2）\贴图生成（4K）\朝武芳乃-私服-v4-4k.glb"),
    ("朝武芳乃-私服-v4_2K",
     r"D:\GameDev\assets-3d-model\rigcheck-assets\千恋万花-朝武芳乃\私服\生成源（tripo3d-p2）\贴图生成（2Kpbr）\朝武芳乃-私服-v4_2K.glb"),
    ("鞍马小春-带贴图",
     r"D:\GameDev\assets-3d-model\rigcheck-assets\千恋万花-鞍马小春\生成源（tripo3d-p2）\智能网格\鞍马小春-带贴图.glb"),
    ("莲-水手服三角面_带动作",
     r"D:\GameDev\assets-3d-model\rigcheck-assets\永不枯萎的世界与终焉之花-莲\生成源（tripo3d-p2）\原始\莲-水手服三角面_带动作.glb"),
    ("莲-水手服三角面_贴图",
     r"D:\GameDev\assets-3d-model\rigcheck-assets\永不枯萎的世界与终焉之花-莲\生成源（tripo3d-p2）\原始\莲-水手服三角面_贴图.glb"),
    ("独角兽_幸福乐章",
     r"D:\GameDev\assets-3d-model\rigcheck-assets\碧蓝航线-独角兽\幸福乐章\生成源（tripo3d-h3.1）\高精度\独角兽_幸福乐章.glb"),
    ("百可花-v2-拆件-贴图-动作",
     r"D:\GameDev\assets-3d-model\rigcheck-assets\闪耀星骑士-百可花\生成源（tripo3d-p2）\贴图\百可花-v2-拆件-贴图-动作.glb"),
]


def render_one(stem: str, glb: str, apply: bool) -> tuple[str, str]:
    """渲一件，返回 (status, detail)。status: OK/FAIL/SKIP"""
    outdir = str(HERE / "reports" / ("shots_" + stem))
    glb_stem = os.path.splitext(os.path.basename(glb))[0]
    needs_rename = glb_stem != stem

    # 检查是否已有 front.png（跳过已渲的）
    front = os.path.join(outdir, stem + "_front.png")
    if os.path.isfile(front):
        return "SKIP", "已存在 front.png"

    if not apply:
        return "OK", f"dry-run（glb_stem={glb_stem}，{'需重命名' if needs_rename else '无需重命名'}）"

    # 渲：shot_turnaround 会按 GLB 文件名作 stem 写输出
    r = subprocess.run(
        [BLENDER, "-b", "--python", SHOT_SCRIPT, "--",
         "--glb", glb, "--outdir", outdir],
        capture_output=True, text=True, timeout=120
    )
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
    sidecar = json.load(open(sidecar_fp, encoding="utf-8")) if os.path.isfile(sidecar_fp) else {}
    facing_src = sidecar.get("source", "?")
    facing_axis = sidecar.get("blender_axis", "?")

    return "OK", f"{facing_axis} ({facing_src})" + (" [已重命名]" if needs_rename else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真正渲图（默认 dry-run）")
    a = ap.parse_args()

    print(f"批量补热区底图: {len(ITEMS)} 件" + ("（--apply 渲图）" if a.apply else "（dry-run）"))
    print()

    ok = fail = skip = 0
    low_conf = []
    for stem, glb in ITEMS:
        if not os.path.isfile(glb):
            print(f"  x {stem:<30} GLB 不存在: {glb}")
            fail += 1
            continue

        status, detail = render_one(stem, glb, a.apply)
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
