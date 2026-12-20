# -*- coding: utf-8 -*-
"""genintake.py — 生成批登记一次过（2026-12-01，docs/705；119 §五 的自动化落点）

    python _rigcheck\\run.py genintake <资产目录名> --zip <包/文件/通配> [...] [--dst 子目录]

为什么存在：p2.0 四变体登记实测手敲 ~15 条命令、~10 分钟墙钟（obj_peek×4 → part_peek×4
→ compare×6 → rigfit×4 → status → 手写表），每步重启解释器、同一批文件被解析 4~5 遍，
且流程全靠当轮现推。本命令把同一条链收进**一个进程**：
  解包/重命名（121 教训：包名会骗人——zip 成员 GBK 乱码一律按扩展名重命名为规范件名，
  mtllib/map_* 引用同步改写）→ 逐件现势体检（obj_peek/part_peek/obj_facing/uv/rigfit，
  全部复用既有判据，**不加新判据**）→ 两两 Δ（不挑版）→
  机读落 `.work/variants/` + 走 status_scan/variant_scan 刷新 status.json 与变体页契约 →
  打可粘贴 markdown 表。
边界：解包 + 读数落盘是仅有的写侧动作；**不写 `说明.md`**（叙述归代理/人），
**不挑版、不判定路线**——判定语义与散命令完全一致（同一批函数）。
分工（705 收编轮定）：**散件落 Downloads、归属未定 → 先 `run.py intake` 认领**；
已知资产目录 + 一批变体 → 本命令。**重跑前先 `run.py brief . --asset X` 查现状**：
已有 `.work/variants/intake.json` = 登记跑过，同内容重跑是 no-op（异内容要 --force），别闷头再来一轮。
  读数两处非重复：`.work/variants/` = 资产私有现势快照（本命令写），`reports/part/` = viewer 变体页
契约（尾部经 variant_scan 刷）——同一 part_peek 源、两个消费方。

FBX 入库（2026-12-01，docs/714 §五）：FBX 是权威几何源，OBJ 是工具链消费的派生物。
`--zip` 吃 `.fbx`（单文件/目录/zip 成员均可）：FBX 原样归档，同 stem 的原始 OBJ 不再入库，
改为当场调 `tools/part/fbx_to_obj.py`（Blender 5.2 headless）生成焊后 OBJ 再体检。人手不碰 OBJ。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import atomic_write_bytes, read_json, run_capture, write_json  # noqa: E402
from infrastructure.registry.blender_path import blender_argv  # noqa: E402

import subprocess
import riglib
import json
import os
import re
import shutil
import sys
import time
import zipfile
from pathlib import Path

HERE = TOOL_REPO_ROOT
sys.path.insert(0, str(HERE))

import rigcheck_util  # noqa: E402  （UTF-8 stdio 兜底，GBK 管道防崩）
from infrastructure.registry import slots  # noqa: E402  槽位名单单一事实源（服装层判定与 ref_audit/layout_audit 同口径）
from paths_hash import VOLUME_ASSETS, reports_root, REPO_ROOT  # noqa: E402  报告根唯一事实源
ROOT = REPO_ROOT
rigcheck_util.ensure_utf8_stdio()

MESH = (".obj", ".glb")          # 下游工具链直接消费的格式
FBX = (".fbx",)                  # 权威几何源：入库后必须转成 OBJ 才进体检（docs/714）
SRC_MESH = MESH + FBX            # --zip 认的源格式
AUX = (".mtl", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".bin")
DEFAULT_DST = "生成源（tripo3d-p2）/智能网格"


def _check_landing(root: Path, dst: Path) -> None:
    """入库前落点自检（12-04 云端 AI 卡点 P1）——只认仓 + 验 ignore，不碰判据。

    三件事，任一失败即 SystemExit，在 stage() 写盘之前拦下：
      1. 资产根必须在 git 仓内；
      2. 该仓必须是资源区 rigcheck-assets（认仓名或 remote，防把生成源塞成品区/主仓）；
      3. 目标落点不能被该仓 .gitignore 吃掉（git add 再多次也进不去）。
    不解析 git 输出里的中文路径（Git 会加引号转义），只看退出码与原文。
    """
    def _git(args, cwd):
        return riglib.git_triplet(cwd, *args)

    rc, top, err = _git(["rev-parse", "--show-toplevel"], root)
    if rc != 0:
        raise SystemExit(f"[genintake] 落点校验：资产根 {root} 不在 git 仓内（{err}）。"
                         "生成源必须进资源区仓 rigcheck-assets 的 <资产>/ 下。")
    top = Path(top).resolve()
    rc, url, _ = _git(["config", "--get", "remote.origin.url"], top)
    if VOLUME_ASSETS not in top.name.lower() and VOLUME_ASSETS not in url.lower():
        raise SystemExit(f"[genintake] 落点校验：当前仓 {top}（remote={url or '无'}）不是资源区 "
                         "rigcheck-assets。生成源放这里云端 AI 拿不到，也会和成品区双源分歧。")
    try:
        rel = dst.relative_to(top)
    except ValueError:
        raise SystemExit(f"[genintake] 落点校验：落点 {dst} 不在仓根 {top} 内。")
    rc, out, err = _git(["check-ignore", "-v", "--", rel.as_posix()], top)
    if rc == 0:
        raise SystemExit(f"[genintake] 落点校验：{rel.as_posix()} 被 .gitignore 吃掉（{out}）。"
                         "git add 再多次也进不去；换 <资产>/生成源（<来源>）/。")
    if rc != 1:
        raise SystemExit(f"[genintake] 落点校验：git check-ignore 异常 rc={rc} {err}")


def natural(s):
    return [int(t) if t.isdigit() else str(t).casefold() for t in re.split(r"(\d+)", str(s))]


def decode_name(info):
    """zip 成员名非 UTF-8 标志位时 zipfile 按 cp437 解码；按 GBK 复原出真名（121：包名骗人，扩展名不骗）。"""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        raw = info.filename.encode("cp437")
    except UnicodeEncodeError:
        return info.filename
    for enc in ("gbk", "utf-8"):
        try:
            t = raw.decode(enc)
            if any("一" <= c <= "鿿" for c in t):
                return t
        except (UnicodeDecodeError, LookupError):
            pass
    return info.filename


def _tag_and_stem(name):
    """`静羽-心愿-v3.zip` → (stem=静羽-心愿, tag=3)；认不出 -vN 则 tag=None（由调用方按序补号）。"""
    base = re.sub(r"\.(zip|obj|glb|fbx)$", "", name, flags=re.I)
    m = re.search(r"[-_ ]v(\d+)$", base, flags=re.I)
    return (base[:m.start()], m.group(1)) if m else (base, None)


def _safe(s, fb):
    t = re.sub(r"[^\w.\-]+", "_", s, flags=re.U).strip("._-")
    return t or fb


def expand_srcs(pats):
    """--zip 吃 zip/模型文件/目录/通配串；返回按自然序排的源路径（tag 缺号时按此序补 v1..vN）。"""
    import glob as _glob
    accepted = (".zip",) + SRC_MESH
    out = []
    for p in pats:
        hits = [Path(x) for x in _glob.glob(str(p))]
        if not hits and Path(p).exists():
            hits = [Path(p)]
        for h in hits:
            if h.is_dir():
                out += sorted([q for q in h.iterdir()
                               if q.suffix.lower() in accepted], key=lambda q: natural(q.name))
            elif h.suffix.lower() in accepted:
                out.append(h)
    return sorted(out, key=lambda q: natural(q.name))


def _collect_members(src):
    """一个源（zip 或模型文件）→ [(成员名, bytes)]。模型文件连同名 .mtl/.png 兄弟一起收。

    R38-F21：zip 成员历史上只取 **basename**，不同目录的同名成员会撞成一条
    （`a/x.obj` 与 `b/x.obj` 都变 `x.obj`）——下游 `_plan_rename` 以成员名为键，
    后一个覆盖前一个的映射，最终只落一个文件，前一份静默消失（intake 行仍是两行）。
    按扩展名分档处置：
      · 网格/mtl 同名 → **报错**：一个包里两条同名主网格，没法判断该算一件还是两件，
        静默改名会凭空多算一个变体（变体数直接进下游体检与选稿），必须让人拆包确认；
      · 其余附属件（贴图等）同名 → 加 `_2/_3` 后缀保留两份：贴图撞名是打包噪音，
        丢掉才是真丢数据。
    """
    if src.suffix.lower() == ".zip":
        with zipfile.ZipFile(src) as z:
            out, seen = [], {}
            for info in z.infolist():
                if info.is_dir():
                    continue
                full = decode_name(info).replace("\\", "/")
                nm = os.path.basename(full)
                ext = os.path.splitext(nm)[1].lower()
                if ext not in SRC_MESH + AUX:
                    continue
                if nm in seen:
                    if ext in SRC_MESH or ext == ".mtl":
                        raise SystemExit(
                            f"[genintake] {src.name} 里有同名成员 {nm}："
                            f"{seen[nm]} 与 {full}\n"
                            "  一个包里两条同名网格/mtl 分不清该算一件还是两件——"
                            "请拆包后分别入库（静默改名会凭空多算一个变体）")
                    stem0, ext0 = os.path.splitext(nm)
                    i = 2
                    while f"{stem0}_{i}{ext0}" in seen:
                        i += 1
                    nm = f"{stem0}_{i}{ext0}"
                    print(f"[genintake] {src.name} 内附属件重名：{full} → {nm}")
                seen[nm] = full
                out.append((nm, z.read(info)))
            return out
        # 单文件：带上同 stem 的附属
    out = [(src.name, src.read_bytes())]
    for sib in src.parent.glob(re.escape(src.stem) + ".*"):
        if sib != src and sib.suffix.lower() in AUX:
            out.append((sib.name, sib.read_bytes()))
    return out


def _plan_rename(members, stem, tag):
    """成员名 → 规范名映射：主网格/mtl 用 {stem}-v{tag}.*，贴图加原名尾巴防撞。"""
    mapping, used = {}, set()
    for m, _ in members:
        ext = os.path.splitext(m)[1].lower()
        if ext in SRC_MESH:
            nn = f"{stem}-v{tag}{ext}"
        elif ext == ".mtl":
            nn = f"{stem}-v{tag}.mtl"
        else:
            nn = f"{stem}-v{tag}_{_safe(os.path.splitext(m)[0], 'aux')}{ext}"
        i = 2
        while nn in used:
            nn = f"{Path(nn).stem}_{i}{Path(nn).suffix}"
            i += 1
        mapping[m] = nn
        used.add(nn)
    return mapping


MTL_TEX_KEYS = ("map_kd", "map_ka", "map_ks", "map_ke", "map_kn", "map_bump",
                "map_pr", "map_pm", "map_d", "norm", "bump")


def _fix_refs(text, mapping):
    """mtllib / 材质贴图引用按改名映射同步，防止重命名后断引用（obj 找不着 mtl = 丢材质）。

    贴图行的文件名**不在第二个 token 上**：Tripo 的 normal 常写成
    `map_Bump -bm 1.0 x.jpg` / `bump -bm 1.0 x.jpg`，只认 keyword+1 会把 `-bm` 当文件名，
    于是 normal 静默丢（12-02 六包全中）。所以整行按 token 扫，改所有命中映射的那个。
    """
    by_base = {os.path.basename(k): v for k, v in mapping.items()}
    out = []
    for ln in text.splitlines(keepends=True):
        body = ln.lstrip()
        toks = body.split()
        kw = toks[0].lower() if toks else ""
        if kw == "mtllib" or kw in MTL_TEX_KEYS:
            hit = False
            for i in range(1, len(toks)):
                nn = by_base.get(toks[i].replace("\\", "/").rsplit("/", 1)[-1])
                if nn:
                    toks[i] = nn
                    hit = True
            if hit:
                eol = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "")
                ln = ln[:len(ln) - len(body)] + " ".join(toks) + eol
        out.append(ln)
    return "".join(out)


def _convert_fbx(fbx, obj, force):
    """调 Blender headless 跑 tools/part/fbx_to_obj.py，产出焊后 OBJ（docs/714 §五）。

    先写临时文件再比对：同内容 no-op；异内容无 --force 拒绝；失败不留半个 OBJ。
    FBX 保留原样（权威几何源），OBJ 是派生物。
    """
    from infrastructure.registry import blender_path
    exe = blender_path.try_find()
    if not exe:
        raise SystemExit("[genintake] FBX 入库需要 Blender（tools/part/fbx_to_obj.py 走 bpy）——"
                         "设 RIGCHECK_BLENDER 或把 blender 放进 PATH")
    script = HERE / "tools/part/fbx_to_obj.py"
    if not script.exists():
        raise SystemExit(f"[genintake] 找不到 FBX 转换工具 {script}")
    tmp = obj.with_name(obj.name + f".tmp{os.getpid()}")
    cmd = blender_argv(exe, str(script), str(fbx), str(tmp), factory_startup=True, exit_code=None)
    cp = run_capture(cmd, stderr=subprocess.STDOUT)
    if cp.returncode != 0 or not tmp.exists() or tmp.stat().st_size == 0:
        tmp.unlink(missing_ok=True)
        tail = "\n".join((cp.stdout or "").splitlines()[-12:])
        raise SystemExit(f"[genintake] FBX→OBJ 转换失败：{fbx.name}\n{tail}")
    payload = tmp.read_bytes()
    if obj.exists() and obj.read_bytes() == payload:
        tmp.unlink(missing_ok=True)
        return False
    if obj.exists() and not force:
        tmp.unlink(missing_ok=True)
        raise SystemExit(f"[genintake] {obj.name} 已存在且内容不同于 FBX 转换结果——"
                         "确认用权威 FBX 覆盖请加 --force")
    # 原子落盘口径只留一份（proc_io.atomic_write_bytes），不自己 os.replace
    atomic_write_bytes(obj, payload)
    tmp.unlink(missing_ok=True)
    return True


def stage(srcs, dst, force):
    """解包/改名进 dst，返回 [{path, tag, fbx?}]（仅下游可消费的网格件）。

    同内容视为 no-op，异内容无 --force 拒绝。FBX 同 stem 的原始 OBJ 被判为派生物，
    不当输入收——改由 tools/part/fbx_to_obj.py 现场生成，避免「权威 FBX + 手改 OBJ」两套事实。
    """
    dst.mkdir(parents=True, exist_ok=True)
    # R38-F21：补号必须避让同批的显式 -vN。旧实现 auto 从 1 逐个递增、完全不看别的源，
    # 于是「无号包 + b-v1.zip」两个源都拿到 tag=1 → 下游按 tag 写同一个 v1_part.json，
    # 后处理的覆盖前者（intake.json 的 rows 仍两行，前一件的逐件体检读数静默丢失）。
    # 口径：补号取「最小未占用正整数」——同批内 tag 唯一，且尽量贴近文件名的自然序。
    _taken = {int(t) for t in (_tag_and_stem(s.name)[1] for s in srcs)
              if t and t.isdigit()}
    auto = 0

    def _next_auto() -> int:
        nonlocal auto
        while True:
            auto += 1
            if auto not in _taken:
                _taken.add(auto)
                return auto

    staged = []
    for oi, src in enumerate(srcs, 1):
        members = _collect_members(src)
        stem, tag = _tag_and_stem(src.name)
        tag_src = "name"
        if not tag:
            tag = str(_next_auto())
            tag_src = "auto"  # 文件名不带 -vN：按 --zip 通配的自然序补号（顺序 = 点击/命名顺序，非质量序）
        fbx_stems = {os.path.splitext(m)[0] for m, _ in members
                     if os.path.splitext(m)[1].lower() in FBX}
        members = [(m, d) for m, d in members
                   if not (os.path.splitext(m)[1].lower() == ".obj"
                           and os.path.splitext(m)[0] in fbx_stems)]
        mapping = _plan_rename(members, stem, tag)
        for m, data in members:
            ext = os.path.splitext(m)[1].lower()
            tgt = dst / mapping[m]
            text = None
            if ext in (".obj", ".mtl"):
                try:
                    text = _fix_refs(data.decode("utf-8"), mapping)
                except UnicodeDecodeError:
                    text = None
            payload = text.encode("utf-8") if text is not None else data
            if tgt.exists() and not force and tgt.read_bytes() != payload:
                raise SystemExit(f"[genintake] {tgt.name} 已存在且内容不同——确认要覆盖请加 --force")
            tgt.write_bytes(payload)
            if ext in SRC_MESH:
                item = {"path": tgt, "tag": f"v{tag}", "origin": src.name, "member": m,
                        "tag_src": tag_src, "order": oi}
                if ext in FBX:
                    obj = tgt.with_suffix(".obj")
                    changed = _convert_fbx(tgt, obj, force)
                    item = dict(item, path=obj, fbx=tgt.name)
                    print(f"[genintake] FBX→OBJ {tgt.name} → {obj.name}"
                          f"（{'重写' if changed else '同内容跳过'}）")
                staged.append(item)
        print(f"[genintake] 解包 {src.name} → " + ", ".join(sorted(mapping.values())))
    return sorted(staged, key=lambda s: natural(s["tag"]))


def write_provenance(root: Path, asset: str, dst: Path, staged: list) -> Path:
    """v 号位置溯源账（docs/720）：tag 取自文件名还是补号、解包顺序、包内成员原名、件指纹。

    为什么要单独留一份：`.work/variants/intake.json` 不进库，全仓只剩 2 份——
    「生成端是不是把好结果排在 v1/v4」这种问题，没有原始包名与顺序就永远只能靠印象。
    键含 origin+member，故「一个包出多件」（命名成 -v1/_v1_2）与「四次下载」（v1..v4）两种形状都留得下。
    """
    from rigcheck_util import sha256_of
    pdir = reports_root() / "part" / asset
    pdir.mkdir(parents=True, exist_ok=True)
    dst_path = pdir / "_provenance.json"
    doc = {"schema": 1, "asset": asset, "batches": {},
           "note": ("genintake 入库溯源（docs/720）：tag_src=name 表示 -vN 抄自下载文件名，"
                    "auto 表示按 --zip 自然序补号；order = 本次 --zip 的源序号；"
                    "sha16 是入库后网格件指纹，与 *_parts.json 的 src_sha 同口径")}
    if dst_path.is_file():
        try:
            old = read_json(dst_path)
            if isinstance(old.get("batches"), dict):
                doc["batches"] = old["batches"]
        except Exception:
            pass  # 读不懂就重建，别拿半截脏账继续 merge
    rel = str(dst.relative_to(root)).replace("\\", "/")
    b = doc["batches"].setdefault(rel, {"updated": "", "variants": {}})
    b["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    for s in staged:
        key = f"{s['tag']}::{s.get('origin', '')}::{s.get('member', '')}"
        b["variants"][key] = {
            "tag": s["tag"], "tag_src": s.get("tag_src", ""), "order": s.get("order", 0),
            "origin": s.get("origin", ""), "member": s.get("member", ""),
            "obj": str(s["path"].relative_to(root)).replace("\\", "/"),
            "fbx": (str((s["path"].parent / s["fbx"]).relative_to(root)).replace("\\", "/")
                    if s.get("fbx") else ""),
            "sha16": sha256_of(s["path"], short=16) or "",
        }
    write_json(dst_path, doc, indent=1)
    return dst_path


def analyze_one(p):
    """单件现势体检：全部调用既有函数（peek/part_peek/obj_facing/uv/rigfit），零新判据。"""
    from diagnostics.probes import obj_peek
    from tools.part import part_peek
    if p.suffix.lower() in FBX:
        raise SystemExit(f"[genintake] {p.name} 是 FBX 二进制，不能进体检链——"
                         "应由 tools/part/fbx_to_obj.py 先转 OBJ（docs/714 §五）")
    row = {"file": p.name}
    if p.suffix.lower() == ".obj":
        pk = obj_peek.peek(str(p))
        row.update(tri=pk["tri_equiv"], verts=pk["verts"], quads_pct=pk["quads_pct"],
                   parts=pk["weld_components"], largest_pct=pk["weld_largest_pct"],
                   boundary=pk["weld_boundary_edges"], nonmanifold=pk["weld_nonmanifold_edges"],
                   flip=pk["flip_edges"], neg_vol=pk["neg_vol_comps"], uv=pk["uv"], mb=pk["mb"])
        if pk["uv"]:
            from uv import uv_peek
            fvs, fvts, vt, vc, _, _ = uv_peek.parse_uv(str(p))
            row["uv_islands"] = uv_peek.uv_island_count(fvs, fvts, vt, vc)
    else:
        row.update(notes="GLB 件：tri/绑定/uv 走 run.py gate 与 glb_uv_peek（本表不重复解析）")
    pp = part_peek.analyze(str(p))
    parts = pp.get("parts") or []
    if isinstance(pp, list):
        pp, parts = pp[0], (pp[0].get("parts") or [])
    band = [x.get("y_band") or 0 for x in parts] or [0]
    row.update(part_top=max(band), foot_parts=sum(1 for b in band if b < 0.15),
               suspect=sum(1 for x in parts if x.get("suspect")))
    from tools.geometry import obj_facing
    fr = obj_facing.analyze(str(p))
    if fr.get("ok"):
        row.update(front=fr.get("front"), cand="/".join(fr.get("candidates") or []),
                   sign_conf=fr.get("sign_confidence"), height_m=fr.get("height_m"))
    else:
        row["front"] = f"判不出({fr.get('reason','?')[:40]})"
    from tools.rig import rigfit
    _, verdict, _ = rigfit.fit(str(p))
    row["rigfit"] = verdict
    return row, pp


def wjson(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, obj, indent=1)


def _outfit_layers(adir: Path) -> list:
    """一级目录里含 参考图/生成源/绑定 的服装层（与 ref_audit.is_outfit 同口径）。"""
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


def run(a) -> int:
    root = Path(a.root).resolve()
    adir = root / a.asset
    if not adir.is_dir():
        raise SystemExit(f"[genintake] 找不到资产目录 {adir}。"
                         f"默认根已指向资源区 rigcheck-assets；资产名拼错、或资产在别的仓时"
                         f"显式传 --root 覆盖（嵌套 B / 平级 A 自动认）；当前 root={root}")
    srcs = expand_srcs(a.zips)
    if not srcs:
        raise SystemExit("[genintake] --zip 没匹配到任何 zip/模型文件")
    dst = adir / (a.dst or DEFAULT_DST)
    outfits = _outfit_layers(adir)
    try:
        dst_first = dst.relative_to(adir).parts[0] if dst != adir else ""
    except ValueError:
        dst_first = ""
    if outfits and dst_first.startswith(slots.GEN_SRC):
        raise SystemExit(
            f"[genintake] 资产已有服装层 {outfits}，生成源不能落资产级（dst={dst_first}/…）："
            f"归不到服装、layout_audit 判 A2 硬红（docs/753 同族）。\n"
            f"  改法：--dst \"{outfits[0]}/生成源（tripo3d-p2）/智能网格\"")
    _check_landing(root, dst)  # 写盘前拦：放错仓/被 ignore 立刻退，不留半截字节
    t0 = time.time()
    staged = stage(srcs, dst, bool(getattr(a, "force", False)))

    # .work/variants：119 §五 要求逐版读数落资产私有沙箱
    work = adir / ".work" / "variants"
    rows = []
    for s in staged:
        row, pp = analyze_one(s["path"])
        row["tag"] = s["tag"]
        row["tag_src"] = s.get("tag_src", "")
        row["origin"] = s.get("origin", "")
        row["order"] = s.get("order", 0)
        if s.get("fbx"):
            row["fbx"] = str((s["path"].parent / s["fbx"]).relative_to(root)).replace("\\", "/")
        pp["file"] = str(s["path"].relative_to(root)).replace("\\", "/")  # 183：读数不带绝对路径
        wjson(work / f"{s['tag']}_part.json", pp)
        rows.append(row)
    objs = [s["path"] for s in staged if s["path"].suffix.lower() == ".obj"]
    if len(objs) >= 2:
        from tools.geometry import obj_diff
        import itertools
        pairs = (list(itertools.combinations(objs, 2)) if len(objs) <= 6
                 else list(zip(objs, objs[1:])))  # >6 版只比相邻对（同 variant_scan 防组合爆炸）
        for x, y in pairs:
            wjson(work / f"diff__{x.stem}__{y.stem}.json",
                  obj_diff.diff_json(str(x), str(y), mode=obj_diff.pair_mode(x.name, y.name)))
    wjson(work / "intake.json", {"asset": a.asset, "dst": str(dst.relative_to(root)).replace("\\", "/"),
                                 "generated": time.strftime("%Y-%m-%dT%H:%M:%S"), "rows": rows,
                                 "note": "genintake 现势读数（docs/705）；FBX 为权威源、OBJ 为转换派生物（docs/714）；"
                                         "叙述与选版进 说明.md，本文件不代替"})
    prov = write_provenance(root, a.asset, dst, staged)
    try:
        prov_rel = str(prov.relative_to(root)).replace("\\", "/")
    except ValueError:
        # 溯源账落工具仓 reports（reports_root 口径），资产根在资源区/成品区时跨仓，展示绝对路径
        prov_rel = str(prov).replace("\\", "/")
    print(f"[genintake] 溯源账（v 号来源/顺序）→ {prov_rel}")

    # 刷新 status.json（原子替换同 cmd_status）+ 变体页契约读数
    from infrastructure.registry import status_scan
    from variant import variant_scan
    doc = status_scan.scan_tree(root)
    dest = reports_root() / "status.json"
    # 临时根（测试夹具 / 一次性试跑）不写共享账：做一次 intake 就把 /tmp 的树写进
    # reports/status.json，后续所有读者拿到的都是假账（2026-12-07 test_regression 实测）。
    rootp = Path(root).resolve()
    repo_root = Path(rigcheck_util.REPO_ROOT).resolve()
    if rootp == repo_root or repo_root in rootp.parents:
        rigcheck_util.write_json(dest, doc, indent=1)
    else:
        print(f"[genintake] 临时根（{rootp}）不写共享 status.json，账本保持原样")
    rec = next((r for r in doc["assets"] if r["dir"] == a.asset), None)
    vs = variant_scan.scan_asset(root, rec, True, False,
                                 tool_root=rigcheck_util.REPO_ROOT) if rec else {}
    print(f"[genintake] 体检 {len(rows)} 件 · 变体契约 parts={vs.get('parts', 0)} diffs={vs.get('diffs', 0)} · {time.time() - t0:.1f}s")

    # 可粘贴表（数字全部来自上面的行，别处不再手抄）
    print("\n—— 以下 markdown 可直接贴 `说明.md` ——\n")
    hdr = ("版本", "三角面", "顶点", "焊后件数", "最大件占比%", "边界边", "非流形边", "绕向反常",
           "UV(vt/岛)", "脚件", "可疑件", "最大带", "面朝", "rigfit")
    print("| " + " | ".join(hdr) + " |")
    print("|" + "---|" * len(hdr))
    for r in rows:
        uv = f"{r.get('uv', '—')}" + (f"/{r['uv_islands']}" if r.get("uv_islands") is not None else "")
        face = r.get("front", "—")
        if r.get("cand") and "/" in r["cand"]:
            face += f"→{r['cand']}({r.get('sign_conf', '')})"
        print("| " + " | ".join(str(x) for x in (
            r["tag"], f"{r.get('tri', '—'):,}" if isinstance(r.get('tri'), int) else r.get('tri', '—'),
            f"{r.get('verts', '—'):,}" if isinstance(r.get('verts'), int) else r.get('verts', '—'),
            r.get("parts", "—"), r.get("largest_pct", "—"),
            r.get("boundary", "—"), r.get("nonmanifold", "—"), r.get("flip", "—"),
            uv if r.get("tri") else "glb", r.get("foot_parts", "—"), r.get("suspect", "—"),
            f"{r.get('part_top', 0):.2f}" if r.get("part_top") is not None else "—",
            face, r.get("rigfit", "—"))) + " |")
    if any(r.get("uv", 1) == 0 for r in rows):
        print("\n提醒：零 UV 白模——G2 贴图：单网格走网页 Smart UV（G2 网页 UV，Save 后导出 UV-only 件），"
              "拆分件走拆分补全→网页贴图（G2 拆分→补全→G2 网页贴图；`g2-smart-uv`、docs/730）；"
              "朝向读数置信低时绑骨前逐件 objface --render 复核（别按本表定 import 轴）。")
    print("\n列含义（人话版）："
          "\n  焊后件数 = 把重合顶点焊起来后，模型碎成几块独立的小块；个位数到几十都正常"
          "\n  最大件占比% = 最大那块占全部顶点的比例；分件模型看它——<45% = 拆得开，能局部换装/换材质"
          "\n  边界边/非流形边 = 网格的破口和病态边；数量大先别慌，目视看有没有真破洞"
          "\n  UV(vt/岛) = UV 坐标数/UV 岛数；0 = 白模没 UV")
    print(f"\n下一步：读数贴 `{a.asset}/说明.md`，阶段指针手写；`run.py table --write` 回填机读块。")
    return 0
