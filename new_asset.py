# -*- coding: utf-8 -*-
"""new_asset.py — 一键建资产：按规范模板在仓库根脚手架新角色（142/E6，viewer F10）。

    python _rigcheck\\new_asset.py 千恋万花-新角色 [--series 千恋万花] [--outfit 常服] [--dry]

为什么存在：新角色进门第一步（建目录、开槽位、写阶段指针）此前纯手工——
目录建歪一个槽位，138 的「按路径找图」就永远猜不到（119 调研：refs 三层权威全靠位置）。
本脚本把 AGENTS 文件路径约定 + docs/138 槽位目录 + docs/148/002 §11.1.1 生成源命名固化成一次 mkdir。

建什么（全部 = 138/124 既有约定的模板化，零新约定）：
    <角色>/说明.md                      指针「当前阶段：S0」+ 目录表骨架（docslint 认账）+ 计划块（E7）
    <角色>/参考图/原始立绘/  手办图/    槽位目录（views/{front,left,right,back,tpose}）
    <角色>/生成源（待定）/                生成件落件位（148/002 §11.1.1：层一常量 `生成源（<端>-<版本>）`，
                                          占位名故意带「待定」逼进门后按实际生成端改名）
    <角色>/.work/                       试验位（.gitignore 已有 .work 排除）
交付件不在资源区建：成品区 `rigcheck-dist/<角色>/<服装>/绑定工作区（<生成线>）/`，首次 deliver 时落（docs/740）。
不建 asset.json——manifest.py 出库时生成，status 由事实推导，手填即违规（AGENTS 目录约定）。

生成源三层（docs/148 / 002 §11.1.1，取代 124 格式前缀目录名）：
    层一 `生成源（<端>-<版本>）/`  强制常量，括号内只写生成端+版本，格式/档位都不进
    层二 `智能网格/` `高精度/` `原始/`  多来源/多选项才建（贴生成界面真实选项名）
    层三 `v1..vN/`                 多变体才建（119 §五：四版全留）
建账默认只落**扁平层一**占位（单来源单选项资产多数如此）；`--source` 已知端+版本则直接落名免进门改名。
不预建层二/层三——空壳二级会让「多变体」误判，等生成件进门按实际选项/变体再建。

计划块（docs/142/E7）：创建时把「意图」记进说明.md——目标精度/拓扑（高精 vs 智能网格，148 层二选项名）、
打算存几套服饰、导出格式、自由备注。这是**计划不是读数**（纯散文，不带 auto:/fact: 记号，
docgen/doctor 不解析它），定位同 known_limits：声明性意图，与「由事实推导的 status」划清界限。
价值排序（119/138）：多服饰 > 精度目标 > 导出格式；多服饰决定目录拓扑（服装层 <outfit>/参考图/），
精度目标决定进门走不走本地 remesh（116：生成端贴图可用就别 remesh），格式现钉死 GLB+.blend 仅登记。

红线（docs/141 §三）：结构可写（本脚本=结构）、测量不可写（不碰任何读数）。
已存在则整链拒绝（幂等交给跑过的目录，不在这里覆盖）。
"""
import slots as SLOTS

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # 仓库根（工具在 _rigcheck/ 里）


def default_asset_root() -> Path:
    """新角色默认落点 = 资源区仓 rigcheck-assets（12-04 六仓口径修正）。

    此前默认 ROOT（主仓），但主仓 .gitignore 白名单只收 md/json —— 参考图的
    .gitkeep 与生成源字节全被吃掉，且紧接着跑 genintake 落点自检会被拦。
    嵌套 B（仓内 rigcheck-assets）优先，平级 A（../rigcheck-assets）次之；
    两者都不在时仍指嵌套位，让下面的落点校验报出「不在 git 仓内」而非静默建歪。
    """
    for cand in (ROOT / "rigcheck-assets", ROOT.parent / "rigcheck-assets"):
        if cand.is_dir():
            return cand
    return ROOT / "rigcheck-assets"


def check_asset_root(root: Path) -> None:
    """落点自检（12-04）：只认资源区仓，防新角色建进主仓被 gitignore 静默吃掉。

    认仓名或 remote（与 genintake._check_landing 同一口径），不解析 git 输出里的
    中文路径（Git 会加引号转义），只看退出码与原文。dry 也拦——预览一个错落点
    比不预览更误导。
    """
    import subprocess

    def _git(args, cwd):
        try:
            p = subprocess.run(["git", *args], cwd=str(cwd), text=True,
                               capture_output=True, encoding="utf-8", errors="replace")
            return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()
        except OSError as exc:
            return 127, "", str(exc)

    rc, top, err = _git(["rev-parse", "--show-toplevel"], root)
    if rc != 0:
        raise SystemExit(f"[new-asset] 落点校验：{root} 不在 git 仓内（{err}）。"
                         "新角色必须建在资源区仓 rigcheck-assets 下（先按 REPO_MAP bootstrap clone）。")
    top = Path(top).resolve()
    rc, url, _ = _git(["config", "--get", "remote.origin.url"], top)
    if "rigcheck-assets" not in top.name.lower() and "rigcheck-assets" not in url.lower():
        raise SystemExit(f"[new-asset] 落点校验：当前仓 {top}（remote={url or '无'}）不是资源区 "
                         "rigcheck-assets。参考图/生成源放这里会被 gitignore 吃掉，"
                         "genintake 也会拦——新角色请建在资源区。")


VIEW_SLOTS = ("front", "left", "right", "back", "tpose")

TPL_SHUOMING = """# {name}

**当前阶段：S0（刚建账，等生成件进门）。**
本目录由 `new_asset.py` 脚手架（docs/142/E6）。进门三件事：
① 立绘进 `参考图/原始立绘/`，炼手办图进 `参考图/手办图/`（教程 `011` §2.2 / `405` 口径）；
② 生成件落 `生成源（{source_ph}）/`：已知名就把「{source_ph}」改成实际生成端-版本，未知名进门后按 148/002 §11.1.1 改；
③ 生成件进门登记走一条命令：`python _rigcheck\\run.py genintake {name} --zip <包/文件/通配> --root <资源区仓>`
   （资产在资源区仓，`--root` 必传：嵌套布局 B 传 `rigcheck-assets`，平级 A 传 `../rigcheck-assets`；
    不传会被 genintake 落点校验拦下。解包改名+逐件体检+两两Δ+变体页刷新，`docs/705`；
    单件复检才用 `run.py rigfit <obj>`）。
出库走 `run.py deliver --poses`（AGENTS 出库路径；`--poses` 必带）。

## 下一步

S0 → S1：补参考图槽位 → 生成件 `run.py genintake` 登记进门（含 rigfit 预检，`docs/705`）。

## 目录表

| 目录 | 内容 |
|---|---|
| `参考图/` | 原始立绘 / views×{nviews} / 手办图 槽位（138 三层权威） |
| `生成源（{source_ph}）/` | 生成件落件位（进门按实际生成端-版本改名，`148`/`002 §11.1.1`） |

交付件不落本目录：成品区 `rigcheck-dist/{name}/`（权威 `asset.json` + S4–S6 说明 + `<服装>/绑定工作区（<生成线>）/`，`docs/740`）。

## 计划（建账时登记 · 非读数）

- 目标精度/拓扑：{target}
- 服饰策略：{outfit_plan}
- 导出格式：{fmt}
- 备注：{plan}
"""


def source_ok(source: str):
    """生成源括号内容规范：拒路径注入与特殊字符（E7/P1：--source 直接拼进目录名）。"""
    if not source:
        return "source 不能为空"
    if any(c in source for c in ("/", "\\", "..", ":", "*", "?", "<", ">", "|", '"')):
        return "source 不能含路径分隔符或特殊字符"
    if len(source) > 40:
        return "source 过长（>40 字符，生成端-版本应精简）"
    return None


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


def sanitize_text(text: str, max_len: int = 200) -> str:
    """计划块自由文本净化（E7/P1）：防 docgen 记号注入 + 长度截断。
    剥离 auto:/fact: 记号括号、尖括号、反引号，保留纯中文/英文/数字/常用标点。"""
    import re as _re
    # 剥 HTML 注释（docgen 记号载体）
    text = _re.sub(r"<!--.*?-->", "", text, flags=_re.DOTALL)
    # 剥尖括号内容（防 <script>/<img> 等）
    text = _re.sub(r"<[^>]*>", "", text)
    # 剥反引号（防 markdown 代码块）
    text = text.replace("`", "'")
    # 长度截断
    if len(text) > max_len:
        text = text[:max_len] + "…"
    return text.strip()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("name", help="资产目录名，如 千恋万花-新角色")
    ap.add_argument("--series", default=None, help="系列名（仅记录进说明.md，不改目录名）")
    ap.add_argument("--outfit", default=None, help="首套服装名：服装层=参考图槽位放进 <outfit>/参考图/（138）")
    ap.add_argument("--target", default=None, help="目标精度/拓扑：如 高精度 / 智能网格（148 层二选项名，登记进计划块）")
    ap.add_argument("--format", default=None, help="导出格式：如 GLB+.blend（登记用，现管线基本钉死）")
    ap.add_argument("--multi", action="store_true", help="打算存多套服饰（登记进计划块；决定后续加服装层）")
    ap.add_argument("--plan", default=None, help="自由备注（计划块一行，散文）")
    ap.add_argument("--source", default=None, help="已知生成端-版本：如 tripo3d-p2 / 混元3d-3.0。给了就落 生成源（<它>）/，免进门改名（148 层一）")
    ap.add_argument("--root", default=str(default_asset_root()),
                    help="资产根（默认探测资源区 rigcheck-assets；嵌套 B / 平级 A 都认）")
    ap.add_argument("--dry", action="store_true", help="只打印将建什么，不落盘")
    a = ap.parse_args(argv)

    root = Path(a.root).resolve()
    check_asset_root(root)          # 建目录前拦：放主仓会被 gitignore 吃掉 + genintake 也会拦

    bad = slug_ok(a.name, a.series)
    if bad:
        sys.exit(f"拒绝：{bad}")
    if a.source:
        bad = source_ok(a.source)
        if bad:
            sys.exit(f"拒绝：{bad}")
    base = Path(a.root).resolve() / a.name
    if base.exists():
        sys.exit(f"拒绝：{base} 已存在（脚本不覆盖、不合并；要补槽位请手动建）")

    refroot = base / (f"{a.outfit}/参考图" if a.outfit else "参考图")
    slots = [refroot / "原始立绘", refroot / "手办图"] + [refroot / "views" / v for v in VIEW_SLOTS]
    source_ph = a.source or "待定"          # 层一括号内容：已知生成端-版本则直接落名（148/002 §11.1.1）
    srcdir = base / f"生成源（{source_ph}）"
    dirs = slots + [srcdir, base / SLOTS.WORKDIR]

    tag = "[dry] " if a.dry else ""
    for d in dirs:
        print(f"{tag}mkdir {d.relative_to(Path(a.root).resolve())}")
    print(f"{tag}write {a.name}/说明.md")
    print(f"{tag}（不建 asset.json——deliver 时由 manifest.py 生成）")
    if a.dry:
        return 0

    for d in dirs:
        d.mkdir(parents=True, exist_ok=False)
    outfit_plan = "多套（建账即声明，后续按 138 加服装层）" if a.multi else "暂定单套"
    shuming = base / "说明.md"
    shuming.write_text(
        TPL_SHUOMING.format(
            name=a.name, nviews=len(VIEW_SLOTS), source_ph=source_ph,
            target=sanitize_text(a.target) if a.target else "未定（进门 rigfit 前先定：高精 vs 智能网格，148 层二选项）",
            outfit_plan=outfit_plan + (f"（首套：{a.outfit}）" if a.outfit else ""),
            fmt=sanitize_text(a.format) if a.format else "GLB + .blend（交付腿现钉死，OBJ 仅交换）",
            plan=sanitize_text(a.plan) if a.plan else "—"),
        encoding="utf-8")
    # .gitkeep 保空槽位目录存活（git 只收 *.md/asset.json——目录靠说明.md 与 keep 文件表意；
    # 槽位目录进不进库不重要，重要的是盘上有位置，138 按路径找图）
    for d in slots:
        (d / ".gitkeep").write_text("", encoding="utf-8")
    print(f"\n建成 {base}")
    print(f"下一步（viewer F10 跳转同此）：\n"
          f"  1) 立绘放入 {refroot.relative_to(Path(a.root).resolve()) / '原始立绘'}/，跑 "
          f"python _rigcheck\\manifest.py --ref-art <路径> 登记（或控制台「转正」按钮）\n"
          f"  2) 生成件落 {srcdir.relative_to(Path(a.root).resolve())}/"
          f"{'（已按 --source 落名）' if a.source else '，进门按实际生成端-版本改名（148/002 §11.1.1）'}\n"
          f"  3) python _rigcheck\\run.py status . && python _rigcheck\\viewer_serve.py")
    return 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
