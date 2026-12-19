# -*- coding: utf-8 -*-
"""build_head_crop.py — 合成 W0b 送件的 head_crop（full / tight 两版）。

full  = face + 全部 hair + 12 features（整头/整发上下文）
tight = face + 头部发帽（hair 壳 bbox_min.y >= 0.83）+ 12 features（面部像素优先）
不做高度切分：face/hair 已是同源 9 组拆件；保留四边形与 UV。
"""
from __future__ import annotations
# architecture: 工具下沉到 tools/rig 后，把工具仓根放回 sys.path 供根级公共层 import。
import os as _arch_os, sys as _arch_sys
_ARCH_ROOT = _arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.abspath(__file__))))
if _ARCH_ROOT not in _arch_sys.path:
    _arch_sys.path.insert(0, _ARCH_ROOT)
from pathlib import Path
from paths_hash import sha256_file as _sha256_file   # 文件摘要唯一实现
import argparse, json, os
import numpy as np
from tools.part.piece_texture import parse_obj, write_obj
from shell import shell_key
from rigcheck_util import write_json  # noqa: E402

BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), '.work/trials/t3_shells/fanai_私服_weld_packed')
FEAT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), '.work/trials/t3_features/b1_v2_features.obj')
OUTDIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), '.work/trials/t3_w0b/head_crop')

cap_hair = shell_key.cap_top      # 唯一实现在 shell_key.cap_top（原两处同名不同大小写副本）

def build(mode, outpath):
    pieces = [('face', os.path.join(BASE, 'face.obj')), ('hair', os.path.join(BASE, 'hair.obj')), ('features', FEAT)]
    V_all, VT_all, F_all, stats, src_sha = [], [], [], [], {}
    vo = to = 0
    for name, path in pieces:
        V, VT, F = parse_obj(path)
        src_sha[name] = _sha256_file(path)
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
    body = Path(outpath).read_text(encoding="utf-8")
    hdr = [f'# W0b head_crop ({mode}): face + {"cap" if mode=="tight" else "full"} hair + b1_v2_features(12 shells)',
           '# quads preserved; no material slot, no vn']
    with open(outpath, 'w', encoding="utf-8") as _wf_out:
        _wf_out.write('\n'.join(hdr) + '\n' + body)
    Vo, _, _ = parse_obj(outpath)
    bbox_min, bbox_max = Vo.min(0), Vo.max(0)
    fv = V_all[0]; fmin, fmax = fv.min(0), fv.max(0)
    # 正面相机沿 x，像平面为 z(横) × y(竖)；不是 x 宽
    face_frac = float((fmax[2]-fmin[2])/(bbox_max[2]-bbox_min[2]) * (fmax[1]-fmin[1])/(bbox_max[1]-bbox_min[1]))
    manifest = {'mode': mode, 'out': os.path.abspath(outpath), 'sha256': _sha256_file(outpath), 'bytes': os.path.getsize(outpath),
                'faces': int(n), 'verts': int(len(Vo)), 'uvs': int(len(parse_obj(outpath)[1])),
                'bbox_min': bbox_min.round(6).tolist(), 'bbox_max': bbox_max.round(6).tolist(),
                'pieces': stats, 'source_sha256': src_sha,
                'face_bbox_fraction_front': round(face_frac, 4),
                'projection_note': 'front camera along x; image axes z(width)/y(height)',
                'note': '无材质槽、无法线；tight 只裁发帽，不带脖子/衣领'}
    mpath = os.path.splitext(outpath)[0] + '_manifest.json'
    write_json(mpath, manifest, indent=2)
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
