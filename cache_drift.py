"""整链复核 vs A/B 缓存：逐件漂移 + 突发保护（ADR §十八.6）。

用法：
    python3 cache_drift.py --manifest <dir> --chain <gate.json 或 rows.json> \
        --tol-p999 0.10 --tol-spike 0.001 --tol-follow 0.15 --burst 3

判定：
- 单件漂移 → 该件回退 fallback 并标 cache_drift（不回滚其它件）；
- 漂移件数 ≥ burst（默认 3）或 ≥20% 有效行 → 整体判 UNSAFE，切换必须回滚到 --roles 关闭，
  不许出现「切换成功、一半件实际退回 fallback」的静默降级。
"""
import argparse
import json
import sys
from pathlib import Path


def _rows(path):
    """闸门 JSON 的逐件行：g6t.parts / g6.parts（G6t 优先，cache 比的是躯干弯折）。"""
    d = json.loads(Path(path).read_text())
    if isinstance(d, list):
        return d
    for key in ("g6t", "g6"):
        blk = d.get(key) or {}
        if isinstance(blk.get("parts"), list):
            return blk["parts"]
    for k in ("rows", "parts", "items"):
        if isinstance(d.get(k), list):
            return d[k]
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--chain", required=True, nargs="+")
    ap.add_argument("--tol-p999", type=float, default=0.10)
    ap.add_argument("--tol-spike", type=float, default=0.001)
    ap.add_argument("--tol-follow", type=float, default=0.15)
    ap.add_argument("--burst", type=int, default=3)
    a = ap.parse_args()

    man = {}
    for f in Path(a.manifest).glob("breadth_*.json"):
        for r in json.loads(f.read_text()).get("rows", []):
            man[r.get("part")] = r

    drift = []
    for f in a.chain:
        for row in _rows(f):
            part = row.get("part") or row.get("name")
            if part not in man:
                continue
            m = man[part]
            b = m.get("breadth")
            if b not in ("narrow", "broad", "legacy"):
                continue
            cached = (m.get("readings") or {}).get(b) or {}
            reasons = []
            if "p999" in row and cached.get("p999") is not None:
                if abs(row["p999"] - cached["p999"]) > a.tol_p999:
                    reasons.append(f"p99.9 {cached['p999']}→{row['p999']}")
            if "spike_rate" in row and cached.get("spike_rate") is not None:
                if abs(row["spike_rate"] - cached["spike_rate"]) > a.tol_spike:
                    reasons.append(f"spike {cached['spike_rate']}→{row['spike_rate']}")
            if "follow_ratio" in row and cached.get("follow_ratio") is not None:
                if abs(row["follow_ratio"] - cached["follow_ratio"]) > a.tol_follow:
                    reasons.append(f"follow {cached['follow_ratio']}→{row['follow_ratio']}")
            if reasons:
                drift.append({"part": part, "breadth": b, "why": reasons})

    valid = sum(1 for m in man.values() if m.get("breadth") in ("narrow", "broad", "legacy"))
    unsafe = len(drift) >= a.burst or (valid and len(drift) / valid >= 0.20)
    for d in drift:
        print(f"DRIFT {d['part']} [{d['breadth']}] " + "; ".join(d["why"]))
    print(f"CACHE_DRIFT drifted={len(drift)} covered={valid} burst={a.burst} "
          f"verdict={'UNSAFE_ROLLBACK' if unsafe else 'OK'}")
    return 1 if unsafe else 0


if __name__ == "__main__":
    sys.exit(main())
