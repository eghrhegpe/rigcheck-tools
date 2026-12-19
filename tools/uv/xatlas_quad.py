"""xatlas 对照：四边面 OBJ（三角化后）跑 xatlas 0.0.11，量占用/重叠/密度。

依赖系统 python3.12（xatlas 装在 ~/.local），不能用 bpyenv。
    python3 xatlas_quad.py <quad.obj>
"""
# architecture: 工具下沉到 tools/uv 后，把工具仓根放回 sys.path 供根级公共层 import。
import os as _arch_os, sys as _arch_sys
_ARCH_ROOT = _arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.abspath(__file__))))
if _ARCH_ROOT not in _arch_sys.path:
    _arch_sys.path.insert(0, _ARCH_ROOT)
import sys, json, numpy as np
import xatlas

def load(path):
    vs=[]; faces=[]
    for line in open(path, errors="ignore", encoding="utf-8"):
        if line.startswith("v "):
            vs.append([float(x) for x in line.split()[1:4]])
        elif line.startswith("f "):
            idx=[int(t.split("/")[0])-1 for t in line.split()[1:]]
            for k in range(1, len(idx)-1):
                faces.append([idx[0], idx[k], idx[k+1]])
    return np.array(vs, dtype=np.float32), np.array(faces, dtype=np.uint32)


def main():
    path = sys.argv[1]
    V, F = load(path)
    print("XA in verts", len(V), "tris", len(F))
    vmapping, indices, uvs = xatlas.parametrize(V, F.astype(np.uint32))
    uv = np.array(uvs, dtype=np.float64)
    idx = np.array(indices, dtype=np.int64).reshape(-1, 3)
    Vnew = V[np.array(vmapping, dtype=np.int64)].astype(np.float64)
    print("XA out verts", len(uv), "tris", len(idx))

    # 三角形 UV 面积 / 3D 面积
    def areas(tri_idx):
        a3, a2 = [], []
        for tri in tri_idx:
            p = Vnew[tri]
            a3.append(np.linalg.norm(np.cross(p[1]-p[0], p[2]-p[0]))/2)
            q = uv[tri]
            a2.append(abs((q[1][0]-q[0][0])*(q[2][1]-q[0][1])-(q[2][0]-q[0][0])*(q[1][1]-q[0][1]))/2)
        return np.array(a3), np.array(a2)

    A3, A2 = areas(idx)
    m = (A3 > 1e-12) & (A2 > 1e-14)
    r = (A2[m]/A3[m])**0.5
    r = r/np.median(r)
    p95, p99 = np.percentile(r, [95, 99])
    n = 512
    occ = np.zeros((n, n), dtype=np.int16)
    Q = uv[idx] * (n-1)
    for tri in Q:
        x, y = tri[:,0], tri[:,1]
        ar = (x[1]-x[0])*(y[2]-y[0])-(x[2]-x[0])*(y[1]-y[0])
        if abs(ar) < 1e-9: continue
        x0, x1 = max(0,int(np.floor(x.min()))), min(n-1,int(np.ceil(x.max())))
        y0, y1 = max(0,int(np.floor(y.min()))), min(n-1,int(np.ceil(y.max())))
        if x1 < x0 or y1 < y0: continue
        gx, gy = np.meshgrid(np.arange(x0,x1+1), np.arange(y0,y1+1))
        w0 = ((x[1]-gx)*(y[2]-gy)-(x[2]-gx)*(y[1]-gy))/ar
        w1 = ((x[2]-gx)*(y[0]-gy)-(x[0]-gx)*(y[2]-gy))/ar
        w2 = 1-w0-w1
        hit = (w0>=-1e-6)&(w1>=-1e-6)&(w2>=-1e-6)
        occ[gy[hit], gx[hit]] += 1
    cov = float((occ>0).mean()); ov = int((occ>=2).sum())
    print(f"XA RESULT cover={cov*100:.1f}% overlap={ov} p95={p95:.2f} p99={p99:.2f} "
          f"zero_uv={(A2<1e-14).sum()}/{len(A2)}")


if __name__ == "__main__":
    main()
