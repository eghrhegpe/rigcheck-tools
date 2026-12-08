# -*- coding: utf-8 -*-
"""rig_gate.py — 判据聚合器：读各层 --out 的 json，合成一份带「层:原因」的 report。

    python _rigcheck/rig_gate.py --in a.json b.json c.json --out report.json

只做聚合，不执行判据：每层仍各自 CLI（bpy 依赖各自处理），聚合层是纯函数、可单测。
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reportlib

_INFER = (
    ("semantic", ("violations", "scan_objects")),
    ("coverage", ("used_deform", "covered_deform")),
    ("provenance", ("dead_groups", "foreign")),
    ("contract", ("fails", "no_bind", "samples")),
    ("behavior", ("xtalk", "parts")),
)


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
        items.append((p, json.load(open(p, encoding="utf-8")), tags.get(os.path.basename(p))))
    rep = aggregate(items)
    reportlib.emit("RIG_GATE", rep, kv("--out"))
    return 0 if rep["verdict"] == "OK" else 1


if __name__ == "__main__":
    sys.exit(main())
