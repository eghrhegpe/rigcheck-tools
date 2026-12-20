# -*- coding: utf-8 -*-
"""texgen_plan.py — 贴图生成统筹入口：读模型 → 选路线 → 列门禁/产出/验收命令。

用法:
    python _rigcheck/texgen/texgen_plan.py <模型.obj|.glb|.blend> [--ref <参考图或目录> ...]
        [--route auto|tripo|local-paint|project|figure|zero-uv|ai|patch]
        [--deliver texture|procedural|either] [--target 0.75]
        [--json 读数.json] [--md 计划.md]

回答四件事（别把它们混成一个分数）:
1. 这件资产现在是什么形态（面数/UV 岛/重叠/材质/已有贴图/参考图）；
2. 该走哪条贴图生成路线（A 生成端直出 / B 投影烘焙 / C 立绘对齐 / D 零 UV 底色 /
   E AI 上色[程序化或烘贴图] / PATCH 审计修补 / NEEDS_INPUT 补输入），为什么；
3. 哪些硬门禁没过去（如 UV 岛 > 200、零 UV、重叠过大、缺参考图）；
4. 下一步跑什么命令、交付什么、怎么验收。

复用既有读数：OBJ 走 tools/uv/uv_peek.py，GLB 走 tools/glb/glb_uv_peek.py + tools/glb/glb_texture_peek.py；
本脚本不重写 UV/贴图解析，不开 Blender；.blend 只给路由与探针提示（UV/材质球由阶段 0 探针或外部 AI 读）。
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os as _os
import sys
import tempfile
import time
from pathlib import Path

_R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
sys.path.insert(0, _R)
sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import texgen_routes as routes  # noqa: E402
from core.mesh_io import align_obj_attributes  # noqa: E402
from proc_io import atomic_write_path, write_json  # noqa: E402

REV = "texgen_plan=1"
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tga"}
DIGEST = "贴图生成统筹"


def collect_refs(paths) -> list[str]:
    """参考图路径展开：文件原样收，目录收其中图片（排序稳定）。"""
    out = []
    for raw in paths or []:
        p = Path(raw).expanduser()
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and f.suffix.lower() in IMG_EXT:
                    out.append(str(f.resolve()))
        elif p.is_file():
            out.append(str(p.resolve()))
        else:
            raise FileNotFoundError(f"参考图不存在: {raw}")
    # 去重保持顺序
    seen, uniq = set(), []
    for x in out:
        if x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq


def _run_probe(fn, path: Path, **kw) -> tuple[dict | None, str]:
    """跑既有探针的 main()（它们只 print + 写 json，不返回对象）。返回 (json, 捕获文本/错误)。"""
    with tempfile.TemporaryDirectory(prefix="texgen_probe_") as td:
        jp = Path(td) / "probe.json"
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                fn(str(path), json_out=str(jp), **kw)
            if jp.is_file():
                return json.loads(jp.read_text(encoding="utf-8")), buf.getvalue()
            return None, buf.getvalue() + "（探针未写 json）"
        except (OSError, ValueError, SystemExit) as exc:
            return None, f"{type(exc).__name__}: {exc} | {buf.getvalue()[:400]}"


def _obj_materials(path: Path) -> dict:
    mats, mtllib = [], None
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = line.strip()
                if s.startswith("usemtl "):
                    name = s[7:].strip()
                    if name and name not in mats:
                        mats.append(name)
                elif s.startswith("mtllib ") and mtllib is None:
                    mtllib = s[7:].strip()
    except OSError:
        pass
    return {"materials": len(mats), "material_names": mats, "mtllib": mtllib}


def inspect_model(path) -> dict:
    """读模型结构；复用既有 uv_peek / glb_uv_peek / glb_texture_peek。"""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"模型不存在: {path}")
    suf = p.suffix.lower()
    feat = {
        "file": p.name, "path": str(p), "format": suf.lstrip("."), "bytes": p.stat().st_size,
        "faces": None, "has_uv": None, "vt": None,
        "uv_islands": None, "uv_islands_welded": None, "uv_overlap": None,
        "materials": None, "texture_present": None, "texture_complete": None,
        "texture_images": 0, "texture_sizes": [], "textures_found": [], "tex_missing": [],
        "texture_verdict": None, "probe_errors": [],
    }
    if suf == ".obj":
        info = _obj_materials(p)
        feat["materials"] = info["materials"]
        feat["material_names"] = info["material_names"]
        feat["mtllib"] = info["mtllib"]
        try:
            from core import uv_peek
        except ImportError as exc:
            feat["probe_errors"].append(f"导入 uv_peek 失败: {exc}")
            return feat
        rep, msg = _run_probe(uv_peek.main, p)
        if rep is None:
            feat["probe_errors"].append(f"uv_peek: {msg.strip()[:300]}")
            return feat
        feat.update({
            "faces": rep.get("faces"), "vt": rep.get("vt"),
            "has_uv": bool(rep.get("vt")),
            "uv_islands": rep.get("uv_islands"),
            "uv_islands_welded": rep.get("uv_islands_welded", rep.get("uv_islands")),
            "uv_overlap": rep.get("uv_overlap"),
            "uv_overlap_sampled": rep.get("uv_overlap"),
            "uv_verdict": rep.get("verdict"),
        })
        # 2026-12-19：uv_peek 的 uv_overlap 是 64×64 栅格重心采样「>1 次命中的格子比例」，
        # 面数上万时几乎每格多命中 → 密集但正常的 UV 会被读成 0.99~1.0（全库 44 个 OBJ 有 UV
        # 100% 假阳性）。门禁改用 uv_injectivity 精确正面积重叠（SAT+裁剪）读数；旧采样值留在
        # uv_overlap_sampled 供对照。实测丛雨-校服-v4：采样 0.9995 → 精确面积 0.0005。
        if feat["has_uv"]:
            try:
                from tools.uv import uv_seam_metrics as _uv_sm, uv_injectivity as _uv_inj
                _V, _F, _FT, _VT = _uv_sm.load_obj(str(p))
                _aud = _uv_inj.audit_faces(_V, _VT, _F, _FT)
                _tri = max(int(_aud.get("triangles") or 0), 1)
                feat.update({
                    "uv_overlap": round(float(_aud.get("overlap_pair_area_frac_of_uv") or 0.0), 6),
                    "uv_overlap_method": "uv_injectivity.audit_faces(exact_area_frac)",
                    "uv_overlap_face_frac": round(float(_aud.get("overlap_faces") or 0) / _tri, 6),
                    "uv_flipped_frac": round(float(_aud.get("flipped_faces") or 0) / _tri, 6),
                })
            except (OSError, ValueError, KeyError, IndexError) as exc:
                feat["probe_errors"].append(f"uv_injectivity: {type(exc).__name__}: {exc}")
        tf_raw = rep.get("textures_found")
        if isinstance(tf_raw, list):
            tf = tf_raw
        elif isinstance(tf_raw, int) and tf_raw > 0:
            tf = [f"<{tf_raw} 张贴图，uv_peek 只给数量>"] * tf_raw
        else:
            tf = []
        feat["textures_found"] = tf
        feat["tex_missing"] = rep.get("tex_missing") or []
        tf = feat["textures_found"]
        feat["texture_images"] = len(tf)
        feat["texture_present"] = bool(tf) and not feat["tex_missing"]
        low = " ".join(str(x).lower() for x in tf)
        feat["texture_complete"] = all(k in low for k in ("basecolor", "normal", "roughness", "metallic"))
        return feat

    if suf == ".glb":
        try:
            from tools.glb import glb_texture_peek, glb_uv_peek
        except ImportError as exc:
            feat["probe_errors"].append(f"导入 GLB 探针失败: {exc}")
            return feat
        # 1) 贴图/材质结构
        try:
            tr = glb_texture_peek.probe_texture(str(p))
            feat.update({
                "materials": tr.get("n_materials"),
                "texture_images": tr.get("n_images", 0),
                "texture_sizes": tr.get("unique_sizes") or [],
                "texture_verdict": glb_texture_peek._verdict(tr),
                "texture_present": (tr.get("n_images", 0) > 0),
                "pbr_slot_missing": tr.get("slot_missing") or {},
                "external_images": tr.get("external_images", 0),
                "pot_ok": tr.get("pot_ok"),
            })
            sm = tr.get("slot_missing") or {}
            feat["texture_complete"] = bool(
                tr.get("n_images", 0) > 0 and sm.get("baseColor", 1) == 0
                and sm.get("metalRough", 1) == 0 and sm.get("normal", 1) == 0)
        except (OSError, ValueError, KeyError, SystemExit) as exc:
            feat["probe_errors"].append(f"glb_texture_peek: {exc}")
        # 2) UV 结构
        rep, msg = _run_probe(glb_uv_peek.main, p)
        if rep is None:
            feat["probe_errors"].append(f"glb_uv_peek: {msg.strip()[:300]}")
            return feat
        feat.update({
            "faces": rep.get("uv_tri"), "vt": rep.get("vt"),
            "has_uv": bool(rep.get("vt")),
            "uv_islands": rep.get("uv_islands"),
            "uv_islands_welded": rep.get("uv_islands"),
            "uv_verdict": rep.get("verdict"),
            "uv_fill_pct": rep.get("uv_fill_pct"),
            "materials": rep.get("materials", feat.get("materials")),
        })
        if feat.get("texture_images") == 0:
            feat["texture_images"] = rep.get("images", 0) or 0
            feat["texture_sizes"] = rep.get("tex_desc") or feat.get("texture_sizes") or []
            feat["texture_present"] = feat["texture_images"] > 0
        return feat

    if suf == ".blend":
        # 不开 Blender：UV/材质球由 texprobe/texlink 或外部 AI 阶段 0 读
        feat["note"] = "blend 未实测 UV/材质球：先跑 run.py texprobe / texlink，或把工程交给 AI 阶段 0 分析"
        return feat

    raise ValueError(f"不支持的模型格式: {suf or '(无后缀)'}（支持 .obj/.glb/.blend）")


ATLAS_ROUTE_BY_KIND = {
    "face": "preserve_uv", "body": "preserve_uv", "face_features": "preserve_uv",
    "hair": "direction_field", "clothes": "local_repair", "accessories": "local_repair",
    "other": "preserve_uv",
}


def build_atlas_plan(model, feat, *, budget_res=2048, max_groups=5) -> dict:
    """把 Atlas Group 规划接入统筹入口：读 OBJ 面/材质 → 部件分组 → 等纹素预算 DP。

    复用 texgen_atlas_pipeline.build_atlas_groups（面映射）+ texgen_atlas.plan_atlas_groups（预算）。
    返回不可用时给 available=False + reason，不阻塞整份 plan。
    """
    if str(Path(model).suffix).lower() != ".obj":
        return {"available": False, "reason": "仅 OBJ 接入（GLB/Blend 需先导出 OBJ 或走 GPU 阶段 0）"}
    if not feat.get("has_uv"):
        return {"available": False, "reason": "模型无 UV，先走 UV 展开再规划 Atlas Group"}
    try:
        from core import uv_semantic_core as core
        import texgen_atlas_pipeline as TP
        import texgen_atlas as TA
        V, VT, F, FT = core.load_obj(str(model))
        mats, face_mats = TP.obj_material_of_faces(str(model))
        raw_groups = TP.build_atlas_groups(V, VT, F, FT, material_of_face=face_mats,
                                           max_groups=max_groups)
        parts = [dict(name=g["name"], kind=g["kind"], area3=g["area3"],
                      material=g.get("material"), face_count=len(g["faces"])) for g in raw_groups]
        ap = TA.plan_atlas_groups(parts, budget_res=int(budget_res), max_groups=max_groups)
        by_name = {p["name"]: p for p in parts}
        for g in ap["groups"]:
            src = by_name.get(g["name"], {})
            g["face_count"] = int(src.get("face_count", 0))
            g["material"] = src.get("material")
            g["uv_route"] = ATLAS_ROUTE_BY_KIND.get(g["kind"], "preserve_uv")
        ap["available"] = True
        ap["source"] = {"model": str(Path(model).resolve()), "materials": mats,
                        "grouping": "material" if len(mats) >= 2 else "weld_shell",
                        "part_to_faces": {p["name"]: p["face_count"] for p in parts}}
        return ap
    except (OSError, ValueError, KeyError, IndexError, ImportError) as exc:
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}


def _next_commands(plan: dict, model: str, refs: list[str]) -> list[str]:
    ch = plan["route"]
    res = plan.get("res", routes.DEFAULT_RES)
    pbr = plan.get("pbr", "basecolor")
    cmds = []
    if ch in ("E_AI_TEXTURE", "E_AI_PROCEDURAL"):
        rflag = "--deliver procedural " if ch == "E_AI_PROCEDURAL" else ""
        ref_flag = " ".join(f'--ref "{r}"' for r in refs[:4])
        cmds.append(f"python _rigcheck/texgen/texgen_brief.py \"{model}\" {ref_flag} {rflag}--res {res} --pbr {pbr} --out 贴图生成任务书.md")
        cmds.append(f'python _rigcheck/texgen/texgen_check.py <上色后.glb> --expect {pbr} --res {res} --before "{model}"')
        cmds.append("python _rigcheck/run.py shots --glb <上色后.glb> --outdir <资产>/.work/shots")
    elif ch in ("A_TRIPO_PBR", "A_LOCAL_PAINT", "B_PROJECT_BAKE", "C_FIGURE_ALIGN", "D_ZERO_UV_BAKE"):
        cmds.append("python _rigcheck/tools/glb/glb_texture_peek.py <产物.glb> --json <读数.json>")
        cmds.append("python _rigcheck/tools/glb/glb_uv_peek.py <产物.glb> --json <读数.json>")
        cmds.append(f'python _rigcheck/texgen/texgen_check.py <产物.glb> --expect {pbr} --res {res} --before "{model}"')
    elif ch == "PATCH_EXISTING":
        cmds.append("python _rigcheck/run.py texaudit --root rigcheck-assets --only <资产>")
        cmds.append("python _rigcheck/texgen/texgen_check.py <产物.glb> --expect pbr --res 2048")
    else:
        cmds.append('python _rigcheck/texgen/texgen_plan.py "<模型>" --ref "<参考图>"')
    return cmds


AUTO_SCHEMA = "texgen_auto_route/1"
AUTO_POLICY = "existing_uv_repair"
AUTO_MAX_CHART_INCREASE_FRAC = 0.10
AUTO_UNMEASURED = [
    "L1 密度/覆盖率/接缝/微岛等扩展指标（本闭环只用 uv_policy 事实与判词）",
    "L2 纹理保真、透明 Alpha、mipmap 渗色与渲染观感",
    "L3 引擎显存/draw call/加载耗时",
    "候选的真实画质收益（接受只代表通过当前硬约束，不等于画质验收通过）",
]


def _quality_summary(facts: dict, rep: dict, res: int) -> dict:
    """把 uv_policy 的事实/判词压成自动路线决策可比较的公开质量画像。"""
    px = float(res) * float(res)
    defects = [dict(kind=d.get("kind"), severity=d.get("severity"),
                    count=int(d.get("count") or 0), detail=d.get("detail"))
               for d in (rep.get("defects") or [])]
    hard = [d for d in defects if d.get("severity") == "FAIL"]
    return {
        "verdict": rep.get("verdict"),
        "hard_fail_defects": len(hard),
        "hard_fail_units": int(sum(d["count"] for d in hard)),
        "hard_fail_kinds": sorted({str(d["kind"]) for d in hard}),
        "warn_defects": int(sum(1 for d in defects if d.get("severity") == "WARN")),
        "counts": rep.get("counts"),
        "facts": {
            "res": int(res),
            "charts": int(facts.get("charts") or 0),
            "audit_legal": bool(facts.get("audit_legal")),
            "zero_area": int(facts.get("zero_area") or 0),
            "flip_faces": int(facts.get("flip_faces") or 0),
            "whole_negative_charts": int(facts.get("whole_negative_charts") or 0),
            "nonfinite": int(facts.get("nonfinite_uv_vertices") or 0) + int(facts.get("nonfinite_vertices") or 0),
            "invalid_faces": int(facts.get("invalid_faces") or 0),
            "overlap_pairs": int(facts.get("overlap_pairs") or 0),
            "overlap_px": round(float(facts.get("overlap_area") or 0.0) * px, 4),
            "self_overlap_px": round(float(facts.get("self_overlap_area") or 0.0) * px, 4),
            "cross_chart_pairs": int(facts.get("cross_chart_pairs") or 0),
            "cross_chart_px": round(float(facts.get("cross_chart_area") or 0.0) * px, 4),
            "out_of_canvas_faces": int(facts.get("out_of_canvas_faces") or 0),
        },
        "defects": defects,
    }


def _evaluate_uv_arrays(V, VT, F, FT, res: int):
    from tools.uv import uv_policy as POL
    facts = POL.measure_uv_facts(V, VT, F, FT, res=res)
    rel = POL.classify_uv_relations(facts)
    rep = POL.evaluate_uv_policy(facts, rel, policy=AUTO_POLICY, res=res)
    return facts, rel, rep


def _change_cost(V0, VT0, F0, FT0, V1, VT1, F1, FT1, res: int,
                 charts_before: int, charts_after: int) -> dict:
    """变更成本（横向维度）：位移、受影响面、UV 顶点增量与岛数变化。"""
    import numpy as np
    VT0a = np.asarray(VT0, float)
    VT1a = np.asarray(VT1, float)
    n_common = min(len(VT0a), len(VT1a))
    moved = moved_gt1 = 0
    max_delta_px = 0.0
    if n_common > 0:
        d = np.linalg.norm(VT1a[:n_common] - VT0a[:n_common], axis=1) * float(res)
        moved = int((d > 0.01).sum())
        moved_gt1 = int((d > 1.0).sum())
        if len(d):
            max_delta_px = float(d.max())
    affected_faces = 0
    same_faces = len(F0) == len(F1)
    if same_faces:
        for fi in range(len(F0)):
            v0 = [int(x) for x in F0[fi]]
            v1 = [int(x) for x in F1[fi]]
            if v0 != v1:
                affected_faces += 1
                continue
            t0 = FT0[fi]
            t1 = FT1[fi]
            if len(t0) != len(t1):
                affected_faces += 1
                continue
            hit = False
            for k in range(len(v0)):
                i0, i1 = int(t0[k]), int(t1[k])
                if i1 >= len(VT0a) or i0 != i1:
                    hit = True
                    break
                a = VT0a[i0]
                b = VT1a[i1]
                if (abs(float(a[0] - b[0])) * res > 0.01
                        or abs(float(a[1] - b[1])) * res > 0.01):
                    hit = True
                    break
            if hit:
                affected_faces += 1
    Va = np.asarray(V0, float)
    Vb = np.asarray(V1, float)
    geometry_unchanged = (Va.shape == Vb.shape and bool(np.allclose(Va, Vb))) if Va.size else True
    return {
        "charts_before": int(charts_before),
        "charts_after": int(charts_after),
        "charts_delta": int(charts_after - charts_before),
        "charts_delta_pct": round(100.0 * (charts_after - charts_before) / max(charts_before, 1), 3),
        "vt_added": int(max(0, len(VT1a) - len(VT0a))),
        "moved_vt_gt_0_01px": int(moved),
        "moved_vt_gt_1px": int(moved_gt1),
        "max_uv_delta_px": round(max_delta_px, 4),
        "affected_faces": int(affected_faces),
        "affected_faces_pct": round(100.0 * affected_faces / max(len(F0), 1), 3),
        "geometry_unchanged": bool(geometry_unchanged),
    }


def _accept_candidate(q_before: dict, q_after: dict, cost: dict) -> tuple[bool, list[str]]:
    """硬约束优先：候选必须先没有 FAIL，再检查收益与不可退化约束。"""
    reasons = []
    if q_after.get("verdict") == "FAIL":
        reasons.append("硬约束未通过：仍有 FAIL 缺陷 " + ",".join(q_after.get("hard_fail_kinds") or ["unknown"]))
    if int(q_after.get("hard_fail_defects") or 0) >= int(q_before.get("hard_fail_defects") or 0):
        reasons.append("没有减少硬失败缺陷数，收益不足")
    fb = q_before["facts"]; fa = q_after["facts"]
    if fa["out_of_canvas_faces"] > fb["out_of_canvas_faces"]:
        reasons.append("越出画布面数增加")
    if fa["zero_area"] > fb["zero_area"] or fa["flip_faces"] > fb["flip_faces"]:
        reasons.append("零面积/翻面未改善反而退化")
    if int(fa["charts"]) > max(int(fb["charts"]) * (1.0 + AUTO_MAX_CHART_INCREASE_FRAC), int(fb["charts"]) + 2):
        reasons.append(f"岛数代价超过预算（{fb['charts']}→{fa['charts']}，允许 +{int(AUTO_MAX_CHART_INCREASE_FRAC * 100)}%）")
    return (len(reasons) == 0), reasons


def _write_candidate_atomic(out_path, V, VT, F, FT, attrs=None) -> str:
    from tools.uv import uv_legalize as LG
    out = Path(out_path).expanduser().resolve()
    if attrs is None or attrs.is_empty:
        return atomic_write_path(out, lambda tmp: LG.write_uv_obj(tmp, V, VT, F, FT),
                                 prefix=".auto_route_", suffix=".obj")
    return atomic_write_path(
        out,
        lambda tmp: LG.write_uv_obj(tmp, V, VT, F, FT, attrs=attrs),
        prefix=".auto_route_", suffix=".obj")


def decide_auto_route(model, out_path=None, *, res=2048, relax_ring=1,
                      relax_sweeps=8, relax_move_px=2.0) -> dict:
    """texgen_plan 自动路线选择最小闭环（OBJ）。

    输入资产 → 质量画像（L0/L1 policy 事实与 FAIL/WARN 判词）→ 候选路线：
      1) 保留：输入无 FAIL（WARN 仅记录残余风险，不假装通过 L2/L3）；
      2) 最小修复：修整岛负向/翻面/零面积/跨岛重叠，接受条件是修复后无 FAIL 且无岛数/画布退化；
      3) 最小修复 + 局部自交松弛：仅当剩余硬缺陷包含 self_overlap 时尝试。
    候选失败→记录诊断并回滚（不写输出），预算耗尽→needs_rebuild_or_manual。
    输出只会在候选被接受后通过临时文件原子落盘；原输入文件永不原地覆盖。
    """
    p = Path(model).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"模型不存在: {model}")
    base = {
        "schema": AUTO_SCHEMA, "rev": REV, "model": str(p),
        "policy": AUTO_POLICY, "supported": True, "status": "retained",
        "selected_route": "retain", "accepted": True, "applied": False,
        "output": str(p), "attempts": [], "unmeasured": list(AUTO_UNMEASURED),
    }
    if p.suffix.lower() != ".obj":
        base.update({
            "supported": False, "status": "unsupported", "selected_route": "unsupported",
            "accepted": False, "reason": "自动路线最小闭环当前只支持 OBJ（GLB/Blend 需先导出 OBJ）",
        })
        return base
    out_p = None
    if out_path:
        out_p = Path(out_path).expanduser().resolve()
        if out_p == p:
            raise ValueError("auto_out 不能与输入模型同路径（事务式输出不能覆盖原输入）")
    from core import uv_semantic_core as core
    from tools.uv import uv_minimal_repair as MR
    V, VT, F, FT = core.load_obj(str(p))
    if len(F) == 0 or len(VT) == 0:
        base.update({
            "status": "no_uv", "selected_route": "needs_rebuild_or_manual",
            "accepted": False, "reason": "模型无面或无 UV（vt=0）：不在 UV 最小修复闭环内",
        })
        return base

    facts0, rel0, rep0 = _evaluate_uv_arrays(V, VT, F, FT, res)
    q0 = _quality_summary(facts0, rep0, res)
    base["quality_before"] = q0
    base["budget"] = {"max_attempts": 2, "attempted": 0}
    if q0["verdict"] != "FAIL":
        base["reason"] = "输入硬约束已通过（无 FAIL）；保留是正式路线，WARN/未测项按风险记录"
        base["budget"]["stop_reason"] = "retain_authorized"
        return base

    attempts = []
    accepted = None  # (route_name, V, VT, F, FT)

    def _run_attempt(route_name, params, Vt, VTt, Ft, FTt, q_after, extra=None, elapsed_s=0.0):
        q = q_after
        cost = _change_cost(V, VT, F, FT, Vt, VTt, Ft, FTt, res,
                            q0["facts"]["charts"], q["facts"]["charts"])
        ok, reasons = _accept_candidate(q0, q, cost)
        rec = {
            "route": route_name, "params": params,
            "quality_after": q, "change_cost": cost,
            "quality_delta": {
                "hard_fail_defects": q["hard_fail_defects"] - q0["hard_fail_defects"],
                "hard_fail_units": q["hard_fail_units"] - q0["hard_fail_units"],
                "zero_area": q["facts"]["zero_area"] - q0["facts"]["zero_area"],
                "flip_faces": q["facts"]["flip_faces"] - q0["facts"]["flip_faces"],
                "whole_negative_charts": q["facts"]["whole_negative_charts"] - q0["facts"]["whole_negative_charts"],
                "self_overlap_px": round(q["facts"]["self_overlap_px"] - q0["facts"]["self_overlap_px"], 4),
                "cross_chart_px": round(q["facts"]["cross_chart_px"] - q0["facts"]["cross_chart_px"], 4),
            },
            "accepted": bool(ok), "reason": "接受：通过硬约束且收益成立" if ok else "；".join(reasons),
            "elapsed_s": round(float(elapsed_s), 3),
        }
        if extra:
            rec.update(extra)
        attempts.append(rec)
        return ok

    # 尝试 1：最小干预修复（不重排、不拆合法 chart）
    t1 = time.monotonic()
    r1 = MR.minimal_repair_uv(V, VT, F, FT, res=res, fix_cross_overlaps=True,
                              max_nudge_px=16, relax_self_ring=None)
    q1 = _quality_summary(r1["facts_after"], r1["policy_report"], res)
    t1_elapsed = time.monotonic() - t1
    if _run_attempt("minimal_repair", {"relax": False, "max_nudge_px": 16,
                                       "fix_cross_overlaps": True},
                    r1["V"], r1["VT"], r1["F"], r1["FT"], q1,
                    {"repair_log": {k: r1["log"].get(k) for k in (
                        "charts_before", "charts_after", "charts_delta", "mirrored_charts",
                        "fixed_faces", "fixed_flip_faces", "fixed_degenerate_faces",
                        "overlap_fixes", "overlap_unresolved")}}, elapsed_s=t1_elapsed):
        accepted = ("minimal_repair", r1["V"], r1["VT"], r1["F"], r1["FT"])
    else:
        still_self = "self_overlap" in (q1.get("hard_fail_kinds") or [])
        if still_self and int(relax_sweeps) > 0:
            # 尝试 2：在尝试 1 的候选上做受约束局部自交松弛（只动重叠局部邻域）
            t2 = time.monotonic()
            VT2, relax_log = MR.relax_self_overlaps(
                V, r1["VT"], r1["F"], r1["FT"], res=res, ring=int(relax_ring),
                max_sweeps=int(relax_sweeps), max_move_px=float(relax_move_px))
            facts2, rel2, rep2 = _evaluate_uv_arrays(V, VT2, r1["F"], r1["FT"], res)
            q2 = _quality_summary(facts2, rep2, res)
            t2_elapsed = time.monotonic() - t2
            rl = {k: relax_log.get(k) for k in (
                "ring", "max_sweeps", "max_move_px_budget", "charts_attempted",
                "charts_accepted", "charts_rejected", "overlap_px_before",
                "overlap_px_after", "overlap_reduction_pct")}
            if _run_attempt("minimal_repair+relax", {
                    "relax_ring": int(relax_ring), "relax_sweeps": int(relax_sweeps),
                    "relax_move_px": float(relax_move_px)},
                    V, VT2, r1["F"], r1["FT"], q2, {"relax_log": rl}, elapsed_s=t2_elapsed):
                accepted = ("minimal_repair+relax", V, VT2, r1["F"], r1["FT"])
        else:
            attempts.append({
                "route": "minimal_repair+relax", "skipped": True,
                "reason": "尝试 1 未收敛且剩余硬缺陷不是 self_overlap，无需松弛",
            })

    base["attempts"] = attempts
    base["budget"]["attempted"] = len([a for a in attempts if not a.get("skipped")])
    if accepted is None:
        base.update({
            "status": "rejected", "selected_route": "needs_rebuild_or_manual",
            "accepted": False, "applied": False, "output": str(p),
            "reason": "所有候选均未通过硬约束/收益门禁；已回滚，未写输出，需换重建路线或人工处理",
        })
        base["budget"]["stop_reason"] = "budget_exhausted_no_acceptable_candidate"
        return base

    route_name, Va, VTa, Fa, FTa = accepted
    q_final = attempts[-1]["quality_after"]
    base.update({
        "status": "accepted", "selected_route": route_name,
        "accepted": True, "quality_after": q_final,
        "quality_delta": attempts[-1]["quality_delta"],
        "change_cost": attempts[-1]["change_cost"],
        "reason": "候选通过硬约束且收益成立；已接受" + ("并原子写出" if out_p else "（未指定输出路径）"),
    })
    if out_p:
        attrs = align_obj_attributes(str(p), V, F, Va, Fa)
        base["output"] = _write_candidate_atomic(out_p, Va, VTa, Fa, FTa, attrs=attrs)
        base["normals_preserved"] = bool(attrs is not None and attrs.has_normals)
        base["metadata_preserved"] = bool(attrs is not None and attrs.has_metadata)
        base["applied"] = True
    base["budget"]["stop_reason"] = "accepted"
    return base


def build_plan(model, refs=(), *, route="auto", deliver="texture",
               target=routes.DEFAULT_TARGET, res=routes.DEFAULT_RES, pbr="basecolor",
               atlas=True, atlas_budget_res=None, atlas_max_groups=5,
               auto_route=False, auto_out=None, auto_relax_sweeps=8,
               auto_relax_move_px=2.0) -> dict:
    if pbr not in ("basecolor", "pbr"):
        raise ValueError("pbr 只能是 basecolor / pbr")
    ref_list = collect_refs(refs)
    feat = inspect_model(model)
    feat["references"] = ref_list
    decision = routes.choose_route(feat, route=route, deliver=deliver, target=target)
    plan = {
        "schema": "texgen_plan/1", "rev": REV,
        "model": str(Path(model).expanduser().resolve()),
        "refs": ref_list,
        "res": int(res), "pbr": pbr,
        "inspect": feat,
        **decision,
    }
    if atlas:
        plan["atlas"] = build_atlas_plan(model, feat,
                                          budget_res=int(atlas_budget_res or res),
                                          max_groups=int(atlas_max_groups))
    effective_model = str(Path(model).expanduser().resolve())
    if auto_route:
        plan["auto_route"] = decide_auto_route(
            model, out_path=auto_out, res=int(res),
            relax_sweeps=int(auto_relax_sweeps), relax_move_px=float(auto_relax_move_px))
        ar = plan["auto_route"]
        if ar.get("accepted") and ar.get("applied") and ar.get("output"):
            effective_model = str(ar["output"])
    plan["next_commands"] = _next_commands(plan, effective_model, ref_list)
    ap = plan.get("atlas") or {}
    if ap.get("available") and int(ap.get("texture_count") or 0) > 1:
        bres = int(atlas_budget_res or res)
        plan["next_commands"].append(
            f'python _rigcheck/texgen/texgen_atlas_pipeline.py "{effective_model}" --out-dir <资产>/.work/atlas '
            f'--budget-res {bres} --max-groups {int(atlas_max_groups)}')
    plan["fidelity_note"] = (
        f"目标还原度 {float(target) * 10:g} 成（区间 6–9 成）；"
        "AI 上色不如手动准确，观感由用户四视图按三维度（参考图对齐 / 几何-贴图一致 / 局部质量）目检，不写成机器读数"
    )
    return plan


def render_plan(plan: dict) -> str:
    ins = plan["inspect"]
    lines = [f"== {DIGEST} {ins['file']} ({plan['rev']}) =="]
    lines.append(f"  读数: 格式={ins['format']} 面/uv_tri={ins['faces']} vt={ins['vt']} "
                 f"UV岛={ins['uv_islands_welded']} overlap={ins['uv_overlap']} "
                 f"材质={ins['materials']} 贴图={ins['texture_images']} 张"
                 + (f" 贴图判词={ins['texture_verdict']}" if ins.get("texture_verdict") else ""))
    lines.append(f"  参考图: {len(plan['refs'])} 个输入")
    for e in ins.get("probe_errors") or []:
        lines.append(f"  ⚠ {e}")
    if ins.get("note"):
        lines.append(f"  注: {ins['note']}")
    lines.append(f"  路线: {plan['route']} · {plan['name']}")
    lines.append(f"  交付形态: {plan['deliver']} · 分辨率默认 {plan['res']} · PBR={plan['pbr']}")
    for w in plan["why"]:
        lines.append(f"    · {w}")
    lines.append("  门禁:")
    mark = {True: "✓", False: "✗", None: "?"}
    for g in plan["gates"]:
        lines.append(f"    {mark[g['ok']]} {g['label']}: {g['detail']}")
    if plan["blocking"]:
        lines.append("  阻塞（未过门禁）:")
        for g in plan["blocking"]:
            lines.append(f"    ! {g['label']}: {g['detail']}")
    lines.append("  要做的:")
    for x in plan["spec"]["needs"]:
        lines.append(f"    - {x}")
    lines.append("  产出:")
    for x in plan["spec"]["outputs"]:
        lines.append(f"    - {x}")
    lines.append("  验收:")
    for x in plan["spec"]["acceptance"]:
        lines.append(f"    - {x}")
    if plan["spec"].get("caveats"):
        lines.append("  注意:")
        for x in plan["spec"]["caveats"]:
            lines.append(f"    - {x}")
    if plan.get("alternatives"):
        lines.append("  备选路线:")
        for a in plan["alternatives"]:
            lines.append(f"    - {a['route']} {a['name']}: {a['when']}")
    lines.append("  观感三维度（用户勾选，不写机器分）:")
    for r in plan.get("quality_rubric") or []:
        lines.append(f"    - {r['name']}：{r['what']}")
    vp = plan.get("view_plan") or {}
    if vp:
        lines.append(f"  视角方案: {vp.get('start')} 标准视图起步（{'/'.join(vp.get('canonical') or [])}），"
                     f"按需 +{vp.get('optional_diagonal')} 对角精修")
    ap = plan.get("atlas") or {}
    if ap.get("available"):
        lines.append(f"  Atlas Group 规划（预算 {ap.get('budget_res')}²，利用率 {ap.get('budget_used_frac')}）:")
        for g in ap.get("groups") or []:
            lines.append(f"    - {g['name']} [{g['kind']}] {g['res']}² · {g['face_count']} 面 · UV路线={g['uv_route']}")
    elif ap:
        lines.append(f"  Atlas Group 规划: 不可用（{ap.get('reason')}）")
    ar = plan.get("auto_route")
    if ar:
        lines.append("  质量路线决策（auto）:")
        lines.append(f"    状态={ar.get('status')} · 路线={ar.get('selected_route')} · 接受={ar.get('accepted')} · 输出={ar.get('output')}")
        if ar.get("reason"):
            lines.append(f"    理由: {ar['reason']}")
        qb = ar.get("quality_before") or {}
        qa = ar.get("quality_after") or {}
        if qb:
            lines.append(f"    修复前: verdict={qb.get('verdict')} FAIL缺陷={qb.get('hard_fail_defects')} "
                         f"self_overlap={(qb.get('facts') or {}).get('self_overlap_px')}px")
        if qa:
            lines.append(f"    修复后: verdict={qa.get('verdict')} FAIL缺陷={qa.get('hard_fail_defects')} "
                         f"self_overlap={(qa.get('facts') or {}).get('self_overlap_px')}px")
        for a in ar.get("attempts") or []:
            if a.get("skipped"):
                lines.append(f"    - [跳过] {a.get('route')}: {a.get('reason')}")
                continue
            cc = a.get("change_cost") or {}
            lines.append(f"    - [{'接受' if a.get('accepted') else '拒绝'}] {a.get('route')}: "
                         f"{a.get('reason')} | 岛数 {cc.get('charts_before')}→{cc.get('charts_after')} "
                         f"位移VT {cc.get('moved_vt_gt_0_01px')} 受影响面 {cc.get('affected_faces')} "
                         f"({cc.get('affected_faces_pct')}%) 耗时 {a.get('elapsed_s')}s")
        if ar.get("unmeasured"):
            lines.append("    未测量（不等于通过）: " + "；".join(ar["unmeasured"]))
    lines.append("  下一步命令:")
    for c in plan.get("next_commands") or []:
        lines.append(f"    {c}")
    lines.append(f"  还原度: {plan['fidelity_note']}")
    return "\n".join(lines)


def main(argv=None) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="贴图生成统筹：读模型→选路线→列门禁/产出/验收")
    ap.add_argument("model", help="模型文件：.obj / .glb / .blend")
    ap.add_argument("--ref", action="append", default=[], help="参考图文件或目录（可多次）")
    ap.add_argument("--route", default="auto",
                    choices=["auto", "tripo", "local-paint", "project", "figure", "zero-uv", "ai", "patch",
                             *[k for k in routes.ROUTES if k != "NEEDS_INPUT"]],
                    help="auto=自动选；ai=E AI 上色（按 deliver 分程序化/贴图）")
    ap.add_argument("--deliver", default="texture", choices=["texture", "procedural", "either"],
                    help="交付形态：贴图（默认，GLB/VRM 需要）/ 程序化节点（仅 .blend 生效）")
    ap.add_argument("--target", type=float, default=routes.DEFAULT_TARGET,
                    help="目标还原度，默认 0.75（允许 0.6–0.9）")
    ap.add_argument("--res", type=int, default=routes.DEFAULT_RES, help="目标贴图边长，默认 2048")
    ap.add_argument("--pbr", default="basecolor", choices=["basecolor", "pbr"],
                    help="只要底色还是 PBR 四件套（默认 basecolor）")
    ap.add_argument("--no-atlas", action="store_true", help="不生成 Atlas Group 规划")
    ap.add_argument("--atlas-budget-res", type=int, default=0, help="Atlas 总预算边长（0=用 --res）")
    ap.add_argument("--atlas-max-groups", type=int, default=5, help="Atlas Group 最大组数（默认 5）")
    ap.add_argument("--auto-route", action="store_true",
                    help="运行质量驱动自动路线最小闭环（保留/最小修复/局部松弛；拒绝即回滚）")
    ap.add_argument("--auto-out", default="", help="自动路线被接受且发生变换后才原子写出的候选 OBJ（保留路线不复制）")
    ap.add_argument("--auto-relax-sweeps", type=int, default=8, help="自动路线局部自交松弛最大 sweep 数")
    ap.add_argument("--auto-relax-move-px", type=float, default=2.0, help="自动路线局部松弛单点位移预算（px）")
    ap.add_argument("--json", default="", help="机读计划落盘路径")
    ap.add_argument("--md", default="", help="人读计划落盘路径")
    a = ap.parse_args(argv)
    try:
        plan = build_plan(a.model, a.ref, route=a.route, deliver=a.deliver,
                          target=a.target, res=a.res, pbr=a.pbr,
                          atlas=not a.no_atlas, atlas_budget_res=(a.atlas_budget_res or None),
                          atlas_max_groups=a.atlas_max_groups,
                          auto_route=(a.auto_route or bool(a.auto_out)), auto_out=(a.auto_out or None),
                          auto_relax_sweeps=a.auto_relax_sweeps, auto_relax_move_px=a.auto_relax_move_px)
    except (FileNotFoundError, ValueError) as exc:
        print(f"用法/输入错误：{exc}", file=sys.stderr)
        return 2
    text = render_plan(plan)
    print(text)
    if a.json:
        out = Path(a.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        write_json(out, plan)
        print(f"  → {out}")
    if a.md:
        outm = Path(a.md)
        outm.parent.mkdir(parents=True, exist_ok=True)
        outm.write_text(text + "\n", encoding="utf-8")
        print(f"  → {outm}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())