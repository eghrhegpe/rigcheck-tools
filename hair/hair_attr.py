"""hair 归属规则（ANG 可配置，默认 50°）。语义见 docs/1128。"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "tools", "uv"))  # 跨族：uv_peek
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "shell"))  # 跨族：shell_slice（2026-12-13 建 shell/ 族后补）
import os, sys, json, math, argparse
import shell_slice, uv_peek
import numpy as np
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from paths_hash import REPO_ROOT  # noqa: E402  仓库根唯一事实源
from collections import defaultdict

def run(src, out, ANG=50.0, big=0.15, zback=-0.02, ymin=0.85):
    obj=shell_slice.read_obj(src)
    fv=[[int(t.split('/')[0]) for t in f] for f in obj['faces']]
    fvt=[[(int(t.split('/')[1]) if len(t.split('/'))>1 and t.split('/')[1] else None) for t in f] for f in obj['faces']]
    st,lab,remap=shell_slice.shell_stats(obj['verts'],obj['faces'])
    roots,_=uv_peek.uv_island_labels(fv,fvt,obj['vts'],len(obj['verts']),remap)
    g=defaultdict(list)
    for fi in range(len(fv)): g[roots[fi][0]].append(fi)
    def S(fis):
        vs=set()
        for fi in fis: vs.update(fv[fi])
        P=np.array([obj['verts'][v-1] for v in vs])
        return dict(f=len(fis),y0=float(P[:,1].min()),y1=float(P[:,1].max()),
                    cy=float(P[:,1].mean()),cx=float(P[:,0].mean()),cz=float(P[:,2].mean()),P=P)
    def ang(P):
        P=P-P.mean(0)
        if len(P)<4: return 90.0
        w,V=np.linalg.eigh(np.cov(P.T)); ax=V[:,np.argmax(w)]
        return math.degrees(math.acos(min(1,abs(ax[1])/(np.linalg.norm(ax)+1e-12))))
    isl={r:S(f) for r,f in g.items()}
    parts={}; split=[]
    for r,d in isl.items():
        if d['y1']-d['y0']>big and d['y0']<ymin<=d['y1']: split.append(r)
    top=[r for r,d in isl.items() if r not in split and d['cy']>=ymin and d['cz']<zback]
    top_y0=min((isl[r]['y0'] for r in top),default=ymin)
    drape=[r for r,d in isl.items() if r not in split and r not in top and d['cy']<ymin
           and ang(isl[r]['P'])<=ANG and d['y1']>=top_y0 and d['cy']>=0.45]
    for r in split:
        d=isl[r]
        hp=sum(1 for fi in g[r] if np.mean([obj['verts'][v-1][1] for v in fv[fi]])>=ymin)
        parts[r]=dict(role="split_by_y",faces=d['f'],hair_part=hp,torso_part=d['f']-hp)
    for r in top: parts[r]=dict(role="hair_top",faces=isl[r]['f'])
    for r in drape:
        review="pending_front_check" if isl[r]['cz']>=0 else None
        parts[r]=dict(role="hair_drape",faces=isl[r]['f'],angle=round(ang(isl[r]['P']),1),
                      **({"review":review} if review else {}))
    unr=[r for r,d in isl.items() if r not in parts and d['cy']>=0.60 and d['f']>=40]
    for r in unr: parts[r]=dict(role="unresolved",faces=isl[r]['f'])
    hair_faces=sum(isl[r]['f'] for r in top)+sum(isl[r]['f'] for r in drape)+sum(parts[r]['hair_part'] for r in split)
    dump=dict(ANG=ANG,islands_total=len(isl),
              hair_islands=len(top)+len(drape)+len(split),
              hair_faces=hair_faces,
              hair_ids=sorted(top+drape+split),
              pending_front=[r for r in drape if isl[r]['cz']>=0],
              parts={str(k):v for k,v in parts.items()})
    write_json(out, dump, indent=1)
    print("ANG",ANG,"islands",len(isl),"hair_islands",dump['hair_islands'],
          "hair_faces",hair_faces,"pending",dump['pending_front'])
    for r in split: print(f"  split {r} {parts[r]['faces']}f hair{parts[r]['hair_part']} torso{parts[r]['torso_part']}")
    for r in drape: print(f"  drape {r} {parts[r]['faces']}f ang{parts[r]['angle']} cz{isl[r]['cz']*100:.1f} review{parts[r].get('review')}")
    print("  unresolved",len(unr),sum(isl[r]['f'] for r in unr))
    return dump

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--src',default=os.environ.get('RIGCHECK_HAIR_SRC') or str(REPO_ROOT / '.work/unicorn_bind_4k_2026-12-07/uni_body_m.obj'))
    ap.add_argument('--out',default=os.environ.get('RIGCHECK_HAIR_OUT') or str(REPO_ROOT / '.work/unicorn_bind_4k_2026-12-07/parts.json'))
    ap.add_argument('--ang',type=float,default=50.0)
    a=ap.parse_args(); run(a.src,a.out,a.ang)
