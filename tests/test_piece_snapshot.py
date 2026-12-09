#!/usr/bin/env python3
"""现状快照测试：把 docs/1112 §十、§十四、§十六、§十八 已验证的读数固化成断言。

重构/改脚本后先跑它，任何一条 FAIL 都说明"某条隐含约定漂了"。
用法：python3 _rigcheck/tests/test_piece_snapshot.py [--slow]
--slow 追加 Blender 导入恒等断言（需要 blender，约 10s）。
"""
import argparse
import subprocess
import sys

import numpy as np

ROOT = "/home/user/dev/AI-3d-model-library"
SRC = ROOT + "/rigcheck-assets/千恋万花-朝武芳乃/私服/生成源（tripo3d-p2）/智能UV/朝武芳乃-私服-v4-uv.obj"
CHAT = "/home/user/Doubao/chats/38458842878137346/T3_face_atlas"
BLENDER = "/home/user/opt/blender-5.2.5-linux-x64/blender"

FAIL = []
CUR = []


def chk(name, actual, expect, tol=0, intent="correct"):
    """intent: correct = 这就是对的值（变了就是错）；current = 现状快照（允许改进，但要留痕）。"""
    ok = abs(actual - expect) <= tol if isinstance(expect, (int, float)) else actual == expect
    tag = "正确" if intent == "correct" else "现状"
    if ok:
        mark = "PASS"
    else:
        mark = "FAIL" if intent == "correct" else "DRIFT"
    print(f"{mark:<5} [{tag}] {name:<32} 实测 {actual}  期望 {expect}±{tol}")
    if not ok:
        (FAIL if intent == "correct" else CUR).append(name)


def parse_obj(path):
    V, VT, F = [], [], []
    for ln in open(path):
        if ln.startswith("v "):
            V.append([float(x) for x in ln.split()[1:4]])
        elif ln.startswith("vt "):
            VT.append([float(x) for x in ln.split()[1:3]])
        elif ln.startswith("f "):
            e = [s.split("/") for s in ln.split()[1:]]
            F.append(([int(x[0]) - 1 for x in e], [int(x[1]) - 1 for x in e]))
    return np.array(V), np.array(VT), F


def shells(V, F, eps):
    key = np.round(V / eps).astype(np.int64)
    d, nk = {}, np.zeros(len(V), int)
    for i, k in enumerate(map(tuple, key)):
        if k not in d:
            d[k] = len(d)
        nk[i] = d[k]
    par = list(range(len(d)))

    def f(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a

    for vi, _ in F:
        a = f(nk[vi[0]])
        for b in vi[1:]:
            x, y = f(a), f(nk[b])
            if x != y:
                par[x] = y
    sid = np.array([f(nk[vi[0]]) for vi, _ in F])
    return len(d), len(set(sid.tolist())), sid


def uv_islands(json_path):
    """UV 岛：两条面共享同一条边且两端 (顶点,UV) 都相同才连通。"""
    import json
    j = json.load(open(json_path))
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    edges = []
    for fi, o in enumerate(j):
        n = len(o["w"])
        for i in range(n):
            a = tuple(round(v, 5) for v in o["w"][i]); b = tuple(round(v, 5) for v in o["w"][(i + 1) % n])
            ua, ub = tuple(round(x, 5) for x in o["uv"][i]), tuple(round(x, 5) for x in o["uv"][(i + 1) % n])
            k = tuple(sorted([(a, ua), (b, ub)]))
            edges.append((k, fi))
    key2face = {}
    for k, fi in edges:
        if k in key2face:
            union(key2face[k], fi)
        else:
            key2face[k] = fi
        find(fi)
    return len({find(f) for f in range(len(j))})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slow", action="store_true")
    a = ap.parse_args()

    V, VT, F = parse_obj(SRC)
    chk("源顶点数", len(V), 40117)
    chk("源面数", len(F), 29807)
    chk("四边面数", sum(1 for vi, _ in F if len(vi) == 4), 24658)
    chk("三角面数", sum(1 for vi, _ in F if len(vi) == 3), 5149)
    chk("vt 数", len(VT), 33199)  # §十 记的 33,257 是旧导出读数，实测源文件 33,199

    bmin, bmax = V.min(0), V.max(0)
    chk("bbox.x.min(前向-0.15)", round(float(bmin[0]), 3), -0.15, 0.001)
    chk("bbox.z.max(左右0.372)", round(float(bmax[2]), 3), 0.372, 0.001)

    n, s, sid = shells(V, F, 1e-4)
    chk("焊接 1e-4 顶点簇", n, 28089)
    chk("焊接 1e-4 壳数", s, 65)
    _, s3, _ = shells(V, F, 1e-3)
    chk("焊接 1e-3 壳数(误并)", s3, 35)

    # 脸件（§十一 切分结果）在图集 json 里
    import json
    jf = json.load(open(CHAT + "/face_pack.json"))
    chk("脸件面数", len(jf), 2565)
    chk("脸件 UV 岛(打包后)", uv_islands(CHAT + "/face_pack.json"), 55, 6, intent="current")

    tris = []
    for o in jf:
        uv = np.array(o["uv"])
        for t in range(1, len(uv) - 1):
            q = np.array([uv[0], uv[t], uv[t + 1]])
            tris.append(abs((q[1, 0] - q[0, 0]) * (q[2, 1] - q[0, 1]) - (q[2, 0] - q[0, 0]) * (q[1, 1] - q[0, 1])) / 2)
    tris = np.array(tris) * 512 * 512
    chk("脸件 UV 填充率%", round(float(tris.sum() / (512 * 512) * 100), 1), 64.4, 1.0, intent="current")
    chk("亚像素三角形(<1px²)", int((tris < 1).sum()), 156, 20, intent="current")

    # 眼球壳（§十七）
    for target, zc in ((16401, 0.0266), (22986, -0.0251)):
        m = sid == target
        vv = V[np.unique(np.concatenate([vi for vi, mm in zip([f[0] for f in F], m) if mm]))]
        chk(f"眼壳{target} 面数", int(m.sum()), 56)
        chk(f"眼壳{target} z中心", round(float(vv[:, 2].mean()), 3), zc, 0.002)

    if a.slow:
        out = subprocess.run(
            [BLENDER, "--python-exit-code", "2", "-b", "-P", ROOT + "/_rigcheck/_bpy_piece.py", "--", "probe", "--obj", CHAT + "/face_packed.obj"],
            capture_output=True, text=True).stdout
        line = [l for l in out.splitlines() if l.startswith("PROBE")]
        if line:
            bb = [float(x) for x in line[0].split()[1:7]]
            chk("导入恒等(bbox.z.min)", round(bb[2], 3), -0.082, 0.002)
            chk("导入恒等(bbox.y.max)", round(bb[4], 3), 0.964, 0.002)

    print()
    if CUR:
        print(f"现状漂移 {len(CUR)} 项（不算错，改了就要在文档里记账）：{CUR}")
    print("结果：", "ALL PASS" if not FAIL else f"{len(FAIL)} FAIL -> {FAIL}")
    sys.exit(0 if not FAIL else 1)


if __name__ == "__main__":
    main()
