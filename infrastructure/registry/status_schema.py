"""status.json 的字段契约：56 个键 × 68 个消费者，终于有 schema 了（docs/773 P0）。

**为什么要有这个文件**
`_rigcheck/reports/status.json` 是整条流水线的唯一出口：`status_scan` 生产，
68 个文件消费（脚本、前端、测试、文档）。它此前没有任何声明——哪个键必填、哪个
可空、哪个恒空是历史遗留，全靠读代码猜。改名那一轮我给 `outfits[].has_art` 取值，
是先 dump 一眼猜出来的；这种取数方式每猜一次就多一处隐性耦合。

**契约怎么来的**
早期从交付快照提取字段，现以生产端的已交付、未交付和标记素材分支为准。
固定输出的键保持必填；缺台账或读数时保留 null，不用 0 或空串伪造结论。
只在实测后输出的字段（如 `deform_summary`）才可缺键。

**最重要的一条规则**
`strict=True` 时**未知键即违规**。生产端加一个键，必须同步改这里，否则 doctor 红——
否则「schema」只是注释，加字段的人永远不需要知道谁在消费。

这条规则第一天就逮住我自己：我先按 `assets[0]` 数出 54 个键，strict 一跑就报
`anim_summary`（6/12 件）和 `g2_outfit`（1/12 件）未知——**按一个样本数出来的键表
从来就不是全量**。并集 56 个。

**刻意不做的**
不校验业务语义（`has_art=True` 是否真有图、`outfits[].name` 是否唯一），
那些归 `ref_audit` / `layout` / doctor 既有条目。这里只管「形状」。

**已知缺口**
`actions` / `versions` / `candidates` / `evidence` / `known_limits` / `reasons` /
`views` 七种列表在当前产物里元素为 0（12 件全空），元素结构没有观测样本，
故元素 spec 记 None（不约束）。等真出现数据再补——空着是诚实，编一个结构才是负债。
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from proc_io import read_json  # noqa: E402

from rigcheck_util import emit_json, ensure_utf8_stdio, reports_root  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

# ── spec 语法（只有四种形态，够用就不再加） ────────────────────────────────
#   "str" / "str|null"        标量，竖线分隔允许的类型
#   ("list", elem)            列表；elem=None 表示元素结构未观测、不约束
#   ("dict", val)             键任意（如服装名）的字典，值受 val 约束
#   ("obj", {k: spec})        固定键的嵌套对象
# 可选键用 ("opt", spec) 包一层。

def _opt(spec):
    return ("opt", spec)


TOP = {
    "generated": "str",
    "root": "str",
    "invar": "bool",
    "binding_root": "str|null",  # 未配置、也未发现成品区
    "assets": ("list", ("obj", None)),      # 元素 spec 下面单独给（ASSET）
    "other_dirs": ("list", None),
    "md_dangling": ("list", None),
    "red": "int",
    "yellow": "int",
    "partial": "bool",          # 单资产扫描；汇总项不是全树结论
    "pending_adrs": ("list", None),
    "global_adrs": ("list", None),
    # 2026-12-08：缝判据的豁免登记（texture_sources.py 生产）。不可判 ≠ 红，也 ≠ 合格。
    "unjudgeable": ("list", ("obj", {
        "asset": "str", "glb": "str", "source": "str",
        "evidence": "str", "declared": "str|null", "by": "str",
    })),
}

ASSET = {
    "dir": "str",
    "flags": ("list", ("obj", {
        "level": "str", "code": "str", "msg": "str",
    })),
    "actions": ("list", None),
    "out_of_layer": "int",
    "asset_id": "str",
    "status": "str|null",
    "generated": "str|null",
    "known_limits_n": "int|null",
    "tri": "int|null",
    "joints": "int|null",
    "morph": "int|null",
    "refs": "dict|null",             # 4/12 件无 asset.json → null
    "material": "dict|null",       # 本地素材标记；未标记时为 null
    "primary_outfit": "str|null",
    "files": ("dict", "dict"),
    "outfit_files": ("dict", "dict"),
    "outfit_limits_n": ("dict", "int"),
    "outfit_stages": ("dict", "str|null"),  # 服装已登记、但阶段尚未固化
    "gate_verdict": "str",
    "gate_checks": ("dict", "str"),
    "versions": ("list", None),
    "candidates": ("list", None),
    "pending_decisions": ("list", ("obj", {
        "adr": "str", "file": "str", "title": "str",
    })),
    "uv_reports": "int",
    "texture_reports": "int",
    "obj_count": "int",
    "obj_by_outfit": ("list", ("obj", {
        "name": "str|null", "obj_count": "int",
    })),
    "model_dirs": ("list", ("obj", {
        "dir": "str", "objs": ("list", None), "glbs": ("list", None),
    })),
    "upstream_glb": "int",
    "has_work": "bool",
    "views": ("list", None),
    "pointer": "int|null",      # 未绑定资产（蕾娜）没有指针，null 是事实不是缺字段
    "pointer_src": "str|null",
    "next_step": "str|null",
    "dir_path": "str",
    "diary": "str",
    "ledger": "str",
    "stage_gen": "str|null",
    "stage_ledger": "str|null",
    "gate_mm": _opt("float"),        # 只在测过形变的资产上出现（8/12）
    "height_m": _opt("float"),
    "evidence": ("list", None),
    "known_limits": ("list", None),
    "pose_evidence": _opt("dict"),   # 仅登记了三层姿态证据的资产才出现
    "pose_evidences": _opt("dict"),  # 同目录多资产：asset_id → 三层姿态证据（精确匹配，不互相顶替）
    "deform_summary": _opt(("obj", {
        "failed_poses": "int",
        # 2026-12-06 新口径（可选：只有重跑过新探针的件才有）
        "failed_poses_any": ("opt", "int"),
        "verdict_caliber": ("opt", "str"),
        "failed_poses_p99": ("opt", "int|null"),
        "failed_poses_spike": ("opt", "int|null"),
        "over_by_obj": ("opt", "dict|null"),
        "measured_from": "str|null",
        "non_exported_modifiers": ("list", None),
        "over": "int",
        "over_line_poses": "int",
        "over_src": "str",
        "over_worst5": "int",
        "peak_axis": "str",
        "peak_bone": "str",
        "peak_deg": "float",
        "peak_mm": "float",
        "peak_src": "str",
        "poses_run": "int",
        "readout_caveat": "null",
        "worst_bone": "str",
        "worst_mm": "float",
    })),
    # 6/12 件才有：按 clip 名分组的动画读数（walk_cycle / idle / *_retarget …）
    "anim_summary": _opt(("dict", "dict")),
    # 1/12 件才有：S3.5 检查用的服装名（docs/1007）
    "g2_outfit": _opt("str"),
    "reasons": ("list", None),
    "bone_axis": ("list", ("obj", {
        "bone": "str", "outside": "int", "stations": "int", "max_dist_mm": "float",
    })),
    "glb_gate_brief": "dict|null",
    "seam_slip": "dict|null",
    "seam_slip_all": "null",         # 恒空（12/12 null）：历史遗留
    "renders": ("list", ("obj", {
        "stage": "str",
        "role": "str",
        "label": "str",
        "path": "str|null",
        "url": "str|null",
        "available": "bool",
        "note": "str|null",
        "count": _opt("int"),          # 24/84 条才有
        "views": _opt(("list", None)),  # 12/84
        "worst_frame": _opt("int"),     # 6/84
    })),
    "outfits": ("list", ("obj", {
        "name": "str",
        "art": "str|null",
        "url": "str|null",
        "has_art": "bool",
        "delivered": "bool",
        "source": "str",               # "asset.json" / "derived:refs"
    })),
    "generations": ("list", ("obj", {
        "name": "str",
        "dir": "str",
        "outfit": "str|null",
        "obj_count": "int",
    })),
    "status_class": "str",
    "deform": "dict|null",
    "split": "dict|null",
    "verdict": "str",
}

# split 嵌套（拆件闸门，docs/789–790）；没测为 None——不许把「未测」读成「可分件」
SPLIT = {
    "parts": "int", "materials": "int", "max_shell_share": "float",
    "named_parts": "int", "verdict": "str",
}

# deform 嵌套（7 键）；只在 8/12 件出现
DEFORM = {
    "fail_ratio": "float",
    "failed_poses": "int",
    "failed_poses_any": ("opt", "int"),
    "caliber": ("opt", "str"),
    "gate_mm": "float",
    "over_total": "int",
    "peak_mm": "float",
    "poses_run": "int",
    "verdict": "str",
}

_CHECKS = {
    "str": lambda v: isinstance(v, str),
    "int": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "float": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "bool": lambda v: isinstance(v, bool),
    "list": lambda v: isinstance(v, list),
    "dict": lambda v: isinstance(v, dict),
    "null": lambda v: v is None,
}


def _name(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, str):
        return "str"
    if isinstance(v, list):
        return "list"
    if isinstance(v, dict):
        return "dict"
    return type(v).__name__


def _check(spec, val, path, errs, *, asset_spec=None, require_all=True):
    """递归校验一处。errs 收集 "路径: 期望 X，实得 Y" 一类的人类可读串。"""
    if isinstance(spec, tuple) and spec and spec[0] == "opt":
        if val is None and spec[1] == "null":
            return
        return _check(spec[1], val, path, errs, require_all=require_all)
    if isinstance(spec, str):
        allowed = spec.split("|")
        if not any(_CHECKS[t](val) for t in allowed):
            errs.append(f"{path}: 期望 {spec}，实得 {_name(val)}")
        return
    if isinstance(spec, tuple) and len(spec) == 2:
        kind, sub = spec
        if kind == "list":
            if not isinstance(val, list):
                errs.append(f"{path}: 期望 list，实得 {_name(val)}")
                return
            if sub is not None:
                for i, item in enumerate(val):
                    _check(sub, item, f"{path}[{i}]", errs, require_all=require_all)
            return
        if kind == "dict":
            if not isinstance(val, dict):
                errs.append(f"{path}: 期望 dict，实得 {_name(val)}")
                return
            for k, v in val.items():
                _check(sub, v, f"{path}.{k}", errs, require_all=require_all)
            return
        if kind == "obj":
            if not isinstance(val, dict):
                errs.append(f"{path}: 期望 obj(dict)，实得 {_name(val)}")
                return
            fields = sub if sub is not None else {}
            if asset_spec is not None and not fields:
                fields = asset_spec
            for k, sp in fields.items():
                optional = isinstance(sp, tuple) and sp and sp[0] == "opt"
                if k not in val:
                    if not optional and require_all:
                        errs.append(f"{path}: 缺必填键 {k}")
                    continue
                _check(sp, val[k], f"{path}.{k}", errs, require_all=require_all)
            for k in val:
                if k not in fields:
                    errs.append(f"{path}: 未知键 {k}（生产端加了字段就必须同步 status_schema.py）")
            return
    errs.append(f"{path}: schema 本身写错（{spec!r}）")


def validate(doc, *, strict: bool = True, require_all: bool = True) -> list:
    """校验一份 status.json 结构。返回违规串列表（空=通过）。

    strict=False：只查类型，不查未知键。
    require_all=False：不查「缺必填键」——给 CI 用。CI clone 的是账仓快照，
    快照可能早于当前生产端（多了新字段、少了旧字段都正常），而本机推不动账仓；
    「缺键」因此只在本机 doctor / `run.py status` 后重算的那份上才判。
    未知键与类型错**不豁免**：那才是 schema 要防的漂移方向。
    """
    errs: list = []
    if not isinstance(doc, dict):
        return [f"顶层: 期望 dict，实得 {_name(doc)}"]
    for k, spec in TOP.items():
        optional = isinstance(spec, tuple) and spec and spec[0] == "opt"
        if k not in doc:
            if not optional and require_all:
                errs.append(f"顶层: 缺必填键 {k}")
            continue
        if k == "assets":
            val = doc[k]
            if not isinstance(val, list):
                errs.append(f"assets: 期望 list，实得 {_name(val)}")
                continue
            for i, a in enumerate(val):
                _check(("obj", ASSET), a, f"assets[{i}]", errs, require_all=require_all)
                # deform 单独深一层（"dict|null" 太松，等于没查）
                d = a.get("deform") if isinstance(a, dict) else None
                if isinstance(d, dict):
                    _check(("obj", DEFORM), d, f"assets[{i}].deform", errs,
                           require_all=require_all)
            continue
        _check(spec, doc[k], k, errs, require_all=require_all)
    if strict:
        for k in doc:
            if k not in TOP:
                errs.append(f"顶层: 未知键 {k}（生产端加了字段就必须同步 status_schema.py）")
    else:
        errs = [e for e in errs if "未知键" not in e]
    return errs


def main(argv=None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="校验 status.json 的字段契约（docs/773 P0）")
    ap.add_argument("path", nargs="?", default=str(reports_root() / "status.json"),
                    help="默认 _rigcheck/reports/status.json")
    ap.add_argument("--json", default=None, help="结果 JSON 落盘路径（给了就写；stdout 照旧）")
    ap.add_argument("--no-strict", action="store_true", help="只查类型，不查未知键")
    a = ap.parse_args(argv)

    if not os.path.exists(a.path):
        print(f"× 找不到 {a.path}（账仓没 clone？或还没跑过 run.py status）", file=sys.stderr)
        return 2
    doc = read_json(a.path)
    errs = validate(doc, strict=not a.no_strict)
    out = {"path": a.path, "schema": "status_schema", "strict": not a.no_strict,
           "assets": len(doc.get("assets") or []), "violations": errs,
           "verdict": "PASS" if not errs else "FAIL"}
    if errs:
        print(f"× status schema 违规 {len(errs)} 处：")
        for e in errs[:40]:
            print("   " + e)
        if len(errs) > 40:
            print(f"   … 还有 {len(errs) - 40} 处")
    else:
        print(f"✅ status schema 通过：{out['assets']} 件资产 × {len(ASSET)} 个键")
    emit_json(out, a.json)
    return 0 if not errs else 1


if __name__ == "__main__":
    from rigcheck_util import exit_cli
    raise SystemExit(exit_cli(lambda: emit_rc(main())))
