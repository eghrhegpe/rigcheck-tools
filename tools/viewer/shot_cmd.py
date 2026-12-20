# -*- coding: utf-8 -*-
"""tools/viewer/shot_cmd.py — `run.py shots` 领域实现（从 run.py 下沉）。

标准验收四视图/cel 预览编排：参数已由 cli_parser 适配，run.py 只保留 `cmd_shots` 薄壳。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import paths  # noqa: E402
import registry  # noqa: E402
from proc_io import read_json, run_capture  # noqa: E402
from rigcheck_tools import TOOLS  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
from infrastructure.registry import blender_path  # noqa: E402
from infrastructure.registry import run_runtime as rt  # noqa: E402


def _cel_artifacts(outdir: Path, stem: str, size: int):
    """cel 迭代图的产物硬检查：文件在、非空、尺寸对（不判观感/配色）。

    迭代图跳过 view_selfcheck（C6 跨视图配色会被 rim/硬色阶打成缺陷），但不能连
    「渲出来了没有」都不查——半张黑图被当成 cel 效果是最容易发生的假绿。
    """
    from tools.glb import glb_uv_peek
    bad = []
    for tag in ("front", "right", "back"):
        f = outdir / f"{stem}_{tag}.png"
        if not f.exists() or f.stat().st_size <= 0:
            bad.append(f"{tag} 缺失/空")
            continue
        w, h = glb_uv_peek.image_size(_read_bytes(f))
        if (w, h) != (size, size):
            bad.append(f"{tag} 尺寸 {w}x{h} ≠ {size}")
    return bad


def _read_bytes(p: Path) -> bytes:
    with open(p, "rb") as f:
        return f.read()


def _cel_manifest(outdir: Path, stem: str) -> list:
    """清单必须是迭代清单：顶层与每条都 acceptance=false（字段随文件走，不靠目录名）。"""
    mp = outdir / "manifest.json"
    if not mp.exists():
        return ["manifest.json 缺失"]
    try:
        doc = read_json(mp)
    except Exception as e:
        return [f"manifest 解析失败：{e}"]
    bad = []
    if doc.get("acceptance") is not False:
        bad.append("顶层 acceptance 不是 false")
    entries = doc.get("entries") or []
    if not entries:
        bad.append("entries 为空")
    for e in entries:
        if e.get("acceptance") is not False:
            bad.append("%s acceptance 不是 false" % e.get("file"))
        if (e.get("extra") or {}).get("mode") != "cel":
            bad.append("%s mode 不是 cel" % e.get("file"))
    return bad


def cmd_shots(a) -> int:
    """标准验收四视图：观感裁定/目检/交付验收的统一输入。--cel 是迭代档，不判验收。"""
    srcs = [x for x in (a.glb, a.obj, a.blend) if x]
    if len(srcs) != 1:
        rt._die("source 三选一：--glb / --obj / --blend")
    p = Path(srcs[0])
    if not p.exists():
        rt._die(f"找不到 {p}")
    mode = "cel" if getattr(a, "cel", False) else ("fast" if getattr(a, "fast", False) else "eevee")
    if mode == "cel" and getattr(a, "fast", False):
        rt._die("模式冲突：--fast（灰模）与 --cel（cel 预览）二选一")
    outdir = Path(a.outdir) if a.outdir else paths.asset_root(
        f"shots_cel_{p.stem}" if mode == "cel" else p.stem)
    import shot as _S0
    outdir = Path(_S0.resolve_outdir(outdir)) if a.outdir else outdir   # 与引擎同口径（仓库根）
    outdir.mkdir(parents=True, exist_ok=True)
    flag = "--glb" if a.glb else ("--obj" if a.obj else "--blend")
    argv = [flag, str(p), "--outdir", str(outdir), "--size", str(a.size)]
    if mode == "cel":
        argv.append("--cel")
    elif mode == "fast":
        argv.append("--fast")
    if getattr(a, "cel_hair", False):
        argv.append("--cel-hair")
    if getattr(a, "front_axis", ""):
        argv.append(f"--front-axis={a.front_axis}")
    if getattr(a, "pose_mode", "as-saved") != "as-saved":
        argv.extend(["--pose-mode", a.pose_mode])
    import shot as _S
    _one = None if mode == "cel" else _S.primary_spec(str(p))
    spec_rows = [_one] if _one else []
    if spec_rows and getattr(a, "pose_mode", "as-saved") != "as-saved":
        rt._die("--pose-mode rest 目前只支持 legacy shot_turnaround；该资产有 spec，拒绝静默忽略")
    if spec_rows and getattr(a, "front_axis", ""):
        rt._die("--front-axis 目前只支持 legacy shot_turnaround；该资产有 spec，拒绝静默忽略")
    if spec_rows:
        # 切换：有 spec 就走 spec 引擎（命令与 `shot.py render` 同源，见 shot.spec_argv）
        print("SPEC_ROUTE %s specs=%s → spec 引擎"
              % (p.name, [s.get("name") for s in spec_rows]))
        rc, argv_used = _S.render_specs(spec_rows, str(outdir), a.size)
        r = type("R", (), {"returncode": rc})()
        _by = _S.render_token(argv_used)
        print("SPEC_NO_GRID 当前 spec 路径不产出 grid（由 tools/viewer/sheet.py spec 模式提供），"
              "勿因此退回 legacy")
    else:
        r = rt.run_blender(rt._script("shot_turnaround"), argv, keep=["POSE_MODE", "[WARN]", "ENV_HASH", "FRONT_OVERRIDE", "FRONT_AXIS_BAD"])
        _by = _S.render_token([str(rt._script("shot_turnaround"))] + argv)   # 由实际命令反推
    try:                                    # 退役读数：这次活是谁执行、有没有 spec 接管
        _hit = _S.record_hit(p, mode=mode, outdir=str(outdir), tag="cmd_shots",
                                 grid=False,  # legacy _grid 已退役；contact 是独立证据
                                 sidecar=(outdir / "pose_sidecar.json").exists(),
                                 rendered_by=_by)
        print(("SPEC_HIT " if _hit["spec_hit"] else "SPEC_BARE ")
              + f"{p.name} specs={_hit['specs']} rendered_by={_hit['rendered_by']} "
              + f"views={_hit['views_emitted']}/{_hit['views_expect']} "
              + ("covered" if _hit["covered"] else "不计 covered"))
    except Exception as _e:                 # 记不上不能挡渲染
        print(f"SPEC_HIT_SKIP {_e}")
    for f in sorted(outdir.glob("*.png")):
        print("  " + str(f))

    # 白模读数：图已落盘，顺手算剪影层读数并落 <stem>_clay.json（只记不改交付裁决）。
    # 钩子挂在这里而不是 deliver：deliver 只有 GLB，没有帧；帧是这条命令产出的。
    try:
        from tools.viewer import clayqa as _C
        _cr = _C.measure_dir(str(outdir))
        _cr["columns"] = _C.COLUMNS
        _cj = outdir / f"{p.stem}_clay.json"
        write_json(_cj, _cr, indent=1)
        _f = ((_cr.get("views") or {}).get("front") or {})
        _s = _f.get("silhouette") or {}
        _fr = _f.get("framing") or {}
        print(f"CLAY 画高 {_fr.get('fill_height_pct')}%｜透光洞 {_s.get('holes')}（{_s.get('hole_area_pct')}%）"
              f"｜连通块 {_s.get('components')}｜灰度 {(_f.get('gray') or {}).get('mean')} → {_cj.name}")
    except Exception as _e:      # 读数不该挡渲染，但必须可见（同 g1gate auto 的教训）
        print(f"CLAY_SKIP {type(_e).__name__}: {_e}")

    if mode == "cel":
        bad = _cel_artifacts(outdir, p.stem, a.size) + _cel_manifest(outdir, p.stem)
        if bad:
            print("CEL_BAD " + "；".join(bad))
            return 2
        print("MANIFEST acceptance=false（顶层 + 全部条目；字段随文件走，不靠目录名）")
        print("ITER_ONLY  --cel 迭代预览：不作验收口径，不跑 view_selfcheck（docs/1108 T6）")

    # N 视图自洽闸（docs/1126）：渲完立即判。--cel 整体跳过（rim/硬色阶会打 C6 配色），
    # 不做「部分降级」——降级阈值混进来，迭代图就会开始被当验收图读。
    def _view_gate() -> int:
        """N 视图自洽闸（docs/1126）：渲完立即判。--cel 整体跳过。返回 gate_rc。"""
        gate_rc = 0
        if r.returncode == 0 and mode != "cel":
            from view import view_selfcheck as VS
            baseline_edges = None
            bs = getattr(a, "baseline_store", None)
            side_path = outdir / "pose_sidecar.json"
            if not side_path.exists():
                print("SIDECAR_MISS 缺 pose_sidecar.json（渲染脚本未落姿势/相机指纹）")
                if bs:
                    rt._die("--baseline-store 需要 pose_sidecar.json；拒绝猜 env_hash")
            else:
                side = read_json(side_path)
                if not side.get("pose_hash"):
                    _noarm = side.get("pose_state") == "no_armature"
                    print(("SIDECAR_NOARM 该件无骨架，pose 不适用（env 用 no_armature 占位）"
                           if _noarm else
                           "SIDECAR_BAD pose_hash 空：%s" % side.get("pose_error")))
                    if bs and not _noarm:
                        rt._die("pose_hash 为空，拒绝登记/比对基线")
                from view import view_baseline_store as _B
                env = _B.env_from_sidecar(side)
                ver = _B.major_blender(side.get("blender_version") or "")
                if getattr(a, "env_hash", None) and a.env_hash != env:
                    rt._die(f"--env-hash 与 sidecar 推导不一致：手传 {a.env_hash} / 推导 {env}")
                a.env_hash = env
                view_sig = _B.view_signature_from_sidecar(side)
                a.view_signature = view_sig
                print(f"ENV_HASH {env} pose={side['pose_hash']} view_sig={view_sig or '-'} res={side['resolution']} "
                      f"engine={side.get('engine')} blender={ver}")
            if bs:
                asset = getattr(a, "asset_id", None) or outdir.name
                doc = _B.load_store(bs)
                baseline_edges = {v: _B.get_entry(doc, asset, v, a.env_hash,
                                                  getattr(a, "view_signature", None))
                                  for v in VS.auto_views(outdir)}
                baseline_edges = {k: v for k, v in baseline_edges.items() if v}
                if not baseline_edges:
                    print(f"BASELINE_MISS asset={asset} env={a.env_hash}（不猜其他 env）")
            gate_rc, rep = VS.run_dir(outdir, baseline_edges=baseline_edges)
            soft = any(c["level"] == "warn" for c in rep["checks"])
            rep["overall"] = "fail" if rep["n_fail"] else ("warn" if soft else "pass")
            rep["gate"] = "hard" if rep["n_fail"] else ("soft" if soft else "pass")
            from datetime import datetime
            rep["generated"] = datetime.now().isoformat(timespec="seconds")
            rep["tool_rev"] = "view_selfcheck"
            # contact 的几何卡只读这份 selfcheck；先落盘，避免 contact_index 再抄一份 views。
            write_json(outdir / "selfcheck.json", rep, indent=1)
            # 视觉证据页：2×2 contact sheet；C6 fail/warn 再加色板
            try:
                from tools.viewer import vrt_report as _VR
                sheet_dir = outdir
                try:   # 抬头用资产名而不是临时 outdir 名（图离开会话还得能认出是哪件）
                    _side = read_json(outdir / "pose_sidecar.json")
                    _title = _side.get("source_name") or outdir.name
                except (OSError, ValueError):
                    _title = outdir.name
                rep["contact_sheet_path"] = str(_VR.make_contact_sheet(
                    outdir, sheet_dir, rep["checks"], _title,
                    view_stats=rep.get("views"), geometry_ref=outdir / "selfcheck.json"))
                c6 = next((c for c in rep["checks"] if c.get("id") == "C6"), None)
                if c6 and c6.get("level") in ("fail", "warn"):
                    rep["color_report_path"] = str(_VR.make_palette_panel(outdir, sheet_dir, rep["checks"]))
            except Exception as e:
                print(f"CONTACT_ERROR {e}")
            # VRT 归档：有基线就把四宫格落到 reports/vrt/<asset>/<env_hash>/，并写回 selfcheck
            try:
                c2 = next((c for c in rep["checks"] if c.get("id") == "C2"), None)
                detail = ((c2 or {}).get("values") or {}).get("edge_detail") or {}
                if detail and baseline_edges and getattr(a, "env_hash", None):
                    from tools.viewer import vrt_report as _VR
                    vrt_dir = outdir / "vrt" / a.env_hash
                    for view, ent in baseline_edges.items():
                        sd = (ent or {}).get("shots_dir")
                        if sd:
                            sp = Path(sd)
                            if not sp.is_absolute():
                                from rigcheck_util import resolve as _resolve_stored
                                sp = Path(_resolve_stored(sd))
                            if sp.is_dir() and view in detail:
                                _VR.make_panel(sp, outdir, vrt_dir, view)
                    rep["vrt_report_path"] = str(vrt_dir)
                    print(f"VRT_REPORT {vrt_dir}")
                c4 = next((c for c in rep["checks"] if c.get("id") == "C4"), None)
                c4_boxes = ((c4 or {}).get("values") or {}).get("boxes") or {}
                if c4 and c4.get("level") in ("fail", "warn") and c4_boxes:
                    from tools.viewer import vrt_report as _VR
                    vrt_dir = outdir / "vrt" / "no_baseline"
                    for view, bs in c4_boxes.items():
                        _VR.make_evidence_panel(outdir, vrt_dir, view, bs,
                                                c4.get("summary") or c4.get("msg", ""))
                    rep["vrt_report_path"] = str(vrt_dir)
                    print(f"VRT_REPORT {vrt_dir}")
            except Exception as e:
                print(f"VRT_ERROR {e}")
            print(VS.text(rep))
            write_json(outdir / "selfcheck.json", rep, indent=1)
            # 对外只认这一份：视图 + 姿势 + 自检 + 证据页，全部聚合
            try:
                from shot import shot_manifest as _SM
                sidecar = {}
                sp = outdir / "pose_sidecar.json"
                if sp.exists():
                    sidecar = read_json(sp)
                if getattr(a, "view_signature", None):
                    sidecar["view_signature"] = a.view_signature
                sm_stem = (_one.get("name") if _one else p.stem)
                sm_views = None
                if _one:
                    sm_views = {v: str(outdir / f"{_one['name']}_{v}.png")
                                for v in (_one.get("views") or [])
                                if (outdir / f"{_one['name']}_{v}.png").exists()}
                sm = _SM.build(outdir, sm_stem, a.size, rep, sidecar, views=sm_views,
                               contact_sheet=rep.get("contact_sheet_path"),
                               color_report=rep.get("color_report_path"),
                               vrt=rep.get("vrt_report_path"))
                _SM.write(outdir / "shot_manifest.json", sm)
                print("SHOT_MANIFEST → %s" % (outdir / "shot_manifest.json"))
                # contact 已消费 selfcheck.views；这里做写入时硬断言，audit 只留兜底。
                ci_path = outdir / "contact_index.json"
                if ci_path.exists():
                    ci = read_json(ci_path)
                    for v, info in ((ci.get("info") or {}).get("views") or {}).items():
                        ev = (sm.get("view_evidence") or {}).get(v) or {}
                        for k in ("bbox", "fg_frac", "ncomp"):
                            if k in info and ev.get(k) is not None and info[k] != ev[k]:
                                print(f"CONTACT_EVIDENCE_MISMATCH {v}.{k}: {info[k]!r} != {ev[k]!r}")
                                gate_rc = 2
            except Exception as e:
                print(f"SHOT_MANIFEST_ERROR {e}")
            print("SELFCHECK → %s" % (outdir / "selfcheck.json"))
            if gate_rc == 2:
                return 2
        return gate_rc

    gate_rc = _view_gate()
    if gate_rc == 2:
        return 2
    prev = getattr(a, "diff_prev", "")
    if prev and r.returncode == 0:
        if not Path(prev).is_dir():
            print("DIFF_SKIP 不是目录：%s" % prev)
        else:
            from shot import shot_track
            res = shot_track.compare_dirs(str(outdir), str(prev),
                                          heatmap_dir=str(outdir / "diff"))
            print(shot_track.text(res))
            jp = outdir / "shotdiff.json"
            write_json(jp, res, indent=1)
            print("DIFFJSON %s" % jp)
    return gate_rc if gate_rc == 1 else r.returncode
