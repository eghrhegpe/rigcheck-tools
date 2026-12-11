"""GLB 端 LBS 复核（纯 python + numpy，不依赖 Blender / 不依赖 GPU）。

复算引擎侧形变：读 JOINTS_0 / WEIGHTS_0 / inverseBindMatrices，按 glTF 规范做线性混合蒙皮，
对指定关节施加与 Blender 相同的局部旋转，再算每条边的长度变化。
用途：验证「Blender 里看到的形变」与「引擎里 LBS 出来的形变」是否等价，
尤其是导出时每顶点最多 4 骨、多余影响被丢弃的情况。
"""
import json
import struct
import sys
import numpy as np

COMP = {5120: ('b', 1), 5121: ('B', 1), 5122: ('h', 2), 5123: ('H', 2), 5125: ('I', 4), 5126: ('f', 4)}
NCOMP = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}


def load_glb(path):
    d = open(path, 'rb').read()
    _, _, length = struct.unpack('<III', d[:12])
    off, js, bin_ = 12, None, None
    while off < length:
        clen, ctype = struct.unpack('<II', d[off:off + 8])
        chunk = d[off + 8:off + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(chunk)
        elif ctype == 0x004E4942:
            bin_ = chunk
        off += 8 + clen
    return js, bin_


def accessor(js, bin_, i):
    acc = js['accessors'][i]
    fmt, size = COMP[acc['componentType']]
    n = NCOMP[acc['type']]
    bv = js['bufferViews'][acc['bufferView']]
    start = bv.get('byteOffset', 0) + acc.get('byteOffset', 0)
    stride = bv.get('byteStride') or (size * n)
    count = acc['count']
    out = np.zeros((count, n), dtype=np.float64)
    for k in range(count):
        vals = struct.unpack_from('<' + fmt * n, bin_, start + k * stride)
        out[k] = vals
    if acc.get('normalized'):
        mx = {'B': 255.0, 'H': 65535.0, 'b': 127.0, 'h': 32767.0}.get(fmt)
        if mx:
            out = np.maximum(out / mx, -1.0)
    return out


def trs(node):
    if 'matrix' in node:
        return np.array(node['matrix'], dtype=np.float64).reshape(4, 4).T
    t = np.array(node.get('translation', [0, 0, 0]), dtype=np.float64)
    r = np.array(node.get('rotation', [0, 0, 0, 1]), dtype=np.float64)
    s = np.array(node.get('scale', [1, 1, 1]), dtype=np.float64)
    x, y, z, w = r
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4)
    M[:3, :3] = R * s[None, :]
    M[:3, 3] = t
    return M


def world_matrices(js):
    nodes = js['nodes']
    parent = {}
    for i, n in enumerate(nodes):
        for c in n.get('children', []):
            parent[c] = i
    W = {}

    def get(i):
        if i in W:
            return W[i]
        M = trs(nodes[i])
        if i in parent:
            M = get(parent[i]) @ M
        W[i] = M
        return M

    for i in range(len(nodes)):
        get(i)
    return W, parent


def skin_matrices(js, bin_, joint_world, ibm):
    return {j: joint_world[j] @ ibm[k] for k, j in enumerate(js['skins'][0]['joints'])}


def axis_angle(axis, deg):
    a = np.array(axis, dtype=np.float64)
    a /= np.linalg.norm(a)
    th = np.radians(deg)
    c, s = np.cos(th), np.sin(th)
    x, y, z = a
    R = np.array([[c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
                  [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
                  [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)]])
    M = np.eye(4)
    M[:3, :3] = R
    return M


def main():
    path, bone, deg = sys.argv[1], sys.argv[2], float(sys.argv[3])
    js, bin_ = load_glb(path)
    prim = js['meshes'][0]['primitives'][0]
    pos = accessor(js, bin_, prim['attributes']['POSITION'])
    jnt = accessor(js, bin_, prim['attributes']['JOINTS_0']).astype(int)
    wgt = accessor(js, bin_, prim['attributes']['WEIGHTS_0'])
    idx = accessor(js, bin_, prim['indices']).astype(int).ravel()
    names = [n.get('name', '') for n in js['nodes']]
    ibm = accessor(js, bin_, js['skins'][0]['inverseBindMatrices']).reshape(-1, 4, 4)
    ibm = np.transpose(ibm, (0, 2, 1))          # glTF 是列主序
    wsum = wgt.sum(1)
    print("GLB verts %d tris %d joints %d" % (len(pos), len(idx) // 3, len(js['skins'][0]['joints'])))
    print("WEIGHTS sum: min %.4f max %.4f  |偏离1|>1e-3 的顶点 %d" % (wsum.min(), wsum.max(), int((np.abs(wsum - 1) > 1e-3).sum())))
    nz = (wgt > 0).sum(1)
    print("每顶点生效骨数：1:%d 2:%d 3:%d 4:%d" % tuple(int((nz == k).sum()) for k in (1, 2, 3, 4)))
    jw, _ = world_matrices(js)
    if bone not in names:
        print("NO_BONE", bone)
        return
    bi = names.index(bone)
    # 施加局部旋转（与 Blender 侧同一语义：绕自身局部 X 轴转 deg 度）
    joints = js['skins'][0]['joints']
    jw2 = {k: v.copy() for k, v in jw.items()}
    # 世界空间绕骨head旋转：轴取 (1,0,0)，并对整棵子树重算（否则子骨不动会放大应变）
    nodes = js['nodes']
    # 局部轴旋转：后乘到目标节点的局部旋转上（= 引擎里设 node.rotation.x），再整树重算世界矩阵
    jw2 = {k: v.copy() for k, v in jw.items()}
    parents = {}
    for i, n in enumerate(nodes):
        for c in n.get("children", []):
            parents[c] = i
    root = bi
    while root in parents:
        root = parents[root]

    def local_trs(i):
        n = nodes[i]
        if "matrix" in n:
            return np.array(n["matrix"], dtype=float).reshape(4, 4).T
        t = np.array(n.get("translation", [0, 0, 0]), dtype=float)
        r = np.array(n.get("rotation", [0, 0, 0, 1]), dtype=float)
        sc = np.array(n.get("scale", [1, 1, 1]), dtype=float)
        x, y, z, w = r
        R = np.array([
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        M = np.eye(4)
        M[:3, :3] = R * sc
        M[:3, 3] = t
        return M

    _h = jw[bi][:3, 3].copy()
    _d = np.eye(4); _d[:3, :3] = axis_angle([1, 0, 0], deg)[:3, :3]
    _T = np.eye(4); _T[:3, 3] = _h
    _Ti = np.eye(4); _Ti[:3, 3] = -_h
    delta = _T @ _d @ _Ti                  # 世界空间绕骨 head、绕世界 X 的 25°
    stack, seen = [bi], set()
    while stack:
        nid = stack.pop()
        if nid in seen:
            continue
        seen.add(nid)
        jw2[nid] = delta @ jw[nid]         # 整棵子树刚性跟随
        stack.extend(nodes[nid].get("children", []))
    # JOINTS_0 的取值是 skin.joints 的下标（不是 node 下标），矩阵必须按槽位索引
    # 静止位下 world@IBM = I（自检 0.0016mm），所以引擎侧蒙皮矩阵就是「子树 × delta」，直接构造，
    # 避开 jw / ibm 的存储约定差异
    M_pose = [delta if j in seen else np.eye(4) for j in joints]
    M_rest = [jw[j] @ ibm[k] for k, j in enumerate(joints)]
    nodes_all = js['nodes']
    for nm in ("DEF-shin.L.001", "DEF-foot.L", "DEF-toe.L"):
        if nm in [n.get("name") for n in nodes_all]:
            nid = [n.get("name") for n in nodes_all].index(nm)
            before = jw[nid][:3, 3] * 1000; after = jw2[nid][:3, 3] * 1000
            print("POSECHK %-16s d=(%.2f,%.2f,%.2f) mm  head=(%.1f,%.1f,%.1f)" % (
                nm, after[0]-before[0], after[1]-before[1], after[2]-before[2], after[0], after[1], after[2]))
    P = np.zeros((len(pos), 4))
    P[:, :3] = pos
    P[:, 3] = 1.0
    jnames = [nodes[j].get("name", "?") for j in js["skins"][0]["joints"]]

    def describe(vi):
        out = []
        for k in range(4):
            w = wgt[vi, k]
            if w > 1e-4:
                out.append((jnames[int(jnt[vi, k])], float(w)))
        return sorted(out, key=lambda t: -t[1])

    def skin(M):
        out = np.zeros((len(pos), 3))
        # 按第 k 个影响逐骨累加
        for k in range(4):
            jj = jnt[:, k]
            w = wgt[:, k]
            sel = np.unique(jj)
            for g in sel:
                m = jj == g
                out[m] += w[m, None] * (P[m] @ M[g].T[:, :3])
        return out
    _fs = [k for k, j in enumerate(joints) if nodes[j].get("name") == bone][0]
    _D = M_pose[_fs] @ np.linalg.inv(M_rest[_fs])
    _ang = np.degrees(np.arccos(np.clip((np.trace(_D[:3, :3]) - 1) / 2, -1, 1)))
    _ax = np.array([_D[2, 1] - _D[1, 2], _D[0, 2] - _D[2, 0], _D[1, 0] - _D[0, 1]])
    _ax = _ax / (np.linalg.norm(_ax) + 1e-12)
    _t = _D[:3, 3]; _I = np.eye(3) - _D[:3, :3]
    _fx = np.linalg.solve(_I, _t)
    print("AXISCHK delta fixed point (%.2f,%.2f,%.2f) mm ; bone head (%.2f,%.2f,%.2f)" % (
        _fx[0]*1000, _fx[1]*1000, _fx[2]*1000, jw[bi][0, 3]*1000, jw[bi][1, 3]*1000, jw[bi][2, 3]*1000))
    print("MPCHK M_pose[%d] t=(%.3f,%.3f,%.3f)  delta t=(%.3f,%.3f,%.3f)  equal=%s" % (
        _fs, M_pose[_fs][0,3]*1000, M_pose[_fs][1,3]*1000, M_pose[_fs][2,3]*1000,
        delta[0,3]*1000, delta[1,3]*1000, delta[2,3]*1000, np.allclose(M_pose[_fs], delta, atol=1e-6)))
    print("DELTACHK slot %d angle %.2f deg axis (%.2f,%.2f,%.2f) | scale %.4f" % (
        _fs, _ang, _ax[0], _ax[1], _ax[2], np.cbrt(np.linalg.det(_D[:3, :3]))))
    A = pos
    # SELFCHECK: 静止姿态应逐点复现 pos；并查零 foot 权重顶点是否被误动
    Brest = skin([jw[j] @ ibm[k] for k, j in enumerate(joints)])
    print("SELFCHECK rest max|B-A| %.4f mm" % (np.abs(Brest - A).max() * 1000))
    B = skin(M_pose)
    fslot = [k for k, j in enumerate(joints) if nodes[j].get("name") == bone]
    if fslot:
        fw = np.array([sum(wgt[v, k] for k in range(4) if int(jnt[v, k]) == fslot[0]) for v in range(len(pos))])
        Z = fw < 1e-4
        d = np.linalg.norm(B - A, axis=1) * 1000
        print("SELFCHECK zero-%s verts %d  max disp %.4f mm" % (bone, Z.sum(), d[Z].max() if Z.any() else -1))
        print("SELFCHECK foot-driven verts %d  max disp %.2f mm" % ((~Z).sum(), d[~Z].max()))
    tri = idx.reshape(-1, 3)
    ntr = len(tri)
    incs = []
    for i in range(3):
        a0, b0 = tri[:, i], tri[:, (i + 1) % 3]
        l0 = np.linalg.norm(A[a0] - A[b0], axis=1) * 1000
        l1 = np.linalg.norm(B[a0] - B[b0], axis=1) * 1000
        inc = l1 - l0
        inc[l0 < 2.0] = -1e9          # 短边钝化，但保持索引 = k*ntr + t
        incs.append(inc)
    allinc = np.concatenate(incs)
    tri_i = np.concatenate([np.arange(len(tri))] * 3)
    o = np.argsort(-allinc)[:3]
    print("ENGINE worst (tri-major):")
    for i in o:
        k, t = divmod(i, ntr); a0, b0 = tri[t, k], tri[t, (k + 1) % 3]
        print("   E %.2f l0 %.1f  A(%.1f,%.1f,%.1f)" % (allinc[i], np.linalg.norm(A[a0]-A[b0])*1000,
              A[a0][0]*1000, A[a0][1]*1000, A[a0][2]*1000))
        dv = (B[a0] - A[a0]) * 1000
        print("        vec(%.2f,%.2f,%.2f)" % (dv[0], dv[1], dv[2]))
        print("        PA(%.2f,%.2f,%.2f) PB(%.2f,%.2f,%.2f) dA %.2f dB %.2f" % (
            A[a0][0]*1000, A[a0][1]*1000, A[a0][2]*1000, A[b0][0]*1000, A[b0][1]*1000, A[b0][2]*1000,
            np.linalg.norm(B[a0]-A[a0])*1000, np.linalg.norm(B[b0]-A[b0])*1000))
    d = np.linalg.norm(B - A, axis=1) * 1000
    print("DISPCHK max %.2f  p99 %.2f" % (d.max(), np.percentile(d, 99)))
    _vi = int(np.argmin(np.linalg.norm(A - np.array([-95.9, 120.4, -0.7]) / 1000.0, axis=1)))
    print("DBG vi=%d A=%s P=%s" % (_vi, A[_vi] * 1000, P[_vi]))
    print("DBG delta R=%s t=%s" % (np.round(delta[:3, :3], 4).tolist(), np.round(delta[:3, 3] * 1000, 3).tolist()))
    _mp1 = delta[:3, :3] @ P[_vi][:3] + delta[:3, 3]
    _g0 = int(jnt[_vi, 0])
    _mp2 = P[_vi] @ M_pose[_g0].T[:, :3] + M_pose[_g0][:3, 3]
    print("DBG manual %s  script %s  same=%s" % (np.round(_mp1 * 1000, 3), np.round(_mp2 * 1000, 3),
                                                 np.allclose(_mp1, _mp2, atol=1e-9)))
    print("DBG Mpose[%d] R=%s t=%s" % (_g0, np.round(M_pose[_g0][:3, :3], 4).tolist(),
                                       np.round(M_pose[_g0][:3, 3] * 1000, 3).tolist()))
    for k in range(4):
        g = int(jnt[_vi, k]); wv = float(wgt[_vi, k])
        if wv <= 1e-4:
            continue
        term = (P[_vi] @ M_pose[g].T[:, :3] + M_pose[g][:3, 3]) - A[_vi]
        print("TERM v%d k%d %-16s w=%.2f Mpose[%d] td=(%.2f,%.2f,%.2f) mm  Mrest[%d] id=%s" % (
            _vi, k, jnames[g], wv, g, term[0]*1000, term[1]*1000, term[2]*1000, g,
            np.allclose(M_rest[g], np.eye(4), atol=1e-4)))
    for tgt in ((-95.9, 120.4, -0.7), (-70.7, 57.5, 16.9)):
        tv = np.array(tgt) / 1000.0
        vi = int(np.argmin(np.linalg.norm(A - tv, axis=1)))
        dv = (B[vi] - A[vi]) * 1000
        print("VQ (%.1f,%.1f,%.1f) -> v%d disp %.2f vec(%.2f,%.2f,%.2f) w=%s" % (
            tgt[0], tgt[1], tgt[2], vi, np.linalg.norm(dv), dv[0], dv[1], dv[2],
            " ".join("%s:%.2f" % t for t in describe(vi))))
    try:
        import os
        if os.path.exists("/tmp/bl_disp.npz"):
            z = np.load("/tmp/bl_disp.npz")
            bp, bd = z["pos"], z["disp"]
            sel = bp[:, 2] < 250.0
            key = {}
            for i in np.nonzero(sel)[0]:
                key[(round(bp[i, 0], 1), round(bp[i, 1], 1), round(bp[i, 2], 1))] = i
            ds = (B - A) * 1000.0
            hit, err = 0, []
            for v in range(len(A)):
                if A[v][1] * 1000 > 250:      # glTF Y-up: 高度在 Y
                    continue
                k = (round(A[v][0] * 1000, 1), round(-A[v][2] * 1000, 1), round(A[v][1] * 1000, 1))
                j = key.get(k)
                if j is None:
                    continue
                hit += 1
                err.append(np.linalg.norm(ds[v] - np.array([bd[j][0], bd[j][2], -bd[j][1]])))
            if err:
                err = np.array(err)
                print("CMPDISP matched %d verts  max %.3f mm  p99 %.3f  mean %.4f" % (
                    hit, err.max(), np.percentile(err, 99), err.mean()))
    except Exception as ex:
        print("CMPDISP failed:", ex)
    print("ENGINE  max %.2f  p99 %.2f  p90 %.2f  p50 %.2f  >1mm:%d  n=%d" % (
        allinc.max(), np.percentile(allinc, 99), np.percentile(allinc, 90), np.percentile(allinc, 50),
        int((allinc > 1).sum()), allinc.size))


if __name__ == '__main__':
    main()
