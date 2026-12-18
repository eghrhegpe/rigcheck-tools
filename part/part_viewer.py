# AI生成
"""part_viewer.py — 把 proxy + reconciled 打成一个单文件只读审查页（P2-lite）

    python3 _rigcheck/part/part_viewer.py <x.obj> --reconciled <r.json> --html <out.html>

设计口径（docs/907）：
  * 只做「审查证据」，不做编辑：页面上不提供改语义的按钮，只提供查看/隔离/切换模式/Pick 面号。
  * 渲染用纯软件光栅（Canvas 2D + 画家算法），不用 three.js——单文件离线可开，也不引入
    「导入后三角化」的第二套索引；每个三角形都带 `source_face_id`，点选直接回原始面号。
  * 邻接/边界用**焊接后顶点号**算，避免 UV 缝合处冒出假边界（与 G1 口径一致）。
  * 数据内联（base64 二进制数组），不依赖 fetch，file:// 直接打开。
"""
from __future__ import annotations

import base64
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "part"))
from proc_io import read_json  # noqa: E402
import part_manifest as PM  # noqa: E402
import part_review as RV  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, load_obj_faces, repo_rel  # noqa: E402


def _b64(arr_bytes):
    return base64.b64encode(arr_bytes).decode("ascii")


def _face_texture_colors(obj, faces):
    """按 UV 质心采 basecolor，得到每面一个近似颜色（3 字节/面）。

    审查页只有 Canvas 2D 画家算法，没有贴图管线；纯灰模看不住「这是袜口/鞋带/木底/腿」。
    每面一个平均色足够在 x-ray 下辨认表面语义，也不引入第二套索引。
    返回 None 表示没有贴图或解析失败，调用方退回灰模。
    """
    p = Path(obj)
    mtl = None
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("mtllib "):
            mtl = p.parent / line.split(None, 1)[1].strip()
            break
    tex = None
    if mtl and mtl.exists():
        for line in mtl.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith("map_Kd"):
                cand = mtl.parent / line.split()[-1]
                if cand.exists():
                    tex = cand
                break
    if tex is None:
        return None
    try:
        from PIL import Image
        im = Image.open(tex).convert("RGB")
    except Exception:
        return None
    W, H = im.size
    px = im.load()

    uvs, vt_of_faces = [], []
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("vt "):
            parts = line.split()
            uvs.append((float(parts[1]), float(parts[2])))
        elif line.startswith("f "):
            vt_of_faces.append([(int(t.split("/")[1]) - 1) if len(t.split("/")) >= 2 and t.split("/")[1] else -1
                                for t in line.split()[1:]])

    out = bytearray()
    for i, idx in enumerate(faces):
        vt = vt_of_faces[i] if i < len(vt_of_faces) else []
        if len(vt) != len(idx) or any(v < 0 or v >= len(uvs) for v in vt):
            out += b"\x80\x80\x80"
            continue
        u = sum(uvs[j][0] for j in vt) / len(vt)
        v = sum(uvs[j][1] for j in vt) / len(vt)
        x = min(W - 1, max(0, int((u % 1.0) * W)))
        y = min(H - 1, max(0, int((1.0 - (v % 1.0)) * H)))
        out += bytes(px[x, y])
    return bytes(out) if len(out) == len(faces) * 3 else None


def build_payload(obj, rec):
    nv, (xs, ys, zs), faces, remap, _nq = load_obj_faces(obj)
    f2r = RV.region_map(rec)
    regions = [{"region_id": r["region_id"], "semantic": r["semantic"],
                "status": (r.get("evidence") or {}).get("review_status"),
                "count": r["face_count"], "shells": r["shells"],
                "color": c} for r, c in zip(rec["regions"], RV.PALETTE * 8)]
    UNK = "region_unknown"
    rid_idx = {r["region_id"]: i for i, r in enumerate(regions) if r["region_id"] != UNK}
    is_unk = [r["region_id"] == UNK for r in regions]
    for r, u in zip(regions, is_unk):
        r["unknown_slot"] = u

    # 三角化（扇形）但保留 tri → 原始面号，绝不让面号丢失
    tris, tri_src = [], []
    for fi, idx in enumerate(faces):
        if len(idx) < 3:
            continue
        v0 = idx[0]
        for k in range(1, len(idx) - 1):
            tris += [v0 - 1, idx[k] - 1, idx[k + 1] - 1]
            tri_src.append(fi)

    # 边界边：用焊接后顶点号建面邻接，region 不同的边才算边界
    edge_owner = {}
    for fi, idx in enumerate(faces):
        w = [remap[v] for v in idx]
        for k in range(len(w)):
            a, b = w[k], w[(k + 1) % len(w)]
            if a == b:
                continue
            key = (a, b) if a < b else (b, a)
            edge_owner.setdefault(key, []).append(fi)
    border = []
    for (a, b), owners in edge_owner.items():
        if len(owners) == 2 and f2r.get(owners[0]) != f2r.get(owners[1]):
            border += [a - 1, b - 1]
        elif len(owners) > 2:
            border += [a - 1, b - 1]

    verts = array_f(verts_flat(xs, ys, zs))
    fcol = _face_texture_colors(obj, faces)
    return {
        "meta": {
            "asset": repo_rel(obj),
            "sha": PM.sha256_of(obj)[:12],
            "sha256": PM.sha256_of(obj),
            "candidate_version": str((rec.get("params") or {}).get("candidate_version")
                                     or rec.get("candidate_version") or "unversioned"),
            "faces": len(faces),
            "unknown": (len(faces) - sum(1 for i in range(len(faces)) if rid_idx.get(f2r.get(i)) is not None)),
            "attributed": sum(1 for i in range(len(faces)) if rid_idx.get(f2r.get(i)) is not None),
            "vertices": nv,
            "tris": len(tri_src),
            "border_edges": len(border) // 2,
            "regions": regions,
            "weld_mm": 10 ** (3 - 4),
            "tex_colored": bool(fcol),
        },
        "V": _b64(verts), "T": _b64(array_u32(tris)), "S": _b64(array_u32(tri_src)),
        "R": _b64(array_u16([rid_idx.get(f2r.get(i), 0xffff) for i in range(len(faces))])),
        "C": _b64(fcol) if fcol else "",
        "B": _b64(array_u32(border)),
    }


def array_f(vals):
    return struct.pack("<%df" % len(vals), *vals)


def array_u32(vals):
    return struct.pack("<%dI" % len(vals), *vals)


def array_u16(vals):
    return struct.pack("<%dH" % len(vals), *vals)


def verts_flat(xs, ys, zs):
    out = []
    for x, y, z in zip(xs, ys, zs):
        out += [x, y, z]
    return out


def render_html(payload) -> str:
    meta = json.dumps(payload["meta"], ensure_ascii=False)
    return (_TEMPLATE
            .replace("__META__", meta)
            .replace("__V__", payload["V"])
            .replace("__T__", payload["T"])
            .replace("__S__", payload["S"])
            .replace("__R__", payload["R"])
            .replace("__B__", payload["B"])
            .replace("__C__", payload.get("C") or "")
            .replace("__PRE__", json.dumps(payload.get("preload") or {}, ensure_ascii=False)))


_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>GSD · Region Review</title>
<style>
*{box-sizing:border-box}html,body{height:100%}body{margin:0;font:13px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif;color:#222;background:#ece9e2}
#wrap{display:flex;height:100vh}
#left{flex:1;position:relative;min-width:0}
canvas{display:block;width:100%;height:100%;cursor:grab}
#left.drag canvas{cursor:grabbing}
#hud{position:absolute;left:14px;top:12px;background:rgba(255,255,255,.92);border:1px solid #d8d3c7;border-radius:8px;padding:8px 10px;max-width:56%}
#hud b{font-size:13px}#hud .m{color:#666;font-size:11px;margin-top:2px}
#modes{position:absolute;left:14px;bottom:14px;display:flex;gap:6px;flex-wrap:wrap;max-width:60%}
#modes button,#views button{font:12px/1 inherit;padding:7px 9px;border:1px solid #c9c3b6;background:#fffdf8;border-radius:7px;cursor:pointer}
#modes button.on{background:#2b2b2b;color:#fff;border-color:#2b2b2b}
#views{position:absolute;right:14px;bottom:14px;display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end;max-width:46%}
#side{width:340px;background:#1f1f22;color:#e8e6e1;padding:16px;overflow:auto}
#side h1{font-size:14px;margin:0 0 2px}#side .sub{color:#9b988f;font-size:11px;margin-bottom:10px}
.chip{display:inline-block;font-size:10px;padding:2px 6px;border-radius:4px;background:#3a3a40;margin-left:6px;color:#cfccc3}
#legend{display:flex;flex-direction:column;gap:6px;margin:8px 0 12px}
.row{display:flex;align-items:center;gap:8px;padding:7px 8px;border-radius:8px;background:#28282c;cursor:pointer;border:1px solid #28282c}
.row:hover{border-color:#4a4a52}.row.on{border-color:#8d8a84;background:#303036}
.sw{width:10px;height:10px;border-radius:50%;flex:0 0 10px}
.row .nm{font-size:12px}.row .cnt{margin-left:auto;color:#8f8c83;font-size:11px}
#info{background:#26262b;border:1px solid #33333a;border-radius:9px;padding:10px}
#info.small{min-height:110px}
#info table{width:100%;border-collapse:collapse;font-size:12px}
#info td{padding:2px 0;color:#cfccc3}#info td:first-child{color:#8f8c83;width:88px}
#note{color:#8f8c83;font-size:11px;margin-top:10px}
</style></head><body>
<div id="wrap">
  <div id="left">
    <canvas id="c"></canvas>
    <div id="hud"><b>GSD · Region Review</b><span class="chip" id="draftchip">DRAFT</span>
      <div class="m" id="meta"></div><div class="m" id="vis"></div></div>
    <div id="modes"></div>
    <div id="views"></div>
  </div>
  <div id="side">
    <h1>Region 清单</h1><div class="sub" id="sha"></div>
    <div id="legend"></div>
    <div id="info" class="small"><div style="color:#8f8c83">点网格或清单查看证据</div></div>
    <div id="note">审查 + 选择模式：本页不写文件；选择模式只产出原始面号集合，导出 Override JSON 由 CLI 校验后落盘。</div>
  </div>
</div>
<script>
const META = __META__;
const PRE = __PRE__;
const B64 = {V:"__V__",T:"__T__",S:"__S__",R:"__R__",B:"__B__",C:"__C__"};
function dec(s){const b=atob(s),u=new Uint8Array(b.length);for(let i=0;i<b.length;i++)u[i]=b.charCodeAt(i);return u}
const V=new Float32Array(dec(B64.V).buffer);
const T=new Uint32Array(dec(B64.T).buffer);
const S=new Uint32Array(dec(B64.S).buffer);
const R=new Uint16Array(dec(B64.R).buffer);
const B=new Uint32Array(dec(B64.B).buffer);
/* 每面贴图近似色（3 字节/面），只有审查页需要区分材质时才用 */
const FC=(B64.C? dec(B64.C) : null);
const FCSS=new Array(FC? FC.length/3 : 0);
if(FC){ for(let i=0;i<FCSS.length;i++){ const r=FC[i*3],g=FC[i*3+1],b=FC[i*3+2];
  FCSS[i]='rgb('+r+','+g+','+b+')'; } }
function faceColor(fi){ return FCSS.length? FCSS[fi] : '#8d8a84'; }
/* 压暗版贴图色：背景表面用，保留色相便于认材质 */
function faceColorDim(fi,k){
  if(!FCSS.length) return '#6e6b66';
  const r=Math.round(FC[fi*3]*0.5*k*1.6), g=Math.round(FC[fi*3+1]*0.5*k*1.6), b=Math.round(FC[fi*3+2]*0.5*k*1.6);
  return 'rgb('+Math.min(255,r)+','+Math.min(255,g)+','+Math.min(255,b)+')';
}
const REG=META.regions;

let bb=[1e9,1e9,1e9,-1e9,-1e9,-1e9];
for(let i=0;i<V.length;i+=3)for(let k=0;k<3;k++){const v=V[i+k];if(v<bb[k])bb[k]=v;if(v>bb[k+3])bb[k+3]=v}
const CEN=[(bb[0]+bb[3])/2,(bb[1]+bb[4])/2,(bb[2]+bb[5])/2];
const DIM=Math.max(bb[3]-bb[0],bb[4]-bb[1],bb[5]-bb[2])||1;

const cv=document.getElementById('c'),ctx=cv.getContext('2d');
let yaw=0,pitch=0,zoom=1,mode='region',sel=-1,pickT=-1;
/* 选择模式：只存原始面号，不生成第二套索引；Proxy 的拓扑/三角化/顶点顺序一律冻结 */
const SEL=new Set((PRE.preselect||[])); let selHide=false;
const REF=new Set((PRE.reference||[]));
if(SEL.size) mode='select';
const MODES=[['region','Region 分区'],['border','Region 边界'],['isolate','单区隔离'],['unknown','只看 UNKNOWN'],['flat','灰模'],['select','选择模式'],['inspect','单面检查']];
/* 视角按「相机所在的轴」命名，不猜哪个方向算「正面」（不同资产朝向不同，猜错就会把左右判反） */
const VIEWS=[['+X',-Math.PI/2,0],['−X',Math.PI/2,0],['+Z',0,0],['−Z',Math.PI,0],['+Y 顶',0,Math.PI/2],['−Y 底',0,-Math.PI/2],['透视',-0.45,-0.32]];

document.getElementById('meta').textContent =
  META.asset.split('/').slice(-1)[0]+' · 面 '+META.faces+' / 三角 '+META.tris+
  ' / 已认领 '+META.attributed+' / UNKNOWN '+META.unknown+' / 边界边 '+META.border_edges;
document.getElementById('sha').textContent='sha '+META.sha+' · 顶点 '+META.vertices;

function calcYmin(){let m=1e9;for(let i=1;i<V.length;i+=3){if(V[i]<m)m=V[i];}return m===1e9?0:m;}
function resize(){const dpr=Math.min(devicePixelRatio||1,2);cv.width=Math.max(1,cv.clientWidth*dpr);cv.height=Math.max(1,cv.clientHeight*dpr);ctx.setTransform(dpr,0,0,dpr,0,0);draw()}
addEventListener('resize',resize);

function proj(i){
  const x=V[i*3]-CEN[0],y=V[i*3+1]-CEN[1],z=V[i*3+2]-CEN[2];
  const cy=Math.cos(yaw),sy=Math.sin(yaw);
  const x1=x*cy+z*sy, z1=-x*sy+z*cy;
  const cp=Math.cos(pitch),sp=Math.sin(pitch);
  const y2=y*cp-z1*sp, z2=y*sp+z1*cp;
  return [x1,y2,z2];
}
let SC=1,OX=0,OY=0;
let FOCUS=-1, FOCUS_NB=new Set(), FOCUS_NB2=new Set(), PATCH=new Set(), PANX=0, PANY=0;
let XRAY=true, showPatch=true, showRing=true, LOCAL=null;   /* 单面检查：X-ray 开=焦点叠画置顶；关=参与正常遮挡排序 */
let YMIN=0;
/* 面邻接：按三角边建一次（单面检查要同时显示"这个面和它挨着的面"） */
let NB=null;
function buildNB(){
  const em=new Map();
  for(let t=0;t<T.length/3;t++){
    const v=[T[t*3],T[t*3+1],T[t*3+2]];
    for(let k=0;k<3;k++){
      const a=v[k],b=v[(k+1)%3],key=a<b?a*262144+b:b*262144+a;
      const cur=em.get(key);
      if(cur===undefined) em.set(key,t);
      else if(cur>=0){ em.set(key,-1); NB===null; }
    }
  }
  NB=new Map();
  const key2=new Map();
  for(let t=0;t<T.length/3;t++){
    const v=[T[t*3],T[t*3+1],T[t*3+2]];
    for(let k=0;k<3;k++){
      const a=v[k],b=v[(k+1)%3],key=a<b?a*262144+b:b*262144+a;
      if(!key2.has(key)) key2.set(key,[]);
      key2.get(key).push(t);
    }
  }
  for(const [,ts] of key2){
    if(ts.length!==2) continue;
    const f0=S[ts[0]], f1=S[ts[1]];
    if(f0===f1) continue;
    if(!NB.has(f0)) NB.set(f0,new Set()); NB.get(f0).add(f1);
    if(!NB.has(f1)) NB.set(f1,new Set()); NB.get(f1).add(f0);
  }
}

function vis(fi){
  if(mode==='select') return selHide ? SEL.has(fi) : true;
  const ri=R[fi];
  if(mode==='unknown') return ri===0xffff;
  if(mode==='isolate'&&sel>=0) return ri===sel;
  return true;
}
function draw(){
  const W=cv.clientWidth,H=cv.clientHeight;
  SC=Math.min(W,H)/DIM*0.86*zoom; OX=W/2+PANX*SC; OY=H/2+PANY*SC;
  ctx.fillStyle='#f4f1ea';ctx.fillRect(0,0,W,H);
  const n=T.length/3, cache=new Array(n), order=[];
  for(let t=0;t<n;t++){
    const p0=proj(T[t*3]),p1=proj(T[t*3+1]),p2=proj(T[t*3+2]);
    cache[t]=[OX+p0[0]*SC,OY-p0[1]*SC,OX+p1[0]*SC,OY-p1[1]*SC,OX+p2[0]*SC,OY-p2[1]*SC,(p0[2]+p1[2]+p2[2])/3];
    order.push(t);
  }
  order.sort((a,b)=>cache[a][6]-cache[b][6]);
  let nv=0;
  for(const t of order) if(vis(S[t])) nv++;
  const vb=document.getElementById('vis');
  if(vb) vb.textContent='可见 '+nv+' / '+n+' 三角';
  ctx.lineJoin='round';
  for(const t of order){
    if(!vis(S[t])) continue;
    const c=cache[t], fi=S[t], ri=R[fi];
    if(mode==='inspect'){
      /* 焦点面最后单画（实色+白描边）；这里画其余表面，X-ray 开关决定半透明还是实体 */
      if(fi===FOCUS) continue;
      if(LOCAL && !LOCAL.has(fi)) continue;   /* 局部裁剪：只保留 28mm 内表面 */
      const k=shade(triNormal(t));
      ctx.globalAlpha = XRAY? 0.34 : 1;
      if(FOCUS_NB.has(fi)){ ctx.fillStyle = XRAY? 'rgba(240,192,74,0.50)' : '#f0c24a'; }
      else if(FCSS.length){ ctx.fillStyle=faceColorDim(fi, XRAY?1.45:1.0); }
      else { const g=Math.round(70+70*k); ctx.fillStyle='rgb('+g+','+g+','+(g-4)+')'; }
    } else if(mode==='select'){
      const on=SEL.has(fi), ref=REF.has(fi);
      ctx.globalAlpha = on?1:(selHide?0:0.16);
      ctx.fillStyle = on?'#e8873d':(ref?'#5f8fc4':(selHide?'#000':(ri===0xffff?'#8d8a84':REG[ri].color)));
    } else {
      ctx.fillStyle = (mode==='flat'||mode==='border') ? '#d3cdbf' : (ri===0xffff?'#8d8a84':REG[ri].color);
    }
    ctx.beginPath();ctx.moveTo(c[0],c[1]);ctx.lineTo(c[2],c[3]);ctx.lineTo(c[4],c[5]);ctx.closePath();ctx.fill();
  }
  ctx.globalAlpha=1;
  if(mode==='inspect'&&FOCUS>=0){
    /* 证据增强：10mm 斑块只做淡底（可关）→ 1 环只描边 → 焦点面实色填充 + 白描边 */
    if(showPatch){
      for(const t of order){
        if(!PATCH.has(S[t])||S[t]===FOCUS) continue;
        const c=cache[t];
        ctx.globalAlpha=0.10; ctx.fillStyle='#4f8f5c';
        ctx.beginPath();ctx.moveTo(c[0],c[1]);ctx.lineTo(c[2],c[3]);ctx.lineTo(c[4],c[5]);ctx.closePath();ctx.fill();
      }
    }
    if(showRing){
      for(const t of order){
        if(!FOCUS_NB.has(S[t])) continue;
        const c=cache[t];
        ctx.globalAlpha=1; ctx.strokeStyle='#e0a92c'; ctx.lineWidth=1.6;
        ctx.beginPath();ctx.moveTo(c[0],c[1]);ctx.lineTo(c[2],c[3]);ctx.lineTo(c[4],c[5]);ctx.closePath();ctx.stroke();
      }
    }
    for(const t of order){
      if(S[t]!==FOCUS) continue;
      const c=cache[t];
      ctx.globalAlpha=1; ctx.fillStyle='#e5271b';
      ctx.beginPath();ctx.moveTo(c[0],c[1]);ctx.lineTo(c[2],c[3]);ctx.lineTo(c[4],c[5]);ctx.closePath();ctx.fill();
      ctx.strokeStyle='#fff'; ctx.lineWidth=2.2; ctx.stroke();
    }
    const ct=faceCentroid(FOCUS);
    if(ct){
      const p=proj(0); /* placeholder */
      const pp=projPoint(ct);
      const sx=OX+pp[0]*SC, sy=OY-pp[1]*SC;
      ctx.fillStyle='#c0392b'; ctx.beginPath(); ctx.arc(sx,sy,4,0,7); ctx.fill();
      ctx.strokeStyle='#fff'; ctx.lineWidth=2; ctx.stroke();
    }
  }
  if(nv===0){
    ctx.fillStyle='#6b6862';ctx.font='13px sans-serif';ctx.textAlign='center';
    ctx.fillText('当前模式筛掉了全部 '+n+' 个三角（无可见面）',W/2,H/2);
    ctx.textAlign='start';
  }
  if(mode==='inspect'&&FOCUS>=0){
    /* 10 mm 比例尺：模型单位为米 */
    const barPx=0.010*SC;
    if(barPx>8&&barPx<W*0.6){
      const bx=18, by=H-26;
      ctx.strokeStyle='#3a3a3a'; ctx.lineWidth=2;
      ctx.beginPath(); ctx.moveTo(bx,by); ctx.lineTo(bx+barPx,by);
      ctx.moveTo(bx,by-5); ctx.lineTo(bx,by+5);
      ctx.moveTo(bx+barPx,by-5); ctx.lineTo(bx+barPx,by+5); ctx.stroke();
      ctx.fillStyle='#3a3a3a'; ctx.font='11px sans-serif'; ctx.fillText('10 mm',bx+barPx+6,by+4);
    }
  }
  if(mode==='border'||mode==='isolate'){
    ctx.strokeStyle=mode==='border'?'rgba(34,34,34,.55)':'rgba(196,58,48,.9)';ctx.lineWidth=1;
    ctx.beginPath();
    for(let k=0;k<B.length;k+=2){
      if(mode==='isolate'&&sel>=0){
        const f0=edgeOwner(B[k],B[k+1]); if(f0<0||R[f0]!==sel) continue;
      }
      const p=proj(B[k]),q=proj(B[k+1]);
      ctx.moveTo(OX+p[0]*SC,OY-p[1]*SC);ctx.lineTo(OX+q[0]*SC,OY-q[1]*SC);
    }
    ctx.stroke();
  }
}
/* 边界边归属：只用于「单区隔离」时只画该区的边界；取先出现的邻接面 */
let EDGE_OWNER=null;
function edgeOwner(a,b){
  if(!EDGE_OWNER){
    EDGE_OWNER=new Map();
    for(let t=0;t<T.length/3;t++){
      const v=[T[t*3],T[t*3+1],T[t*3+2]];
      for(let k=0;k<3;k++){
        const x=v[k],y=v[(k+1)%3],key=x<y?x+','+y:y+','+x;
        if(!EDGE_OWNER.has(key)) EDGE_OWNER.set(key,S[t]);
      }
    }
  }
  return EDGE_OWNER.has(a< b?a+','+b:b+','+a)?EDGE_OWNER.get(a<b?a+','+b:b+','+a):-1;
}

/* —— 交互：拖拽旋转 / 滚轮缩放 —— */
let drag=false,lx=0,ly=0,moved=0;
cv.addEventListener('mousedown',e=>{drag=true;lx=e.clientX;ly=e.clientY;moved=0;document.getElementById('left').classList.add('drag')});
addEventListener('mouseup',e=>{
  document.getElementById('left').classList.remove('drag');
  if(drag&&moved<4) pick(e);
  drag=false;
});
addEventListener('mousemove',e=>{
  if(!drag) return;
  moved+=Math.abs(e.clientX-lx)+Math.abs(e.clientY-ly);
  yaw+=(e.clientX-lx)*0.012; pitch+=(e.clientY-ly)*0.012;
  pitch=Math.max(-Math.PI/2,Math.min(Math.PI/2,pitch));
  lx=e.clientX;ly=e.clientY;draw();
});
cv.addEventListener('wheel',e=>{e.preventDefault();zoom*=Math.exp(-e.deltaY*0.0012);zoom=Math.max(0.25,Math.min(8,zoom));draw()},{passive:false});

/* 面法线（世界坐标），用于局部表面明暗，让曲面起伏可读 */
function triNormal(t){
  const a=T[t*3],b=T[t*3+1],c=T[t*3+2];
  const ux=V[b*3]-V[a*3],uy=V[b*3+1]-V[a*3+1],uz=V[b*3+2]-V[a*3+2];
  const vx=V[c*3]-V[a*3],vy=V[c*3+1]-V[a*3+1],vz=V[c*3+2]-V[a*3+2];
  let nx=uy*vz-uz*vy, ny=uz*vx-ux*vz, nz=ux*vy-uy*vx;
  const L=Math.hypot(nx,ny,nz)||1; return [nx/L,ny/L,nz/L];
}
/* 光随相机走：朝屏幕左上前方打光 */
function shade(n){
  const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
  let lx=-0.45,ly=0.55,lz=0.70;
  let x1=lx*cy+lz*sy, z1=-lx*sy+lz*cy;
  let y2=ly*cp-z1*sp, z2=ly*sp+z1*cp;
  const d=Math.abs(n[0]*x1+n[1]*y2+n[2]*z2);
  return 0.35+0.65*d;
}
/* 面质心缓存：一张表算一次，之后 O(1)。单面检查要按距离筛面，逐个重扫 6 万三角会卡死。 */
let CENT=null;
function buildCent(){
  const n=META.faces; CENT=new Float32Array(n*3);
  const cnt=new Uint32Array(n);
  for(let t=0;t<T.length/3;t++){
    const fi=S[t];
    for(let k=0;k<3;k++){ const i=T[t*3+k];
      CENT[fi*3]+=V[i*3]; CENT[fi*3+1]+=V[i*3+1]; CENT[fi*3+2]+=V[i*3+2]; cnt[fi]+=1; }
  }
  for(let f=0;f<n;f++){ const c=cnt[f]||1; CENT[f*3]/=c; CENT[f*3+1]/=c; CENT[f*3+2]/=c; }
}
function faceCentroid(fi){
  if(!CENT) buildCent();
  return [CENT[fi*3],CENT[fi*3+1],CENT[fi*3+2]];
}
function inspectFace(fi, close){
  if(!NB) buildNB();
  FOCUS=fi; FOCUS_NB=NB.get(fi)||new Set();
  FOCUS_NB2=new Set();
  PATCH=buildPatch(fi,0.010);
  LOCAL=localSet(fi,0.028);   /* 只画 28mm 内的表面：否则几万面叠加半透明会糊成一片 */   /* 10mm 局部斑块：人类判读需要一定面积的连续表面 */
  FOCUS_NB2=new Set();
  for(const g of PATCH) if(g!==fi&&!FOCUS_NB.has(g)) FOCUS_NB2.add(g);
  mode='inspect'; syncModes();
  const c=faceCentroid(fi);
  if(c){
    const p=projPoint(c);
    PANX=-p[0]; PANY=p[1];   /* 屏幕 y 向下，proj 的 y 向上，符号相反 */
    if(close){
      /* 自适应：让「检查面 + 邻接面」的包围盒约占画面 22%，既看得清局部也留得住上下文 */
      const box=localBox(fi);
      if(box){
        const d=Math.hypot(box[3]-box[0],box[4]-box[1],box[5]-box[2])||0.004;
        zoom=Math.max(2,Math.min(60, 0.55*DIM/(0.86*d)));
      }
    }
  }
  const b=document.getElementById('info'); b.classList.remove('small');
  const nb=[...FOCUS_NB].sort((x,y)=>x-y);
  const c0=faceCentroid(fi);
  if(!YMIN) YMIN=calcYmin();
  const hm=c0? (c0[1]-YMIN)*1000 : 0;
  b.innerHTML='<table>'+
   '<tr><td>检查面</td><td><b>'+fi+'</b>（0-based 原始面号）</td></tr>'+
   '<tr><td>高度</td><td>'+hm.toFixed(1)+' mm（相对最低点）</td></tr>'+
   '<tr><td>1 环邻接</td><td>'+(nb.length?nb.length+' 面：'+nb.slice(0,10).join(' ')+(nb.length>10?' …':''):'无（孤面/边界）')+'</td></tr>'+
   '<tr><td>10mm 斑块</td><td>'+PATCH.size+' 面（浅绿，含 1 环）</td></tr>'+
   '<tr><td>颜色</td><td>红=当前面 · 深绿=1 环 · 浅绿=10mm 斑块 · 橙半透明=候选集 · 蓝半透明=v2</td></tr>'+
   '<tr><td>操作</td><td>拖拽旋转 · 滚轮缩放 · Esc 退出</td></tr></table>';
  draw();
}
function buildPatch(fi,R){
  const c=faceCentroid(fi); if(!c) return new Set();
  const out=new Set([fi]); const q=[fi];
  while(q.length){
    const g=q.shift();
    for(const h of (NB.get(g)||new Set())){
      if(out.has(h)) continue;
      const hc=faceCentroid(h); if(!hc) continue;
      if(Math.hypot(hc[0]-c[0],hc[1]-c[1],hc[2]-c[2])>R) continue;
      out.add(h); q.push(h);
    }
  }
  return out;
}
function localSet(fi,R){
  if(!CENT) buildCent();
  const c=faceCentroid(fi), n=META.faces, R2=R*R;
  const out=new Set();
  for(let f=0;f<n;f++){
    const dx=CENT[f*3]-c[0], dy=CENT[f*3+1]-c[1], dz=CENT[f*3+2]-c[2];
    if(dx*dx+dy*dy+dz*dz<=R2) out.add(f);
  }
  out.add(fi);
  return out;
}
function localBox(fi){
  let mn=[1e9,1e9,1e9], mx=[-1e9,-1e9,-1e9], hit=false;
  const want=(g)=>g===fi||PATCH.has(g);
  for(let t=0;t<T.length/3;t++){
    if(!want(S[t])) continue;
    for(let k=0;k<3;k++){ const i=T[t*3+k];
      for(let a=0;a<3;a++){ const x=V[i*3+a]; if(x<mn[a])mn[a]=x; if(x>mx[a])mx[a]=x; }
      hit=true;
    }
  }
  return hit?[mn[0],mn[1],mn[2],mx[0],mx[1],mx[2]]:null;
}
function projPoint(v){
  const x=v[0]-CEN[0],y=v[1]-CEN[1],z=v[2]-CEN[2];
  const cy=Math.cos(yaw),sy=Math.sin(yaw);
  const x1=x*cy+z*sy, z1=-x*sy+z*cy;
  const cp=Math.cos(pitch),sp=Math.sin(pitch);
  const y2=y*cp-z1*sp;
  return [x1,y2];
}

function pick(e){
  const r=cv.getBoundingClientRect(), mx=e.clientX-r.left, my=e.clientY-r.top;
  let best=-1,bd=-1e9;
  for(let t=0;t<T.length/3;t++){
    if(!vis(S[t])) continue;
    const p0=proj(T[t*3]),p1=proj(T[t*3+1]),p2=proj(T[t*3+2]);
    const ax=OX+p0[0]*SC,ay=OY-p0[1]*SC,bx=OX+p1[0]*SC,by=OY-p1[1]*SC,cx2=OX+p2[0]*SC,cy2=OY-p2[1]*SC;
    if(mx<Math.min(ax,bx,cx2)-1||mx>Math.max(ax,bx,cx2)+1||my<Math.min(ay,by,cy2)-1||my>Math.max(ay,by,cy2)+1) continue;
    /* 重心坐标判定 + 按重心插值出「该像素处的深度」——用三角形质心深度会让大三角在重叠处判错远近 */
    const den=(by-cy2)*(ax-cx2)+(cx2-bx)*(ay-cy2);
    if(Math.abs(den)<1e-12) continue;
    const w0=((by-cy2)*(mx-cx2)+(cx2-bx)*(my-cy2))/den;
    const w1=((cy2-ay)*(mx-cx2)+(ax-cx2)*(my-cy2))/den;
    const w2=1-w0-w1;
    if(w0<-1e-9||w1<-1e-9||w2<-1e-9) continue;
    const dep=w0*p0[2]+w1*p1[2]+w2*p2[2];
    if(dep>bd){bd=dep;best=t}
  }
  if(best<0){                       /* 点到空处：必须清空面板，否则会留着上一次的面号当成本次结果 */
    pickT=-1; sel=-1;
    const b=document.getElementById('info'); b.classList.add('small');
    b.innerHTML='<div style="color:#8f8c83">此处没有面（背景或镂空）。面板已清空，勿把上一次读数当本次。</div>';
    markRows(); draw(); return;
  }
  pickT=best; const fi=S[best], ri=R[fi];
  if(mode==='select'){
    const drop=e.altKey;   /* Shift=加选（默认），Alt=减选 */
    if(drop) SEL.delete(fi); else SEL.add(fi);
    showSel(fi,drop);
    draw(); return;
  }
  if(mode==='inspect'){      /* 单面检查：点哪个面就聚焦哪个面 */
    inspectFace(fi,true); markRows(); return;
  }
  sel=(ri===0xffff)?-1:ri;
  showFace(fi,ri); markRows(); draw();
}
function showFace(fi,ri){
  const box=document.getElementById('info'); box.classList.remove('small');
  const r=ri===0xffff?null:REG[ri];
  box.innerHTML='<table>'+
   '<tr><td>原始面号</td><td>'+fi+'（0-based，来自 source_faces）</td></tr>'+
   '<tr><td>region</td><td>'+(r?r.region_id:'region_unknown')+'</td></tr>'+
   '<tr><td>semantic</td><td>'+(r?r.semantic:'unknown')+'</td></tr>'+
   '<tr><td>复核状态</td><td>'+(r?(r.status||'—'):'—')+'</td></tr>'+
   '<tr><td>face_count</td><td>'+(r?r.count:'—')+'</td></tr>'+
   '<tr><td>关联壳</td><td>'+(r?r.shells.join(', '):'—')+'</td></tr>'+
   '<tr><td>资产 sha</td><td>'+META.sha+'</td></tr></table>';
}
function showSel(fi,drop){
  const b=document.getElementById('info'); b.classList.remove('small');
  const ids=[...SEL].sort((a,b)=>a-b);
  b.innerHTML='<table>'+
   '<tr><td>本次</td><td>'+(fi<0?'（无操作）':((drop?'减选':'加选')+' 面 '+fi))+'</td></tr>'+
   '<tr><td>选中面数</td><td id="selcnt">'+ids.length+'</td></tr>'+
   '<tr><td>面号范围</td><td>'+(ids.length?ids[0]+' … '+ids[ids.length-1]:'—')+'</td></tr>'+
   '<tr><td>资产 sha</td><td>'+META.sha+'</td></tr></table>'+
   '<div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap">'+
   '<button id="ovcopy">复制 Override JSON</button>'+
   '<button id="ovclear">清空选择</button>'+
   '<button id="ovhide">'+(selHide?'显示全部':'只看选中')+'</button></div>'+
   '<div style="color:#8f8c83;font-size:11px;margin-top:6px">点击=加选，Alt 点击=减选，Shift 点击=加选；Esc 清空并退出选择模式</div>';
  document.getElementById('ovclear').onclick=()=>{SEL.clear();showSel(-1,false);draw()};
  document.getElementById('ovhide').onclick=()=>{selHide=!selHide;showSel(-1,false);draw()};
  document.getElementById('ovcopy').onclick=()=>overrideText();
}
function overrideText(){
  const ov={source_sha256:META.sha256,candidate_version:META.candidate_version,
            selected_face_ids:[...SEL].sort((a,b)=>a-b),
            boundary_method:'manual_face_selection',boundary_evidence:[],boundary_confidence:'pending'};
  const txt=JSON.stringify(ov,null,1);
  if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(txt)}
  const b=document.getElementById('info');
  b.innerHTML='<div style="font-size:11px;color:#8f8c83">已生成（并尝试复制）· 面 '+SEL.size+'</div>'+
              '<textarea style="width:100%;height:190px;margin-top:6px;font:11px/1.4 monospace" spellcheck="false">'+txt+'</textarea>';
}
function showRegion(i){
  const r=REG[i],box=document.getElementById('info');box.classList.remove('small');
  box.innerHTML='<table>'+
   '<tr><td>region</td><td>'+r.region_id+'</td></tr>'+
   '<tr><td>semantic</td><td>'+r.semantic+'</td></tr>'+
   '<tr><td>复核状态</td><td>'+(r.status||'—')+'</td></tr>'+
   '<tr><td>面数</td><td>'+r.count+'</td></tr>'+
   '<tr><td>壳数</td><td>'+r.shells.length+'</td></tr>'+
   '<tr><td>关联壳</td><td>'+(r.shells.slice(0,6).join(', ')+(r.shells.length>6?' …':'')||'—')+'</td></tr>'+
   '<tr><td>资产 sha</td><td>'+META.sha+'</td></tr></table>';
}
/* 清单 */
const legend=document.getElementById('legend');
REG.forEach((r,i)=>{
  const d=document.createElement('div');d.className='row';d.dataset.i=i;
  d.innerHTML='<span class="sw" style="background:'+(r.semantic==='unknown'?'#8d8a84':r.color)+'"></span>'+
    '<span class="nm">'+r.region_id+' · '+r.semantic+'</span><span class="cnt">'+r.count+'</span>';
  d.onclick=()=>{
    if(r.unknown_slot){sel=-1;mode='unknown'}else{sel=i;mode='isolate'}
    markRows();syncModes();if(r.unknown_slot){boxHint()}else{showRegion(i)};draw()
  };
  legend.appendChild(d);
});
function markRows(){[...legend.children].forEach(d=>d.classList.toggle('on',+d.dataset.i===sel))}
/* 模式按钮 */
const mb=document.getElementById('modes');
MODES.forEach(([k,label])=>{
  const b=document.createElement('button');b.textContent=label;b.dataset.k=k;
  b.onclick=()=>{mode=k;if(k!=='isolate'){sel=-1;markRows()};syncModes();draw()};
  mb.appendChild(b);
});
function syncModes(){[...mb.children].forEach(b=>b.classList.toggle('on',b.dataset.k===mode))}
/* 视角按钮 */
const vb=document.getElementById('views');
VIEWS.forEach(([label,y,p])=>{
  const b=document.createElement('button');b.textContent=label;
  b.onclick=()=>{yaw=y;pitch=p;if(mode!=='inspect') zoom=1;draw()};
  vb.appendChild(b);
});
addEventListener('keydown',e=>{
  if(e.key==='Escape'){sel=-1;if(mode==='select'){SEL.clear()}FOCUS=-1;FOCUS_NB=new Set();PANX=0;PANY=0;mode='region';markRows();syncModes();draw()}
  if(e.key==='x'||e.key==='X'){XRAY=!XRAY;draw()}
  if(e.key==='u'||e.key==='U'){mode='unknown';syncModes();draw()}
  if(e.key==='b'||e.key==='B'){mode='border';syncModes();draw()}
});
function boxHint(){const b=document.getElementById('info');b.classList.add('small');
  b.innerHTML='<div style="color:#8f8c83">UNKNOWN 面：未认领，任何语义都还没落。这些面现在是灰的。</div>'}

/* —— 只读测试钩子（供 Playwright 夹具取坐标/断言状态；不提供任何改状态入口） —— */
window.__gsd = {
  mode: () => mode,
  selection: () => [...SEL].sort((a,b)=>a-b),
  visibleFaces: () => { const s=new Set(); for(let t=0;t<T.length/3;t++) if(vis(S[t])) s.add(S[t]); return [...s].sort((a,b)=>a-b); },
  /* 某原始面首个三角的重心 → 客户端坐标（CSS px）；用于夹具确定点击位置 */
  project: (fi) => {
    const r = cv.getBoundingClientRect();
    for(let t=0;t<T.length/3;t++){
      if(S[t]!==fi) continue;
      const p0=proj(T[t*3]),p1=proj(T[t*3+1]),p2=proj(T[t*3+2]);
      const cx=(p0[0]+p1[0]+p2[0])/3, cy=(p0[1]+p1[1]+p2[1])/3;
      return {x: r.left + OX + cx*SC, y: r.top + OY - cy*SC};
    }
    return null;
  },
  /* 只读拾取：与 pick() 同一套三角/深度判据，但不改选择状态 */
  inspect: (fi, close=true) => { inspectFace(fi, close); return {face:fi, neighbors:[...FOCUS_NB].sort((a,b)=>a-b)}; },
  inspectNeighbors: () => [...FOCUS_NB].sort((a,b)=>a-b),
  focus: () => FOCUS,
  pickClient: (cx, cy) => {
    const r = cv.getBoundingClientRect(), mx = cx - r.left, my = cy - r.top;
    let best=-1, bd=-1e9;
    for(let t=0;t<T.length/3;t++){
      if(!vis(S[t])) continue;
      const p0=proj(T[t*3]),p1=proj(T[t*3+1]),p2=proj(T[t*3+2]);
      const ax=OX+p0[0]*SC, ay=OY-p0[1]*SC, bx=OX+p1[0]*SC, by=OY-p1[1]*SC, cx2=OX+p2[0]*SC, cy2=OY-p2[1]*SC;
      if(mx<Math.min(ax,bx,cx2)-1||mx>Math.max(ax,bx,cx2)+1||my<Math.min(ay,by,cy2)-1||my>Math.max(ay,by,cy2)+1) continue;
      const den=(by-cy2)*(ax-cx2)+(cx2-bx)*(ay-cy2);
      if(Math.abs(den)<1e-12) continue;
      const w0=((by-cy2)*(mx-cx2)+(cx2-bx)*(my-cy2))/den;
      const w1=((cy2-ay)*(mx-cx2)+(ax-cx2)*(my-cy2))/den;
      const w2=1-w0-w1;
      if(w0<-1e-9||w1<-1e-9||w2<-1e-9) continue;
      const dep=w0*p0[2]+w1*p1[2]+w2*p2[2];
      if(dep>bd){bd=dep;best=t}
    }
    return best<0 ? -1 : S[best];
  },
  canvasRect: () => { const r = cv.getBoundingClientRect(); return {left:r.left, top:r.top, width:r.width, height:r.height}; },
};
syncModes();
resize();
</script>
</body></html>"""


def main(argv=None) -> int:
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(__doc__)
        return 0
    obj = argv[0]
    rec = json.loads(Path(argv[argv.index("--reconciled") + 1]).read_text(encoding="utf-8"))
    out = Path(argv[argv.index("--html") + 1])
    payload = build_payload(obj, rec)
    import part_override as OV
    nf = payload["meta"]["faces"]
    sha = payload["meta"]["sha256"]
    pre = {}
    for flag, key in (("--reference", "reference"), ("--preselect", "preselect")):
        if flag in argv:
            ovp = Path(argv[argv.index(flag) + 1])
            ov = read_json(ovp)
            # 候选面集不是 override：没有 boundary_method，走独立校验（12-15 裁决）
            if "candidate_source" in ov and "boundary_method" not in ov:
                errs = OV.validate_candidate(ov, face_count=nf, source_sha256=sha)
            else:
                errs = OV.validate(ov, face_count=nf, source_sha256=sha)
            if errs:
                raise SystemExit(f"[VIEWER] {flag} 拒绝：" + " ".join(errs))
            pre[key] = OV.final_faces(ov)
    payload["preload"] = pre
    html = render_html(payload)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    m = payload["meta"]
    print(f"[VIEWER] {m['faces']} 面 / {m['tris']} 三角 / {m['border_edges']} 边界边 → {out} "
          f"({out.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
