# -*- coding: utf-8 -*-
"""ref_audit.py — 参考图（立绘/三视图）分区体检，只读、不动盘（2026-12-03）。

**为什么单独一份**：`layout_audit` 管的是「槽位在不在、在资产级还是服装级」，管不到
「参考图里面这几张图各自是什么角色」。图生 3D 的输入不是「好看的立绘」，而是
**同姿势、同比例、拆成单张的三视图**（Tripo 一次最多 4 张，且官方明确说不要把正面的
T-pose 和放松站姿的侧面混用）；绑骨要的姿势是 A/T-pose、两手空空、没有披风长袖。
把权威立绘直接当生成输入，模型会把动态姿势和手持物一起烘进网格，绑定必然出问题。

所以这里判四件事：
    N1 权威源立绘/ 恰好 1 张        —— 多于 1 张 = 还没做选择，AI 不知道喂哪张
    N2 三视图输入源/ 是拆开的单张   —— 里面出现「三视图.png」这种合集 = 上传方式错了
    N3 生成输入位不许指向非输入区   —— views/character_art 不能指到 整件三视图/分件图/补充参考/选稿池
    N4 参考图/ 下的目录名在白名单   —— 旧名（原始立绘、views）报「待改名」，怪名字直接报

旧名一律**容忍读取**（`原始立绘` 当 `权威源立绘` 数、`views` 当 `三视图输入源` 用），
这样改名前就能拿到一份真实的缺口清单，而不是等改完才发现谁违规。

跑法：
    python ref_audit.py D:\\GameDev\\assets-3d-model --json out.json
    python ref_audit.py <root> --plan        # 只出「改名 + 指针改写」清单
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import ensure_utf8_stdio, read_json, write_json  # noqa: E402

import json
import sys
from pathlib import Path

from infrastructure.registry import slots
from rigcheck_util import ledger_path, auto_bind_root  # 账本权威在 dist（2026-12-03）

# ── 新分区名（本文件是它们的单一事实源） ──────────────────────────────────
ART = "权威源立绘"           # 游戏原生立绘，1 张，只做核对，不当生成输入
ART_OLD = "原始立绘"         # 旧名，容忍
VIEW = "三视图输入源"         # 真正喂给图生 3D 的单张视图
VIEW_OLD = "views"           # 旧名，容忍
SHEET = "整件三视图"          # 合成合集，给人看/校验
PARTS = "分件图"             # 头/身体/部件，提高局部精度
EXTRA = "补充参考"            # 手办图、细节特写、表情、其他角度
POOL = "选稿池"              # 选服装阶段的候选立绘（资产级）
NON_INPUT = (SHEET, PARTS, EXTRA, POOL, ART, ART_OLD)
KNOWN_SUBDIRS = (ART, ART_OLD, VIEW, VIEW_OLD, SHEET, PARTS, EXTRA, POOL, "手办图", "三视图",
                 "tpose", "t-pose", "设定集")   # 设定集：资产级资料页，若下沉进参考图也不算怪名；选稿池：选服装阶段候选
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp")


def _imgs(d: Path) -> list:
    return sorted(p for p in d.iterdir() if p.is_file() and p.suffix.lower() in IMG_EXT)


def _dirs(d: Path) -> list:
    return sorted(p for p in d.iterdir() if p.is_dir())


def is_outfit(d: Path) -> bool:
    """一级目录是不是服装层：子项里有 参考图 / 生成源* / 绑定*。"""
    if d.name.startswith((".", "_")):
        return False
    for x in d.iterdir():
        if not x.is_dir():
            continue
        if x.name == slots.REF or x.name.startswith(slots.GEN_SRC) or slots.is_deliver_dir(x.name):
            return True
    return False


def _refs(ad: Path) -> dict:
    p = ledger_path(ad, auto_bind_root(ad.parent))   # 账本可能在 dist（2026-12-03）
    if not p.is_file():
        return {}
    try:
        return read_json(p).get("refs") or {}
    except Exception:
        return {}


def _views_of(refs: dict, outfit: str) -> dict:
    return ((refs.get("outfits") or {}).get(outfit) or {}).get("views") or {}


def _art_of(refs: dict, outfit: str) -> str:
    o = (refs.get("outfits") or {}).get(outfit) or {}
    return o.get("character_art") or ""


def audit_ref(d: Path, refs: dict, outfit: str, add, asset_level: bool = False) -> None:
    ref = d / slots.REF
    if not ref.is_dir():
        if not asset_level:
            add("N1", "服装层没有 参考图/：生成输入无处可放", "hard")
        return
    subs = {x.name: x for x in _dirs(ref)}

    # N4 目录名白名单（先判，后面的统计才知道读的是新名还是旧名）
    for name, p in subs.items():
        if name not in KNOWN_SUBDIRS:
            add("N4", f"参考图/{name}/ 不是已知分区（{name}）；候选/其它角度应进 选稿池/ 或 补充参考/", "soft")
    flat = _imgs(ref)
    if flat:
        add("N1", f"参考图/ 根下平铺 {len(flat)} 张图（{', '.join(x.name for x in flat[:3])}…）：没有分区，AI 分不清那张是输入", "hard")

    art_dir = subs.get(ART) or subs.get(ART_OLD)
    if art_dir is None:
        add("N1", "缺 权威源立绘/：配色与花纹失去权威对照", "hard")
    else:
        pics = _imgs(art_dir)
        n = len(pics)
        if n == 0:
            add("N1", f"{art_dir.name}/ 是空的", "hard")
        elif n > 1:
            # 同服装多张是允许的：AI 生成时挑一张，其余当备用视角（正视图遮手臂时用侧身）。
            # 脚本不替人删图，只钉住「挑的是哪张」可复核。
            ptr = _art_of(refs, outfit) if not asset_level else (refs.get("character_art") or "")
            if not ptr and not asset_level:
                # 主服装的 character_art 只写在资产级（茉子/芦花/战舰/莲 都是这么记的）
                top = refs.get("character_art") or ""
                ptr = top if top.startswith(f"{outfit}/") else ""
            registered = asset_level or outfit in (refs.get("outfits") or {})
            inside = (f"{slots.REF}/{art_dir.name}/" if asset_level
                      else f"{outfit}/{slots.REF}/{art_dir.name}/")
            if ptr and inside in ptr:
                add("N1", f"{art_dir.name}/ 有 {n} 张同服装立绘，refs 指向 {ptr.rsplit('/', 1)[-1]}；其余按备用视角保留（脚本不动）", "soft")
            elif not registered:
                add("N1", f"{art_dir.name}/ 有 {n} 张，而这套服装没登记 refs.outfits：挑哪张无从复核", "soft")
            else:
                add("N1", f"{art_dir.name}/ 有 {n} 张，但 refs 没指进这个目录：AI 挑哪张无从复核", "hard")
            hits = [p.name for p in pics if any(k in p.stem for k in ("换装", "誓约", "改造"))]
            if hits:
                add("N1", f"其中 {len(hits)} 张看着是别的服装（{', '.join(hits[:3])}）：换装/誓约/改造通常各属一套", "soft")
        if art_dir.name == ART_OLD:
            add("N4", "参考图/原始立绘/ 待改名为 权威源立绘/（名字说的是「最早」，实际要的是「权威」）", "soft")

    # N2 输入源：拆开的单张，不许合集
    view_dir = subs.get(VIEW) or subs.get(VIEW_OLD)
    views = _views_of(refs, outfit)
    if view_dir is None:
        if not asset_level:
            add("N2", "缺 三视图输入源/：只能拿权威立绘硬喂，姿势/手持物会被烘进网格", "hard")
    else:
        pics = _imgs(view_dir)
        sheets = [p.name for p in pics if "三视图" in p.stem or "sheet" in p.stem.lower()]
        if sheets:
            add("N2", f"输入源里放了合集图（{', '.join(sheets[:2])}）：Tripo 要拆成单张、同一姿势，最多 4 张", "hard")
        if len(pics) > 4:
            add("N2", f"输入源有 {len(pics)} 张：图生 3D 一次最多 4 张，多的要挑", "soft")
        if asset_level:
            return
        if not views:
            add("N2", "refs 里没有登记 views：输入到底是哪几张，脚本无从复核", "soft")
        else:
            miss = [k for k, v in views.items() if not (d.parent / v).is_file()]
            if miss:
                add("N2", f"refs.views 有 {len(miss)} 个键指不到文件（{', '.join(miss[:3])}）", "hard")
        if view_dir.name == VIEW_OLD:
            add("N4", "参考图/views/ 待改名为 三视图输入源/", "soft")
    for name in subs:
        if (name.startswith("views") or name.startswith(VIEW)) and name not in (VIEW_OLD, VIEW):
            add("N2", f"参考图/{name}/ 是未登记的视角组：没进 refs，脚本不知道它算什么", "soft")

    # N3 生成输入位不许指向非输入区（资产级没有 outfit 键，跳过 refs 交叉核对）
    if asset_level:
        return
    art_ptr = _art_of(refs, outfit)
    for key, val in list(views.items()) + [("character_art", art_ptr)]:
        if not val:
            continue
        head = val.split("/")
        banned = [x for x in NON_INPUT[:4] if x in head]
        if banned:
            add("N3", f"refs.{key} 指向 {banned[0]}/：那不是生成输入位", "hard")
    if art_ptr and (VIEW in art_ptr.split("/") or VIEW_OLD in art_ptr.split("/")):
        add("N3", "character_art 指向了三视图输入源：权威源应该指向 权威源立绘/", "hard")


def audit_asset(ad: Path) -> list:
    out = []

    def add(code, msg, level="soft"):
        out.append({"code": code, "level": level, "asset": ad.name, "msg": msg})

    refs = _refs(ad)
    # 资产级参考图：有服装层时通常应下沉（D1 已管），这里只报「资产级平铺候选」
    if (ad / slots.REF).is_dir():
        if any(is_outfit(x) for x in _dirs(ad)):
            add("N1", "参考图 还在资产级（服装层里也有一份）：两处并存时 AI 不知道该读哪份", "hard")
        audit_ref(ad, refs, "（资产级）", add, asset_level=True)
    for o in _dirs(ad):
        if is_outfit(o):
            audit_ref(o, refs, o.name, add)
    return out


def rename_plan(ad: Path) -> list:
    """只出清单：哪些目录要改名、改完 refs 里有多少条指针要跟。"""
    plan = []
    refs = _refs(ad)
    for o in _dirs(ad):
        if not is_outfit(o):
            continue
        ref = o / slots.REF
        if not ref.is_dir():
            continue
        for old, new in ((ART_OLD, ART), (VIEW_OLD, VIEW)):
            if (ref / old).is_dir() and not (ref / new).exists():
                body = (refs.get("outfits") or {}).get(o.name) or {}
                vals = [body.get("character_art", "")] + list((body.get("views") or {}).values())
                ptrs = sum(1 for v in vals if v and f"/{slots.REF}/{old}/" in v)
                plan.append({"asset": ad.name, "outfit": o.name,
                             "from": f"{slots.REF}/{old}/", "to": f"{slots.REF}/{new}/",
                             "refs_ptrs": ptrs})
    return plan


def main(root: Path, as_json: str = "", plan_only: bool = False) -> int:
    assets = [x for x in _dirs(root) if not x.name.startswith((".", "_"))]
    findings, plans = [], []
    for ad in assets:
        plans += rename_plan(ad)
        if not plan_only:
            findings += audit_asset(ad)
    if plan_only:
        for p in plans:
            print(f"{p['asset']}/{p['outfit']}: {p['from']} -> {p['to']}  （refs 指针 {p['refs_ptrs']} 条）")
        print(f"\n共 {len(plans)} 个目录待改名，refs 指针 "
              f"{sum(p['refs_ptrs'] for p in plans)} 条")
        return 0
    lv = {"hard": 0, "soft": 0}
    for f in findings:
        lv[f["level"]] += 1
    for f in sorted(findings, key=lambda x: (x["asset"], x["code"])):
        tag = "✗" if f["level"] == "hard" else "·"
        print(f"{tag} {f['asset']} [{f['code']}] {f['msg']}")
    print(f"\n硬 {lv['hard']} 条 / 软 {lv['soft']} 条；改名清单 {len(plans)} 个目录")
    if as_json:
        write_json(Path(as_json), {"findings": findings, "plan": plans}, indent=1)
        print(f"json → {as_json}")
    return 0


if __name__ == "__main__":
    ensure_utf8_stdio()
    argv = [a for a in sys.argv[1:] if not a.startswith("-")]
    out = ""
    if "--json" in sys.argv:
        out = sys.argv[sys.argv.index("--json") + 1]
        argv = [a for a in argv if a != out]
    sys.exit(main(Path(argv[0] if argv else "."), out, "--plan" in sys.argv))
