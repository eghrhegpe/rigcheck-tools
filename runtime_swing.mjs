// runtime_swing.mjs — 逐帧甩测（轴 × 链 × 帧），只出原始表，判词由 Python 派生（四十九轮）
// 用法: node runtime_swing.mjs <file.vrm> <fps> <axis:x|z> <out.json> [seconds]
// 记录：每帧每 joint 摆角（相对 rest 四元数）+ 到腿 capsule 净距；每帧网格最大位移（center 空间）；
//       实际传入的 delta（秒）；该帧驱动角。判词一律从这张表派生，不手填。
import fs from 'fs';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { VRMLoaderPlugin } from '@pixiv/three-vrm';

const [file, fpsS, axis, out, secsS, partPrefix, centerName, capPrefix, capRS] = process.argv.slice(2);
const PREFIX = partPrefix && partPrefix !== '-' ? partPrefix : 'Torpedo';
const CENTER = centerName && centerName !== '-' ? centerName : 'DEF-spine.002';
const CAP = capPrefix && capPrefix !== '-' ? capPrefix : 'DEF-thigh';
const CAP_R = Number(capRS || 0.085);
const fps = Number(fpsS), seconds = Number(secsS || 2.0), dt = 1 / fps;
const buf = fs.readFileSync(file);
const loader = new GLTFLoader();
loader.register((p) => new VRMLoaderPlugin(p));
const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
const vrm = gltf.userData.vrm;
gltf.scene.updateMatrixWorld(true);
const V = () => new THREE.Vector3();
const find = (n) => gltf.scene.getObjectByName(n) || gltf.scene.getObjectByName(n.replace(/\./g, ''));
const center = find(CENTER);
const inv = new THREE.Matrix4();
const toC = (v) => { inv.copy(center.matrixWorld).invert(); return v.applyMatrix4(inv); };

const pick = [];
gltf.scene.traverse((o) => {
  if (!o.isSkinnedMesh) return;
  const bones = o.skeleton.bones.map((b) => b.name);
  const si = o.geometry.attributes.skinIndex, sw = o.geometry.attributes.skinWeight;
  for (let i = 0; i < si.count && pick.length < 400; i++) {
    let w = 0;
    for (let k = 0; k < 4; k++) {
      const b = bones[si.getComponent(i, k)];
      if (b && b.startsWith(PREFIX)) w += sw.getComponent(i, k);
    }
    if (w > 0.5) pick.push({ mesh: o, vi: i });
  }
});
const restP = pick.map(({ mesh, vi }) => toC(mesh.getVertexPosition(vi, V()).applyMatrix4(mesh.matrixWorld)).clone());
const joints = [...vrm.springBoneManager.joints];
const restQ = new Map(joints.map((j) => [j, j.bone.quaternion.clone()]));
const caps = [];
for (const side of ['L', 'R']) {
  const a = find(CAP + '.' + side), b = find(CAP.replace('thigh', 'shin') + '.' + side);
  if (a && b) caps.push([a, b, CAP_R]);
}
const segClear = (p, a, b, r) => {
  const A = a.clone(), B = b.clone();
  const ab = B.sub(A), ap = p.clone().sub(A);
  const u = Math.max(0, Math.min(1, ap.dot(ab) / ab.lengthSq()));
  return p.distanceTo(A.add(ab.multiplyScalar(u))) - r;
};
const hips = vrm.humanoid.getNormalizedBoneNode('hips');
const frames = Math.round(seconds * fps);
const angle = [], clear = [], meshDisp = [], drive = [];
for (let i = 0; i < frames; i++) {
  const t = i / fps;                       // 解析求值，不按帧号采样
  const ang = 0.6 * Math.sin(2 * Math.PI * 1.2 * t);
  hips.rotation[axis] = ang;
  drive.push(ang);
  vrm.update(dt);                          // delta 单位是秒
  gltf.scene.updateMatrixWorld(true);
  angle.push(joints.map((j) => j.bone.quaternion.angleTo(restQ.get(j)) * 180 / Math.PI));
  clear.push(joints.map((j) => {
    const tail = j.bone.localToWorld(new THREE.Vector3().copy(j.initialLocalChildPosition));
    return caps.length ? Math.min(...caps.map(([a, b, r]) => segClear(tail, a.getWorldPosition(V()), b.getWorldPosition(V()), r))) * 1000 : null;
  }));
  let md = 0;
  pick.forEach(({ mesh, vi }, k) => {
    const d = toC(mesh.getVertexPosition(vi, V()).applyMatrix4(mesh.matrixWorld)).distanceTo(restP[k]);
    if (d > md) md = d;
  });
  meshDisp.push(md * 1000);
}
const rep = {
  file, fps, axis, delta_sec: dt, frames,
  joints: joints.map((j) => j.bone.name),
  angle, clear, mesh_disp_mm: meshDisp, drive_rad: drive,
};
fs.writeFileSync(out, JSON.stringify(rep));
console.log(`RSWING prefix=${PREFIX} ${axis}@${fps} joints=${joints.length} frames=${frames} delta=${dt.toFixed(6)}s written=${out}`);
