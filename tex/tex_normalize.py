"""tex_normalize.py — 把贴图的存放与命名收敛到一条规则（plan / apply / check）

**为什么有**（2026-12-14，接 tex_audit 之后）：同一批资产里贴图有六种存法——
原生贴图躺在 `智能网格/`、GLB 内嵌、混元平铺在源根、`贴图` 裸名、8K 目录里混 4096、
单通道导出和四通道混在一个目录。名字还不能说明版本。靠人记是记不住的，必须先定死一条规则。

**规则**（唯一布局，见 configs/tex_layout.json 的 human 段）：

    <服装>/生成源（<来源>）/
       贴图生成（<最小>Kpbr[ -<通道><更大>K][ -<变体>]）/    四通道成品
       贴图修复（<最小>Kpbr[ -<变体>]）/                     修过、但仍是四通道
       贴图生成（<res>K-基色）/                              只有基色的单图导出
       贴图生成（<res>Kpbr-取自GLB）/                       从 GLB 里抽出来的
       贴图生成（<res>Kpbr-混元）/                           混元源自带

    文件名：<件>-v<n>_<basecolor|normal|roughness|metallic>.<ext>
    件名去重（A_ A → A）、去 uuid、去 -2k/-4k 后缀。

**禁止**（--check 会红）：
    - 贴图直接躺在 `智能网格/` 或 `智能UV/` 下
    - 目录名只是 `贴图` / `贴图生成`（不带分辨率）
    - 同目录内四通道分辨率不一致却没有标注（靠 tex_audit 的 LABEL_MISMATCH 兜底）

**为什么不大改目录名**：`贴图生成（2Kpbr）` 这类名字已被 29 篇文档引用。只改
"说谎的那几个"（8Kpbr 里混 4096、裸名、单通道混放），其余保持原名，文档不用跟着重写。

用法：
    python _rigcheck/tex_normalize.py --root rigcheck-assets --plan reports/texture/normalize_plan.json
    python _rigcheck/tex_normalize.py --root rigcheck-assets --apply
    python _rigcheck/tex_normalize.py --root rigcheck-assets --check
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import ensure_utf8_stdio, write_json  # noqa: E402
import tex_audit as T  # noqa: E402

REV = "texnormalize=1"
CH_ORDER = ("basecolor", "normal", "roughness", "metallic")
CH_CN = {"basecolor": "基色", "normal": "法线", "roughness": "粗糙", "metallic": "金属"}
SKIP = {".git", ".work", "__pycache__", "参考图", "设定集", "选稿池", "_体检图"}
FROM_GLB = "-取自GLB"
FROM_HUNYUAN = "-混元"
MESH_DIRS = ("智能网格", "智能UV")


# ---------------------------------------------------------------- 收集


_TAIL = re.compile(r"[_\-.](basecolor|albedo|diffuse|normal|nrm|roughness|rough|metallic|metal|ao|occlusion|"
                   r"kd|kn|pr|pm)(?![a-z0-9])", re.I)
_TAIL_CN = {"basecolor": "basecolor", "albedo": "basecolor", "diffuse": "basecolor", "kd": "basecolor",
            "normal": "normal", "nrm": "normal", "kn": "normal",
            "roughness": "roughness", "rough": "roughness", "pr": "roughness",
            "metallic": "metallic", "metal": "metallic", "pm": "metallic",
            "ao": "occlusion", "occlusion": "occlusion"}


def _chan(name: str):
    # 先认「结尾处的通道词」：tripo_rgb_<uuid>_normal 里那个 _rgb 是前缀噪声，不能当成基色
    hits = _TAIL.findall(name)
    if hits:
        return _TAIL_CN[hits[-1].lower()]
    for chan, pat in T.CH_PAT:
        if pat.search(name):
            return chan
    return None


def _is_hunyuan_dir(d: Path) -> bool:
    return "混元" in str(d)


def collect(outfit: Path):
    """返回 packs：{dir, files:{chan:[path]}, glb, hunyuan}；同时收集 mtl 列表。"""
    packs, mtls = {}, []
    for root, dirs, files in os.walk(outfit):
        dirs[:] = [d for d in dirs if d not in SKIP and not d.endswith(".fbm")
                   and d not in ("参考件", "局部重试实验")]
        r = Path(root)
        for f in files:
            ext = Path(f).suffix.lower()
            if ext == ".mtl":
                mtls.append(r / f)
            elif ext in T.IMG_EXT:
                stem = Path(f).stem
                chan = _chan(stem)
                hy = _is_hunyuan_dir(r)
                if chan is None and hy and stem.startswith("texture_pbr"):
                    chan = "basecolor"      # 混元基色不带通道词
                if chan is None:
                    continue                # uv-layout / 预览 / 参考图
                key = (str(r), T._item_key(stem) if chan else "", "HY" if hy else "RAW")
                packs.setdefault(key, {"dir": r, "files": {}, "hunyuan": hy})
                packs[key]["files"].setdefault(chan, []).append(r / f)
    # mtl 里的权威通道映射（Tripo 原生导出靠它，文件名不一定带通道词）
    for m in mtls:
        chans = {c: i for c, i in T.parse_mtl(m).items() if Path(i["path"]).parent == m.parent}
        key = (str(m.parent), T._item_key(m.stem), "RAW")
        rec = packs.get(key)
        if not rec or not chans:
            continue
        for chan, info in chans.items():
            p = Path(info["path"])
            if p.exists() and p.suffix.lower() in T.IMG_EXT:
                rec["files"].setdefault(chan, [])
                if p not in rec["files"][chan]:
                    rec["files"][chan].append(p)
    out = list(packs.values())

    # GLB 内嵌
    for root, dirs, files in os.walk(outfit):
        dirs[:] = [d for d in dirs if d not in SKIP and d not in ("参考件", "局部重试实验")]
        for f in files:
            if not f.lower().endswith(".glb"):
                continue
            g = Path(root) / f
            chans = T.glb_textures(g)
            if chans and max((max(v["w"], v["h"]) for v in chans.values()), default=0) >= 256:
                out.append({"dir": Path(root), "glb": g, "files": {}, "hunyuan": False,
                            "glb_chans": chans})
    return out, mtls


# ---------------------------------------------------------------- 命名


def _clean_base(key: str, fallback: str) -> str:
    k = key.strip()
    k = re.sub(r"^tripo_convert_[0-9a-f\-]+", "", k, flags=re.I)
    k = re.sub(r"[_\-]tripo_(rgb|normal|nr|convert|basecolor).*$", "", k, flags=re.I)
    k = re.sub(r"[_\-]\d+[kK]$", "", k)
    k = re.sub(r"[_\-]\d+[kK]$", "", k)      # _2K / -2k 两种写法都去
    k = re.sub(r"_(副本|copy|Copy)(_\d+)?$", "", k)
    parts = [p for p in k.split("_") if p]
    if len(parts) >= 2 and (parts[1] in parts[0] or parts[0] in parts[1]):
        k = parts[0]
    if not k or re.fullmatch(r"tripo(_basecolor)?", k, flags=re.I):
        return fallback
    return k


def _res_word(px: int) -> int:
    return max(1, round(px / 1024)) if px else 2


def _label(pack, fallback: str):
    """返回 (前缀, 标签)，标签里如实写出混分辨率的那一档。"""
    sizes = {c: max((T.image_size(f) or (0, 0))[0] for f in fs) for c, fs in pack["files"].items()}
    sizes = {c: s for c, s in sizes.items() if s}
    for c, sz in (pack.get("glb_chans") or {}).items():
        sizes.setdefault(c, max(sz.get("w", 0), sz.get("h", 0)))
    present = set(pack["files"]) | set(pack.get("glb_chans") or {})
    four = [c for c in CH_ORDER if c in present]
    variant = ""
    d = pack["dir"].name
    for v in ("v1su", "沟槽padding"):
        if v in d:
            variant = f"-{v}"
    if pack.get("glb") is not None or "取自GLB" in d:
        variant = FROM_GLB
    elif pack.get("hunyuan") or "混元" in d:
        variant = FROM_HUNYUAN
    prefix = "贴图修复" if "修复" in d else "贴图生成"

    if not sizes:
        return prefix, f"2Kpbr{variant}"
    lo, hi = min(sizes.values()), max(sizes.values())
    if len(four) <= 1:
        return prefix, f"{_res_word(hi)}K-基色{variant}"
    tag = f"{_res_word(lo)}Kpbr"
    if hi > lo:
        for c in four:
            if sizes.get(c, 0) > lo:
                tag += f"-{CH_CN.get(c, c)}{_res_word(sizes[c])}K"
    return prefix, tag + variant


def _plan_file(old: Path, base: str, chan: str, target_dir: Path, used: set, ext: str = None):
    ext = ext or old.suffix.lower()
    name = f"{base}_{chan}{ext}"
    dst = target_dir / name
    if dst in used or dst.exists():
        i = 2
        while (target_dir / f"{base}_{chan}-r{i}{ext}") in used or \
                (target_dir / f"{base}_{chan}-r{i}{ext}").exists():
            i += 1
        dst = target_dir / f"{base}_{chan}-r{i}{ext}"
    used.add(dst)
    return dst


def plan_root(root: Path, only=None):
    ops, warnings = [], []
    for asset in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        if only and asset.name not in only:
            continue
        short = asset.name.split("-")[-1]
        outfits = [d for d in sorted(asset.iterdir())
                   if d.is_dir() and not d.name.startswith(".") and d.name not in ("参考图", "设定集", "选稿池")]
        for outfit in outfits:
            packs, mtls = collect(outfit)
            used = set()
            loose_gens = {_生成源_ancestor(pk["dir"]) for pk in packs
                          if pk.get("glb") is None and len(pk["files"]) >= 4}
            loose_gens.discard(None)
            for pack in packs:
                prefix, label = _label(pack, f"{short}-{outfit.name}")
                if pack.get("glb") is not None:
                    root_src = pack["dir"]
                else:
                    root_src = pack["dir"]
                gen = _生成源_ancestor(root_src)
                if gen is None:
                    warnings.append(f"{asset.name}/{outfit.name}: 找不到 生成源 祖先（{root_src}）")
                    continue
                tdir = gen / f"{prefix}（{label}）"
                if tdir != pack["dir"] and not tdir.exists() and not any(
                        o["kind"] == "mkdir" and o["dst"] == str(tdir) for o in ops):
                    ops.append({"kind": "mkdir", "dst": str(tdir), "why": f"{prefix}（{label}）"})
                if pack.get("glb") is not None:
                    if _生成源_ancestor(pack["dir"]) in loose_gens:
                        continue        # 同源已有四通道散图，抽出来只会多一份同名件
                    # 同源散图已经覆盖的通道不重复抽；单通道 glb 在别处没有散图时照样要抽
                    covered = set()
                    for pk in packs:
                        if pk.get("glb") is None and _生成源_ancestor(pk["dir"]) == gen:
                            covered |= set(pk["files"])
                    gmime = _glb_mime(pack["glb"])
                    for chan, sz in pack["glb_chans"].items():
                        if chan in covered:
                            continue
                        ext = ".png" if "png" in gmime else ".jpg"
                        if tdir.exists() and any(tdir.glob(f"*_{chan}.*")):
                            continue
                        ops.append({"kind": "extract", "src": str(pack["glb"]), "chan": chan,
                                    "dst": str(_plan_file(pack["glb"], _clean_base(pack["glb"].stem, outfit.name),
                                                          chan, tdir, used, ext)),
                                    "why": "GLB 内嵌抽成散图"})
                    continue
                key = _base_key_of(pack)
                base = _clean_base(key, f"{short}-{outfit.name}")
                for chan in sorted(pack["files"]):
                    for old in pack["files"][chan]:
                        if old.parent == tdir and old.name == f"{base}_{chan}{old.suffix.lower()}":
                            continue        # 已经在目标位
                        if old.parent == tdir and re.fullmatch(rf"{re.escape(base)}_{chan}(-r\d+)?{re.escape(old.suffix.lower())}",
                                                               old.name):
                            continue        # 名字已规范（含既有 -rN），不再追加
                        dst = _plan_file(old, base, chan, tdir, used)
                        ops.append({"kind": "move", "src": str(old), "dst": str(dst), "chan": chan,
                                    "why": f"{chan} → {tdir.name}"})
            # mtl 改写：只要它引用的图被搬/改名，就重写相对路径
            moves = {Path(o["src"]).resolve(): Path(o["dst"]).resolve()
                     for o in ops if o["kind"] in ("move", "extract") and "src" in o}
            for m in mtls:
                refs = T.parse_mtl(m)
                hits = {chan: info for chan, info in refs.items()
                        if Path(info["path"]).resolve() in moves}
                if not hits:
                    continue
                lines = {}
                for chan, info in hits.items():
                    lines[str(Path(info["path"]).resolve())] = str(moves[Path(info["path"]).resolve()])
                ops.append({"kind": "rewrite_mtl", "src": str(m), "map": lines, "why": "贴图搬家后重指"})
    _repair_orphans(root, only, ops)
    # 没有任何文件真正搬进去的空目录不必建
    used = {str(Path(o["dst"]).parent) for o in ops if o["kind"] in ("move", "extract")}
    ops = [o for o in ops if o["kind"] != "mkdir" or o["dst"] in used]
    return {"rev": REV, "root": str(root), "ops": ops, "warnings": warnings}


def _repair_orphans(root: Path, only, ops):
    """历史 mtl 里指向别目录（或已搬走）的图：按件名模糊对上目标，补一条重指。"""
    targets = [(Path(o["dst"]), o.get("chan")) for o in ops if o["kind"] in ("move", "extract")]
    moved = {Path(o["src"]).resolve() for o in ops if o["kind"] in ("move", "extract")}
    for asset in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        if only and asset.name not in only:
            continue
        for outfit in asset.iterdir():
            if not outfit.is_dir() or outfit.name in SKIP:
                continue
            for r_, ds, fs in os.walk(outfit):
                ds[:] = [d for d in ds if d not in SKIP]
                for f in fs:
                    if not f.lower().endswith(".mtl"):
                        continue
                    m = Path(r_) / f
                    for chan, info in T.parse_mtl(m).items():
                        if chan not in CH_ORDER:
                            continue
                        old = Path(info["path"])
                        if old.exists() and old.resolve() not in moved:
                            continue
                        cand = _fuzzy_target(m.stem, chan, targets)
                        if not cand:
                            continue
                        if any(o["kind"] == "rewrite_mtl" and o["src"] == str(m) for o in ops):
                            continue
                        ops.append({"kind": "rewrite_mtl", "src": str(m),
                                    "map": {str(old.resolve()): str(cand.resolve())},
                                    "why": "孤儿引用按件名重指"})


def _fuzzy_target(mtl_stem: str, chan: str, targets):
    def norm(x):
        return re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]", "", x).lower()

    want = norm(mtl_stem)
    best, score = None, 3
    for dst, c in targets:
        if c != chan:
            continue
        base = norm(Path(dst).stem)
        n = 0
        while n < min(len(base), len(want)) and base[n] == want[n]:
            n += 1
        if n > score:
            best, score = dst, n
    return best


def _glb_mime(glb: Path) -> str:
    parts = T.glb_parts(glb)
    if not parts:
        return "image/jpeg"
    for im in (parts[0].get("images") or []):
        if im.get("mimeType"):
            return im["mimeType"]
    return "image/jpeg"


def _生成源_ancestor(p: Path):
    for anc in [p] + list(p.parents):
        if anc.name.startswith("生成源（"):
            return anc
    return None


def _base_key_of(pack):
    names = [f.stem for fs in pack["files"].values() for f in fs]
    names.sort(key=len, reverse=True)
    for n in names:
        if _chan(n):
            return T._item_key(n)
    return names[0] if names else ""


# ---------------------------------------------------------------- 执行


def _img_bytes_from_glb(glb: Path, chan: str):
    parts = T.glb_parts(glb)
    if not parts:
        return None
    doc, binchunk = parts
    texs = doc.get("textures") or []
    imgs = doc.get("images") or []
    views = doc.get("bufferViews") or []
    idx = None
    for mat in doc.get("materials") or []:
        pbr = mat.get("pbrMetallicRoughness") or {}
        if chan == "basecolor":
            idx = (pbr.get("baseColorTexture") or {}).get("index")
        elif chan == "normal":
            idx = (mat.get("normalTexture") or {}).get("index")
        elif chan in ("metallic", "roughness"):
            idx = (pbr.get("metallicRoughnessTexture") or {}).get("index")
        if idx is not None:
            break
    if idx is None or idx >= len(texs):
        return None
    src = texs[idx].get("source")
    if src is None or src >= len(imgs):
        return None
    bv = views[imgs[src]["bufferView"]]
    return binchunk[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv.get("byteLength", 0)]


def apply_plan(plan: dict):
    done = {"mkdir": 0, "move": 0, "extract": 0, "rewrite_mtl": 0}
    for op in plan["ops"]:
        if op["kind"] == "mkdir":
            Path(op["dst"]).mkdir(parents=True, exist_ok=True)
            done["mkdir"] += 1
        elif op["kind"] == "move":
            src, dst = Path(op["src"]), Path(op["dst"])
            if not src.exists():
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            done["move"] += 1
        elif op["kind"] == "extract":
            body = _img_bytes_from_glb(Path(op["src"]), op["chan"])
            if body:
                Path(op["dst"]).parent.mkdir(parents=True, exist_ok=True)
                Path(op["dst"]).write_bytes(body)
                done["extract"] += 1
        elif op["kind"] == "rewrite_mtl":
            p = Path(op["src"])
            text = p.read_text(encoding="utf-8", errors="ignore")
            for old, new in op["map"].items():
                oldname = Path(old).name
                newname = os.path.relpath(new, p.parent)
                text = re.sub(rf"(?m)^{re.escape(oldname)}", newname, text)
                text = text.replace(oldname, newname)
            p.write_text(text, encoding="utf-8")
            done["rewrite_mtl"] += 1
    # 搬空的旧贴图目录：只删「名字像贴图目录且目录已空」的，obj/mtl 还留着的保持原样
    import os as _os
    roots = {}
    for op in plan["ops"]:
        if op["kind"] == "move":
            roots.setdefault(Path(op["src"]).parent, None)
    for d in sorted(roots, key=lambda x: -len(str(x))):
        if d.exists() and not any(d.iterdir()) and d.name.startswith(("贴图生成", "贴图修复", "贴图")):
            _os.rmdir(d)
            done["rmdir"] = done.get("rmdir", 0) + 1
    return done


# ---------------------------------------------------------------- 校验


def check_root(root: Path):
    problems = []
    for asset in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        for outfit in asset.iterdir():
            if not outfit.is_dir() or outfit.name in SKIP:
                continue
            for root_, dirs, files in os.walk(outfit):
                dirs[:] = [d for d in dirs if d not in SKIP and not d.endswith(".fbm")
                   and d not in ("参考件", "局部重试实验")]
                r = Path(root_)
                for f in files:
                    if Path(f).suffix.lower() not in T.IMG_EXT:
                        continue
                    stem = Path(f).stem
                    if _chan(stem) is None and not stem.startswith("texture_pbr"):
                        continue
                    rel = r.relative_to(outfit)
                    if any(p in MESH_DIRS for p in rel.parts):
                        problems.append(f"{outfit.relative_to(root)}/{rel}/{f}: 贴图还在 {rel.parts[0]}/ 下")
                    elif not any(p.startswith(("贴图生成（", "贴图修复（")) for p in rel.parts):
                        problems.append(f"{outfit.relative_to(root)}/{rel}/{f}: 不在 贴图生成/贴图修复 目录")
                    if _chan(stem) is None:
                        problems.append(f"{outfit.relative_to(root)}/{rel}/{f}: 文件名没有通道词")
            # 裸名目录
            for d in dirs:
                if d not in ("贴图", "贴图生成"):
                    continue
                has_tex = any(f.lower().endswith(tuple(T.IMG_EXT)) and (_chan(Path(f).stem) or Path(f).stem.startswith("texture_pbr"))
                              for f in os.listdir(outfit / d))
                if has_tex:
                    problems.append(f"{outfit.relative_to(root)}: 裸名目录 {d}/")
            # mtl 引用必须都能解析
            for root_, dirs, files in os.walk(outfit):
                for f in files:
                    if not f.lower().endswith(".mtl"):
                        continue
                    m = Path(root_) / f
                    for chan, info in T.parse_mtl(m).items():
                        if info.get("missing"):
                            problems.append(f"{m.relative_to(root)}: {chan} 指向不存在的图 {Path(info['path']).name}")
    return problems


def main(argv=None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="贴图存放/命名收敛（plan→apply→check）")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent.parent / "rigcheck-assets"))
    ap.add_argument("--only", default="")
    ap.add_argument("--plan", default="", help="只出计划，落盘 JSON")
    ap.add_argument("--apply", action="store_true", help="执行计划并写改名账")
    ap.add_argument("--check", action="store_true", help="只校验布局是否合规")
    a = ap.parse_args(argv)
    root = Path(a.root)
    if not root.is_dir():
        print(f"用法错误：找不到 {root}", file=sys.stderr)
        return 2
    only = {s.strip() for s in a.only.split(",") if s.strip()} or None

    if a.check:
        probs = check_root(root)
        for p in probs:
            print("  ✗ " + p)
        print(f"  = 违规 {len(probs)} 条")
        return 1 if probs else 0

    plan = plan_root(root, only)
    counts = {}
    for o in plan["ops"]:
        counts[o["kind"]] = counts.get(o["kind"], 0) + 1
    print(f"  计划：mkdir {counts.get('mkdir', 0)} / move {counts.get('move', 0)} / "
          f"extract {counts.get('extract', 0)} / rewrite_mtl {counts.get('rewrite_mtl', 0)}")
    for w in plan["warnings"]:
        print("  ! " + w)
    if a.plan:
        out = Path(a.plan)
        out.parent.mkdir(parents=True, exist_ok=True)
        write_json(out, plan)
        print(f"  → {out}")
    if a.apply:
        done = apply_plan(plan)
        ledger = Path(__file__).resolve().parent.parent / "reports" / "texture" / "normalize_ledger_2026-12-14.json"
        write_json(ledger, {"rev": REV, "root": str(root), "done": done, "ops": plan["ops"]})
        print(f"  已执行：{done}")
        print(f"  → 改名账 {ledger}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
