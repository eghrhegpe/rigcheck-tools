# -*- coding: utf-8 -*-
"""new_asset.py — 一键建资产：按规范模板在仓库根脚手架新角色（142/E6，viewer F10）。

    python _rigcheck\\new_asset.py 千恋万花-新角色 [--series 千恋万花] [--outfit 常服] [--dry]

为什么存在：新角色进门第一步（建目录、开槽位、写阶段指针）此前纯手工——
目录建歪一个槽位，138 的「按路径找图」就永远猜不到（119 调研：refs 三层权威全靠位置）。
本脚本把 AGENTS 文件路径约定 + docs/138 槽位目录 + docs/124 命名规范固化成一次 mkdir。

建什么（全部 = 138/124 既有约定的模板化，零新约定）：
    <角色>/说明.md                      指针「当前阶段：S0」+ 目录表骨架（docslint 认账）
    <角色>/参考图/原始立绘/  手办图/    槽位目录（views/{front,left,right,back,tpose}）
    <角色>/obj原始模型（待命名）/        白模落件位（124 规范：目录名要写 生成端-版本，
                                          占位名故意带「待命名」逼进门后改名）
    <角色>/绑定成品/  <角色>/.work/     交付位 / 试验位（.gitignore 已有 .work 排除）
不建 asset.json——manifest.py 出库时生成，status 由事实推导，手填即违规（AGENTS 目录约定）。

红线（docs/141 §三）：结构可写（本脚本=结构）、测量不可写（不碰任何读数）。
已存在则整链拒绝（幂等交给跑过的目录，不在这里覆盖）。
"""
import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # 仓库根（工具在 _rigcheck/ 里）

VIEW_SLOTS = ("front", "left", "right", "back", "tpose")

TPL_SHUOMING = """# {name}

**当前阶段：S0（刚建账，等生成件进门）。**
本目录由 `new_asset.py` 脚手架（docs/142/E6）。进门三件事：
① 立绘进 `参考图/原始立绘/`，炼手办图进 `参考图/手办图/`（教程 `011` §2.2 / `405` 口径）；
② 生成件落 `obj原始模型（{{生成端}}-{{版本}}）/` 并把占位目录改名（`124` 命名规范）；
③ `python _rigcheck\\run.py rigfit <obj>` + `python _rigcheck\\variant_scan.py --asset {name}` 登记。
出库走 `run.py deliver --poses`（AGENTS 出库路径；`--poses` 必带）。

## 下一步

S0 → S1：补参考图槽位 → 生成/进门 → `rigfit` 预检。

## 目录表

| 目录 | 内容 |
|---|---|
| `参考图/` | 原始立绘 / views×{nviews} / 手办图 槽位（138 三层权威） |
| `obj原始模型（待命名）/` | 生成件白模落件位（进门按 124 改名） |
| `绑定成品/` | 各环节较好一版 .blend/.glb（出库指针从这里取） |
"""


def slug_ok(name: str, series: str):
    """目录名规范：`<系列>-<角色>`，拒路径注入与保留前缀。"""
    if not name or name != name.strip():
        return "名字两端不能留空白"
    if any(s in name for s in ("/", "\\", "..", ":")):
        return "名字不能含路径分隔符"
    if name.startswith(("_", ".")):
        return "下划线/点开头是工具区/隐藏目录保留前缀"
    if name.split(os.sep)[0] in ("docs", "sandbox"):
        return "不能落进非资产目录"
    if "-" not in name and not series:
        return "目录名应为 `<系列>-<角色>`（或给 --series）"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", help="资产目录名，如 千恋万花-新角色")
    ap.add_argument("--series", default=None, help="系列名（仅记录进说明.md，不改目录名）")
    ap.add_argument("--outfit", default=None, help="首套服装名：服装层=参考图槽位放进 <outfit>/参考图/（138）")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--dry", action="store_true", help="只打印将建什么，不落盘")
    a = ap.parse_args()

    bad = slug_ok(a.name, a.series)
    if bad:
        sys.exit(f"拒绝：{bad}")
    base = Path(a.root).resolve() / a.name
    if base.exists():
        sys.exit(f"拒绝：{base} 已存在（脚本不覆盖、不合并；要补槽位请手动建）")

    refroot = base / (f"{a.outfit}/参考图" if a.outfit else "参考图")
    slots = [refroot / "原始立绘", refroot / "手办图"] + [refroot / "views" / v for v in VIEW_SLOTS]
    dirs = slots + [base / "obj原始模型（待命名）", base / "绑定成品", base / ".work"]

    tag = "[dry] " if a.dry else ""
    for d in dirs:
        print(f"{tag}mkdir {d.relative_to(Path(a.root).resolve())}")
    print(f"{tag}write {a.name}/说明.md")
    print(f"{tag}（不建 asset.json——deliver 时由 manifest.py 生成）")
    if a.dry:
        return 0

    for d in dirs:
        d.mkdir(parents=True, exist_ok=False)
    shuming = base / "说明.md"
    shuming.write_text(
        TPL_SHUOMING.format(name=a.name, nviews=len(VIEW_SLOTS)), encoding="utf-8")
    # .gitkeep 保空槽位目录存活（git 只收 *.md/asset.json——目录靠说明.md 与 keep 文件表意；
    # 槽位目录进不进库不重要，重要的是盘上有位置，138 按路径找图）
    for d in slots:
        (d / ".gitkeep").write_text("", encoding="utf-8")
    print(f"\n建成 {base}")
    print(f"下一步（viewer F10 跳转同此）：\n"
          f"  1) 立绘放入 {refroot.relative_to(Path(a.root).resolve()) / '原始立绘'}/，跑 "
          f"python _rigcheck\\manifest.py --ref-art <路径> 登记（或控制台「转正」按钮）\n"
          f"  2) 生成件落 obj原始模型（待命名）/ 后按 124 改名\n"
          f"  3) python _rigcheck\\run.py status . && python _rigcheck\\viewer_serve.py")
    return 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
