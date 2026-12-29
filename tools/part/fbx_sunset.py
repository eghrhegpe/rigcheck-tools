# -*- coding: utf-8 -*-
"""tools/part/fbx_sunset.py — FBX→OBJ 覆盖只读扫描与移除提醒（2026-12-29，docs/714）

为什么存在：docs/714 定 FBX 为权威几何源、OBJ 为派生物；库存里大量静态 FBX 与
同 stem 焊后 OBJ 并存（双份）。清理前必须逐件确认「OBJ 已在、面型/四边面/UV 对得上」
才给移除提醒；带骨架/动作的 FBX 是动作源，永不提醒删。

用法：
  python _rigcheck\\run.py fbxsunset
  python _rigcheck\\tools\\part\\fbx_sunset.py [--root <rigcheck-assets>] [--json out.json]
  blender -b --factory-startup -P _rigcheck\\tools\\part\\fbx_sunset.py -- --_probe-list <txt> --_probe-out <json>

只读承诺：不删除、不转换、不写资源文件；除 `.work/fbx_sunset/meta_cache.json`
（按 size+mtime 缓存 Blender 元数据）和显式 `--json` 报告外不落盘。
分类口径：
  REMOVABLE              静态 FBX + 同 stem OBJ 面数/quad/tri 全等（FBX 带 UV 时 OBJ 也须有 vt）
  REMOVABLE_CORRUPT_FBX  FBX 导入失败，但同 stem OBJ 已存在（未做面型校验，需人工看一眼）
  KEEP_RIGGED            含骨架/动作（armature / action > 0）→ 保留 FBX
  NEEDS_CONVERT          静态 FBX 无同 stem OBJ → 先用 tools/part/fbx_to_obj.py 转 OBJ
  MISMATCH               同 stem OBJ 在但面型/UV 不一致 → 先别删
  CORRUPT_FBX_NO_OBJ     FBX 导入失败且无同 stem OBJ
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  path bootstrap
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import atomic_write_text, run_capture  # noqa: E402
from infrastructure.registry import blender_path  # noqa: E402

HERE = TOOL_REPO_ROOT
CACHE_DIR = HERE / ".work" / "fbx_sunset"
CACHE_FILE = CACHE_DIR / "meta_cache.json"
REPORT_VERSION = 1

STATUS_ORDER = (
    "REMOVABLE",
    "REMOVABLE_CORRUPT_FBX",
    "KEEP_RIGGED",
    "NEEDS_CONVERT",
    "MISMATCH",
    "CORRUPT_FBX_NO_OBJ",
)
STATUS_LABELS = {
    "REMOVABLE": "面型一致，可提醒删 FBX（OBJ 已在）",
    "REMOVABLE_CORRUPT_FBX": "FBX 导入失败，同 stem OBJ 已在（未校验面型，可提醒删 FBX）",
    "KEEP_RIGGED": "带骨架/动作，保留 FBX（不可转 OBJ）",
    "NEEDS_CONVERT": "静态、无同 stem OBJ，待转换后再谈删 FBX",
    "MISMATCH": "同 stem OBJ 在但面型/UV 不一致，先别删",
    "CORRUPT_FBX_NO_OBJ": "FBX 导入失败且无同 stem OBJ",
}
REMINDER_STATUSES = ("REMOVABLE", "REMOVABLE_CORRUPT_FBX")
MESH_SUFFIXES = (".fbx", ".obj", ".glb")


class FbxSunsetError(RuntimeError):
    """扫描环境不满足（缺 Blender / 探测失败），由 main 转成退出码 2。"""


# ───────────────────────────── Blender 侧：逐件探测 FBX ─────────────────────────────

def _blender_probe_main(argv):
    """在 Blender `-P` 内跑：读路径列表 → 逐件导入 FBX → 写 JSON 列表。"""
    import bpy

    args = list(argv)
    if "--" in args:
        args = args[args.index("--") + 1:]
    list_path = out_path = None
    i = 0
    while i < len(args):
        if args[i] == "--_probe-list" and i + 1 < len(args):
            list_path = args[i + 1]
            i += 2
            continue
        if args[i] == "--_probe-out" and i + 1 < len(args):
            out_path = args[i + 1]
            i += 2
            continue
        i += 1
    if not list_path or not out_path:
        print("PROBE_ERROR missing --_probe-list/--_probe-out")
        return 2
    paths = [ln.strip() for ln in Path(list_path).read_text(encoding="utf-8").splitlines() if ln.strip()]
    records = []
    for src in paths:
        rec = {"path": src, "ok": False}
        try:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.import_scene.fbx(filepath=src)
            meshes = [o for o in bpy.data.objects if o.type == "MESH"]
            arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
            verts = polys = quads = tris = ngons = uv_layers = 0
            for ob in meshes:
                me = ob.data
                verts += len(me.vertices)
                uv_layers = max(uv_layers, len(me.uv_layers))
                for poly in me.polygons:
                    n = len(poly.vertices)
                    polys += 1
                    if n == 4:
                        quads += 1
                    elif n == 3:
                        tris += 1
                    else:
                        ngons += 1
            rec.update(
                ok=True,
                verts=verts,
                polys=polys,
                quads=quads,
                tris=tris,
                ngons=ngons,
                uv_layers=uv_layers,
                meshes=len(meshes),
                armatures=len(arms),
                bones=sum(len(a.data.bones) for a in arms),
                actions=len(bpy.data.actions),
            )
        except Exception as exc:  # noqa: BLE001 — 坏 FBX 记下错误继续下一件
            first = ""
            for line in str(exc).splitlines():
                if line.strip():
                    first = line.strip()
                    break
            rec["error"] = (first or exc.__class__.__name__)[:240]
        records.append(rec)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"PROBE_DONE n={len(records)} ok={sum(1 for r in records if r.get('ok'))}")
    return 0


# ───────────────────────────── 纯 Python 侧：扫描与分类 ─────────────────────────────

def obj_stats(path):
    """解析 OBJ 文本统计 v / vt / 面数（quad/tri/ngon）。只读，逐行流式。"""
    v = vt = faces = quads = tris = ngons = 0
    with open(path, "rb") as fh:
        for raw in fh:
            if raw.startswith(b"v "):
                v += 1
            elif raw.startswith(b"vt "):
                vt += 1
            elif raw.startswith(b"f "):
                n = len(raw.split()) - 1
                if n < 3:
                    continue
                faces += 1
                if n == 4:
                    quads += 1
                elif n == 3:
                    tris += 1
                else:
                    ngons += 1
    return {"v": v, "vt": vt, "faces": faces, "quads": quads, "tris": tris, "ngons": ngons}


def _short_error(err, limit=120):
    """Blender 报错常是 `Error: Couldn't open file '<长路径>' (真正原因)`；优先留括号里的原因。"""
    s = " ".join(str(err or "import failed").split())
    m = re.search(r"\(([^()]{8,})\)\s*$", s)
    if m:
        s = m.group(1)
    return s if len(s) <= limit else s[:limit - 3] + "..."


def classify_fbx(meta, obj_meta, has_glb=False):
    """把单件 FBX 的 Blender 元数据 + 同 stem OBJ 统计 → (status, reason)。

    纯函数，便于单测；不碰盘。meta 来自 Blender 探测（含 error / armatures / actions 等）。
    """
    if meta.get("error") or meta.get("ok") is False:
        err = _short_error(meta.get("error"))
        if obj_meta is not None:
            return "REMOVABLE_CORRUPT_FBX", (
                f"FBX 无法被 Blender 解析（{err}）；同 stem OBJ 已在（{obj_meta['faces']} 面："
                f"{obj_meta['quads']} quad / {obj_meta['tris']} tri），可删 FBX（未做面型校验）"
            )
        return "CORRUPT_FBX_NO_OBJ", f"FBX 无法被 Blender 解析（{err}），且无同 stem OBJ"

    arms = int(meta.get("armatures", 0) or 0)
    bones = int(meta.get("bones", 0) or 0)
    actions = int(meta.get("actions", 0) or 0)
    if arms > 0 or bones > 0 or actions > 0:
        return "KEEP_RIGGED", (
            f"含骨架/动作（armatures={arms} bones={bones} actions={actions}），"
            "属动作源，保留 FBX，不转 OBJ"
        )

    if obj_meta is None:
        why = "无同 stem OBJ；静态 FBX 需先用 fbx_to_obj.py 转 OBJ，确认覆盖后才可删 FBX"
        if has_glb:
            why += "（同 stem 有 GLB，但 GLB 已三角化，不能替代四边面 OBJ）"
        return "NEEDS_CONVERT", why

    fp = int(meta.get("polys", 0) or 0)
    fq = int(meta.get("quads", 0) or 0)
    ft = int(meta.get("tris", 0) or 0)
    if (obj_meta["faces"], obj_meta["quads"], obj_meta["tris"]) != (fp, fq, ft):
        return "MISMATCH", (
            f"面型不一致：FBX polys={fp} quad={fq} tri={ft} / "
            f"OBJ faces={obj_meta['faces']} quad={obj_meta['quads']} tri={obj_meta['tris']}"
        )
    fbx_uv = int(meta.get("uv_layers", 0) or 0) > 0
    if fbx_uv and obj_meta["vt"] <= 0:
        return "MISMATCH", "FBX 带 UV，但同 stem OBJ 无 vt，先别删"

    notes = [f"面型一致（{fp} 面：{fq} quad / {ft} tri）"]
    fv = int(meta.get("verts", 0) or 0)
    if fv and obj_meta["v"] > fv:
        notes.append(f"OBJ 顶点未焊（{obj_meta['v']} vs FBX 焊后 {fv}），面型不受影响")
    elif fv and obj_meta["v"] < fv:
        notes.append(f"OBJ 顶点数少于 FBX（{obj_meta['v']} vs {fv}），建议人工复核")
    if fbx_uv:
        notes.append(f"UV 保留（OBJ vt={obj_meta['vt']}）")
    return "REMOVABLE", "；".join(notes)


def _list_asset_files(root):
    """列出 root 下工作树里的 .fbx/.obj/.glb，返回 posix 相对路径列表。

    优先 `git ls-files -co --exclude-standard -z`（尊重 .gitignore、与仓库一致）；
    非 git 目录退回 os.walk（跳过 .git/.work/__pycache__）。
    """
    root = Path(root)
    rels = []
    proc = None
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"],
            capture_output=True,
        )
    except OSError:
        proc = None  # 没有 git 可用 → 退回 os.walk
    if proc is not None and proc.returncode == 0:
        for raw in proc.stdout.split(b"\0"):
            if not raw:
                continue
            rel = raw.decode("utf-8", "surrogateescape")
            if not rel.lower().endswith(MESH_SUFFIXES):
                continue
            if (root / rel).is_file():
                rels.append(rel.replace("\\", "/"))
        return sorted(set(rels))
    skip = {".git", ".work", "__pycache__"}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip]
        for fn in filenames:
            if fn.lower().endswith(MESH_SUFFIXES):
                rel = os.path.relpath(os.path.join(dirpath, fn), root).replace("\\", "/")
                rels.append(rel)
    return sorted(set(rels))


def _mesh_key(rel):
    p = Path(rel)
    return (str(p.parent).lower().replace("\\", "/"), p.stem.lower())


def _load_cache(path=CACHE_FILE):
    data = None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("entries"), dict):
            return data
    except (OSError, ValueError):
        data = None
    return {"version": 1, "entries": {}}


def _save_cache(cache, path=CACHE_FILE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(str(path), json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True))


def _probe_fbx(root, fbx_rels, cache, refresh=False, quiet=False, cache_path=CACHE_FILE):
    """补探缺失/过期（size+mtime 变）的 FBX；返回 (metas_by_rel, newly_probed_count)。"""
    root = Path(root)
    metas = {}
    need = []
    for rel in fbx_rels:
        abs_p = root / rel
        st = abs_p.stat()
        ent = cache["entries"].get(rel)
        if (not refresh and isinstance(ent, dict)
                and ent.get("size") == st.st_size and ent.get("mtime_ns") == st.st_mtime_ns
                and isinstance(ent.get("meta"), dict)):
            metas[rel] = ent["meta"]
            continue
        need.append((rel, st.st_size, st.st_mtime_ns))

    if not need:
        return metas, 0

    exe = blender_path.try_find()
    if not exe:
        raise FbxSunsetError(
            "未找到 Blender 可执行文件（试过 RIGCHECK_BLENDER / 常见安装路径）；"
            "请设置环境变量 RIGCHECK_BLENDER 后重跑"
        )
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    list_file = CACHE_DIR / "probe_list.txt"
    out_file = CACHE_DIR / "probe_out.json"
    atomic_write_text(str(list_file), "\n".join(str((root / rel).resolve()) for rel, _, _ in need))
    cmd = blender_path.blender_argv(
        exe, str(Path(__file__).resolve()), "--_probe-list", str(list_file),
        "--_probe-out", str(out_file), factory_startup=True,
    )
    if not quiet:
        print(f"fbx_sunset: Blender 探测 {len(need)} 个 FBX（缓存命中 {len(metas)}）…", flush=True)
    proc = run_capture(cmd, stderr=subprocess.STDOUT)
    if proc.returncode != 0 or not out_file.exists():
        tail = "\n".join((proc.stdout or "").splitlines()[-8:])
        raise FbxSunsetError(f"Blender 探测失败 rc={proc.returncode}\n{tail}")
    records = json.loads(out_file.read_text(encoding="utf-8"))
    by_abs = {os.path.normcase(os.path.abspath(r["path"])): r for r in records if isinstance(r, dict) and r.get("path")}
    for rel, size, mtime_ns in need:
        abs_key = os.path.normcase(os.path.abspath(str(root / rel)))
        rec = by_abs.get(abs_key)
        if rec is None:
            meta = {"ok": False, "error": "probe output missing this file"}
        else:
            meta = {k: v for k, v in rec.items() if k != "path"}
        cache["entries"][rel] = {"size": size, "mtime_ns": mtime_ns, "meta": meta}
        metas[rel] = meta
    cache["version"] = 1
    _save_cache(cache, cache_path)
    return metas, len(need)


def scan(root, refresh_meta=False, quiet=False, cache_path=CACHE_FILE):
    """只读扫描 root：返回报告 dict（含 summary / items）。不删、不转、不改资源文件。"""
    root = Path(root).resolve()
    rels = _list_asset_files(root)
    fbx_rels = [r for r in rels if r.lower().endswith(".fbx")]
    obj_by_key = {}
    glb_keys = set()
    for rel in rels:
        low = rel.lower()
        if low.endswith(".obj"):
            obj_by_key[_mesh_key(rel)] = rel
        elif low.endswith(".glb"):
            glb_keys.add(_mesh_key(rel))

    cache = _load_cache(cache_path)
    metas, probed = _probe_fbx(root, fbx_rels, cache, refresh=refresh_meta,
                              quiet=quiet, cache_path=cache_path)

    obj_cache = {}
    items = []
    status_counts = {s: 0 for s in STATUS_ORDER}
    status_bytes = {s: 0 for s in STATUS_ORDER}
    obj_total = sum((root / r).stat().st_size for r in obj_by_key.values())
    for rel in fbx_rels:
        abs_p = root / rel
        size = abs_p.stat().st_size
        meta = metas.get(rel, {})
        key = _mesh_key(rel)
        obj_rel = obj_by_key.get(key)
        obj_meta = None
        obj_size = 0
        if obj_rel:
            if obj_rel not in obj_cache:
                obj_cache[obj_rel] = obj_stats(root / obj_rel)
            obj_meta = obj_cache[obj_rel]
            obj_size = (root / obj_rel).stat().st_size
        has_glb = key in glb_keys
        status, reason = classify_fbx(meta, obj_meta, has_glb=has_glb)
        status_counts[status] = status_counts.get(status, 0) + 1
        status_bytes[status] = status_bytes.get(status, 0) + size
        items.append({
            "path": rel,
            "size": size,
            "status": status,
            "reason": reason,
            "obj": obj_rel,
            "obj_size": obj_size,
            "obj_stats": obj_meta,
            "has_glb": has_glb,
            "fbx_meta": {k: meta.get(k) for k in (
                "ok", "error", "verts", "polys", "quads", "tris", "ngons",
                "uv_layers", "armatures", "bones", "actions", "meshes") if k in meta},
        })

    removable_n = sum(status_counts[s] for s in REMINDER_STATUSES)
    removable_bytes = sum(status_bytes[s] for s in REMINDER_STATUSES)
    fbx_bytes = sum(i["size"] for i in items)
    summary = {
        "fbx_total": len(items),
        "fbx_bytes": fbx_bytes,
        "obj_total": len(obj_by_key),
        "obj_bytes": obj_total,
        "status_counts": status_counts,
        "status_bytes": status_bytes,
        "removable_total": removable_n,
        "removable_bytes": removable_bytes,
        "removable_pct": round(100.0 * removable_bytes / fbx_bytes, 1) if fbx_bytes else 0.0,
        "probed_now": probed,
    }
    return {
        "tool": "fbx_sunset",
        "version": REPORT_VERSION,
        "read_only": True,
        "root": str(root),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "summary": summary,
        "items": items,
    }


def _fmt_mb(n):
    return f"{n / 1048576:.1f} MB"


def render_text(report, list_limit=20):
    """把报告渲染成终端摘要 + 分类清单（只读提醒）。"""
    s = report["summary"]
    lines = [
        "FBX_SUNSET 只读扫描（不删除、不转换、不改资源）",
        f"root: {report['root']}",
        f"FBX {s['fbx_total']} 个 / {_fmt_mb(s['fbx_bytes'])}；同目录 OBJ {s['obj_total']} 个 / {_fmt_mb(s['obj_bytes'])}",
        "",
    ]
    for st in STATUS_ORDER:
        n = s["status_counts"].get(st, 0)
        b = s["status_bytes"].get(st, 0)
        lines.append(f"  {st:<22} {n:>3} 个 / {_fmt_mb(b):>10}  {STATUS_LABELS[st]}")
    lines.append("")
    lines.append(
        f"可提醒移除（REMOVABLE + REMOVABLE_CORRUPT_FBX）: {s['removable_total']} 个 / "
        f"{_fmt_mb(s['removable_bytes'])}（占 FBX 字节 {s['removable_pct']}%）"
    )
    if s.get("probed_now"):
        lines.append(f"本次 Blender 新探测 {s['probed_now']} 个 FBX；其余走 size+mtime 缓存")
    lines.append("提示：本工具只输出移除提醒，不执行删除；确认清单后请自行 git rm 并同步台账。")

    by_status = {st: [] for st in STATUS_ORDER}
    for it in report["items"]:
        by_status.setdefault(it["status"], []).append(it)
    for st in STATUS_ORDER:
        rows = sorted(by_status.get(st, []), key=lambda x: (-x["size"], x["path"]))
        if not rows:
            continue
        lines.append("")
        lines.append(f"[{st}] {STATUS_LABELS[st]}（{len(rows)} 个）")
        shown = rows if list_limit <= 0 else rows[:list_limit]
        for it in shown:
            extra = f" | OBJ={it['obj']}" if it.get("obj") else ""
            if it["status"] == "NEEDS_CONVERT" and it.get("has_glb"):
                extra += " | 有同 stem GLB"
            lines.append(f"  - {it['path']}  ({_fmt_mb(it['size'])}){extra}")
            lines.append(f"      {it['reason']}")
        if len(shown) < len(rows):
            lines.append(f"  … 其余 {len(rows) - len(shown)} 个（--list-limit 0 显示全部）")
    return "\n".join(lines)


def build_parser():
    ap = argparse.ArgumentParser(description="FBX→OBJ 覆盖只读扫描：输出可移除 FBX 提醒（不删不改）")
    ap.add_argument("--root", default=str(_default_root()), help="资源根（默认 rigcheck-assets）")
    ap.add_argument("--refresh-meta", action="store_true", help="忽略 size+mtime 缓存，重跑 Blender 探测全部 FBX")
    ap.add_argument("--json", dest="json_out", default=None, help="机读报告落盘路径（可选；不写默认零文件）")
    ap.add_argument("--quiet", action="store_true", help="只打汇总/不显示 Blender 进度")
    ap.add_argument("--list-limit", type=int, default=20, help="每类终端最多列几条（默认 20；0=不限）")
    ap.add_argument("--no-cache", action="store_true", help="兼容 run.py 公共参数（同 --refresh-meta）")
    return ap


def _default_root():
    try:
        from rigcheck_util import default_asset_root
        return default_asset_root()
    except Exception:  # noqa: BLE001
        return str(Path(TOOL_REPO_ROOT).parent / "rigcheck-assets")


def main(argv=None):
    import rigcheck_util
    rigcheck_util.ensure_utf8_stdio()
    if argv is None:
        argv = sys.argv[1:]
    if "--_probe-list" in argv or "--_probe-out" in argv:
        return _blender_probe_main(sys.argv)
    a = build_parser().parse_args(argv)
    try:
        report = scan(
            a.root,
            refresh_meta=bool(a.refresh_meta or a.no_cache),
            quiet=a.quiet,
            cache_path=CACHE_FILE,
        )
    except FbxSunsetError as exc:
        print(f"fbx_sunset: {exc}", file=sys.stderr)
        return 2
    print(render_text(report, list_limit=a.list_limit))
    if a.json_out:
        out = Path(a.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(str(out), json.dumps(report, ensure_ascii=False, indent=2))
        print(f"\n报告已写入: {out}")
    return 0


if __name__ == "__main__":
    if "--_probe-list" in sys.argv or "--_probe-out" in sys.argv:
        sys.exit(_blender_probe_main(sys.argv))
    sys.exit(main())
