"""obj 侧体检（纯 Python，不起 Blender）。与 atlas_batch.py 同一套公式。

为什么单独一份：Blender 逐件 import 约 6 s/件，133 件要 13 分钟；
obj 是文本，numpy 直读 50 万顶点也在 1 s 内。公式与 atlas_batch 完全一致：
  焊接  round(pos/1e-5) → np.unique
  壳    core.topo.components(n_unique, 焊接后边)
  焊死  壳≥200 顶点 且 dmax>0.25 且 dmin<0.05
用法:
  python3 obj_scan.py <filelist.txt> <out.jsonl>
"""
import sys, os, json
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.topo import components  # noqa


def main():
    lst_p, out_p = sys.argv[1], sys.argv[2]
    paths = [l.strip() for l in open(lst_p, encoding="utf-8") if l.strip()]
    fh = open(out_p, "a", encoding="utf-8")

    for p in paths:
        row = dict(file=p, kind="obj")
        try:
            V, F, nvt = [], [], 0
            with open(p, "rb") as f:
                for ln in f:
                    if ln.startswith(b"v "):
                        s = ln.split()
                        V.append((float(s[1]), float(s[2]), float(s[3])))
                    elif ln.startswith(b"vt "):
                        nvt += 1
                    elif ln.startswith(b"f "):
                        ids = []
                        for tok in ln.split()[1:]:
                            a = tok.split(b"/")
                            ids.append(int(a[0]))
                        # 扇形三角化，保持顶点引用
                        for i in range(1, len(ids) - 1):
                            F.append((ids[0] - 1, ids[i] - 1, ids[i + 1] - 1))
            P = np.array(V, dtype=np.float64)
            F = np.array(F, dtype=np.int64)
            n = len(P)
            # 边（唯一边）
            E = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
            E = np.unique(np.sort(E, 1), axis=0)

            spans = P.max(0) - P.min(0)
            up = int(np.argmax(spans))
            rest = [i for i in range(3) if i != up]
            lat = rest[int(np.argmax([spans[i] for i in rest]))]
            H = float(spans[up])
            clat = (float(P[:, lat].max()) + float(P[:, lat].min())) / 2
            d = np.abs(P[:, lat] - clat) / H

            Q = np.round(P / 1e-5).astype(np.int64)
            _u, _idx, inv = np.unique(Q, axis=0, return_index=True, return_inverse=True)
            inv = inv.reshape(-1)
            n_u = int(inv.max() + 1)
            Ew = inv[E]
            lab, sz = components(n_u, Ew)
            lab = lab[inv]
            valid = int(sum(1 for x in sz if x >= 10))
            welded = 0
            for c, s in enumerate(sz):
                if s < 200:
                    continue
                m = lab == c
                if d[m].max() > 0.25 and d[m].min() < 0.05:
                    welded += 1
            row.update(verts=n, polys=len(F), objs=1, H=round(H, 4),
                       uv=bool(nvt > 0), uv_islands=-1,
                       uniq_pos=n_u, seam_dup=int(n - n_u),
                       shells=int(len(sz)), shells_valid=valid, debris=int(len(sz) - valid),
                       arm_maxd=round(float(d.max()), 4), welded_shells=welded,
                       max_shell_share=round(max(sz) / n_u, 4) if len(sz) else 0.0)
        except Exception as ex:
            row["error"] = "%s: %s" % (type(ex).__name__, str(ex)[:80])
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()
    print("OBJSCAN done %d" % len(paths))


if __name__ == "__main__":
    main()
