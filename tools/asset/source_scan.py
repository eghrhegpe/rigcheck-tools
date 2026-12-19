# -*- coding: utf-8 -*-
"""tools/asset/source_scan.py — 全扫「未绑定」源网格：离开 .blend 之后还剩什么可抓

    python _rigcheck/source_scan.py <root> [root ...] [--json out.json] [--md out.md]
                                    [--ext obj,fbx,glb]

名字避坑：`diagnostics/probes/unbound_scan.py` 是**静态查未绑定名**（NameError 类）、`mesh_sweep.py` 是
探针骨×角度扫描，两者都与此无关，勿混。

为什么要它（2026-12-10，医学生物阶段）：
  绑定区 `.work` 清空后能进管线的只有源网格（obj/fbx/glb）——没有 armature、没有权重、
  常常没有 UV。`asset_precheck` 旧逻辑会把这类文件判成「0 件 0 顶点」静默通过。
  抓取能力必须先逐件量出来，而不是绑到一半才发现「这个 obj 根本没闭合」。

读得懂的：obj（顶点/面/连通块/边界边/非流形/quad%/尺寸/UV/mtllib）、
           glb（skins → 到底带不带骨架、meshes/nodes/anims/材质/贴图数）。
读不懂的不猜：fbx 只登记体积并标 UNPARSED_FBX，解析交给 Blender。

flags 只做**登记**，不设阈值门禁：
  NO_UV / NO_MTL / SPLIT / OPEN_SHELL / EMPTY / NO_SKIN / UNPARSED_FBX / PARSE_FAIL
"""
# path bootstrap: repo root + script dir (moved into tools/asset)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from tools.glb import glbchunk  # noqa: E402
from diagnostics.probes import obj_peek  # noqa: E402
from rigcheck_util import repo_rel  # noqa: E402


def glb_head(path):
    """GLB 头 → skins/meshes/nodes/anims；判「这个 glb 到底带不带骨架」。"""
    out = dict(kind="glb", bytes=os.path.getsize(path), skins=0, meshes=0, nodes=0,
               anims=0, materials=0, images=0)
    try:
        with open(path, "rb") as f:
            j, ver, _ = glbchunk.read_stream_json(f, decode_errors="replace")
        out.update(ver=ver, skins=len(j.get("skins") or []), meshes=len(j.get("meshes") or []),
                   nodes=len(j.get("nodes") or []), anims=len(j.get("animations") or []),
                   materials=len(j.get("materials") or []), images=len(j.get("images") or []))
    except glbchunk.GlbStreamError as e:
        out["error"] = {"bad_magic": "BAD_MAGIC",
                        "first_chunk_not_json": "FIRST_CHUNK_NOT_JSON"}.get(e.code, str(e)[:120])
    except Exception as e:
        out["error"] = str(e)[:120]
    return out


def one(path):
    ext = os.path.splitext(path)[1].lower()
    r = dict(file=repo_rel(path), ext=ext.lstrip("."), mb=round(os.path.getsize(path) / 1e6, 2))
    flags = []
    try:
        if ext == ".obj":
            p = obj_peek.peek(path)
            mtl = p.get("mtllib") or None
            mtl_found = True
            if mtl:
                # obj_peek 只报 mtllib 名字，不解析路径：这里就地核一次同目录是否存在
                cand = mtl if os.path.isabs(mtl) else os.path.join(os.path.dirname(path), mtl)
                mtl_found = os.path.exists(cand)
            r.update(verts=p["verts"], faces=p["faces"], quad_pct=p["quads_pct"],
                     tri_equiv=p["tri_equiv"], comps=p["components"],
                     boundary=p["boundary_edges"], nonmanifold=p["nonmanifold_edges"],
                     largest_comp_pct=p.get("largest_comp_pct"), uv=p["uv"],
                     mtl=mtl, mtl_found=mtl_found,
                     size_m=p["size_m"], height_m=p["height_m"])
            if not p["uv"]:
                flags.append("NO_UV")
            if mtl and not mtl_found:
                flags.append("NO_MTL")
            if p["components"] > 50 and (p.get("largest_comp_pct") or 1.0) < 0.30:
                flags.append("SPLIT")
            if p["boundary_edges"]:
                flags.append("OPEN_SHELL")
            if not p["verts"]:
                flags.append("EMPTY")
        elif ext == ".glb":
            r.update(glb_head(path))
            if not r.get("skins") and not r.get("error"):
                flags.append("NO_SKIN")
        elif ext == ".fbx":
            flags.append("UNPARSED_FBX")
    except Exception as e:
        flags.append("PARSE_FAIL")
        r["error"] = str(e)[:160]
    r["flags"] = flags
    return r


def main():
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    out = md = None
    exts = {".obj", ".fbx", ".glb"}
    roots, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--json":
            out = argv[i + 1]; i += 2; continue
        if a == "--md":
            md = argv[i + 1]; i += 2; continue
        if a == "--ext":
            exts = {"." + e.strip().lstrip(".").lower() for e in argv[i + 1].split(",")}
            i += 2; continue
        roots.append(a); i += 1
    if not roots:
        print("SRCSCAN-NO-ROOT 需要至少一个根目录")
        return 2

    rows = []
    for root in roots:
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d not in (".git", "node_modules")]
            for fn in sorted(fns):
                if os.path.splitext(fn)[1].lower() in exts:
                    rows.append(one(os.path.join(dp, fn)))
    ok = sum(1 for r in rows if "PARSE_FAIL" not in r["flags"])
    print("SRCSCAN total=%d parsed=%d fail=%d" % (len(rows), ok, len(rows) - ok))
    by = {}
    for r in rows:
        for f in r["flags"]:
            by[f] = by.get(f, 0) + 1
    print("SRCSCAN flags " + " ".join("%s=%d" % kv for kv in sorted(by.items(), key=lambda x: -x[1])))
    for r in rows:
        print("SRCSCAN %-56s %-4s v=%7s comp=%5s bnd=%6s quad=%5s H=%5s flags=%s" % (
            r["file"][-56:], r["ext"], r.get("verts", r.get("meshes", "-")), r.get("comps", "-"),
            r.get("boundary", "-"), r.get("quad_pct", r.get("skins", "-")),
            round(r["height_m"], 3) if r.get("height_m") else "-", ",".join(r["flags"]) or "-"))
    if out:
        write_json(out, rows, indent=1)
        print("SRCSCAN json -> " + out)
    if md:
        L = ["# 未绑定源网格全扫（source_scan）", "",
             "| 文件 | 类型 | 顶点/mesh | 连通块 | 边界边 | quad% | 高度(m) | flags |",
             "|---|---|---|---|---|---|---|---|"]
        for r in rows:
            L.append("| `%s` | %s | %s | %s | %s | %s | %s | %s |" % (
                r["file"], r["ext"], r.get("verts", "-"), r.get("comps", "-"),
                r.get("boundary", "-"), r.get("quad_pct", "-"),
                round(r["height_m"], 3) if r.get("height_m") else "-",
                ", ".join(r["flags"]) or "—"))
        with open(md, "w", encoding="utf-8") as _wf_out:
            _wf_out.write("\n".join(L) + "\n")
        print("SRCSCAN md -> " + md)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
