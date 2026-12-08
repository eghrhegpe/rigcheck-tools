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
    ap.add_argument("--crosscheck", action="store_true",
                    help="跨尺交叉验证：只比排序方向与探针集，不认绝对值")
    ap.add_argument("--chain-breadth", default="narrow",
                    help="整链实际用的档（默认 narrow；交叉验证只比这一档的同料读数）")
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

    if a.crosscheck:
        # 双尺交叉验证：绝对值不可比（尺差是变数，见 ADR §二十.6），
        # 只核两件事 —— ① 探针集是否同一套 ② 方向/量级是否一致（差 >0.15 或比 <0.9 标低置信）
        man = {}
        for f in Path(a.manifest).glob("breadth_*.json"):
            for r in json.loads(f.read_text()).get("rows", []):
                man[(asset_of_breadth(f.name), r.get("part"))] = r
        agree, low, incomp = [], [], []
        for f in a.chain:
            asset = asset_of_gate(f)
            for row in _rows(f):
                nm = row.get("part") or row.get("name")
                m = man.get((asset, nm))
                if not m:
                    continue
                b = a.chain_breadth
                c = (m.get("readings") or {}).get(b) or {}
                if c.get("p999") is None or row.get("p999") is None:
                    continue
                pa, pg = c.get("probe_bones"), row.get("probe_bones")
                if pa and pg and sorted(pa) != sorted(pg):
                    incomp.append((asset, nm, f"探针 {len(pa)} vs {len(pg)}"))
                    continue
                prv, nxt = c["p999"], row["p999"]
                d = nxt - prv
                if abs(d) <= 0.15 and 0.90 <= (nxt / prv if prv else 0) <= 1.10:
                    agree.append((asset, nm, b, prv, nxt, d))
                else:
                    low.append((asset, nm, b, prv, nxt, d, m.get("breadth")))
        for x in agree:
            print(f"AGREE  {x[1]:16} [{x[2]}] A/B {x[3]:.3f} / 链 {x[4]:.3f} （Δ{x[5]:+.3f}）")
        for x in low:
            print(f"LOW_CONF {x[1]:14} [{x[2]}] A/B {x[3]:.3f} / 链 {x[4]:.3f} "
                  f"（Δ{x[5]:+.3f}，A/B赢档={x[6]}）")
        for x in incomp:
            print(f"INCOMPARABLE {x[1]:12} {x[2]}")
        print(f"CROSSCHECK agree={len(agree)} low_conf={len(low)} incomparable={len(incomp)}")
        return 0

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
