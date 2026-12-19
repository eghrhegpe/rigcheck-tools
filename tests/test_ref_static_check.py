"""test_ref_static_check.py — 参照静态区自检的口径网（2026-12-10 四十一轮）

跑法：`python _rigcheck/test_ref_static_check.py -v`
两个方向都要锁：该不动的没动必须判 OK，动了 20mm 必须判 POLLUTED 且非零退出——
这条闸一旦"永远 OK"，参照污染就又会漏回归因里。
"""
import os
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(HERE, "ref", "ref_static_check.py")


def _grid(zmax=0.2):
    xs = np.linspace(-0.1, 0.1, 5)
    ys = np.linspace(-0.1, 0.1, 5)
    zs = np.linspace(0.0, zmax, 5)
    return np.array([[x, y, z] for x in xs for y in ys for z in zs], dtype=np.float64)


def _run(rest, pose, extra=()):
    d = tempfile.mkdtemp()
    rp, pp = os.path.join(d, "rest.npy"), os.path.join(d, "pose.npy")
    np.save(rp, rest)
    np.save(pp, pose)
    p = subprocess.run([sys.executable, TOOL, rp, pp] + list(extra),
                       capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


def main():
    ok = True
    g = _grid()
    rc, out = _run(g, g.copy())
    print("check 干净参照 -> OK/0 :", rc == 0 and "REFSTATIC OK" in out)
    ok &= rc == 0 and "REFSTATIC OK" in out

    moved = g.copy()
    moved[:, 2] += 0.02
    rc, out = _run(g, moved)
    print("check 静态区动 20mm -> POLLUTED/1 :", rc == 1 and "POLLUTED" in out)
    ok &= rc == 1 and "POLLUTED" in out

    rc, out = _run(g, moved, ("--tol", "30"))
    print("check tol=30 放行同一污染 :", rc == 0 and "REFSTATIC OK" in out)
    ok &= rc == 0 and "REFSTATIC OK" in out

    rc, out = _run(g, g.copy(), ("--z-max", "-1"))
    print("check 空区域 -> EMPTY-ZONE/1 :", rc == 1 and "EMPTY-ZONE" in out)
    ok &= rc == 1 and "EMPTY-ZONE" in out
    print("RESULT", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
