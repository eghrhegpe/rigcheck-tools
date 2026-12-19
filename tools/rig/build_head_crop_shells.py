# -*- coding: utf-8 -*-
"""build_head_crop_shells.py — 头皮肤切件 + face/hair/features 原壳合成。

body.obj 是单个全身壳，用 split_head_body 切出上半；再把切件从 Blender 轴
(x,z,-y) 转回源轴 (x,-z,y)。face/hair/features 用 9 组原 OBJ，不切，
所以 12 个 feature 壳保持原面数，shell_key 可复算。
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

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BASE = os.path.join(ROOT, '.work/trials/t3_shells/fanai_私服_weld_packed')
BODY_HEAD = os.path.join(ROOT, '.work/trials/t3_w0b/body_cut/head_part.obj')
FEAT = os.path.join(ROOT, '.work/trials/t3_features/b1_v2_features.obj')
OUTDIR = os.path.join(ROOT, '.work/trials/t3_w0b/head_crop')

hair_cap = shell_key.cap_top    # 同上：唯一实现在 shell_key.cap_top

def build(mode, outpath):
    pieces=[]; stats=[]; src_sha={}; V_all=[]; VT_all=[]; F_all=[]; vo=to=0
    # 1 body head，轴回转
    Vb,VTb,Fb=parse_obj(BODY_HEAD)
    Vs=np.column_stack([Vb[:,0],-Vb[:,2],Vb[:,1]])
    pieces.append(('body_head',Vs,VTb,Fb)); src_sha['body_head']=_sha256_file(BODY_HEAD)
    # 2 face / hair / features
    for name in ['face','hair','features']:
        path=FEAT if name=='features' else os.path.join(BASE,name+'.obj')
        V,VT,F=parse_obj(path); src_sha[name]=_sha256_file(path)
        if name=='hair' and mode=='tight': F=hair_cap(V,F)
        pieces.append((name,V,VT,F))
    for name,V,VT,F in pieces:
        stats.append({'name':name,'verts':int(len(V)),'uvs':int(len(VT)),'faces':int(len(F)),
                      'quads':int(sum(len(f[0])==4 for f in F)),
                      'tris':int(len(F)+sum(len(f[0])==4 for f in F))})
        V_all.append(V); VT_all.append(VT)
        F_all += [([i+vo for i in vi],[j+to for j in ti]) for vi,ti in F]
        vo+=len(V); to+=len(VT)
    V=np.vstack(V_all); VT=np.vstack(VT_all)
    os.makedirs(os.path.dirname(os.path.abspath(outpath)),exist_ok=True)
    n=write_obj(outpath,V,VT,F_all)
    body=Path(outpath).read_text(encoding="utf-8")
    hdr=[f'# W0b head_crop_shells ({mode}): body_head + face + {mode} hair + b1_v2_features(12 shells)',
         '# body_head transformed back to source axes (x,-z,y); features not cut']
    with open(outpath,'w', encoding="utf-8") as _wf_out:
        _wf_out.write('\n'.join(hdr)+'\n'+body)
    Vo,_,_=parse_obj(outpath); bmin,bmax=Vo.min(0),Vo.max(0)
    fv=V_all[0]; fmin,fmax=fv.min(0),fv.max(0)
    # 正面沿 x，像平面 z(横)/y(竖)
    frac=float((fmax[2]-fmin[2])/(bmax[2]-bmin[2])*(fmax[1]-fmin[1])/(bmax[1]-bmin[1]))
    man={'mode':mode,'out':os.path.abspath(outpath),'sha256':_sha256_file(outpath),'bytes':os.path.getsize(outpath),
         'faces':int(n),'verts':int(len(Vo)),'uvs':int(len(parse_obj(outpath)[1])),
         'bbox_min':bmin.round(6).tolist(),'bbox_max':bmax.round(6).tolist(),
         'pieces':stats,'source_sha256':src_sha,'face_bbox_fraction_front':round(frac,4),
         'projection_note':'front along x; image z(width)/y(height)',
         'note':'12 features 未切；body_head 只取上半，无全身；无材质槽、无法线（write_obj 不写）'}
    write_json(os.path.splitext(outpath)[0] + '_manifest.json', man, indent=2)
    return man

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--mode',choices=['tight','full','both'],default='both'); a=ap.parse_args()
    ms=[]
    if a.mode in ('tight','both'): ms.append(build('tight',os.path.join(OUTDIR,'head_crop_shells.obj')))
    if a.mode in ('full','both'): ms.append(build('full',os.path.join(OUTDIR,'head_crop_shells_fullhair.obj')))
    print(json.dumps(ms,ensure_ascii=False,indent=2))

if __name__=='__main__': main()
