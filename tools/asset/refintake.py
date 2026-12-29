# -*- coding: utf-8 -*-
"""refintake.py — 参考图入库收口（2026-12-18，根治「覆盖已提交槽位」事故）

    python _rigcheck\run.py refintake <资产目录名> --outfit <服装> --zip <图/目录/通配> [...]

为什么存在：G0 参考图入库此前纯手工——一批 multiview/upscaled 图落进哪个服装槽、
槽里已有东西没有、新图到底属不属于这套服装，全凭经手人记得。2026-12-18 实测事故：
一批休闲裙四视图被直接覆盖进已提交且已进 G1 体检的 `蛋糕店员/参考图/三视图输入源/`，
6 个文件静默换血（git 里才救回）。根因不是缺体检脚本（`ref_audit` 一直在），
是缺**写侧收口**：没有一条命令在落盘前强制「槽位冲突 + 服装归属」两道核对。

本命令把 g0-reference 的入库动作固化成一次过，判据零新增（IoU/配色全是既有口径的
复用），只做三件既有约定的事 + 两道新硬闸：
    1. 槽位映射：multiview_0/1/2/3 → front/left/back/right（官方键序，g0-reference §槽序），
       upscaled_* → tpose；认不出的文件名 → 报错列出，不猜。
    2. 硬闸一（槽位冲突）：目标槽已有**已提交**文件且内容不同 → 拒绝（除非 --force）。
       这是事故根因的直接对症：已提交槽位不许静默换血。
    3. 硬闸二（服装归属）：每张四视图与该服装 `权威源立绘/` 做轮廓 IoU；同时与**其他服装**
       的已入库四视图/立绘做交叉 IoU——若别的服装匹配度更高且 margin 足够，报「疑似串槽」
       拒绝落盘（--accept-mismatch 才放行，放行记录进读数）。
    4. 落盘：原图原样——JPEG/PNG/WebP 原始字节直接落盘（JPEG 用 `.jpg`，不再解码转
       PNG；PNG 也不再重编码），拼图落 `整件三视图/`（同规格 4216×1072，JPEG q95），
       空槽 `.gitkeep` 移除；读数落 `.work/variants/ref_intake.json`。

边界：只写 `参考图/` 两槽 + 读数，不碰 `说明.md`（叙述归代理/人）、不碰 asset.json
（refs 登记走 `tools/asset/manifest.py --ref-view`，g0-reference §工具与路径）、不提交。
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import ensure_utf8_stdio, read_json, write_json  # noqa: E402
from paths_hash import VOLUME_ASSETS, REPO_ROOT  # noqa: E402

import re
import sys
import time
from pathlib import Path

import riglib
from infrastructure.registry import slots
ensure_utf8_stdio()

HERE = Path(__file__).resolve().parents[2]
ROOT = REPO_ROOT

IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
# 官方多视图键序（g0-reference §槽序）：下载名 multiview_N 即 前/左/后/右
MULTIVIEW_SLOTS = ("front", "left", "back", "right")
TPOSE_PAT = re.compile(r"upscaled[_-]", re.I)
# 拼图规格（与常服/蛋糕店员/莲/春琉/琴濑同规格，g0-reference 实测）
SHEET_W, SHEET_H = 1024, 1024
SHEET_PAD_X, SHEET_PAD_Y, SHEET_GAP = 30, 24, 20


def _outfit_layers(adir: Path) -> list:
    """一级目录里含 参考图/生成源/绑定 的服装层（与 genintake/_outfit_layers 同口径）。"""
    out = []
    for d in sorted(adir.iterdir()):
        if not d.is_dir() or d.name.startswith((".", "_")):
            continue
        if d.name == slots.REF or d.name.startswith(slots.GEN_SRC) or slots.is_deliver_dir(d.name):
            continue
        try:
            subs = [x.name for x in d.iterdir() if x.is_dir()]
        except OSError:
            continue
        if any(s == slots.REF or s.startswith(slots.GEN_SRC) or slots.is_deliver_dir(s)
               for s in subs):
            out.append(d.name)
    return out


def _check_landing(root: Path, dst: Path) -> None:
    """落点自检（与 genintake._check_landing 同口径）：只认资源区仓 + 验 ignore。"""
    def _git(args, cwd):
        return riglib.git_triplet(cwd, *args)

    rc, top, err = _git(["rev-parse", "--show-toplevel"], root)
    if rc != 0:
        raise SystemExit(f"[refintake] 落点校验：资产根 {root} 不在 git 仓内（{err}）。"
                         "参考图必须进资源区仓 rigcheck-assets 的 <资产>/ 下。")
    top = Path(top).resolve()
    rc, url, _ = _git(["config", "--get", "remote.origin.url"], top)
    if VOLUME_ASSETS not in top.name.lower() and VOLUME_ASSETS not in url.lower():
        raise SystemExit(f"[refintake] 落点校验：当前仓 {top}（remote={url or '无'}）不是资源区 "
                         "rigcheck-assets。参考图放这里云端 AI 拿不到。")
    try:
        rel = dst.relative_to(top)
    except ValueError:
        raise SystemExit(f"[refintake] 落点校验：落点 {dst} 不在仓根 {top} 内。")
    rc, out, err = _git(["check-ignore", "-v", "--", rel.as_posix()], top)
    if rc == 0:
        raise SystemExit(f"[refintake] 落点校验：{rel.as_posix()} 被 .gitignore 吃掉（{out}）。")
    if rc != 1:
        raise SystemExit(f"[refintake] 落点校验：git check-ignore 异常 rc={rc} {err}")


def _is_tracked(repo: Path, p: Path) -> bool:
    """文件是否已被 git 跟踪（已提交槽位的判据）。未跟踪返回 False。"""
    try:
        rel = p.relative_to(repo)
    except ValueError:
        return False
    rc, out, _ = riglib.git_triplet(repo, "ls-files", "--", rel.as_posix())
    return rc == 0 and bool(out.strip())


def expand_srcs(pats):
    """--zip 吃图/目录/通配串；返回按自然序排的源路径。"""
    import glob as _glob
    out = []
    for p in pats:
        hits = [Path(x) for x in _glob.glob(str(p))]
        if not hits and Path(p).exists():
            hits = [Path(p)]
        for h in hits:
            if h.is_dir():
                out += sorted([q for q in h.iterdir()
                               if q.suffix.lower() in IMG_EXT], key=lambda q: natural(q.name))
            elif h.suffix.lower() in IMG_EXT:
                out.append(h)
    return sorted(out, key=lambda q: natural(q.name))


def natural(s):
    return [int(t) if t.isdigit() else str(t).casefold() for t in re.split(r"(\d+)", str(s))]


def classify(srcs) -> dict:
    """文件名 → 槽位。multiview_N → MULTIVIEW_SLOTS[N]；upscaled_* → tpose。认不出报错不猜。"""
    mapping = {}
    unknown = []
    for s in srcs:
        name = s.name
        m = re.search(r"multiview_(\d+)", name, re.I)
        if m:
            idx = int(m.group(1))
            if idx >= len(MULTIVIEW_SLOTS):
                unknown.append((s, f"multiview_{idx} 超出官方键序 0–3"))
                continue
            slot = MULTIVIEW_SLOTS[idx]
        elif TPOSE_PAT.search(name):
            slot = "tpose"
        else:
            unknown.append((s, "文件名不含 multiview_N 也不是 upscaled_*，槽位不明"))
            continue
        if slot in mapping:
            unknown.append((s, f"槽位 {slot} 已被 {mapping[slot].name} 占用"))
            continue
        mapping[slot] = s
    return {"mapping": mapping, "unknown": unknown}


def _mask(im):
    """主体掩膜：非白底像素（与 2026-12-18 复核同口径，阈值 720 = 3×240）。"""
    import numpy as np
    a = np.asarray(im.convert("RGB")).astype(int)
    return a.sum(axis=2) < 720


def _iou(a, b) -> float:
    if a.shape != b.shape:
        # 两图比例不同（四视图 1024² vs 权威源立绘竖图 782×1450）没法逐像素按位与：
        # 先各自归一到 256×256 网格再比，否则 shape mismatch 直接抛 ValueError。
        import numpy as np
        from PIL import Image

        def _norm(m):
            im = Image.fromarray((m.astype("uint8") * 255)).resize((256, 256), Image.NEAREST)
            return np.asarray(im) > 127

        a, b = _norm(a), _norm(b)
    inter = int((a & b).sum())
    uni = int((a | b).sum())
    return inter / uni if uni else 0.0


def _slot_existing(dst: Path, slot: str):
    """槽位已落盘文件（任意受支持图片扩展名）；没有返回 None。"""
    for ext in IMG_EXT:
        p = dst / f"{slot}{ext}"
        if p.is_file():
            return p
    return None


def outfit_mask(ad: Path, outfit: str, slot: str):
    """取某服装某槽位的已入库掩膜；没有返回 None。优先 三视图输入源/，次选 权威源立绘/。"""
    from PIL import Image
    ref = ad / outfit / slots.REF
    views = ref / "三视图输入源"
    if views.is_dir():
        p = _slot_existing(views, slot)
        if p is not None:
            return _mask(Image.open(p)), str(p.relative_to(ad.parent))
    art = ref / "权威源立绘"
    if art.is_dir():
        pics = sorted(q for q in art.iterdir() if q.suffix.lower() in IMG_EXT)
        if pics:
            return _mask(Image.open(pics[0])), str(pics[0].relative_to(ad.parent))
    return None


def outfit_ref_mask(ad: Path, outfit: str):
    """该服装 权威源立绘/ 第一张的掩膜（服装归属复核的基准）。"""
    from PIL import Image
    art = ad / outfit / slots.REF / "权威源立绘"
    if not art.is_dir():
        return None
    pics = sorted(q for q in art.iterdir() if q.suffix.lower() in IMG_EXT)
    return _mask(Image.open(pics[0])) if pics else None


def slot_conflicts(repo: Path, ad: Path, outfit: str, mapping: dict, force: bool) -> list:
    """硬闸一：已提交槽位且内容不同 → 冲突。返回冲突清单 [(slot, path, reason)]。"""
    from PIL import Image
    conflicts = []
    for slot, src in mapping.items():
        for sub in ("三视图输入源", "权威源立绘"):
            d = ad / outfit / slots.REF / sub
            if not d.is_dir():
                continue
            tgt = _slot_existing(d, slot)
            if tgt is None:
                continue
            if _is_tracked(repo, tgt):
                # 已提交槽位：内容不同即冲突（同内容视为 no-op 放行）
                try:
                    same = Image.open(src).convert("RGB").tobytes() == Image.open(tgt).convert("RGB").tobytes()
                except Exception:
                    same = False
                if not same and not force:
                    conflicts.append((slot, str(tgt.relative_to(ad.parent), ),
                                      "已提交槽位，内容不同——覆盖即篡改已入库台账"))
    return conflicts


def outfit_match(root: Path, ad: Path, outfit: str, mapping: dict, accept_mismatch: bool):
    """硬闸二：服装归属复核。

    对每张四视图：与该服装 权威源立绘 做 IoU（归属置信），再与其他服装的已入库四视图
    交叉 IoU——若别装匹配更高且 margin ≥ 0.05，判疑似串槽。返回 (rows, mismatch_list)。
    """
    from PIL import Image
    rows, mismatch = [], []
    outfits = _outfit_layers(ad)
    ref_masks = {o: outfit_ref_mask(ad, o) for o in outfits}
    for slot in MULTIVIEW_SLOTS:
        if slot not in mapping:
            continue
        src = mapping[slot]
        m = _mask(Image.open(src))
        # 与目标服装立绘的 IoU
        rm = ref_masks.get(outfit)
        own_iou = _iou(m, rm) if rm is not None else None
        # 与其他服装已入库四视图交叉 IoU
        best_other, best_other_iou = None, -1.0
        for o in outfits:
            if o == outfit:
                continue
            om = outfit_mask(ad, o, slot)
            if om is None:
                continue
            iou = _iou(m, om[0])
            if iou > best_other_iou:
                best_other_iou, best_other = iou, (o, om[1])
        row = {"slot": slot, "src": src.name, "own_ref_iou": round(own_iou, 3) if own_iou is not None else None,
               "best_other": best_other[0] if best_other else None,
               "best_other_iou": round(best_other_iou, 3) if best_other_iou >= 0 else None,
               "best_other_path": best_other[1] if best_other else None}
        # 串槽判据：别装交叉 IoU 明显高于本装立绘 IoU（margin ≥ 0.05）且别装 ≥ 0.5
        if (best_other and own_iou is not None
                and best_other_iou - own_iou >= 0.05 and best_other_iou >= 0.5):
            row["verdict"] = "疑似串槽"
            mismatch.append(row)
        else:
            row["verdict"] = "ok"
        rows.append(row)
    return rows, mismatch


def _slot_ext(src: Path) -> str:
    """.jpeg 统一落 .jpg；其余保留原扩展名（原图原样，不解码重编码）。"""
    ext = src.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        return ".jpg"
    return ext if ext in IMG_EXT else ".png"


def stage_images(ad: Path, outfit: str, mapping: dict, force: bool) -> list:
    """落盘：原图字节直接复制（JPEG 存 .jpg，不再转 PNG），进 三视图输入源/。

    返回 [{slot, path, changed}]。若槽位已有同内容文件（即使扩展名不同）则 no-op。
    """
    dst = ad / outfit / slots.REF / "三视图输入源"
    dst.mkdir(parents=True, exist_ok=True)
    staged = []
    for slot, src in sorted(mapping.items(), key=lambda kv: kv[0]):
        payload = src.read_bytes()
        ext = _slot_ext(src)
        tgt = dst / f"{slot}{ext}"
        existing = _slot_existing(dst, slot)
        if existing is not None and existing != tgt:
            # 已有旧扩展名槽位：同内容（逐像素）视为 no-op，不制造双份槽位
            try:
                from PIL import Image
                same = Image.open(src).convert("RGB").tobytes() == Image.open(existing).convert("RGB").tobytes()
            except Exception:
                same = False
            if same and not force:
                staged.append({"slot": slot, "path": existing, "changed": False})
                continue
            existing.unlink()
        if tgt.is_file():
            changed = tgt.read_bytes() != payload
            if not changed:
                staged.append({"slot": slot, "path": tgt, "changed": False})
                continue
            # 内容不同且没 force → 前面硬闸一已拦（未跟踪槽位允许覆盖）
        tgt.write_bytes(payload)
        staged.append({"slot": slot, "path": tgt, "changed": True})
    # 空槽 .gitkeep 移除（g0-reference 实测形态）
    gk = dst / ".gitkeep"
    if gk.exists():
        gk.unlink()
    return staged


def make_sheet(ad: Path, outfit: str, asset_stem: str) -> Path:
    """四视图横向拼图（front→left→back→right），同规格 4216×1072。

    文件名 `<资产末段>-<服装>-四视图.jpg`（JPEG q95；同规格 4216×1072）；
    asset_stem 由调用方从资产目录名推（`永不枯萎的世界与终焉之花-雪菜` → `雪菜`）。
    """
    from PIL import Image
    src = ad / outfit / slots.REF / "三视图输入源"
    imgs = []
    for s in ("front", "left", "back", "right"):
        p = _slot_existing(src, s)
        if p is not None:
            imgs.append(Image.open(p).convert("RGB"))
    if len(imgs) < 4:
        return None
    canvas = Image.new("RGB", (SHEET_W * 4 + SHEET_GAP * 3 + SHEET_PAD_X * 2,
                              SHEET_H + SHEET_PAD_Y * 2), "white")
    for i, im in enumerate(imgs):
        canvas.paste(im, (SHEET_PAD_X + i * (SHEET_W + SHEET_GAP), SHEET_PAD_Y))
    out_dir = ad / outfit / slots.REF / "整件三视图"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{asset_stem}-{outfit}-四视图.jpg"
    canvas.save(out, "JPEG", quality=95, subsampling=2)
    return out


def run(a) -> int:
    root = Path(a.root).resolve()
    adir = root / a.asset
    if not adir.is_dir():
        raise SystemExit(f"[refintake] 找不到资产目录 {adir}。默认根已指向资源区 rigcheck-assets；"
                         f"资产名拼错或资产在别的仓时显式传 --root 覆盖；当前 root={root}")
    if not a.outfit:
        outfits = _outfit_layers(adir)
        raise SystemExit(f"[refintake] 必须指定 --outfit（资产有服装层 {outfits}，"
                         "参考图归不到服装层会被 layout_audit 判 A2 硬红）。")
    outfit = a.outfit
    if outfit not in _outfit_layers(adir):
        raise SystemExit(f"[refintake] --outfit {outfit} 不是已知服装层（已知：{_outfit_layers(adir)}）。"
                         "新服装层先跑 run.py new-asset 建槽。")
    srcs = expand_srcs(a.zips)
    if not srcs:
        raise SystemExit("[refintake] --zip 没匹配到任何图片文件")
    cls = classify(srcs)
    mapping, unknown = cls["mapping"], cls["unknown"]
    if unknown:
        for s, why in unknown:
            print(f"[refintake] 跳过 {s.name}：{why}", file=sys.stderr)
        raise SystemExit(f"[refintake] {len(unknown)} 个文件槽位不明（见上），不猜槽位——"
                         "multiview_N 按官方键序 0–3，T-pose 用 upscaled_* 名；改名后再来。")
    if not mapping:
        raise SystemExit("[refintake] 没有可入库的视图（multiview_N 或 upscaled_* 都没有）")
    rc, top, _ = riglib.git_triplet(root, "rev-parse", "--show-toplevel")
    repo = Path(top).resolve() if rc == 0 else adir
    # 落点自检（资源区 + ignore）
    _check_landing(root, adir / outfit / slots.REF)
    # 硬闸一：槽位冲突
    conflicts = slot_conflicts(repo, adir, outfit, mapping, bool(getattr(a, "force", False)))
    if conflicts:
        print("[refintake] 硬闸一·槽位冲突（已提交槽位不许静默换血）：", file=sys.stderr)
        for slot, path, why in conflicts:
            print(f"  {slot} → {path}：{why}", file=sys.stderr)
        raise SystemExit("[refintake] 拒落盘。确认要覆盖已提交槽位加 --force（覆盖即篡改已入库台账，"
                         "需人工签收）；或这批图本就不该进这个服装层，换 --outfit。")
    # 硬闸二：服装归属
    rows, mismatch = outfit_match(root, adir, outfit, mapping, bool(getattr(a, "accept_mismatch", False)))
    if mismatch and not getattr(a, "accept_mismatch", False):
        print("[refintake] 硬闸二·疑似串槽（新图更像别的服装）：", file=sys.stderr)
        for r in mismatch:
            print(f"  {r['slot']}：本装立绘 IoU={r['own_ref_iou']}，"
                  f"最像 {r['best_other']}（IoU={r['best_other_iou']}，{r['best_other_path']}）", file=sys.stderr)
        raise SystemExit("[refintake] 拒落盘。这批图疑似属于别的服装层——换 --outfit；"
                         "确认就是要进本装加 --accept-mismatch（放行记录进读数）。")
    # 落盘
    staged = stage_images(adir, outfit, mapping, bool(getattr(a, "force", False)))
    asset_stem = adir.name.split("-")[-1] if "-" in adir.name else adir.name
    sheet = make_sheet(adir, outfit, asset_stem)
    # 读数落 .work/variants（资产私有沙箱，gitignore）
    work = adir / ".work" / "variants"
    doc = {"asset": a.asset, "outfit": outfit, "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "mapping": {k: v.name for k, v in mapping.items()},
           "slot_rows": rows, "staged": [{"slot": s["slot"], "path": str(s["path"].relative_to(root)),
                                          "changed": s["changed"]} for s in staged],
           "sheet": str(sheet.relative_to(root)) if sheet else None,
           "force": bool(getattr(a, "force", False)),
           "accept_mismatch": bool(getattr(a, "accept_mismatch", False)),
           "note": "refintake 现势读数（2026-12-18 根治槽位覆盖事故）；叙述与阶段指针进 说明.md，本文件不代替"}
    wp = work / f"ref_intake_{outfit}.json"
    wp.parent.mkdir(parents=True, exist_ok=True)
    write_json(wp, doc, indent=1)
    # 汇报
    print(f"[refintake] 入库 {len(staged)} 张 → {outfit}/{slots.REF}/三视图输入源/（原图字节落盘，JPEG 保留 .jpg）")
    for s in staged:
        print(f"  {s['slot']} ← {mapping[s['slot']].name}（{'重写' if s['changed'] else '同内容跳过'}）")
    if sheet:
        print(f"[refintake] 拼图 → {sheet.relative_to(root)}（4216×1072，只作人眼核读）")
    for r in rows:
        print(f"  归属复核 {r['slot']}：本装立绘 IoU={r['own_ref_iou']}"
              + (f"，最像 {r['best_other']}（{r['best_other_iou']}）" if r["best_other"] else "")
              + f" → {r['verdict']}")
    print(f"[refintake] 读数 → {wp.relative_to(root)}")
    print("\n—— 下一步（手工，本命令不代写）——")
    print(f"  1. 说明.md 登记入库节 + 阶段指针（G0 完 → 挑 4 张送 Tripo P2）")
    print(f"  2. refs 登记：python _rigcheck\\tools/asset/manifest.py --ref-view {outfit}.<key>=<REL>（asset.json 存在时）")
    print(f"  3. 收工前：python _rigcheck\\toollint.py --tier fast")
    return 0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="refintake", description="参考图入库收口（槽位冲突 + 服装归属双硬闸）")
    ap.add_argument("asset", help="资产目录名（资源区 rigcheck-assets 下）")
    ap.add_argument("--outfit", default=None, help="服装层名（必传；不传列出已知服装层）")
    ap.add_argument("--zip", dest="zips", nargs="+", required=True,
                    help="图/目录/通配，可多个；multiview_N 按官方键序、upscaled_* 当 T-pose")
    ap.add_argument("--force", action="store_true",
                    help="覆盖已提交槽位（篡改已入库台账，需人工签收）")
    ap.add_argument("--accept-mismatch", action="store_true", help="放行疑似串槽（记录进读数）")
    ap.add_argument("--root", default=str(ROOT),
                    help="资产根（默认工具仓上一级）")
    a = ap.parse_args(argv)
    return run(a)


if __name__ == "__main__":
    from core.verdict import emit_rc
    try:
        rc = main()
    except SystemExit as e:
        rc = getattr(e, "code", 1)
        if isinstance(rc, int) and rc != 0:
            emit_rc(rc, reason=str(e))
        raise
    emit_rc(rc)
