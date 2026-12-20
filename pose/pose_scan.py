"""全库姿态扫描 + A-pose 隔离清单（§二十.149）。

输出：
  reports/pose_ledger.json       逐件 pose 判定
  _quarantine_apose/MANIFEST.json  非 T-pose 件清单（不移动文件，只登记 + 写 sidecar）
每个非 T-pose 件旁边写 <name>.pose_blocked.json，管线入口据此拒绝。

用法: blender -b -P pose_scan.py -- --all | <files...>
"""
import sys
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, json, glob
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rigcheck_util as _ru  # noqa: E402  （原子写：崩溃/断电不留半截 JSON）
from rigcheck_util import write_json  # noqa: E402
from paths_hash import dist_path, reports_root  # noqa: E402  路径唯一事实源
from core.pose import classify


from collections import Counter

ROOT = str(dist_path(""))


def main(argv=None):
    QDIR = os.path.join(ROOT, "_quarantine_apose")
    if argv is None:
        argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    A = list(argv)
    FILES = [x for x in A if x.endswith(".blend")] if "--all" not in A else sorted(
        f for f in glob.glob(ROOT + "/**/*.blend", recursive=True)
        if "/.work/" not in f and "_quarantine_apose" not in f)

    os.makedirs(QDIR, exist_ok=True)
    rows = []
    print("PS file|pose|angleL|angleR|src")
    for f in FILES:
        try:
            bpy.ops.wm.open_mainfile(filepath=f)
        except Exception as e:      # noqa: BLE001  打不开的件要报出来，否则「少一行」会被读成「这件没问题」
            print("PS skip %s：%s: %s" % (f, type(e).__name__, e), file=sys.stderr)
            continue
        rigs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
        if not rigs:
            continue
        from core.rigpick import pick_measured_rig
        _pk = pick_measured_rig()
        rig = _pk["rig"] if _pk["ok"] else max(rigs, key=lambda r: len(r.data.bones))
        r = classify(rig)
        r["rig_src"] = "modifier" if _pk["ok"] else _pk["verdict"]
        r["file"] = os.path.relpath(f, ROOT)
        rows.append(r)
        print("PS %-58s %-12s %-6s %-6s %s" % (r["file"][:58], r["pose"],
              r["angle_L"], r["angle_R"], r["src"]))
        if r["pose"] != "T_POSE":
            side = os.path.join(os.path.dirname(f), os.path.basename(f) + ".pose_blocked.json")
            write_json(side, dict(pose=r['pose'], angle_L=r['angle_L'], angle_R=r['angle_R'], reason='§二十.149 非 T-pose 禁止进入骨架/权重管线'), indent=1)

    from collections import Counter
    c = Counter(r["pose"] for r in rows)
    print("PS TOTAL=%d  %s" % (len(rows), "  ".join("%s=%d" % kv for kv in sorted(c.items()))))

    blocked = [r for r in rows if r["pose"] != "T_POSE"]
    write_json(os.path.join(QDIR, 'MANIFEST.json'), dict(generated_from='pose_scan.py', tol_T=15, tol_A=60, blocked=blocked, allowed=[r for r in rows if r['pose'] == 'T_POSE']), indent=1)
    ledger_path = str(reports_root() / "pose_ledger.json")
    os.makedirs(os.path.dirname(ledger_path), exist_ok=True)
    _ru.write_json(ledger_path, rows, indent=1)
    print("PS WROTE %s" % os.path.join(QDIR, "MANIFEST.json"))


if __name__ == "__main__":
    raise SystemExit(main())

