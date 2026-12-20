# -*- coding: utf-8 -*-
"""rig_gate.py — 判据聚合器：读各层 --out 的 json，合成一份带「层:原因」的 report。

    python _rigcheck/rig_gate.py --in a.json b.json c.json --out report.json

只做聚合，不执行判据：每层仍各自 CLI（bpy 依赖各自处理），聚合层是纯函数、可单测。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import json, os, sys
from rigcheck_util import read_json  # noqa: E402
from infrastructure.reports import reportlib

KNOWN_KEYS = {
    "verdict", "foreign", "dead_groups", "grafts", "unallowed_groups", "rig",
    "metarig", "nbones", "nmeta", "fails", "bones", "covered",
    "covered_effective", "no_deform_channels", "used_deform", "covered_deform",
    "uncovered", "channels", "channels_with_def", "violations",
    "missing_objects", "scan_objects", "no_bind", "samples", "mean_mm",
    "p95_mm", "max_mm", "bad", "bad_ratio", "tol_mm", "deg", "bone",
    "affected_bones", "deform_affected", "parts", "xtalk", "errors", "skip",
}

_INFER = (
    ("semantic", ("violations", "scan_objects")),
    ("coverage", ("used_deform", "covered_deform")),
    ("provenance", ("dead_groups", "foreign")),
    ("contract", ("fails", "no_bind", "samples")),
    ("behavior", ("xtalk", "parts")),
)


def check_keys(payload, src):
    """未知键直接 raise：宁可拒绝聚合，也不靠猜测归类（版本字段的轻量替代）。"""
    unknown = set(payload) - KNOWN_KEYS
    if unknown:
        raise ValueError(f"{src}: 出现未登记的键 {sorted(unknown)}；"
                         f"新字段必须先登记到 KNOWN_KEYS，否则聚合会静默误分类")


def infer_layer(payload):
    for layer, keys in _INFER:
        if any(k in payload for k in keys):
            a = payload
            if layer == "provenance" and not isinstance(a.get("foreign"), (list, type(None))):
                continue
            return layer
    return "unknown"


def aggregate(items):
    """items: [(src, payload, layer_override 或 None)]"""
    layers, fails = [], []
    for src, p, ov in items:
        check_keys(p, src)
        layer = ov or infer_layer(p)
        v = str(p.get("verdict", "UNKNOWN"))
        if v == "FAIL" and p.get("fails"):
            c = reportlib.verdict_code({"verdict": p["fails"][0]["verdict"]}, layer)
        else:
            c = reportlib.verdict_code(p, layer) if layer != "unknown" else "unknown:unknown"
        row = {"layer": layer, "code": c, "verdict": v, "src": os.path.basename(src)}
        layers.append(row)
        if v.startswith("FAIL"):
            fails.append(row)
    return {"verdict": "FAIL" if fails else "OK", "layers": layers, "fails": fails}


def main(argv=None):
    argv = argv if argv is not None else sys.argv
    args = argv[argv.index("--") + 1:] if "--" in argv else argv[1:]
    def kv(k, d=None):
        return args[args.index(k) + 1] if k in args else d
    ins = []
    if "--in" in args:
        i = args.index("--in") + 1
        while i < len(args) and not args[i].startswith("--"):
            ins.append(args[i]); i += 1
    tags = {}
    for t in args[args.index("--tag") + 1].split(",") if "--tag" in args else []:
        n, _, l = t.partition(":"); tags[n] = l
    items = []
    for p in ins:
        items.append((p, read_json(p), tags.get(os.path.basename(p))))
    rep = aggregate(items)
    reportlib.emit("RIG_GATE", rep, kv("--out"))
    return 0 if rep["verdict"] == "OK" else 1


if __name__ == "__main__":
    sys.exit(main())
