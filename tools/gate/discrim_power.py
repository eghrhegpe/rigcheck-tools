"""tools/gate/discrim_power.py — 判据判别力体检：数「这条判据在真读数里到底分不分得开」

为什么存在：docs/738 只给了「形变闸门 8/8 全红、零区分力」一个断言，没有可复算的度量，
也没覆盖别的判据族。本件把 `reports/` 里已落盘的判据结果当样本，对每条判据算三件事：

  1) 命中率   —— 0% 或 100%（样本 ≥ min-n）判「零区分」：永远同一句话，等于没判。
  2) 密度     —— 每份对照平均命中几项。> 1/3 判「饱和」：永远有话说，不能当门禁，
                 只能当给人看的读数表。
  3) 结构死   —— `direction == 0` 却带 `worse` 字段：`worse` 恒 False 是构造出来的，
                 但消费端（viewer_serve 的 worse_keys）会把「没判」读成「判过且通过」。

只读 `reports/**/*.json`：不开 Blender、不读资产字节、不重算任何读数——它审的是
「已经落盘的判断能不能分辨两件东西」，不是「读数本身对不对」。

    python _rigcheck/run.py raw discrim_power -- --write
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(HERE))
from rigcheck_util import ensure_utf8_stdio, REPO_ROOT  # noqa: E402  （✓/✗ 撞 GBK 控制台，docs/143）
ROOT = REPO_ROOT
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源

REPORTS = reports_root()

ensure_utf8_stdio()

MIN_N = 4          # 少于这么多样本，命中率没有意义，判「样本不足」而不是「零区分」
SATURATE = 1 / 3   # 密度超过这个就认为这张表「永远有话说」

# 读数里带判据的族（目录名 → 人读叫法）。扩张只加表项，不改算法。
FAMILY = {
    "_diff_": "A/B 对照(obj_diff)",
    "split": "拆分闸(split_gate)",
    "part": "多部件(multipart)",
}


def _family(path: Path) -> str:
    name = path.name
    if "_diff_" in name:
        return FAMILY["_diff_"]
    try:
        rel = path.relative_to(REPORTS).as_posix()
    except ValueError:          # 测试用临时树不在 reports/ 下：按裸文件名归类
        rel = path.relative_to(path.parent).as_posix()
    if rel.startswith("split/"):
        return FAMILY["split"]
    if rel.startswith("part/"):
        return FAMILY["part"]
    return "其他"


def scan(root: Path) -> list[dict]:
    """把每份落盘读数压成一条样本：族 / 件标识 / 触发的判据集合。"""
    samples = []
    for p in sorted(root.rglob("*.json")):
        try:
            d = read_json(p)
        except (OSError, ValueError):
            continue          # 坏报纸不是判据问题，跳过不掩盖
        if not isinstance(d, dict):
            continue
        fam = _family(p)

        # ① A/B 对照：每个 metric 一条判据，命中 = worse。
        #    必须带 delta/src_sha_a 才算「真跑过」——`_selection.json` 的 metrics 只是
        #    判据声明（只有 key/label/lower_better，没有读数），当成样本会把「声明」
        #    数成「判过且全绿」，正是本件要抓的那种假信号。
        metrics = d.get("metrics")
        real_pair = ("src_sha_a" in d) or any(
            isinstance(m, dict) and "delta" in m for m in (metrics or []))
        if isinstance(metrics, list) and metrics and real_pair:
            fired, neutral = set(), set()
            for m in metrics:
                if not isinstance(m, dict) or "key" not in m:
                    continue
                if m.get("direction") == 0:
                    neutral.add(m["key"])       # 结构死：worse 不可能为真
                elif m.get("worse"):
                    fired.add(m["key"])
            ident = f"{d.get('src_sha_a', '?')}→{d.get('src_sha_b', '?')}"
            samples.append({"fam": fam, "id": ident, "file": p.name,
                            "fired": fired, "neutral": neutral,
                            "keys": {m["key"] for m in metrics if "key" in m},
                            # 对照类型判定要用的原料：同源 sha 才算「同一件东西前后比」
                            "pair": {"a": d.get("a"), "b": d.get("b"),
                                     "sha_a": d.get("src_sha_a"), "sha_b": d.get("src_sha_b"),
                                     "rev": d.get("tool_rev")}})
            continue

        # ② 带 codes 的闸门：命中 = 该码出现
        codes = d.get("codes")
        if isinstance(codes, list) and any(isinstance(c, dict) and c.get("code") for c in codes):
            src = d.get("source") or fam
            fired = {c["code"] for c in codes if isinstance(c, dict) and c.get("code")}
            samples.append({"fam": src, "id": d.get("file") or p.stem,
                            "fired": fired, "neutral": set(), "keys": None})
            continue

        # ③ 多部件 L0：issues[].code
        l0 = d.get("l0")
        if isinstance(l0, dict) and isinstance(l0.get("issues"), list):
            fired = {i["code"] for i in l0["issues"] if isinstance(i, dict) and i.get("code")}
            samples.append({"fam": "multipart L0", "id": d.get("file") or p.stem,
                            "fired": fired, "neutral": set(), "keys": None})
            continue

        # ④ 选版读数：`metrics` 只是声明，真值在 `variants[].metrics`。
        #    「区分」的判法是批内离散度——1 种取值 = 这条判据对着整批变体只说了同一句话。
        vs = d.get("variants")
        if isinstance(vs, list) and len(vs) >= 2:
            keys = [m["key"] for m in (d.get("metrics") or [])
                    if isinstance(m, dict) and "key" in m]
            spread, blank = {}, {}
            for k in keys:
                vals = [(v.get("metrics") or {}).get(k) for v in vs if isinstance(v, dict)]
                spread[k] = len(set(vals))
                blank[k] = all(x is None for x in vals)
            samples.append({"fam": "选版(_selection)", "id": d.get("asset") or p.parent.name,
                            "fired": set(), "neutral": set(), "keys": None,
                            "spread": spread, "blank": blank, "n_var": len(vs)})
    return samples


def corpus_mix(samples: list[dict]) -> dict:
    """这批 A/B 对照到底在比什么：同源自比 / 同源跨版本回归 / 变体间。

    为什么单列：`metrics[].worse` 的方向语义（+1 变大改善 / -1 变大恶化）只对「同一件
    东西前后比」成立。两个不同变体之间，B 比 A 大是生成差异，不是退化——把它们当恶化
    数出来的「平均 3.87 项」，结论是假的（2026-12-06 实测 151/151 全是变体间）。
    """
    pairs = [s["pair"] for s in samples if s.get("pair")]
    revs: dict = defaultdict(set)
    for p in pairs:
        if p["sha_a"] and p["sha_b"]:
            revs[(p["sha_a"], p["sha_b"])].add(p["rev"])
    self_n = cross = variant = 0
    for p in pairs:
        if p["sha_a"] and p["sha_a"] == p["sha_b"]:
            if len(revs[(p["sha_a"], p["sha_b"])]) > 1:
                cross += 1
            else:
                self_n += 1
        else:
            variant += 1
    return {"n": len(pairs), "variant": variant, "self": self_n, "cross_rev": cross}


def audit(samples: list[dict], min_n: int = MIN_N) -> dict:
    """按 (族, 判据) 汇总命中率，并给出判别力分类。"""
    n_by_fam = Counter(s["fam"] for s in samples)

    # A/B：每族的判据全集来自「keys」并集，命中来自 fired
    fam_keys = defaultdict(set)
    for s in samples:
        if s["keys"]:
            fam_keys[s["fam"]].update(s["keys"])

    hits = Counter()
    for s in samples:
        for k in s["fired"]:
            hits[(s["fam"], k)] += 1

    rows = []
    for fam, keys in fam_keys.items():
        for k in sorted(keys):
            rows.append(_row(fam, k, hits[(fam, k)], n_by_fam[fam], min_n))
    # codes 族：判据是出现过的码；样本数是该族报告数
    for (fam, k), h in sorted(hits.items()):
        if fam in fam_keys:
            continue
        rows.append(_row(fam, k, h, n_by_fam[fam], min_n))

    # 密度：一份对照平均命中几项（只对 A/B 有意义）
    dens = {}
    for fam, keys in fam_keys.items():
        tot = sum(len(s["fired"] & keys) for s in samples if s["fam"] == fam)
        dens[fam] = {"n": n_by_fam[fam], "keys": len(keys),
                     "mean_fired": round(tot / max(n_by_fam[fam], 1), 2),
                     "green": sum(1 for s in samples
                                  if s["fam"] == fam and not (s["fired"] & keys))}

    neutral = Counter()
    for s in samples:
        for k in s["neutral"]:
            neutral[(s["fam"], k)] += 1

    # 选版层：批内离散度 = 1 的判据对「这批变体里选哪件」零贡献
    sel = []
    for s in samples:
        if "spread" not in s:
            continue
        for k, distinct in s["spread"].items():
            sel.append({"asset": s["id"], "n_var": s["n_var"], "key": k,
                        "distinct": distinct, "blank": s["blank"].get(k, False)})

    return {"rows": rows, "density": dens,
            "neutral": [{"fam": f, "key": k, "n": n} for (f, k), n in neutral.items()],
            "selection": sel,
            "corpus": corpus_mix(samples)}


def _row(fam: str, key: str, fire: int, n: int, min_n: int) -> dict:
    rate = fire / n if n else 0.0
    if n < min_n:
        verdict = "样本不足"
    elif fire == 0:
        verdict = "零区分·恒通过"
    elif fire == n:
        verdict = "零区分·恒红"
    elif rate > SATURATE:
        verdict = "饱和"
    else:
        verdict = "有区分"
    return {"fam": fam, "key": key, "n": n, "fire": fire,
            "rate": round(rate, 3), "verdict": verdict}


def render(res: dict) -> str:
    out = ["== 判据判别力 ==", "",
           f"  {'族':22}{'判据':20}{'样本':>5}{'命中':>5}{'命中率':>7}  判别力"]
    for r in sorted(res["rows"], key=lambda r: (r["fam"], -r["rate"])):
        mark = {"零区分·恒通过": "✗", "零区分·恒红": "✗", "饱和": "!", "样本不足": "-"}.get(r["verdict"], "✓")
        out.append(f"  {mark} {r['fam']:20}{r['key']:20}{r['n']:5}{r['fire']:5}"
                   f"{r['rate']:7.1%}  {r['verdict']}")
    out.append("")
    for fam, d in res["density"].items():
        out.append(f"  密度 {fam}：{d['n']} 份对照，每份平均命中 {d['mean_fired']}/{d['keys']} 项，"
                   f"全绿 {d['green']} 份（{d['green'] / max(d['n'], 1):.1%}）")
    cp = res.get("corpus") or {}
    if cp.get("n"):
        out.append("")
        out.append(f"  对照类型：变体间 {cp['variant']} / 同源自比 {cp['self']} / "
                   f"同源跨版本回归 {cp['cross_rev']}（共 {cp['n']} 份）")
        if cp["cross_rev"] == 0 and cp["variant"]:
            out.append("  × 没有一份真回归对照（同源 sha 跨 tool_rev）——"
                       "worse 列在这批数据上只能当「差异」看，不能当「退化」数")
    if res["neutral"]:
        out.append("")
        for x in res["neutral"]:
            out.append(f"  结构死 {x['fam']} / {x['key']}：{x['n']} 份带 worse 字段但 direction=0，恒 False")
    bad = [r for r in res["rows"] if r["verdict"].startswith("零区分")]
    out.append("")
    out.append(f"  零区分判据 {len(bad)} 条 / 判据总数 {len(res['rows'])} 条")

    # 选版层单独结账：它不是「命中率」，是「批内离散度」
    sel = res.get("selection") or []
    if sel:
        flat = [r for r in sel if r["distinct"] == 1 and not r["blank"]]
        blanks = [r for r in sel if r["blank"]]
        n_asset = len({r["asset"] for r in sel})
        out.append("")
        out.append(f"  选版层：{n_asset} 个批次 / {len(sel)} 条判据，"
                   f"批内恒定 {len(flat)} 条，全 None {len(blanks)} 条")
        for r in flat[:6]:
            out.append(f"    ✗ {r['asset']} / {r['key']}：{r['n_var']} 个变体只有 1 种取值")
        for r in blanks[:6]:
            out.append(f"    ✗ {r['asset']} / {r['key']}：整批读数全 None（没有数据可排）")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="判据判别力体检（只读 reports/）")
    ap.add_argument("--root", default=str(REPORTS), help="读数根（默认 _rigcheck/reports）")
    ap.add_argument("--min-n", type=int, default=MIN_N, help="样本下限，低于判「样本不足」")
    ap.add_argument("--write", action="store_true", help="写 checks/discrim.json")
    a = ap.parse_args(argv)

    root = Path(a.root)
    if not root.is_dir():
        print(f"× 读数根不存在：{root}")
        return 2
    samples = scan(root)
    if not samples:
        print("× 没扫到任何带判据的读数")
        return 2
    res = audit(samples, a.min_n)
    print(render(res))
    if a.write:
        out = root / "checks" / "discrim.json"
        write_json(out, res, indent=1)
        print(f"\n  → {out}")
    # 只报不红：本件是体检，不是闸门（同 guard 的 retire 级别）
    return 0


if __name__ == "__main__":
    sys.exit(main())
