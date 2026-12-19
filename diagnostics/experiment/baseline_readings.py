#!/usr/bin/env python3
"""同一批次取健康基线 + 待验证资产的 C6 读数（跑表当场落盘，不吃旧数据）。

    python3 baseline_readings.py --out /tmp/baseline_readings.json \
        reports/visual_proof/gray_制服 reports/visual_proof/gray_私服2 \
        reports/visual_proof/group_color_私服 reports/visual_proof/shots_制服 \
        reports/visual_proof/shots_私服2 reports/visual_proof/shots_制服 ...

为什么必须同一批：双写期读数随渲染环境微抖；健康基线若是上一轮读的、待验证资产是这轮读的，
底噪对照就跨了批次。一份文件、一个 generated、同一轮 run_dir。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE))
from view import view_selfcheck as V  # noqa: E402
from rigcheck_util import ensure_utf8_stdio


def row(shots: Path) -> dict:
    rc, rep = V.run_dir(shots)
    c6 = next((c for c in rep.get("checks") or [] if c.get("id") == "C6"), None)
    return {
        "dir": str(shots),
        "rc": rc,
        "status": rep.get("status"),
        "overall": rep.get("overall") or rep.get("verdict"),
        "digest": rep.get("digest"),
        "c6_level": (c6 or {}).get("level"),
        "c6": (c6 or {}).get("values") or {},
        "checks": [{"id": c.get("id"), "level": c.get("level"),
                    "values": c.get("values") or {}} for c in (rep.get("checks") or [])],
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    rows = [row(Path(d)) for d in a.dirs]
    payload = {"generated": datetime.now().astimezone().isoformat(timespec="seconds"),
               "tools": "view_selfcheck", "rows": rows}
    write_json(Path(a.out), payload, indent=1)
    for r in rows:
        print(f"{Path(r['dir']).name:26s} {r['c6_level']:6s} dEmax={r['c6'].get('deltae_max')}")
    print(f"→ {a.out}（{len(rows)} 条，同批 generated {payload['generated']}）")
    return 0


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
