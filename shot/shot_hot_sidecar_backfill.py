# AI生成
"""shot_hot_sidecar_backfill.py — 已有三视图底图但缺 facing sidecar 的热区件，批量补 sidecar。

2026-12-04，docs/754 §二课题收口：shot_turnaround.py 渲三视图时已自动落 <stem>_facing.json，
但 2026-12-03 及更早渲的底图没这字段——_uv_hot_view 按新口径必须有 sidecar 才投影，
7 件存量件（丛雨/芳乃/芦花/茉子/独角兽）因此退回 2D 身高带。

本脚本调 facing.py --json 判每件朝向，转成 sidecar 格式写到 reports/shots_<stem>/：
不重渲 PNG（已有底图），只补 sidecar。比 shot_turnaround 重渲快（facing.py 几秒 vs 16s）。

用法：
  python _rigcheck/shot/shot_hot_sidecar_backfill.py           # 列待补件（dry-run）
  python _rigcheck/shot/shot_hot_sidecar_backfill.py --apply   # 补 sidecar
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from proc_io import write_json  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, repo_rel, read_json  # noqa: E402
from paths_hash import TOOL_REPO_ROOT, reports_root  # noqa: E402  报告根/工具仓根唯一事实源
HERE = TOOL_REPO_ROOT

ensure_utf8_stdio()
from core.asset_locate import asset_bases, find_asset_glb, find_asset_glb_norm  # noqa: E402

# blender front_dir 标签 → (fx, fy, side_dir, back_dir)
AXIS_VEC = {
    "+X": ((1, 0), (0, 1), (-1, 0)),
    "-X": ((-1, 0), (0, -1), (1, 0)),
    "+Y": ((0, 1), (-1, 0), (0, -1)),
    "-Y": ((0, -1), (1, 0), (0, 1)),
}


def collect_need() -> list[tuple[str, str]]:
    """返回 [(stem, adir)]：有 worst_islands_world、有 front.png、缺 facing.json 的件。"""
    import glob
    hot_items = {}
    for fp in glob.glob(os.path.join(str(reports_root()), "uv", "*", "*.json")):
        try:
            c = read_json(fp)
        except Exception:
            continue
        if c.get("tool") == "uv_area_budget.py":
            continue
        f = str(c.get("file") or "")
        if not f.lower().endswith(".glb") or not c.get("worst_islands_world"):
            continue
        stem = os.path.splitext(f.split("/")[-1])[0]
        adir = os.path.basename(os.path.dirname(fp))
        hot_items[stem] = adir
    out = []
    for fp in sorted(glob.glob(os.path.join(str(reports_root()), "shots_*", "*_front.png"))):
        d = os.path.dirname(fp)
        stem = os.path.basename(fp).rsplit("_front.png", 1)[0]
        if stem in hot_items and not os.path.isfile(os.path.join(d, stem + "_facing.json")):
            out.append((stem, hot_items[stem]))
    return out


def write_sidecar(shots_dir: str, stem: str, facing_label: str, source: str) -> str | None:
    """facing_label 如 "+Y" → 写 <stem>_facing.json。"""
    if facing_label not in AXIS_VEC:
        return f"未识别的 facing 标签: {facing_label}"
    (fx, fy), (sx, sy), (bx, by) = AXIS_VEC[facing_label]
    body = {
        "stem": stem,
        "front_dir": [fx, fy, 0],
        "side_dir": [sx, sy, 0],
        "back_dir": [bx, by, 0],
        "source": source,
        "blender_axis": f"{fx:+d}X {fy:+d}Y",
    }
    path = os.path.join(shots_dir, stem + "_facing.json")
    write_json(path, body, indent=2)
    return None


def run_one(stem: str, adir: str, apply: bool) -> tuple[str, str]:
    """判 facing 并写 sidecar。返回 (status, detail)。status: OK/FAIL/SKIP"""
    from run import run_blender   # noqa: E402
    _bases = asset_bases()
    glb = find_asset_glb(adir, stem, _bases)
    if not glb:
        glb, _matched = find_asset_glb_norm(adir, stem, _bases)
    if not glb:
        return "SKIP", f"找不到 GLB（成品区/资源区兜底都没有）"

    # 调 facing.py --json 拿判定（facing.py 不在 TOOLS 注册表，直接拼绝对路径）
    facing_script = str(HERE / "tools/geometry/facing.py")
    p = run_blender(facing_script,
                    ["--json", repo_rel(glb)],
                    keep=None, verbose=False)
    out = (p.stdout or "")
    line = ""
    for ln in out.splitlines():
        if ln.strip().startswith("{"):
            line = ln.strip()
    if not line:
        return "FAIL", f"facing.py 无 JSON 输出（rc={p.returncode}）"
    r = json.loads(line)
    if not r.get("ok"):
        return "FAIL", r.get("reason", "facing 判不出")
    facing = r["facing"]
    source = f"rig({r['facing']} via {r.get('toe_bone', '?')})"
    shots_dir = os.path.join(str(reports_root()), "shots_" + stem)
    if not os.path.isdir(shots_dir):
        return "FAIL", f"shots 目录不存在: {shots_dir}"
    if apply:
        err = write_sidecar(shots_dir, stem, facing, source)
        if err:
            return "FAIL", err
        return "OK", f"{facing} → {stem}_facing.json"
    return "OK", f"{facing}（dry-run，未写）"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真正写 sidecar（默认 dry-run）")
    a = ap.parse_args()

    items = collect_need()
    print(f"待补 sidecar: {len(items)} 件" + ("（--apply 写盘）" if a.apply else "（dry-run）"))
    ok = fail = skip = 0
    for stem, adir in items:
        status, detail = run_one(stem, adir, a.apply)
        mark = {"OK": "✓", "FAIL": "✗", "SKIP": "⊘"}[status]
        print(f"  {mark} {stem:<28} {detail}")
        if status == "OK":
            ok += 1
        elif status == "FAIL":
            fail += 1
        else:
            skip += 1
    print(f"\n完成: OK={ok} FAIL={fail} SKIP={skip}")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
