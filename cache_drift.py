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
    ap.add_argument("--manifest", default="")
    ap.add_argument("--baseline", nargs="+", default=[],
                    help="同口径漂移：基线闸门 JSON（与 --chain 同一把尺，只比 p99.9/尖刺）")
    ap.add_argument("--chain", required=True, nargs="+")
    ap.add_argument("--tol-p999", type=float, default=0.10)
    ap.add_argument("--tol-spike", type=float, default=0.001)
    ap.add_argument("--tol-follow", type=float, default=0.15)
    ap.add_argument("--burst", type=int, default=3)
    a = ap.parse_args()

    def asset_of_breadth(fname):
        stem = Path(fname).stem                      # breadth_card1
        return stem.replace("breadth_", "", 1)

    def asset_of_gate(fname):
        stem = Path(fname).stem                      # gate_r6_card1
        return stem.rsplit("_", 1)[-1]

    if a.baseline:
        # A/B 缓存与整链闸门是两把尺（自建 LBS vs Blender 求值网格），不能互相比。
        # 漂移必须同尺比：这一支只比「闸门→闸门」。
        base = {}
        for f in a.baseline:
            asset = asset_of_gate(f)
            for row in _rows(f):
                base[(asset, row.get("part") or row.get("name"))] = row
        drift, incomparable, n = [], [], 0
        for f in a.chain:
            asset = asset_of_gate(f)
            for row in _rows(f):
                key = (asset, row.get("part") or row.get("name"))
                b = base.get(key)
                if not b:
                    incomparable.append(("", key[1], "基线缺行"))
                    continue
                nxt, prv = row.get("p999"), b.get("p999")
                if nxt is None or prv is None:
                    incomparable.append(("", key[1], "缺 p99.9"))
                    continue
                n += 1
                if abs(nxt - prv) > a.tol_p999:
                    drift.append((asset, key[1], f"p99.9 {prv}→{nxt}"))
        for d_, p_, why in drift:
            print(f"DRIFT {p_} [{d_}] {why}")
        for _, p_, why in incomparable:
            print(f"INCOMPARABLE {p_} {why}")
        ratio = (len(drift) / n) if n else 0.0
        ver = "UNSAFE_ROLLBACK" if (len(drift) >= a.burst or ratio >= 0.20) else "OK"
        if n < 3:
            ver = "OK｜comparable样本不足(%d<3)→降级逐件回退" % n
        print(f"CACHE_DRIFT(same-meter) drifted={len(drift)} comparable={n} "
              f"incomparable={len(incomparable)} burst={a.burst} verdict={ver}")
        return 0

    man = {}
    for f in Path(a.manifest).glob("breadth_*.json"):
        for r in json.loads(f.read_text()).get("rows", []):
            man[(asset_of_breadth(f.name), r.get("part"))] = r

    drift, incomparable = [], []
    for f in a.chain:
        asset = asset_of_gate(f)
        for row in _rows(f):
            part = row.get("part") or row.get("name")
            if (asset, part) not in man:
                continue
            m = man[(asset, part)]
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
            cmp_ok = True
            mp = cached.get("probe_bones")
            cp = row.get("probes")
            if mp and cp and set(mp) != set(cp):
                # 标注不可比，而不是跳过：跳过会让报告从 11 条变 0 条，问题被藏起来；
                # 标注后每行都保留「口径不同、未参与比对」，探针集对齐后可重新纳入。
                incomparable.append({"part": part, "breadth": b,
                                     "manifest_probes": sorted(mp),
                                     "chain_probes": sorted(cp)})
                cmp_ok = False
            if reasons and cmp_ok:
                drift.append({"part": part, "breadth": b, "why": reasons})

    valid = sum(1 for m in man.values() if m.get("breadth") in ("narrow", "broad", "legacy"))
    comparable = max(0, valid - len(incomparable))
    for d in drift:
        print(f"DRIFT {d['part']} [{d['breadth']}] " + "; ".join(d["why"]))
    for d in incomparable:
        print(f"INCOMPARABLE {d['part']} [{d['breadth']}] "
              f"manifest={len(d['manifest_probes'])}根 chain={len(d['chain_probes'])}根")
    # 突发保护只在 comparable 行上生效；可比样本 <3 时降级为逐件回退（统计无意义）
    if comparable < 3:
        unsafe = False
        note = f"comparable样本不足({comparable}<3)→降级逐件回退"
    else:
        unsafe = len(drift) >= a.burst or (len(drift) / max(comparable, 1) >= 0.20)
        note = ""
    print(f"CACHE_DRIFT drifted={len(drift)} covered={valid} comparable={comparable} "
          f"incomparable={len(incomparable)} burst={a.burst} "
          f"verdict={'UNSAFE_ROLLBACK' if unsafe else 'OK'}{'｜'+note if note else ''}")
    return 1 if unsafe else 0


if __name__ == "__main__":
    sys.exit(main())
