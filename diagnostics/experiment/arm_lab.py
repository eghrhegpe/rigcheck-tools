"""手臂环节批量驱动（§二十.165）。

一个环节 = 建臂骨架 → 刷权重 → FK 上下 60°/肘 90° + IK 姿态 → 截图复核。
共享脚本不改语义，只被这个驱动串起来；每件资产单独一个目录，互不污染。

用法:
  python3 arm_lab.py --out <dir> <glb1> [glb2 ...]
  python3 arm_lab.py --out <dir> --joints <json> --only <glb>   # 指定实测关节（仅单件）
产物:
  <dir>/<stem>/arm.blend, weighted.blend, poses/*, report.txt
  <dir>/summary.jsonl  每件一行（关键读数，便于跨件对比）
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import sys, os, json, shutil

ROOT = str(TOOL_REPO_ROOT)
from proc_io import append_jsonl, read_jsonl, run_capture, py_argv  # noqa: E402
import registry
from infrastructure.registry import blender_path


def main():
    BLENDER = blender_path.find()

    A = sys.argv[1:]
    out = A[A.index("--out") + 1]
    joints = A[A.index("--joints") + 1] if "--joints" in A else None
    glbs = [a for a in A if a.lower().endswith(".glb")]
    os.makedirs(out, exist_ok=True)


    def run(script, blend, args, tag):
        cmd = blender_path.blender_argv(BLENDER, os.path.join(ROOT, script), *args,
                                        blend=blend, factory_startup=True, exit_code="1")
        p = run_capture(cmd)
        log = p.stdout + p.stderr
        with open(os.path.join(out, tag + ".log"), "w", encoding="utf-8") as _wf_out:
            _wf_out.write(log)
        return log


    summary_path = os.path.join(out, "summary.jsonl")
    for g in glbs:
        stem = os.path.splitext(os.path.basename(g))[0]
        d = os.path.join(out, stem)
        os.makedirs(d, exist_ok=True)
        print("LAB === %s" % stem, flush=True)

        a = [g, "--render", d, "--save", os.path.join(d, "arm.blend")]
        if joints and len(glbs) == 1:
            a += ["--joints", joints]
        route = "shell"
        log = run("rig_from_shell.py", None, a, stem + ".rig")
        rig_ok = os.path.exists(os.path.join(d, "arm.blend")) and "NO_ARM_SHELL" not in log
        ep = [l for l in log.splitlines() if "EP SUMMARY" in l]
        print("LAB  rig %s  %s" % ("OK" if rig_ok else "FAIL", ep[-1] if ep else ""), flush=True)
        if not rig_ok and "NO_ARM_SHELL" in log:
            # 袖与躯干焊成同一壳 → 壳法不可能拿到臂，改走 UV 岛法（§二十.155）
            route = "island"
            print("LAB  shell NO_ARM_SHELL -> island", flush=True)
            log = run("rig_from_uvisland.py", None,
                      [g, "--render", d, "--save", os.path.join(d, "arm.blend")], stem + ".rig_island")
            rig_ok = os.path.exists(os.path.join(d, "arm.blend")) and "NO_ARM_SHELL" not in log
        if not rig_ok:
            append_jsonl(summary_path, {"asset": stem, "stage": "rig", "ok": False})
            continue

        wargs = ["--radius", "0.10", "--power", "4", "--top", "2", "--save", os.path.join(d, "weighted.blend")]
        if route == "island":
            wargs += ["--scope", "island"]
        log = run("weight_arm.py", os.path.join(d, "arm.blend"), wargs,
                  stem + ".weight")
        w_ok = os.path.exists(os.path.join(d, "weighted.blend"))
        cov = json.loads([l for l in log.splitlines() if l.startswith("WARM COV ")][-1][9:]) if w_ok else {}
        print("LAB  weight %s unweighted=%.2f%% thin=%s" % ("OK" if w_ok else "FAIL",
              cov.get("unweighted_pct", -1), cov.get("thin_bones")), flush=True)
        if not w_ok:
            append_jsonl(summary_path, {"asset": stem, "stage": "weight", "ok": False})
            continue

        poses = os.path.join(d, "poses")
        os.makedirs(poses, exist_ok=True)
        log = run("pose/pose_arm_pose_sweep.py", os.path.join(d, "weighted.blend"), [poses], stem + ".poses")
        _pj = os.path.join(poses, "poses.jsonl")
        rows = read_jsonl(_pj) if os.path.exists(_pj) else []
        print("LAB  poses rows=%d" % len(rows), flush=True)

        log = run("pose_report.py", None, [], stem + ".report") if False else ""
        rep = run_capture(py_argv(registry.find_script(ROOT, "pose_report.py"), poses))
        with open(os.path.join(d, "report.txt"), "w", encoding="utf-8") as _wf_out:
            _wf_out.write(rep.stdout + rep.stderr)
        head = [l for l in rep.stdout.splitlines() if l.startswith("REPORT images")]
        print("LAB  report %s" % (head[0] if head else "FAIL"), flush=True)

        row = {"asset": stem, "route": route, "stage": "done", "ok": bool(head and "bad=0" in head[0])}
        for r in rows:
            row[r["pose"]] = {k: r.get(k) for k in
                              ("moved", "torso_moved", "torso_moved_1mm", "max_disp_mm",
                               "stretch_p99", "stretch_max", "ik_err_l_mm", "ik_err_r_mm")}
        append_jsonl(summary_path, row)
    print("LAB done -> " + summary_path)


if __name__ == "__main__":
    main()
