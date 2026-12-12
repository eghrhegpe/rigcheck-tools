"""壳级配法判定树 v2：把「组→标签」的静态映射换成消费几何量的规则链。

用法：
  python3 _rigcheck/shell_method_assign.py /tmp/shells65.csv --out /tmp/diff.json
  python3 _rigcheck/shell_method_assign.py 壳清单.csv --out diff.csv --format csv

输入列（与 T3 壳清单一致）：编号,组,面数,顶点,UV岛,开边,非流形边,宽cm,高cm,厚cm,质心X,Y,Z,左右,镜像配对,建议配法,备注,稳定键

规则（按序短路，命中即停）：
  R1 MERGE   厚<0.5cm 且 面数<50            → 并入邻件/隐藏（不单独出图）
  R2 REPAIR  非流形边>0 或 开边率>0.3        → 先修再贴（不进贴图队列）
  R3 REPACK  UV岛>8                         → 重打包 UV 后走 Tripo
  R4 FLAT    组∈{acc,hand,belt} 且 面数<100  → 平涂（几何）
  R5 组默认  hair→多视角投影；face→Tripo（贴片另议）；
             body/legs/shoe/skirt→Tripo 生成；其余→人工

阈值全部可调；默认值是 65 壳单资产的经验值，不是通用口径。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, csv, json, argparse

GROUPS = {
    "hair": "多视角投影",
    "face": "Tripo（贴片另议）",
    "body": "Tripo 生成",
    "legs": "Tripo 生成",
    "shoe": "Tripo 生成",
    "skirt": "Tripo 生成",
    "acc": "平涂（几何）",
    "hand": "平涂（几何）",
    "belt": "平涂（几何）",
}
FLAT_GROUPS = {"acc", "hand", "belt"}


def num(row, key, default=0.0):
    try:
        v = row.get(key, "")
        return float(v) if v not in ("", None) else default
    except (TypeError, ValueError):
        return default


def decide(row, thick=0.5, small_faces=50, open_ratio=0.3, uv_islands=8, flat_faces=100, repair_mode="absent"):
    faces = num(row, "面数")
    thick_cm = num(row, "厚cm")
    open_edges = num(row, "开边")
    nonmani = num(row, "非流形边")
    uv = num(row, "UV岛")
    group = (row.get("组") or "").strip()
    ratio = open_edges / faces if faces else 0.0
    if thick_cm < thick and faces < small_faces:
        return "MERGE", "并入邻件/隐藏"
    if repair_mode == "raw" and (nonmani > 0 or ratio > open_ratio):
        return "REPAIR", "先修再贴"
    if uv > uv_islands and group != "hair":
        return "REPACK_UV", "重打包UV后走Tripo"
    if group in FLAT_GROUPS and faces < flat_faces:
        return "FLAT", "平涂（几何）"
    if group in GROUPS:
        return "GROUP", GROUPS[group]
    return "MANUAL", "人工"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="壳清单 CSV")
    ap.add_argument("--out", default="-", help="输出路径（- 为 stdout）")
    ap.add_argument("--format", choices=("json", "csv"), default="json")
    ap.add_argument("--thick", type=float, default=0.5)
    ap.add_argument("--small-faces", type=int, default=50)
    ap.add_argument("--open-ratio", type=float, default=0.3)
    ap.add_argument("--uv-islands", type=int, default=8)
    ap.add_argument("--flat-faces", type=int, default=100)
    ap.add_argument("--repair-mode", choices=("absent", "raw"), default="absent",
                    help="absent=不按绝对开边/非流形判修（本模固有，见说明页口径）；raw=旧版盲判")
    a = ap.parse_args()

    with open(a.src, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    out, changed = [], 0
    for r in rows:
        rule, new = decide(r, a.thick, a.small_faces, a.open_ratio, a.uv_islands, a.flat_faces, a.repair_mode)
        old = (r.get("建议配法") or "").strip()
        if old and old != new:
            changed += 1
        out.append({
            "编号": r.get("编号", ""),
            "组": r.get("组", ""),
            "面数": r.get("面数", ""),
            "UV岛": r.get("UV岛", ""),
            "开边率": round(num(r, "开边") / max(num(r, "面数"), 1), 2),
            "非流形": r.get("非流形边", ""),
            "厚cm": r.get("厚cm", ""),
            "现配法": old,
            "v2配法": new,
            "规则": rule,
            "切口增量待查": "是" if (num(r, "非流形边") > 0 or num(r, "开边") / max(num(r, "面数"), 1) > a.open_ratio) else "",
        })

    summary = {"总数": len(out), "改变": changed}
    payload = {"summary": summary, "rows": out}
    if a.format == "csv":
        cols = ["编号", "组", "面数", "UV岛", "开边率", "非流形", "厚cm", "现配法", "v2配法", "规则", "切口增量待查"]
        text = "\n".join([",".join(cols)] + [",".join(str(x[c]) for c in cols) for x in out])
    else:
        text = json.dumps(payload, ensure_ascii=False, indent=1)
    if a.out == "-":
        print(text)
        print(f"# 总数 {summary['总数']} / 改变 {summary['改变']}", file=sys.stderr)
    else:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"{a.out}: 总数 {summary['总数']} / 改变 {summary['改变']}")


if __name__ == "__main__":
    import sys as _sys
    from rigcheck_util import exit_cli
    _sys.exit(exit_cli(main))
