# -*- coding: utf-8 -*-
"""texgen_check.py — 上色/贴图生成后的机器验收闸（GLB/OBJ，只用字节读数）。

用法:
    python _rigcheck/texgen/texgen_check.py <产物.glb|.obj> [--expect basecolor|pbr]
        [--res 2048] [--before <上色前.glb|.obj>] [--json 读数.json]

判什么（机器可证的部分；观感仍由用户四视图勾选）:
- 底图存在（NO_BASECOLOR / NO_IMAGE）；
- 外链 / 坏引用（EXTERNAL_IMG / BROKEN_TEXTURE_REF）；
- 尺寸 2 的幂（NON_POT）与是否等于预期档位（RES_MISMATCH，警告）；
- 预期 PBR 档位：basecolor 只要求 BaseColor，pbr 还要求 metalRough + normal；
- 材质数 draw call 分档（DRAWCALL_WARN / DRAWCALL_BAD）；
- 给了 --before 时对比上色前后结构：只准贴图变，不准换拓扑/UV/材质槽数
  （GEOMETRY_CHANGED / UV_CHANGED / MATERIAL_COUNT_CHANGED）。

GLB 复用 tools/glb/glb_texture_peek.py 的 probe_texture；OBJ 复用 tex/tex_audit.py 的 parse_mtl/image_size。
末行统一 `RESULT {json}`（core.verdict）；退出码 0=pass/conditional pass，1=fail，2=输入错/未测。
"""
from __future__ import annotations

import argparse
import os as _os
import sys
from pathlib import Path

_R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
sys.path.insert(0, _R)
sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

from proc_io import write_json  # noqa: E402
from core import verdict as V  # noqa: E402

REV = "texgen_check=1"
DIGEST = "贴图生成验收"
POT_EXPECTED_DEFAULT = 2048


def _issue(issues, level, code, detail):
    issues.append({"level": level, "code": code, "detail": detail})


def _check_sizes(issues, sizes, expect_res):
    """sizes: [(w,h)]；检查 POT 与档位。"""
    for w, h in sizes:
        if not w or not h:
            _issue(issues, "warn", "IMAGE_SIZE_UNKNOWN", "有贴图尺寸读不出来（外链或格式不支持）")
            continue
        if (w & (w - 1)) or (h & (h - 1)):
            _issue(issues, "fail", "NON_POT", f"贴图 {w}x{h} 非 2 的幂")
        if expect_res and max(w, h) != expect_res:
            _issue(issues, "warn", "RES_MISMATCH", f"贴图 {w}x{h} ≠ 预期档位 {expect_res}")


def check_glb(path: Path, expect: str = "basecolor", res: int = POT_EXPECTED_DEFAULT) -> dict:
    from tools.glb import glb_texture_peek
    import rigcheck_util
    tr = glb_texture_peek.probe_texture(str(path))
    issues = []
    sizes = [(u.get("w", 0), u.get("h", 0)) for u in (tr.get("unique_sizes") or [])]
    if tr.get("n_images", 0) == 0:
        _issue(issues, "fail", "NO_IMAGE", "GLB 里没有任何贴图图像")
    if tr.get("external_images", 0) > 0:
        _issue(issues, "fail", "EXTERNAL_IMG", f"{tr['external_images']} 张外链贴图（未 pack）")
    if tr.get("broken_texture_refs", 0) > 0:
        _issue(issues, "fail", "BROKEN_TEXTURE_REF", f"{tr['broken_texture_refs']} 处贴图引用断裂")
    if tr.get("unverified_texture_refs", 0) > 0:
        _issue(issues, "warn", "TEXTURE_SOURCE_UNVERIFIED",
               f"{tr['unverified_texture_refs']} 处贴图来源不可验证（extension source）")
    if tr.get("pot_ok") is False:
        _issue(issues, "fail", "NON_POT", "存在非 2 的幂贴图")
    if tr.get("unknown_size_images", 0) > 0:
        _issue(issues, "warn", "IMAGE_SIZE_UNKNOWN", f"{tr['unknown_size_images']} 张图尺寸未验证")
    _check_sizes(issues, sizes, res)
    sm = tr.get("slot_missing") or {}
    if sm.get("baseColor", 0) > 0:
        _issue(issues, "fail", "NO_BASECOLOR", f"{sm['baseColor']} 个材质缺 BaseColor 槽")
    if expect == "pbr":
        need = {k: sm.get(k, 0) for k in ("metalRough", "normal") if sm.get(k, 0) > 0}
        if need:
            _issue(issues, "fail", "PBR_INCOMPLETE", f"PBR 槽位缺失: {need}")
    else:
        other = {k: sm.get(k, 0) for k in ("metalRough", "normal", "emissive", "occlusion") if sm.get(k, 0) > 0}
        if other:
            _issue(issues, "info", "PBR_OTHER_MISSING", f"只要求底色，其余槽位缺失（豁免）: {other}")
    n_mat = tr.get("n_materials", 0)
    if n_mat > rigcheck_util.UV_DRAWCALL_BAD:
        _issue(issues, "fail", "DRAWCALL_BAD", f"材质数 {n_mat} > {rigcheck_util.UV_DRAWCALL_BAD}")
    elif n_mat > rigcheck_util.UV_DRAWCALL_WARN:
        _issue(issues, "warn", "DRAWCALL_WARN", f"材质数 {n_mat} > {rigcheck_util.UV_DRAWCALL_WARN}")
    return {
        "file": path.name, "format": "glb", "expect": expect, "expect_res": res, "rev": REV,
        "issues": issues, "materials": n_mat, "images": tr.get("n_images", 0),
        "sizes": sizes, "texture_verdict": glb_texture_peek._verdict(tr),
    }


def _obj_materials_and_mtl(path: Path):
    usemtl, mtllibs = [], []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if s.startswith("usemtl "):
                name = s[7:].strip()
                if name and name not in usemtl:
                    usemtl.append(name)
            elif s.startswith("mtllib "):
                mtllibs.append(s[7:].strip())
    return usemtl, mtllibs


def check_obj(path: Path, expect: str = "basecolor", res: int = POT_EXPECTED_DEFAULT) -> dict:
    from tex import tex_audit
    issues = []
    usemtl, mtllibs = _obj_materials_and_mtl(path)
    channels = {}
    missing_refs = 0
    for lib in mtllibs:
        mp = (path.parent / lib.replace("\\", "/"))
        if not mp.is_file():
            missing_refs += 1
            _issue(issues, "fail", "BROKEN_TEXTURE_REF", f"mtllib 不存在: {lib}")
            continue
        for chan, info in tex_audit.parse_mtl(mp).items():
            if info.get("missing"):
                missing_refs += 1
                _issue(issues, "fail", "BROKEN_TEXTURE_REF", f"{chan} 贴图不存在: {info.get('path')}")
            channels.setdefault(chan, []).append(info)
    if not mtllibs or not channels:
        _issue(issues, "fail", "NO_IMAGE", "OBJ 没有 mtllib 或 MTL 里没有任何贴图通道")
    if "basecolor" not in channels:
        _issue(issues, "fail", "NO_BASECOLOR", "MTL 缺 map_Kd（BaseColor）")
    if expect == "pbr":
        need = [c for c in ("normal", "roughness", "metallic") if c not in channels]
        if need:
            _issue(issues, "fail", "PBR_INCOMPLETE", f"PBR 通道缺失: {need}")
    sizes = []
    for info_list in channels.values():
        for info in info_list:
            if info.get("w") and info.get("h"):
                sizes.append((info["w"], info["h"]))
    _check_sizes(issues, sizes, res)
    import rigcheck_util
    if len(usemtl) > rigcheck_util.UV_DRAWCALL_BAD:
        _issue(issues, "fail", "DRAWCALL_BAD", f"材质数 {len(usemtl)} > {rigcheck_util.UV_DRAWCALL_BAD}")
    elif len(usemtl) > rigcheck_util.UV_DRAWCALL_WARN:
        _issue(issues, "warn", "DRAWCALL_WARN", f"材质数 {len(usemtl)} > {rigcheck_util.UV_DRAWCALL_WARN}")
    return {
        "file": path.name, "format": "obj", "expect": expect, "expect_res": res, "rev": REV,
        "issues": issues, "materials": len(usemtl), "images": sum(len(v) for v in channels.values()),
        "channels": sorted(channels), "sizes": sorted(set(sizes)),
    }


def compare_before(before, after: Path) -> tuple[list[dict], dict]:
    """对比上色前后结构：拓扑 / UV / 材质槽数一致才允许放行（只动颜色）。"""
    issues: list[dict] = []
    bp = Path(before).expanduser().resolve()
    if not bp.is_file():
        raise FileNotFoundError(f"上色前模型不存在: {before}")
    if bp.suffix.lower() == ".blend" or after.suffix.lower() == ".blend":
        _issue(issues, "info", "BEFORE_UNVERIFIED",
               ".blend 无法直接读结构；请用阶段 0 读数人工核对面数/UV 岛/材质槽")
        return issues, {"before": str(bp), "checked": False}
    try:
        import texgen_plan
        b = texgen_plan.inspect_model(str(bp))
        a = texgen_plan.inspect_model(str(after))
    except Exception as exc:  # noqa: BLE001 探针失败不应阻断贴图检查
        _issue(issues, "warn", "BEFORE_PROBE_FAILED", f"上色前/后模型结构读不出来: {exc}")
        return issues, {"before": str(bp), "checked": False}
    summary = {
        "before": str(bp), "checked": True,
        "faces": [b.get("faces"), a.get("faces")],
        "vt": [b.get("vt"), a.get("vt")],
        "uv_islands_welded": [b.get("uv_islands_welded"), a.get("uv_islands_welded")],
        "materials": [b.get("materials"), a.get("materials")],
    }
    if b.get("format") != a.get("format"):
        _issue(issues, "info", "BEFORE_FORMAT_DIFF",
               f"上色前是 {b.get('format')}，上色后是 {a.get('format')}，结构项不做数值比对")
        summary["checked"] = False
        return issues, summary
    if b.get("faces") is not None and a.get("faces") is not None and b["faces"] != a["faces"]:
        _issue(issues, "fail", "GEOMETRY_CHANGED", f"面/uv_tri 变了: {b['faces']} → {a['faces']}")
    for key, label in (("vt", "UV 顶点数"), ("uv_islands_welded", "焊后 UV 岛数")):
        if b.get(key) is not None and a.get(key) is not None and b[key] != a[key]:
            _issue(issues, "fail", "UV_CHANGED", f"{label} 变了: {b[key]} → {a[key]}")
    if b.get("materials") is not None and a.get("materials") is not None and b["materials"] != a["materials"]:
        _issue(issues, "fail", "MATERIAL_COUNT_CHANGED",
               f"材质槽数变了: {b['materials']} → {a['materials']}")
    return issues, summary


def check(path, expect: str = "basecolor", res: int = POT_EXPECTED_DEFAULT, before=None) -> dict:
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"产物不存在: {path}")
    suf = p.suffix.lower()
    if suf == ".glb":
        rep = check_glb(p, expect, res)
    elif suf == ".obj":
        rep = check_obj(p, expect, res)
    else:
        raise ValueError(f"不支持的格式: {suf or '(无后缀)'}（支持 .glb/.obj）")
    if before:
        b_issues, b_summary = compare_before(before, p)
        rep["issues"].extend(b_issues)
        rep["before"] = b_summary
    return rep


def decide(rep: dict) -> str:
    levels = {i["level"] for i in rep["issues"]}
    if "fail" in levels:
        return "fail"
    if "warn" in levels:
        return "conditional pass"
    return "pass"


def render_check(rep: dict, v: str) -> str:
    lines = [f"== {DIGEST} {rep['file']} ({rep['rev']}) =="]
    lines.append(f"  expect={rep['expect']} res={rep['expect_res']} "
                 f"materials={rep['materials']} images={rep['images']}")
    if rep.get("before"):
        b = rep["before"]
        lines.append(f"  before={Path(b['before']).name} checked={b.get('checked')}")
    for i in rep["issues"]:
        lines.append(f"  [{i['level']}] {i['code']}: {i['detail']}")
    if not rep["issues"]:
        lines.append("  ✓ 无异常项")
    lines.append(f"  结论: {v}")
    return "\n".join(lines)


def main(argv=None) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="贴图生成验收闸：GLB/OBJ 贴图结构/槽位/尺寸/POT/外链/材质数")
    ap.add_argument("artifact", help="上色/生成后的产物：.glb 或 .obj")
    ap.add_argument("--expect", default="basecolor", choices=["basecolor", "pbr"],
                    help="basecolor=只要有底图（PBR 其余槽位豁免）；pbr=还要 metalRough+normal")
    ap.add_argument("--res", type=int, default=POT_EXPECTED_DEFAULT,
                    help="预期贴图档位（默认 2048；不一致记警告）")
    ap.add_argument("--before", default="",
                    help="上色前模型（.glb/.obj）：比对面数/UV/材质槽数未变，只允许贴图变化")
    ap.add_argument("--json", default="", help="机读读数落盘路径")
    a = ap.parse_args(argv)
    try:
        rep = check(a.artifact, a.expect, a.res, before=a.before or None)
    except (FileNotFoundError, ValueError) as exc:
        print(f"用法/输入错误：{exc}", file=sys.stderr)
        return 2
    v = decide(rep)
    print(render_check(rep, v))
    rep_out = {**rep, "verdict": v}
    if a.json:
        out = Path(a.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        write_json(out, rep_out)
        print(f"  → {out}")
    return V.emit(v, file=rep["file"], issues=len(rep["issues"]), rev=REV)


if __name__ == "__main__":
    raise SystemExit(main())