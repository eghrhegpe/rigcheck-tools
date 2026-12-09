# -*- coding: utf-8 -*-
"""build_head_crop.py — 合成 W0b 送件的 head_crop（full / tight 两版）。

full  = face + 全部 hair + 12 features（整头/整发上下文）
tight = face + 头部发帽（hair 壳 bbox_min.y >= 0.83）+ 12 features（面部像素优先）
不做高度切分：face/hair 已是同源 9 组拆件；保留四边形与 UV。
"""
from __future__ import annotations
import argparse, hashlib, json, os
import numpy as np
from piece_texture import parse_obj, write_obj
import shell_key

BASE = os.path.join(os.path.dirname(__file__), '.work/trials/t3_shells/fanai_私服_weld_packed')
FEAT = os.path.join(os.path.dirname(__file__), '.work/trials/t3_features/b1_v2_features.obj')
OUTDIR = os.path.join(os.path.dirname(__file__), '.work/trials/t3_w0b/head_crop')

def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f: h.update(f.read())
    return h.hexdigest()

def cap_hair(V, F, y_min=0.70):
    G = []
    for vi, _ in F:
        for k in range(1, len(vi) - 1):
            G.append([vi[0], vi[k], vi[k + 1]])
    ss = shell_key.shells(V, np.asarray(G))
    keep_shell = {s['shell'] for s in ss if s['bbox_min'][1] >= y_min}
    # 面质心最近壳；壳是连通的，质心判属足够稳定
    out = []
    for f in F:
        c = V[f[0]].mean(0)
        j = min(range(len(ss)), key=lambda i: np.linalg.norm(ss[i]['centroid'] - c))
        if ss[j]['shell'] in keep_shell: out.append(f)
    return out

def build(mode, outpath):
    pieces = [('face', os.path.join(BASE, 'face.obj')), ('hair', os.path.join(BASE, 'hair.obj')), ('features', FEAT)]
    V_all, VT_all, F_all, stats, src_sha = [], [], [], [], {}
    vo = to = 0
    for name, path in pieces:
        V, VT, F = parse_obj(path)
        src_sha[name] = sha(path)
        if name == 'hair' and mode == 'tight':
            F = cap_hair(V, F)
        stats.append({'name': name, 'verts': int(len(V)), 'uvs': int(len(VT)), 'faces': int(len(F)),
                      'quads': int(sum(len(f[0]) == 4 for f in F)), 'tris': int(len(F) + sum(len(f[0]) == 4 for f in F))})
        V_all.append(V); VT_all.append(VT)
        F_all += [([i + vo for i in vi], [j + to for j in ti]) for vi, ti in F]
        vo += len(V); to += len(VT)
    V = np.vstack(V_all); VT = np.vstack(VT_all)
    os.makedirs(os.path.dirname(os.path.abspath(outpath)), exist_ok=True)
    n = write_obj(outpath, V, VT, F_all)
    body = open(outpath).read()
    hdr = [f'# W0b head_crop ({mode}): face + {"cap" if mode=="tight" else "full"} hair + b1_v2_features(12 shells)',
           '# quads preserved; no material slot, no vn']
    open(outpath, 'w').write('\n'.join(hdr) + '\n' + body)
    Vo, _, _ = parse_obj(outpath)
    bbox_min, bbox_max = Vo.min(0), Vo.max(0)
    fv = V_all[0]; fmin, fmax = fv.min(0), fv.max(0)
    # 正面相机沿 x，像平面为 z(横) × y(竖)；不是 x 宽
    face_frac = float((fmax[2]-fmin[2])/(bbox_max[2]-bbox_min[2]) * (fmax[1]-fmin[1])/(bbox_max[1]-bbox_min[1]))
    manifest = {'mode': mode, 'out': os.path.abspath(outpath), 'sha256': sha(outpath), 'bytes': os.path.getsize(outpath),
                'faces': int(n), 'verts': int(len(Vo)), 'uvs': int(len(parse_obj(outpath)[1])),
                'bbox_min': bbox_min.round(6).tolist(), 'bbox_max': bbox_max.round(6).tolist(),
                'pieces': stats, 'source_sha256': src_sha,
                'face_bbox_fraction_front': round(face_frac, 4),
                'projection_note': 'front camera along x; image axes z(width)/y(height)',
                'note': '无材质槽、无法线；tight 只裁发帽，不带脖子/衣领'}
    mpath = os.path.splitext(outpath)[0] + '_manifest.json'
    json.dump(manifest, open(mpath, 'w'), ensure_ascii=False, indent=2)
    return manifest

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=['full', 'tight', 'both'], default='both')
    a = ap.parse_args()
    ms = []
    if a.mode in ('full', 'both'): ms.append(build('full', os.path.join(OUTDIR, 'head_crop.obj')))
    if a.mode in ('tight', 'both'): ms.append(build('tight', os.path.join(OUTDIR, 'head_crop_tight.obj')))
    print(json.dumps(ms, ensure_ascii=False, indent=2))

if __name__ == '__main__': main()
