"""weight_joint_band_probe.py — 关节过渡带权重曲线探针（纯 Python 直读 GLB，不开 Blender）

量「关节处近远骨段的权重交接带」（docs/1085 §九）：每个顶点把权重按「近段骨族 / 远段骨族」
求和成 wN / wF，再看交接带的形状——商用件的过渡带是 3-4 骨梯度淡入淡出，粗绑是 2 骨 50/50 硬切。

关节族（近/远骨按骨名正则匹配，自家 DEF-* 英文系、PMX 日文 MMD 系、英文 VRM 系三套）：
  hip / elbow / knee / ankle，各分 L / R 侧。
某件上某族某侧的近或远骨一个都没匹配到 ⇒ 记 N/A（`q_*` 自名系骨架大多 N/A，不静默）。

每件每关节输出：
  handoff      交接顶点数（wN>2% 且 wF>2%——权重同时落在近远两段）
  handoff_pct  交接顶点占有权顶点比例（带宽：宽=过渡带拉得开）
  hard_pct     交接顶点里「纯 2 骨、wN 落在 0.45-0.55」的占比（越高=越像 50/50 硬切）
  grad_pct     交接顶点里「3+ 影响 且 wN 落在 0.30-0.70」的占比（越高=梯度淡入淡出）
  na           该关节该侧匹配失败原因（近骨 0 / 远骨 0 / both 0）

判据解读：商用件过渡带应为「宽 + 低 hard + 高 grad」；粗绑件是「窄 + 高 hard + 低 grad」。
100% 单影响的件（茉子）交接带必然全 0——它硬挂，不在此通道。

归属说明：本脚本是**权重诊断**（只读 GLB），不是 chain 包的几何关节带；
`chain_common.joint_band` 负责按骨轴选关节带顶点（写权重手术/覆盖统计用），两者同名不同义。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))  # 族内互引
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import REPO_ROOT, reports_root  # noqa: E402  仓库根/报告根唯一事实源
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = REPO_ROOT

from tools.weight.weight_hist_probe import read_glb, accessor_bytes, norm_weights  # GLB 解析唯一实现

# 近/远骨族正则（按骨名匹配，锚定整词）。
# 日文 MMD 标准命名（20/20 实测）：上臂=右腕 前臂=右ひじ 腕骨=右手首 大腿=右足 胫=右ひざ
#   踝=右足首 趾=右つま先 髋=腰。注意 `右ひざ`（胫）≠ 关节名「膝」，它是小腿段。
# 英文 VRM/自家 DEF- 系：upper_arm/forearm/wrist、thigh/shin/ankle/foot/toe、pelvis/spine。
# 近段 = 关节近身骨，远段 = 关节远端骨；交接带就在「近段骨 vs 远段骨」权重互换处。
# 实测（七海 20/20）：肘部过渡顶点实际挂在 `右腕捩*`（上臂扭转骨）上而非 `右ひじ`，
# 所以 elbow 近段必须含 腕捩/腕捩\d（上臂链），远段含 前腕捩（前臂链）。
FAMILY_PATTERNS = {
    "hip": {
        "n": [r"^腰$", r"^上半身.*$", r"(?i)^(DEF-)?(pelvis|spine|hips|waist)(\.\d+)?$", r"(?i)^(DEF-)?spine\..*$"],
        "f": [r"^[左右]足$", r"(?i)^(DEF-)?thigh\.(L|R)(\.\d+)?$"],
    },
    "elbow": {
        "n": [r"^[左右]肩$", r"^[左右]腕$", r"^[左右]腕捩$", r"^[左右]腕捩[0-9]$",
              r"(?i)^(DEF-)?(shoulder|upper_arm)\.(L|R)(\.\d+)?$"],
        "f": [r"^[左右]ひじ$", r"^[左右]前腕$", r"^[左右]前腕捩$", r"^[左右]前腕捩[0-9]$",
              r"(?i)^(DEF-)?(forearm|wrist)\.(L|R)(\.\d+)?$"],
    },
    "knee": {
        "n": [r"^[左右]足$", r"(?i)^(DEF-)?thigh\.(L|R)(\.\d+)?$"],
        "f": [r"^[左右]ひざ$", r"(?i)^(DEF-)?shin\.(L|R)(\.\d+)?$"],
    },
    "ankle": {
        "n": [r"^[左右]ひざ$", r"(?i)^(DEF-)?shin\.(L|R)(\.\d+)?$"],
        "f": [r"^[左右]足首$", r"^[左右]つま先$", r"(?i)^(DEF-)?(ankle|foot|toe)\.(L|R)(\.\d+)?$"],
    },
}
SIDE_MARK = {"L": (r"(?i)\.L(?![A-Za-z0-9])", "左"), "R": (r"(?i)\.R(?![A-Za-z0-9])", "右")}


def _side_of(name):
    """骨名侧判定：左/右前缀或 .L/.R 后缀；都没有 → None（中心骨，两侧通用）。"""
    if "左" in name or re.search(r"(?i)\.L(?![A-Za-z0-9])", name):
        return "L"
    if "右" in name or re.search(r"(?i)\.R(?![A-Za-z0-9])", name):
        return "R"
    return None


def family_bones(names, fam):
    """返回 fam 在 L/R 两侧的 (近骨索引集, 远骨索引集)。"""
    p = FAMILY_PATTERNS[fam]
    out = {}
    for side in ("L", "R"):
        near, far = set(), set()
        for i, nm in enumerate(names):
            s = _side_of(nm)
            if s is not None and s != side:
                continue  # 对侧骨不进本侧
            for rx in p["n"]:
                if re.search(rx, nm):
                    near.add(i)
                    break
            else:
                for rx in p["f"]:
                    if re.search(rx, nm):
                        far.add(i)
                        break
        out[side] = (near, far)
    return out


def probe(path, eps=0.02):
    js, bin_ = read_glb(path)
    nodes = js.get("nodes", [])
    out = {"glb": str(path), "joints": {}, "na": []}
    skins = js.get("skins", [])
    fams_by_skin = {}
    for si, sk in enumerate(skins):
        names = [nodes[j].get("name", "?") for j in sk.get("joints", [])]
        fams = {f: family_bones(names, f) for f in FAMILY_PATTERNS}
        # N/A 记账：近骨 0 或远骨 0 的关节侧（不静默）
        for f, sides in fams.items():
            for side, (near, far) in sides.items():
                if not near:
                    out["na"].append(f"{f}.{side}:no_near")
                elif not far:
                    out["na"].append(f"{f}.{side}:no_far")
        fams_by_skin[si] = fams
    # accessor 下标 → skin 索引：JOINTS_0 accessor 的 count 必须等于该 skin 的 joint 数（glTF spec）
    acc2skin = {}
    for si, sk in enumerate(skins):
        n_j = len(sk.get("joints", []))
        for aidx, aj in enumerate(js.get("accessors", [])):
            if aj.get("count") == n_j:
                acc2skin.setdefault(aidx, si)
    acc = {}
    weighted = 0
    for m in js.get("meshes", []):
        for p in m.get("primitives", []):
            attrs = p.get("attributes", {})
            if "JOINTS_0" not in attrs or "WEIGHTS_0" not in attrs:
                continue
            fams = fams_by_skin.get(acc2skin.get(attrs["JOINTS_0"], 0))
            if fams is None:
                continue
            w, wacc = accessor_bytes(js, bin_, attrs["WEIGHTS_0"])
            jrows, _ = accessor_bytes(js, bin_, attrs["JOINTS_0"])
            for row, jrow in zip(w, jrows):
                vals = norm_weights(row, wacc["componentType"])
                nz = [(jrow[i], vals[i]) for i in range(4) if vals[i] > 1e-4]  # (bone_idx, weight)
                if not nz:
                    continue
                weighted += 1
                for fam in FAMILY_PATTERNS:
                    for side in ("L", "R"):
                        near, far = fams[fam][side]
                        if not near or not far:
                            continue
                        wN = sum(v for bi, v in nz if bi in near)
                        wF = sum(v for bi, v in nz if bi in far)
                        n_infl = len(nz)
                        k = f"{fam}.{side}"
                        a = acc.setdefault(k, dict(handoff=0, hard=0, grad=0))
                        if wN > eps and wF > eps:
                            a["handoff"] += 1
                            if n_infl == 2 and 0.45 <= wN <= 0.55:
                                a["hard"] += 1
                            if n_infl >= 3 and 0.30 <= wN <= 0.70:
                                a["grad"] += 1
    for k, a in acc.items():
        a["handoff_pct"] = round(100 * a["handoff"] / max(weighted, 1), 2)
        a["hard_pct"] = round(100 * a["hard"] / max(a["handoff"], 1), 1)
        a["grad_pct"] = round(100 * a["grad"] / max(a["handoff"], 1), 1)
        out["joints"][k] = a
    out["weighted_verts"] = weighted
    return out


def ours_glbs():
    st = read_json(reports_root() / "status.json")
    out = []
    for a in st.get("assets", []):
        g = (a.get("files") or {}).get("glb") or {}
        p = g.get("path")
        if p and (ROOT / p).exists():
            out.append((a["dir"], ROOT / p))
    return out


def main(argv=None):
    argv = sys.argv if argv is None else argv
    ap = argparse.ArgumentParser()
    ap.add_argument("glb", nargs="?")
    ap.add_argument("--scan", help="glob 模式")
    ap.add_argument("--ours", action="store_true", help="status.json 交付 GLB 全量")
    ap.add_argument("--json", help="落盘路径")
    ap.add_argument("--out", help="同 --json")
    a = ap.parse_args(argv)
    rows = []
    if a.ours:
        for name, p in ours_glbs():
            r = probe(p)
            r["asset"] = name
            rows.append(r)
    elif a.scan:
        from glob import glob
        pat = a.scan if Path(a.scan).is_absolute() else str(ROOT / a.scan)
        for p in sorted(glob(pat, recursive=True)):
            rows.append(probe(Path(p)))
    elif a.glb:
        rows.append(probe(a.glb))
    else:
        ap.error("need glb or --scan or --ours")
    for r in rows:
        slim = {"glb": r.get("asset") or r.get("glb"), "joints": r["joints"], "na": r["na"]}
        print(json.dumps(slim, ensure_ascii=False))
    out = a.json or a.out
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(out), rows, indent=1)
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
