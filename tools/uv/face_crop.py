"""face_crop.py — 量「脸（上部碎壳）」在贴图里实际占多少像素并裁图。

回收自 uv_conncomp_20261202（2026-12-03，docs/1008 §四）。判据：上部(>0.6 高度) 且面积 <0.5% 的壳=脸壳候选。：量「脸（上部碎壳）」在贴图里实际占多少像素，并裁图出来看。

用法: python -I face_crop.py <obj> <texture.jpg> [--out crop.png] [--json out.json]
"""

import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # -P 不把脚本目录放进 sys.path
from core import cli
from paths_hash import sha16_file  # noqa: E402  文件摘要唯一实现
import os, sys, json, math


def _shell_labels(verts, faces):
    import rigcheck_util  # noqa: E402
    nv = len(verts)
    # 0.1mm 焊接（round4 量化）
    qmap, remap = {}, {}
    for i, (x, y, z) in enumerate(verts, 1):
        key = (round(x, 4), round(y, 4), round(z, 4))
        qmap.setdefault(key, i); remap[i] = qmap[key]

    # 壳
    parent = list(range(nv+1))
    for vi, _ in faces:
        base = remap.get(vi[0], vi[0])
        for v in vi[1:]:
            rigcheck_util.uf_union(parent, base, remap.get(v, v))
    shell_lab = {}
    for v in range(1, nv+1):
        r = rigcheck_util.uf_find(parent, remap.get(v, v))
        shell_lab.setdefault(r, len(shell_lab))
    return parent, remap, shell_lab


def _collect_triangles(verts, faces, shell_state):
    from collections import defaultdict
    import numpy as np
    import rigcheck_util
    parent, remap, shell_lab = shell_state
    nv = len(verts)
    P = np.array(verts)
    area = defaultdict(float); cen = defaultdict(lambda: [0.0,0.0,0.0,0])
    tris = []
    for vi, ti in faces:
        if len(ti) < 3 or any(t is None for t in ti): continue
        sh = shell_lab[rigcheck_util.uf_find(parent, remap.get(vi[0], vi[0]))]
        pts = [P[(v-1 if v>0 else nv+v)] for v in vi]
        for j in range(1, len(pts)-1):
            tris.append((vi[0], vi[j], vi[j+1], ti[0], ti[j], ti[j+1], sh))
            area[sh] += 0.5*float(np.linalg.norm(np.cross(pts[j]-pts[0], pts[j+1]-pts[0])))
        for p in pts:
            cen[sh][0]+=p[0]; cen[sh][1]+=p[1]; cen[sh][2]+=p[2]; cen[sh][3]+=1
    return P, area, cen, tris


def _face_shells(P, area, cen):
    import numpy as np
    tot = sum(area.values()) or 1
    lo = P.min(axis=0); hi = P.max(axis=0)
    ext = hi-lo; up = int(np.argmax(ext)); H = ext[up]; base_z = lo[up]
    face_shells = []
    for sh in area:
        c = cen[sh]
        z = c[up]/max(c[3],1)
        frac = (z-base_z)/H
        if frac > 0.6 and area[sh]/tot < 0.005:
            face_shells.append(sh)
    return face_shells


def _rasterize_faces(tris, face_shells, vts, TW, TH):
    import numpy as np
    nvt = len(vts)
    uvmin = [1e9, 1e9]; uvmax = [-1e9, -1e9]
    mask = np.zeros((TH, TW), dtype=bool)
    for (a, b, c, ta, tb, tc, sh) in tris:
        if sh not in face_shells: continue
        for t in (ta, tb, tc):
            u, v = vts[(t-1 if t>0 else nvt+t)]
            uvmin[0] = min(uvmin[0], u); uvmin[1] = min(uvmin[1], v)
            uvmax[0] = max(uvmax[0], u); uvmax[1] = max(uvmax[1], v)
        # 三角形像素数（近似）
        p = [(vts[(t-1 if t>0 else nvt+t)][0]*TW,
              (1-vts[(t-1 if t>0 else nvt+t)][1])*TH) for t in (ta, tb, tc)]
        x0=max(int(min(q[0] for q in p)),0); x1=min(int(max(q[0] for q in p))+1,TW)
        y0=max(int(min(q[1] for q in p)),0); y1=min(int(max(q[1] for q in p))+1,TH)
        if x1<=x0 or y1<=y0: continue
        xs=np.arange(x0,x1)+0.5; ys=np.arange(y0,y1)+0.5
        X,Y=np.meshgrid(xs,ys)
        d=(p[1][1]-p[2][1])*(p[0][0]-p[2][0])+(p[2][0]-p[1][0])*(p[0][1]-p[2][1])
        if abs(d)<1e-9: continue
        w0=((p[1][1]-p[2][1])*(X-p[2][0])+(p[2][0]-p[1][0])*(Y-p[2][1]))/d
        w1=((p[2][1]-p[0][1])*(X-p[2][0])+(p[0][0]-p[2][0])*(Y-p[2][1]))/d
        w2=1-w0-w1
        ins=(w0>=-1e-9)&(w1>=-1e-9)&(w2>=-1e-9)
        mask[y0:y1, x0:x1] |= ins
    return uvmin, uvmax, int(mask.sum())


def _build_result(obj, tex, size, scanned):
    from paths_hash import sha16_file
    TW, TH = size
    face_shells, area, tot, uvmin, uvmax, face_px = scanned
    return {
        "tool": "face_crop.py",
        "rev": 1,
        "src_sha": sha16_file(obj),
        "tex_sha": sha16_file(tex),
        "file": obj.split("/")[-1], "texture": tex.split("/")[-1], "tex_size": [TW, TH],
        "face_shells": sorted(face_shells), "face_shell_count": len(face_shells),
        "face_area3_share": round(sum(area[s] for s in face_shells)/tot, 5),
        "face_uv_bbox": [round(x,4) for x in uvmin] + [round(x,4) for x in uvmax],
        "face_tex_px": face_px,
        "face_tex_px_share": round(face_px/float(TW*TH), 6),
        "face_tex_px_at_4k": round(face_px*4, 0),
    }


def _save_crop(arr, size, bbox, out):
    from PIL import Image
    TW, TH = size
    uvmin, uvmax = bbox
    x0 = max(int(uvmin[0]*TW)-8, 0); x1 = min(int(uvmax[0]*TW)+8, TW)
    y0 = max(int((1-uvmax[1])*TH)-8, 0); y1 = min(int((1-uvmin[1])*TH)+8, TH)
    crop = arr[y0:y1, x0:x1]
    im2 = Image.fromarray(crop)
    im2 = im2.resize((im2.width*3, im2.height*3), Image.LANCZOS)  # 放大 3× 看细节
    im2.save(out)
    return im2.size


def main():
    argv = sys.argv
    import numpy as np
    from PIL import Image
    import rigcheck_util  # noqa: E402
    rigcheck_util.ensure_utf8_stdio()   # Windows 控制台打印 → 统一兜底
    from rigcheck_util import load_obj_vt, write_json  # OBJ v/vt/f 解析唯一实现（R43-F6 收敛）

    obj, tex = sys.argv[1], sys.argv[2]
    opt = cli.opt_in(argv)
    verts, vts, faces = load_obj_vt(obj)
    shell_state = _shell_labels(verts, faces)
    P, area, cen, tris = _collect_triangles(verts, faces, shell_state)
    tot = sum(area.values()) or 1
    face_shells = _face_shells(P, area, cen)

    # 脸壳的 UV 包围盒 + 像素数（在贴图分辨率下）
    img = Image.open(tex).convert("RGB")
    TW, TH = img.size
    arr = np.asarray(img)
    uvmin, uvmax, face_px = _rasterize_faces(tris, face_shells, vts, TW, TH)
    res = _build_result(obj, tex, (TW, TH),
                        (face_shells, area, tot, uvmin, uvmax, face_px))
    print(json.dumps(res, ensure_ascii=False, indent=1))

    jout = opt("--json")
    if jout:
        write_json(jout, res, indent=1)
        print("json →", jout)

    out = opt("--out")
    if out:
        size = _save_crop(arr, (TW, TH), (uvmin, uvmax), out)
        print("crop →", out, size)

if __name__ == "__main__":
    main()
