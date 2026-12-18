# AI生成
"""part_axis.py — 旧 z 轴读数的失效闸

    python3 _rigcheck/part/part_axis.py --scan _rigcheck/reports/part/candidates --out ledger.json

为什么（docs/913/914）：`part_seg` 在 2323b11 之前按 z 算高度，产出的 height_band /
touches_ground / 观察窗区间全部作废。作废不等于删除——文件留档，但**任何新流程不得引用**。
这里给一个可机械判定的状态：只有 `params.axis_audit.status == "VERIFIED"` 的记录才允许被
下游（人工圈选、绑定、版本比较）消费；其余一律 `INVALIDATED_AXIS_ERROR`。

不做的事：不判断资产「应该」是哪个轴（那是 infer_up_axis 的职责），只判断记录**有没有**
经过轴审计。
"""
from __future__ import annotations
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402

import json
import sys
from pathlib import Path

OK = "VERIFIED"
BAD = "INVALIDATED_AXIS_ERROR"


def classify(rec):
    """→ (状态, 原因)。只认 `params.axis_audit.status`，不看文件名、不看日期。"""
    if not isinstance(rec, dict):
        return BAD, "not_a_json_object"
    aud = (rec.get("params") or {}).get("axis_audit")
    if not isinstance(aud, dict):
        return BAD, "no_axis_audit（早于 2323b11 的 z 轴读数）"
    status = aud.get("status")
    if status != OK:
        return BAD, f"axis_audit.status={status!r}"
    up = aud.get("declared_up_axis") or aud.get("inferred_up_axis")
    if up not in ("x", "y", "z"):
        return BAD, f"axis_audit 缺轴名（declared/inferred_up_axis={up!r}）"
    return OK, f"up_axis={up}"


def scan(paths):
    rows = []
    for p in sorted(Path(x) for x in paths):
        try:
            rec = read_json(p)
        except (OSError, json.JSONDecodeError) as exc:
            rows.append({"path": str(p), "status": BAD, "reason": f"unreadable: {exc}"})
            continue
        st, why = classify(rec)
        rows.append({"path": str(p), "status": st, "reason": why})
    return rows


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--scan" not in argv:
        print(__doc__)
        return 0
    root = Path(argv[argv.index("--scan") + 1])
    files = ([root] if root.is_file() else
             [p for p in root.rglob("*.json") if not p.name.endswith("_dryrun.json")])
    rows = scan(files)
    bad = [r for r in rows if r["status"] == BAD]
    for r in rows:
        print(f"[AXIS] {r['status']:22s} {r['path']}  {r['reason']}")
    print(f"[AXIS] 共 {len(rows)} 条，失效 {len(bad)} 条")
    if "--out" in argv:
        out = Path(argv[argv.index("--out") + 1])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"rule": "只有 params.axis_audit.status=='VERIFIED' 的记录可被下游消费",
                                   "entries": rows}, ensure_ascii=False, indent=1) + "\n",
                        encoding="utf-8")
        print(f"[out] {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())