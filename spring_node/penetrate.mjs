// penetrate.mjs — 网格级穿插：蒙皮后的头发顶点是否落进躯干壳内（three 侧，含弹簧模拟）
// 用法：NODE_OPTIONS=--import=<shim> node penetrate.mjs <vrm> [hair件前缀] [torso件前缀] [Head角度]
// 为什么必须做这一层：collider 只推骨，骨在体外不等于发丝片在体外（实测 6/6 骨余量 11.3mm，
// 而网格仍有 700+ 顶点在躯干内）。Blender 侧的 hair_cross 量的是刚性姿态，量不到弹簧结果。
import fs from 'node:fs'; import path from 'node:path'; import { fileURLToPath } from 'node:url';
const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(HERE, '..', '..');
const M = process.env.RIGCHECK_SPRING_NODE_DEPS || path.join(REPO_ROOT, '.work', 'spring_node_deps', 'node_modules');
const THREE = await import(path.join(M,'three','build','three.module.js'));
const { GLTFLoader } = await import(path.join(M,'three','examples','jsm','loaders','GLTFLoader.js'));
const { VRMLoaderPlugin } = await import(path.join(M,'@pixiv','three-vrm','lib','three-vrm.module.js'));
const [FILE, MI, TI, POSE] = [process.argv[2], process.argv[3]||'tripo_part_0', process.argv[4]||'tripo_part_4', process.argv[5]||'45'];
const buf=fs.readFileSync(FILE);
const loader=new GLTFLoader(); loader.register(p=>new VRMLoaderPlugin(p));
const gltf=await new Promise((res,rej)=>loader.parse(buf.buffer.slice(buf.byteOffset,buf.byteOffset+buf.byteLength),'',res,rej));
const vrm=gltf.userData.vrm; vrm.scene.updateMatrixWorld(true);
if(vrm.humanoid) vrm.humanoid.autoUpdateHumanBones=false;
const byName={}; vrm.scene.traverse(o=>{byName[o.name]=o;});
// 找 mesh：node 名可能带 .001 之类
function findMesh(tag){ let hit=null; vrm.scene.traverse(o=>{ if(!hit && o.isMesh && o.name.startsWith(tag)) hit=o; }); return hit; }
const hair=findMesh(MI), torso=findMesh(TI);
console.log('MESH hair='+hair?.name+' skinned='+!!hair?.isSkinnedMesh+' torso='+torso?.name+' faces='+(torso?.geometry.index?torso.geometry.index.count/3:torso.geometry.attributes.position.count/3));
// 躯干世界三角
const tg=torso.geometry, tp=tg.attributes.position, idx=tg.index? tg.index.array:null;
const M4=torso.matrixWorld;
const tris=idx? idx.length/3 : tp.count/3;
const ray=new THREE.Raycaster();
const A=new THREE.Vector3(), B=new THREE.Vector3(), C=new THREE.Vector3(), d=new THREE.Vector3(1,0,0);
// 用三个顶点构造三角形做射线计数（Raycaster 需要 BufferGeometry，直接对 origin 计数太慢）
// 改：用 torso 的 geometry 建一次 Raycaster（three 会自建 BVH? 没有，但可接受）
function inside(p){
  let hits=0; const o=p.clone();
  for(let k=0;k<16;k++){
    ray.set(o, d); ray.far=10;
    const hit=ray.intersectObject(torso,false);
    if(!hit.length) break;
    const h=hit.find(x=>x.distance>1e-6);
    if(!h) break;
    hits++; o.copy(h.point).addScaledVector(d,1e-5);
  }
  return hits%2===1;
}
function step(n){for(let i=0;i<n;i++){vrm.update(1/60); vrm.scene.updateMatrixWorld(true);}}
function count(tag){
  const v=new THREE.Vector3(); let n=0, tot=0; const ins=[];
  const si=hair.geometry.attributes.skinIndex, sw=hair.geometry.attributes.skinWeight;
  const boneHit = (hair.isSkinnedMesh && si && sw && hair.skeleton) ? {} : null;
  const pos=hair.geometry.attributes.position;
  for(let i=0;i<pos.count;i++){
    v.fromBufferAttribute(pos,i);
    if(hair.isSkinnedMesh) hair.applyBoneTransform(i,v);
    v.applyMatrix4(hair.matrixWorld);
    // 粗筛：躯干 bbox
    tot++;
    if(inside(v)){ n++; ins.push(v.clone()); if(boneHit) {
      // 必须用 getX/getY/getZ/getW：属性可能是 InterleavedBufferAttribute，
      // getComponent(i*4+k) 在交错布局下取到的是别的顶点的分量（实测全命中同一个骨名）。
      const W=[sw.getX(i),sw.getY(i),sw.getZ(i),sw.getW(i)];
      const I=[si.getX(i),si.getY(i),si.getZ(i),si.getW(i)];
      let best=-1,bi=0; for(let k=0;k<4;k++){ if(W[k]>best){best=W[k];bi=I[k];} }
      const nm=hair.skeleton.bones[bi]?.name||('#'+bi);
      boneHit[nm]=(boneHit[nm]||0)+1;
    } }
  }
  const hist=(sel)=>{const b={}; ins.forEach(p=>{const k=(Math.floor(sel(p)*100)/100).toFixed(2); b[k]=(b[k]||0)+1;});
    return Object.entries(b).sort((a,b)=>b[1]-a[1]).slice(0,5).map(([k,v])=>k+':'+v).join(' ');};
  console.log(tag+' hair_verts='+tot+' inside_torso='+n+' ('+(100*n/tot).toFixed(1)+'%)'
    +' y['+hist(p=>p.y)+'] x['+hist(p=>p.x)+'] z['+hist(p=>p.z)+']'
    +(boneHit? ' bones['+Object.entries(boneHit).sort((a,b)=>b[1]-a[1]).slice(0,5).map(([k,v])=>k+':'+v).join(' ')+']' : ''));
}
step(90); count('REST  ');
byName['Head'].quaternion.copy(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1,0,0),Number(POSE)*Math.PI/180));
step(90); count('HEAD'+POSE+' ');
