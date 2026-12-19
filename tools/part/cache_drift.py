"""整链复核 vs A/B 缓存：逐件漂移 + 突发保护（ADR §十八.6）。

用法（必须显式选一种模式，否则返回 2）：
    同尺漂移（这是唯一的漂移判据）：
        python3 cache_drift.py --manifest <dir> --baseline <旧闸门.json...> \
            --chain <新闸门.json...> --known-fail asset:part,... --burst 3
    跨尺方向验证（只验排序/档位，不出漂移判词）：
        python3 cache_drift.py --manifest <dir> --crosscheck --chain <闸门.json...>
    兼容旧报告：--manifest-legacy（不得作为切换依据）

判定：
- 单件漂移 → 该件回退 fallback 并标 cache_drift（不回滚其它件）；
- 漂移件数 ≥ burst（默认 3）或 ≥20% 有效行 → 整体判 UNSAFE，切换必须回滚到 --roles 关闭，
  不许出现「切换成功、一半件实际退回 fallback」的静默降级。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import read_json  # noqa: E402
import argparse
import json
import sys
from pathlib import Path


def _rows(path):
    """闸门 JSON 的逐件行：g6t.parts / g6.parts（G6t 优先，cache 比的是躯干弯折）。"""
    d = read_json(Path(path))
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
    ap.add_argument("--manifest-legacy", action="store_true",
                    help="兼容旧报告：拿 A/B 缓存当基线（不得作为切换依据）")
    ap.add_argument("--crosscheck", action="store_true",
                    help="跨尺交叉验证：只比排序方向与探针集，不认绝对值")
    ap.add_argument("--chain-breadth", default="narrow",
                    help="整链实际用的档（默认 narrow；交叉验证只比这一档的同料读数）")
    ap.add_argument("--baseline", nargs="+", default=[],
                    help="同口径漂移：基线闸门 JSON（与 --chain 同一把尺，只比 p99.9/尖刺）")
    ap.add_argument("--chain", nargs="+", default=[])
    ap.add_argument("--known-fail", default="",
                    help="已知既有失败（asset:part 逗号分隔）：仍进报告但不参与漂移判定")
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
        # 双尺交叉验证：绝对不可比（尺差是变数，ADR §二十.6），只核三件事：
        # ① 探针集是否同一套 ② 清单声明的档 vs 链实际档 ③ 同料读数方向/量级
        man = {}
        for f in Path(a.manifest).glob("breadth_*.json"):
            for r in read_json(f).get("rows", []):
                man[(asset_of_breadth(f.name), r.get("part"))] = r
        agree, agree_fb, low, low_fb, incomp = [], [], [], [], []
        fb_modes = ("narrow", "pending", "role")   # 链上 fallback 的三种写法
        for f in a.chain:
            asset = asset_of_gate(f)
            for row in _rows(f):
                nm = row.get("part") or row.get("name")
                m = man.get((asset, nm))
                if not m:
                    continue
                declared = m.get("breadth")
                chain_b = row.get("breadth") or a.chain_breadth
                fb = declared in (None, "pending") and chain_b in fb_modes
                if declared in (None, "pending") and chain_b not in fb_modes:
                    # pending 件链上却走了实名档：说明链构建时的清单与现在不一致（旧链）或 fallback 异常
                    low.append((asset, nm, declared or "pending", chain_b, None, None))
                    continue
                if fb:
                    eff = "narrow"                     # pending 件在链上就是窄基底
                elif declared in ("narrow", "broad", "legacy") and not m.get("suspect_rigid"):
                    eff = declared
                    if chain_b != declared:
                        low.append((asset, nm, declared, chain_b, None, None))
                        continue
                else:
                    continue
                c = (m.get("readings") or {}).get(eff) or {}
                if c.get("p999") is None or row.get("p999") is None:
                    continue
                pa, pg = c.get("probe_bones"), row.get("probe_bones")
                if pa and pg and sorted(pa) != sorted(pg):
                    incomp.append((asset, nm, f"探针 {len(pa)} vs {len(pg)}"))
                    continue
                prv, nxt = c["p999"], row["p999"]
                d = nxt - prv
                ok = abs(d) <= 0.15 and 0.90 <= (nxt / prv if prv else 0) <= 1.10
                rec = (asset, nm, eff, prv, nxt, d)
                (agree_fb if fb else agree).append(rec) if ok else (low_fb if fb else low).append(rec)
        for x in agree:
            print(f"AGREE         {x[1]:16} [{x[2]}] A/B {x[3]:.3f} / 链 {x[4]:.3f} （Δ{x[5]:+.3f}）")
        for x in agree_fb:
            print(f"AGREE_FALLBACK{x[1]:15} A/B {x[3]:.3f} / 链 {x[4]:.3f} （Δ{x[5]:+.3f}）")
        for x in low:
            if x[4] is None:
                print(f"LOW_CONF      {x[1]:15} 档不同：清单={x[2]} / 链={x[3]}")
            else:
                print(f"LOW_CONF      {x[1]:15} [{x[2]}] A/B {x[3]:.3f} / 链 {x[4]:.3f} （Δ{x[5]:+.3f}）")
        for x in low_fb:
            print(f"LOW_CONF_FB   {x[1]:16} A/B {x[3]:.3f} / 链 {x[4]:.3f} （Δ{x[5]:+.3f}）")
        for x in incomp:
            print(f"INCOMPARABLE  {x[1]:12} {x[2]}")
        print(f"CROSSCHECK agree={len(agree)} agree_fallback={len(agree_fb)} "
              f"low_conf={len(low)} low_conf_fallback={len(low_fb)} incomparable={len(incomp)} "
              f"（pending 件走 AGREE_FALLBACK；臂骨件 LOW_CONF_FB 属预期，见 ADR §二十.6）")
        return 0

    if a.baseline:
        # A/B 缓存与整链闸门是两把尺（自建 LBS vs Blender 求值网格），不能互相比。
        # 漂移必须同尺比：这一支只比「闸门→闸门」。
        base = {}
        for f in a.baseline:
            asset = asset_of_gate(f)
            for row in _rows(f):
                base[(asset, row.get("part") or row.get("name"))] = row
        kf = {t.strip() for t in str(a.known_fail).split(",") if t.strip()}
        drift, incomparable, known, n = [], [], [], 0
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
                if f"{asset}:{key[1]}" in kf:
                    known.append((asset, key[1], f"p99.9 {prv}→{nxt}"))
                    continue
                n += 1
                if abs(nxt - prv) > a.tol_p999:
                    drift.append((asset, key[1], f"p99.9 {prv}→{nxt}"))
        for d_, p_, why in known:
            print(f"KNOWN_FAIL {p_} [{d_}] {why}（不计入漂移判定）")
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

    if not a.manifest_legacy:
        print("× cache_drift 必须显式指定比较模式：--baseline（同尺）或 --crosscheck（跨尺方向）\n"
              "  同尺才是漂移告警；跨尺只能验方向。旧行为请显式加 --manifest-legacy。", file=sys.stderr)
        return 2

    man = {}
    for f in Path(a.manifest).glob("breadth_*.json"):
        for r in read_json(f).get("rows", []):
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
