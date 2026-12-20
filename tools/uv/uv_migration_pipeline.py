# -*- coding: utf-8 -*-
"""uv_migration_pipeline.py — 高模源 UV → 减面低模的单次调用迁移管线。

把已验收的 Round3c final 路径产品化为一个入口：
  1) 源 UV 闸门（可选，传入 stage_group 即启用）：`source_gate_mesh` 给 DIRECT/REPAIR/BLOCK；
     策略 BLOCK 默认拒绝（SourceGateBlocked），allow_blocked=True 可放行并记录；无效输入不可覆盖，
     REPAIR 放行但标记需要修复复核；
  2) 参数归一化：`normalize_migration_params` 合并 criteria/uv_migration.json 默认值与
     调用方部分覆盖，并校验本管线消费的参数；
  3) 表面迁移：`uv_transfer_surface.transfer_surface`；
  4) 保向咬合：`uv_transfer_surface.weld_corner_uvs`（edge_connected + preserve_orientation
     + orientation_fallback）；
  5) 摘要：`migration_summary` 复用 `uv_transfer_surface.summarize_transfer`。

不负责减面（decimate 需要 Blender），输入低模由调用方提供；纯 numpy/trimesh，可单测。
"""
import argparse
import math
import os as _os
import sys as _sys
from collections.abc import Mapping

import numpy as np

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

from core.mesh_io import ObjUVIndexError  # noqa: E402
from tools.uv import uv_gate_tier as _gt  # noqa: E402
from tools.uv import uv_transfer_surface as _ts  # noqa: E402
from core import limits as _LIM  # noqa: E402
from core import uv_params as _uv_params  # noqa: E402
from proc_io import write_json  # noqa: E402


class SourceGateBlocked(RuntimeError):
    """源 UV 无效，或策略判 BLOCK 且调用方未 allow_blocked。"""

    def __init__(self, gate):
        self.gate = gate
        reasons = "; ".join(gate.get("reasons") or [])
        super().__init__("source UV gate BLOCK: %s" % (reasons or gate.get("verdict")))


class UncoveredUVError(ValueError):
    """Export policy refused nonfinite UVs; the OBJ was not touched."""

    def __init__(self, corners):
        self.corners = corners
        self.summary = None
        super().__init__("cannot export OBJ with unverified UV corners "
                         "(use uncovered_policy='zero' to write 0 placeholders)")


def load_migration_params():
    """读取 criteria/uv_migration.json 的 params：整数还原为 int，数值保留 float，字符串原样保留。"""
    crit = _LIM.crit("uv_migration")
    out = {}
    for k, v in crit.params.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            fv = float(v)
            out[k] = int(fv) if fv == int(fv) else fv
        else:
            out[k] = v
    return out


_FLOAT_PARAMS = (
    "transfer_max_dist_frac", "transfer_chart_atol", "transfer_island_precision",
    "weld_cluster_tol",
)
_BOOL_PARAMS = (
    "transfer_normal_filter", "weld_area_weight", "weld_edge_connected",
    "weld_preserve_orientation", "weld_orientation_fallback",
)


def normalize_migration_params(params=None):
    """合并 criteria 默认值与调用方覆盖项，并校验本管线实际消费的参数。

    - `params=None`：全部取 criteria 默认值；
    - `params=dict`：在默认值上浅合并，允许只传需要覆盖的键，避免缺键 KeyError；
    - 已知浮点/布尔参数做类型与有限性校验；其余参数（含测量量具参数）原样保留；
    - 返回新 dict，不修改调用方传入对象。
    """
    out = load_migration_params()
    if params is not None:
        if not isinstance(params, Mapping):
            raise ValueError("params must be a mapping or None")
        out.update(dict(params))
    for key in _FLOAT_PARAMS:
        value = out.get(key)
        if value is None and key == "weld_cluster_tol":
            continue
        try:
            fv = float(value)
        except (TypeError, ValueError):
            raise ValueError("%s must be numeric, got %r" % (key, value)) from None
        if not math.isfinite(fv):
            raise ValueError("%s must be finite, got %r" % (key, value))
        if key in ("transfer_max_dist_frac", "transfer_chart_atol", "weld_cluster_tol") and fv < 0:
            raise ValueError("%s must be >= 0, got %r" % (key, value))
        if key == "transfer_island_precision" and not 0.0 <= fv <= 1.0:
            raise ValueError("%s must be within [0, 1], got %r" % (key, value))
        out[key] = fv
    if "transfer_candidate_k" in out:
        try:
            kv = int(out["transfer_candidate_k"])
        except (TypeError, ValueError):
            raise ValueError("transfer_candidate_k must be an integer, got %r"
                             % (out["transfer_candidate_k"],)) from None
        if isinstance(out["transfer_candidate_k"], bool) or kv < 1:
            raise ValueError("transfer_candidate_k must be >= 1, got %r"
                             % (out["transfer_candidate_k"],))
        out["transfer_candidate_k"] = kv
    for key in _BOOL_PARAMS:
        if key not in out:
            continue
        try:
            bv = int(out[key])
        except (TypeError, ValueError):
            raise ValueError("%s must be 0/1, got %r" % (key, out[key])) from None
        if bv not in (0, 1):
            raise ValueError("%s must be 0/1, got %r" % (key, out[key]))
        out[key] = bv
    if "transfer_island_action" in out:
        out["transfer_island_action"] = str(out["transfer_island_action"]).strip().lower()
    return out


_SOURCE_GATE_FOR_UVC_DEFAULTS = {"res": 2048, "mapping_evidence": False}
_SOURCE_GATE_FOR_UVC_LEGACY_KEYS = ("res",)
normalize_source_gate_for_uvc_params = _uv_params.make_param_normalizer(
    _SOURCE_GATE_FOR_UVC_DEFAULTS, "source_gate_for_uvc")


def source_gate_for_uvc(V, F, UVc, stage_group, *legacy, **options):
    """对高模逐角点 UV (nf,3,2) 做源 UV 三档闸门。"""
    bad = [key for key in options
           if key != "params" and key not in _SOURCE_GATE_FOR_UVC_DEFAULTS]
    if bad:
        raise TypeError("source_gate_for_uvc() got an unexpected keyword argument '%s'" % bad[0])
    if len(legacy) > len(_SOURCE_GATE_FOR_UVC_LEGACY_KEYS):
        raise TypeError("source_gate_for_uvc() takes from 4 to 5 positional arguments but %d were given"
                        % (len(legacy) + 4))
    cfg = _uv_params.bind_legacy_options(
        normalize_source_gate_for_uvc_params, _SOURCE_GATE_FOR_UVC_LEGACY_KEYS,
        legacy, options, "source_gate_for_uvc")
    res, mapping_evidence = cfg["res"], cfg["mapping_evidence"]
    VT, FT = _ts.index_uv_corners(np.asarray(UVc, float))
    Fobj = np.asarray([list(map(int, row)) for row in F], dtype=object)
    FTobj = np.asarray([list(map(int, row)) for row in FT], dtype=object)
    return _gt.source_gate_mesh(np.asarray(V, float), np.asarray(VT, float),
                                Fobj, FTobj, stage_group, res=res, mapping_evidence=mapping_evidence)


_SURFACE_DEFAULTS = {
    "stage_group": None, "params": None, "allow_blocked": False, "gate_res": 2048,
    "strict_island": False, "island_precision": None, "island_action": None,
    "mapping_evidence": False,
}
_SURFACE_OBJ_DEFAULTS = {
    **_SURFACE_DEFAULTS, "out_path": None, "uncovered_policy": "error",
}


def _parse_options(fn_name, defaults, opts):
    """校验公开入口的关键字选项：未知键抛 TypeError，缺省值取 defaults。"""
    unknown = sorted(set(opts) - set(defaults))
    if unknown:
        raise TypeError("%s() got an unexpected keyword argument(s): %s"
                        % (fn_name, ", ".join(unknown)))
    out = dict(defaults)
    out.update(opts)
    return out


def _source_gate_action(Vh, Fh, UVh, opts):
    """可选源 UV 闸门：返回 (gate, gate_action)；BLOCK 且不允许放行时抛异常。"""
    stage_group = opts["stage_group"]
    if not stage_group:
        return None, "skipped"
    gate = source_gate_for_uvc(Vh, Fh, UVh, stage_group, res=opts["gate_res"],
                               mapping_evidence=opts["mapping_evidence"])
    if gate["verdict"] == "BLOCK" and (not opts["allow_blocked"] or gate.get("input_defects")):
        raise SourceGateBlocked(gate)
    if gate["verdict"] == "DIRECT":
        action = "proceed"
    elif gate["verdict"] == "REPAIR":
        action = "proceed_with_repair_review"
    else:
        action = "proceed_allowed_blocked"
    return gate, action


def _island_policy(params, opts):
    """解析严格岛档/显式精度/跨岛处置，返回 (strict_island, precision, action)。"""
    precision = opts["island_precision"]
    if precision is None:
        precision = float(params["transfer_island_precision"])
    else:
        precision = float(precision)
    action = opts["island_action"]
    if action is None:
        action = str(params["transfer_island_action"])
    resolved_action, resolved_precision = _ts.resolve_island_policy(
        strict_island=bool(opts["strict_island"]), island_precision=precision,
        island_action=action)
    return bool(opts["strict_island"]), float(resolved_precision), resolved_action


def _transfer_and_weld(mesh, params, policy):
    """表面迁移 + 保向咬合；mesh = (Vh, Fh, UVh, Vl, Fl)。"""
    Vh, Fh, UVh, Vl, Fl = mesh
    strict_island, precision, action = policy
    bbox_diag = float(np.linalg.norm(np.ptp(Vh, axis=0))) if len(Vh) else 1.0
    tr = _ts.transfer_surface(
        Vh, Fh, UVh, Vl, Fl,
        max_dist=float(params["transfer_max_dist_frac"]) * bbox_diag,
        normal_filter=bool(params["transfer_normal_filter"]),
        candidate_k=int(params["transfer_candidate_k"]),
        chart_atol=float(params["transfer_chart_atol"]),
        strict_island=strict_island, island_precision=precision,
        island_action=action)
    w = _ts.weld_corner_uvs(
        Vl, Fl, tr["low_uvc"], tr["face_chart"],
        uncovered=tr["uncovered"],
        area_weight=bool(params["weld_area_weight"]),
        cluster_tol=None if params["weld_cluster_tol"] is None else float(params["weld_cluster_tol"]),
        edge_connected=bool(params["weld_edge_connected"]),
        preserve_orientation=bool(params["weld_preserve_orientation"]),
        orientation_fallback=bool(params["weld_orientation_fallback"]))
    return tr, w, bbox_diag


def migrate_surface(Vh, Fh, UVh, Vl, Fl, **opts):
    """运行 源闸门(可选) → 表面迁移 → 保向咬合。

    选项全部为关键字：stage_group、params、allow_blocked、gate_res、
    strict_island、island_precision、island_action、mapping_evidence；
    未知关键字抛 TypeError。

    返回 dict(uv, transfer, weld, source_gate, gate_action, params, bbox_diag)。
    gate_action: DIRECT -> "proceed"；REPAIR -> "proceed_with_repair_review"；
    BLOCK 且 allow_blocked -> "proceed_allowed_blocked"；未给 stage_group -> "skipped"。
    """
    o = _parse_options("migrate_surface", _SURFACE_DEFAULTS, opts)
    if o["mapping_evidence"] and (not isinstance(o["stage_group"], str) or not o["stage_group"].strip()):
        raise ValueError("mapping evidence requires a nonblank source stage")
    Vh = np.asarray(Vh, float); UVh = np.asarray(UVh, float)
    Vl = np.asarray(Vl, float)
    gate, gate_action = _source_gate_action(Vh, Fh, UVh, o)
    p = normalize_migration_params(o["params"])
    policy = _island_policy(p, o)
    tr, w, bbox_diag = _transfer_and_weld((Vh, Fh, UVh, Vl, Fl), p, policy)
    weld_meta = {k: w[k] for k in ("groups", "clusters", "rejected_clusters",
                                   "fallback_clusters", "changed_corners", "max_uv_shift")}
    strict_island, resolved_precision, resolved_action = policy
    return dict(uv=w["uv"], transfer=tr, weld=weld_meta, source_gate=gate,
                gate_action=gate_action, params=p, bbox_diag=bbox_diag,
                strict_island=strict_island,
                island_action=resolved_action,
                island_precision=resolved_precision)


def migration_summary(result, high_path=None, low_path=None, out_path=None):
    """把管道结果收成可 JSON 序列化的摘要（不含逐面数组）。"""
    tr = result["transfer"]
    gate = result.get("source_gate")
    source = None
    if gate is not None:
        source = dict(verdict=gate["verdict"], reasons=gate["reasons"],
                      metrics=gate["metrics"], audit_summary=gate.get("audit_summary"))
        if "mapping_evidence" in gate:
            source["mapping_evidence"] = gate["mapping_evidence"]
    return dict(
        high=high_path, low=low_path, output=out_path,
        gate_action=result.get("gate_action"),
        source_gate=source,
        transfer=_ts.summarize_transfer(tr),
        strict_island=bool(result.get("strict_island", False)),
        island_action=result.get("island_action", "preserve"),
        island_precision=float(result.get("island_precision", 0.0)),
        weld=result["weld"], params=result["params"], bbox_diag=result["bbox_diag"])


def export_uv_obj(path, V, F, uv, uncovered_policy="error"):
    """写出迁移 UV OBJ；默认遇到未覆盖(NaN)角点报错，uncovered_policy="zero" 时写 0 占位。"""
    uv = np.asarray(uv, float)
    if uncovered_policy not in ("error", "zero"):
        raise ValueError("uncovered_policy must be 'error' or 'zero'")
    finite = np.isfinite(uv)
    if not finite.all():
        if uncovered_policy == "error":
            raise UncoveredUVError(int(np.count_nonzero(~finite.all(axis=-1))))
        uv = np.where(finite, uv, 0.0)
    _ts.write_transfer_obj(path, V, F, uv)


def migrate_surface_obj(high_path, low_path, **opts):
    """读 OBJ → 迁移 → 可选写出 UV OBJ；返回 (result, summary)。

    关键字选项：stage_group、out_path、params、allow_blocked、gate_res、
    uncovered_policy、strict_island、island_precision、island_action、mapping_evidence。
    """
    o = _parse_options("migrate_surface_obj", _SURFACE_OBJ_DEFAULTS, opts)
    Vh, Fh, UVh = _ts.read_obj_uv(high_path)
    Vl, Fl, _ = _ts.read_obj_uv(low_path)
    r = migrate_surface(Vh, Fh, UVh, Vl, Fl,
                        stage_group=o["stage_group"], params=o["params"],
                        allow_blocked=o["allow_blocked"], gate_res=o["gate_res"],
                        strict_island=o["strict_island"],
                        island_precision=o["island_precision"],
                        island_action=o["island_action"],
                        mapping_evidence=o["mapping_evidence"])
    summary = migration_summary(r, high_path, low_path)
    summary["uncovered_policy"] = o["uncovered_policy"]
    out_path = o["out_path"]
    if out_path:
        try:
            export_uv_obj(out_path, Vl, Fl, r["uv"], uncovered_policy=o["uncovered_policy"])
        except UncoveredUVError as exc:
            summary.update(output_status="blocked_uncovered", requested_output=out_path,
                           output_nonfinite_corners=exc.corners)
            exc.summary = summary
            raise
    summary["output"] = out_path
    return r, summary



def main(argv=None):
    ap = argparse.ArgumentParser(description="高模源 UV → 低模：源闸门 → 表面迁移 → 保向咬合")
    ap.add_argument("--high", required=True, help="高模源 OBJ（带源 UV）")
    ap.add_argument("--low", required=True, help="低模目标 OBJ（三角面）")
    ap.add_argument("--stage", default=None, help="源 UV 阶段分组（启用源闸门，如 贴图生成）")
    ap.add_argument("--out", default=None, help="输出迁移 UV 的 OBJ")
    ap.add_argument("--report", default=None, help="输出摘要 JSON")
    ap.add_argument("--allow-blocked", action="store_true", help="源闸门 BLOCK 仍继续")
    ap.add_argument("--gate-res", type=int, default=2048, help="源闸门 semantic_audit 分辨率")
    ap.add_argument("--uncovered", choices=("error", "zero"), default="error",
                    help="未覆盖(NaN) UV 角点处理：error 报错（默认）/ zero 写 0 占位")
    ap.add_argument("--strict-island", action="store_true",
                    help="兼容严格档：等价 --island-precision 1.0")
    ap.add_argument("--island-precision", type=float, default=None,
                    help="跨 3D 分离岛的连续精度 [0,1]：0 关闭（默认）1 最严格，中间值按面岛支持占比分级")
    ap.add_argument("--island-action", choices=("auto", "preserve", "drop"), default=None,
                    help="跨岛处置：auto 按精度自动（默认）；preserve 只记录冲突保留投影；drop 将合格冲突标未覆盖")
    ap.add_argument("--mapping-evidence", action="store_true",
                    help="在报告中另列源网格 L1；不验收迁移后的低模")
    a = ap.parse_args(argv)
    if a.mapping_evidence and (not a.stage or not a.stage.strip() or not a.report):
        ap.error("--mapping-evidence requires --stage and --report")
    if a.report:
        report_path = _os.path.normcase(_os.path.realpath(a.report))
        if any(report_path == _os.path.normcase(_os.path.realpath(p))
               for p in (a.high, a.low, a.out) if p):
            ap.error("--report must not name an input OBJ or --out")
    for pth, label in ((a.high, "高模 OBJ"), (a.low, "低模 OBJ")):
        if not _os.path.isfile(pth):
            print("UVMIGRATE ERROR: %s 不存在: %s" % (label, pth))
            return 2
    try:
        r, summary = migrate_surface_obj(
            a.high, a.low, stage_group=a.stage, out_path=a.out,
            allow_blocked=a.allow_blocked, gate_res=a.gate_res,
            uncovered_policy=a.uncovered, strict_island=a.strict_island,
            island_precision=a.island_precision, island_action=a.island_action,
            mapping_evidence=a.mapping_evidence)
    except ObjUVIndexError as exc:
        role = "high" if exc.path == a.high else "low"
        print("UVMIGRATE BLOCK %s :: %s" % (role, exc))
        if a.report:
            write_json(a.report, dict(gate_action="blocked", source_gate=None,
                                      high=a.high, low=a.low, output=None,
                                      input_error=dict(code="invalid_obj_index", role=role,
                                                       line=exc.line, index_kind=exc.kind,
                                                       token=exc.token)), indent=1)
        return 1
    except SourceGateBlocked as exc:
        g = exc.gate
        print("UVMIGRATE BLOCK %s :: %s" % (a.low, "; ".join(g.get("reasons") or []) or "BLOCK"))
        if a.report:
            write_json(a.report, dict(gate_action="blocked", source_gate=g,
                                       high=a.high, low=a.low, output=None), indent=1)
        return 1
    except UncoveredUVError as exc:
        print("UVMIGRATE BLOCK %s :: %d uncovered UV corners" % (a.out, exc.corners))
        if a.report:
            write_json(a.report, exc.summary, indent=1)
            print("UVMIGRATE report=%s" % a.report)
        return 1
    gate_v = "-" if r["source_gate"] is None else r["source_gate"]["verdict"]
    print("UVMIGRATE %-28s gate=%s action=%s faces=%d rejected=%d" % (
        _os.path.basename(a.low), gate_v, r["gate_action"], len(r["uv"]),
        r["weld"]["rejected_clusters"]))
    if a.report:
        write_json(a.report, summary, indent=1)
        print("UVMIGRATE report=%s" % a.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
