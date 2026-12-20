# AI生成
"""part_presence.py — 资产级 layer 存在性（present / absent / unknown）

    python3 _rigcheck/tools/part/part_presence.py --write reports/part/presence

为什么（docs/914 用户 12-14 裁决）：词典允许某个 layer 不存在，和某个 layer **尚未识别**，
是两种不同状态。「暂时没有候选」不能判 absent；absent 必须有审核证据（视图 + 尺寸读数）。
反过来，`unknown` 也不是垃圾桶：它表示「证据不足」，允许长期停留。

三条硬规矩：
  1. 只写在资产级（`layer_presence`），绝不落到单个 region 的 `layer` 字段；
  2. `absent` 必须带非空 `evidence`，否则整条记录拒写；
  3. 值只允许 present / absent / unknown，未知词直接报错（不静默转 unknown）。
"""
from __future__ import annotations
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[2]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from proc_io import write_json  # noqa: E402

import json
import sys
from pathlib import Path

VALUES = ("present", "absent", "unknown")
LAYERS = ("body", "hair", "garment", "footwear", "accessory")


def validate(rec):
    """→ 错误列表（空=通过）。"""
    errs = []
    if not rec.get("asset"):
        errs.append("缺 asset")
    lp = rec.get("layer_presence")
    if not isinstance(lp, dict):
        return errs + ["缺 layer_presence"]
    for k, v in lp.items():
        if k not in LAYERS:
            errs.append(f"未知 layer {k!r}（只允许 {LAYERS}）")
            continue
        if v not in VALUES:
            errs.append(f"{k}: 值 {v!r} 不在 {VALUES}")
    ev = rec.get("evidence") or {}
    for k, v in lp.items():
        if v == "absent" and not ev.get(k):
            errs.append(f"{k}=absent 但没有 evidence（absent 必须可审）")
    return errs


def blank(asset):
    return {"asset": asset, "layer_presence": {k: "unknown" for k in LAYERS},
            "evidence": {k: [] for k in LAYERS},
            "note": "absent 需审核证据；unknown 表示证据不足，不是没识别出来"}


RECORDS = {
    "蕾娜": {"footwear": "present", "accessory": "unknown"},
    "芳乃": {"footwear": "present", "accessory": "unknown"},
    "百可花": {"footwear": "present", "accessory": "unknown"},
    "丛雨": {"footwear": "absent", "accessory": "unknown"},
    "战舰": {"footwear": "unknown", "accessory": "unknown"},
}
EVIDENCE = {
    ("蕾娜", "footwear"): ["鞋底纵带 15.5/15.0mm、足印 68.6×140.2mm（cand_0004/0005）",
                          "闭合鞋面外观（脚部六视图 贴图态）"],
    ("芳乃", "footwear"): ["鞋身/76.7mm 粗跟/踝带三块镜像成对（663/642、268/267、65/79 面）"],
    ("百可花", "footwear"): ["短靴整块 + 靴口周长突变 175→180mm（+856mm）",
                            "靴口花瓣装饰碎片（尚未独立成区）"],
    ("丛雨", "footwear"): ["完整脚部视图 0–140mm 段无鞋体/鞋带轮廓（裸足脚趾分瓣可见）",
                          "接地块两脚不等 134.8×51.3 / 88.9×49.8，符合裸足脚型",
                          "脚长/身高 0.135，处于正常裸足比例"],
    ("战舰", "footwear"): [],
}
NOTE = {
    "战舰": "细高跟与飘带碎片混杂，暂留 unknown：不因折角碎片强行生成鞋履语义",
    "丛雨": "absent 是「词典允许不存在」，不是「没识别出来」",
}


def build(name):
    rec = blank(name)
    rec["layer_presence"].update({"body": "present", "hair": "present", "garment": "present"})
    rec["layer_presence"].update(RECORDS[name])
    for k in LAYERS:
        ev = EVIDENCE.get((name, k))
        if ev:
            rec["evidence"][k] = ev
    if name in NOTE:
        rec["note"] = NOTE[name]
    rec["review"] = {"reviewer": None, "at": None, "views": [], "source_sha256": None,
                     "status": "draft"}
    return rec


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--write" not in argv:
        print(__doc__)
        return 0
    out = Path(argv[argv.index("--write") + 1])
    out.mkdir(parents=True, exist_ok=True)
    bad = 0
    for name in RECORDS:
        rec = build(name)
        errs = validate(rec)
        if errs:
            bad += len(errs)
            print(f"[PRESENCE] {name} 拒写：{errs}")
            continue
        write_json(out / f"{name}_2026-12-14.json", rec, indent=1, newline=True)
        print(f"[PRESENCE] {name} " + " ".join(f"{k}={v}" for k, v in rec["layer_presence"].items()))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())