"""pmx_band_run — 20 样本 PMX→GLB→glb_probe 一键跑批（商用基线带，docs/100 待办 3）

系统 python 跑，不在 Blender 里；逐件串两步：
  1) blender -b --python pmx_roundtrip.py -- --pmx <p> --blend <b> --out <g> --scale 0.08
     （不带 --factory-startup：mmd_tools 是扩展，会被一起卸掉，docs/001 实测坑）
  2) blender -b --factory-startup --python glb_probe.py -- --glb <g> --out <r.json> --poses --deg 45
     （口径对齐 docs/2026-12-07-deepseek_skin_baseline：单骨 ±45°×6 全骨 + named 复合姿态，rev3）

断点续跑：探针 JSON 已存在且能解析 → 跳过该件。失败记 manifest 不中断。
中间件（blend/glb）落 _rigcheck/_tmp_pmx_band/（两仓都忽略）；读数落 reports/pmx_baseline_band/。

跑法：
  python _rigcheck/pmx_band_run.py            # 全 20 件
  python _rigcheck/pmx_band_run.py --limit 2  # 先试 2 件
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json
import subprocess
import sys
import time
from pathlib import Path

from blender_path import try_find  # Blender 发现唯一实现（R9-F4，别硬编码安装路径）

HERE = Path(__file__).resolve().parent.parent   # 族目录：脚本的「仓库根」是 _rigcheck/，不是本文件所在目录
ROOT = HERE.parent
BLENDER = try_find()
SAMPLE = HERE / "reports" / "pmx_baseline_band" / "sample_20.json"
OUTDIR = HERE / "reports" / "pmx_baseline_band"
TMP = HERE / "_tmp_pmx_band"
MANIFEST = OUTDIR / "manifest.json"
TIMEOUT_IN = 600   # 303k 面往返 docs/001 实测 2 min，留 5 倍余量
TIMEOUT_PROBE = 600


def load_manifest():
    if MANIFEST.exists():
        return read_json(MANIFEST)
    return {"generated": time.strftime("%F %T"), "items": {}}


def save_manifest(m):
    OUTDIR.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")


def run_blender(script, extra, timeout):
    # mmd_tools 在 -b 后台不会自动启用（blender 5.2 扩展），显式 enable；
    # 仍不加 --factory-startup（会把扩展整个卸掉，docs/001 实测坑）
    cmd = [BLENDER, "-b",
    "--python-exit-code", "1",
           "--python-expr",
           "import addon_utils; addon_utils.enable('bl_ext.user_default.mmd_tools')",
           "--python", str(HERE / script), "--"] + extra
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8", errors="replace")
    return p


def parse_json_line(stdout):
    for ln in stdout.splitlines():
        if ln.startswith("JSON "):
            return json.loads(ln[5:])
    return None


def one(it, m):
    key = it["file"]
    rec = m["items"].setdefault(key, {"file": key, "pmx_path": it["path"]})
    stem = Path(key).stem[:60].replace(" ", "_")
    probe_out = OUTDIR / f"{stem}.probe.json"
    if probe_out.exists() and rec.get("status") == "done":
        rec.setdefault("skipped_existing", True)
        return
    blend = TMP / f"{stem}.blend"
    glb = TMP / f"{stem}.glb"
    t0 = time.time()
    try:
        p = run_blender("pmx_roundtrip.py",
                        ["--pmx", it["path"], "--blend", str(blend), "--out", str(glb),
                         "--scale", "0.08"], TIMEOUT_IN)
        rt = parse_json_line(p.stdout or "")
        if rt is None or "import_error" in rt:
            rec.update(status="import_fail",
                       err=(rt or {}).get("import_error") or (p.stderr or "")[-400:],
                       secs=round(time.time() - t0, 1))
            return
        rec["roundtrip"] = {k: rt.get(k) for k in
                           ("height_m", "bytes_out", "scene", "rig")}
        p2 = run_blender("glb_probe.py",
                         ["--glb", str(glb), "--out", str(probe_out), "--poses", "--deg", "45"],
                         TIMEOUT_PROBE)
        if not probe_out.exists():
            rec.update(status="probe_fail", err=(p2.stderr or "")[-400:],
                       secs=round(time.time() - t0, 1))
            return
        r = read_json(probe_out)
        rec["probe"] = {
            "height_m": r.get("height_m"), "gate_mm": r.get("gate_mm"),
            "bones_deform": r.get("bones_deform"), "poses_run": r.get("poses_run"),
            "failed_poses": r.get("failed_poses"),
            "failed_p99": r.get("failed_poses_p99"), "failed_spike": r.get("failed_poses_spike"),
            "named_runs": r.get("named_pose_runs"), "named_failed": r.get("named_pose_failed"),
            "sum_gt_edge": sum(a.get("gt_edge", 0) for a in r.get("all_poses", [])),
            "sum_gt_2x": sum(a.get("gt_2x", 0) for a in r.get("all_poses", [])),
            "worst_max_mm": max((a.get("max_mm", 0) for a in r.get("all_poses", [])), default=0),
            "verdict": (r.get("deform_verdict") or {}).get("verdict"),
        }
        rec["status"] = "done"
    except subprocess.TimeoutExpired:
        rec.update(status="timeout", secs=round(time.time() - t0, 1))
    except Exception as e:
        rec.update(status="error", err=f"{type(e).__name__}: {e}")
    rec["secs"] = round(time.time() - t0, 1)


def run_ours():
    """自家交付 GLB 走同一探针口径（rev3 + --poses + ±45°），做真 A/B。

    读 reports/status.json 的 files.glb 指针（只认存在件）；输出 ours_<资产>.probe.json。
    """
    st = json.loads((HERE / "reports" / "status.json").read_text(encoding="utf-8"))
    OUTDIR.mkdir(parents=True, exist_ok=True)
    done = fail = 0
    for a in st.get("assets", []):
        g = (a.get("files") or {}).get("glb") or {}
        p = g.get("path")
        if not p or not g.get("exists"):
            print(f"skip(no glb) {a.get('dir')}", flush=True)
            continue
        glb = HERE.parent / p
        if not glb.exists():
            print(f"skip(not found) {a.get('dir')} -> {p}", flush=True)
            continue
        out = OUTDIR / f"ours_{a['dir']}.probe.json"
        if out.exists():
            print(f"skip(existing) {a['dir']}", flush=True)
            continue
        print(f"[ours] {a['dir']}", flush=True)
        t0 = time.time()
        try:
            cmd = [BLENDER, "-b", "--python-exit-code", "1", "--factory-startup", "--python", str(HERE / "glb/glb_probe.py"),
                   "--", "--glb", str(glb), "--out", str(out), "--poses", "--deg", "45"]
            subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_PROBE,
                           encoding="utf-8", errors="replace")
            if out.exists():
                done += 1
                print(f"    -> done ({round(time.time()-t0,1)}s)", flush=True)
            else:
                fail += 1
                print("    -> probe_fail", flush=True)
        except subprocess.TimeoutExpired:
            fail += 1
            print("    -> timeout", flush=True)
    print(f"OURS DONE: {done} ok / {fail} fail", flush=True)


def main(argv=None):
    argv = sys.argv if argv is None else argv
    if "--ours" in argv:
        run_ours()
        return
    limit = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else 0
    TMP.mkdir(exist_ok=True)
    OUTDIR.mkdir(exist_ok=True)
    items = read_json(SAMPLE)
    if limit:
        items = items[:limit]
    m = load_manifest()
    for i, it in enumerate(items):
        prev = m["items"].get(it["file"])
        if prev and prev.get("status") == "done":
            print(f"[{i+1}/{len(items)}] skip(done) {it['file'][:50]}", flush=True)
            continue
        print(f"[{i+1}/{len(items)}] {it['file'][:50]}", flush=True)
        one(it, m)
        save_manifest(m)
        st = m["items"][it["file"]].get("status")
        print(f"    -> {st} ({m['items'][it['file']].get('secs')}s)", flush=True)
    done = sum(1 for v in m["items"].values() if v.get("status") == "done")
    print(f"DONE: {done}/{len(items)}", flush=True)


if __name__ == "__main__":
    main()
