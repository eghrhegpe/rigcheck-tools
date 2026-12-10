// skin_follow_check.mjs — 「骨转了」≠「网格动了」（五十轮）
// 用法: node skin_follow_check.mjs <file.vrm> <bone> [out.json] [--deg 60]
//
// 为什么单独一支：`runtime_swing` 只量 spring joint 相对 rest 的旋转角——零权重空链
// 转 173.84°，网格可以一动不动，判词照样"通过"。这里量的是**顶点世界位移**：
//   · 取样只取「最大权重落在目标骨」的顶点（按权重和取会混进邻骨，量出 0mm 的假读数）；
//   · 目标骨一个被支配顶点都没有 → `SKIP` + rc=3，不算通过（"筛到 0 个还静默通过"是同一个病）；
//   · 每帧必须 `vrm.update(dt)` 传播 normalized→raw，再 `skeleton.update()` 刷 boneMatrices，
//     少一步就永远 0mm——这是 harness 自身的负向用例。
import fs from 'fs';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { VRMLoaderPlugin } from '@pixiv/three-vrm';

globalThis.self = globalThis;                      // node 里没有 self/ImageBitmap
globalThis.createImageBitmap = async () => ({ width: 1, height: 1, close() {} });

const [file, boneName, outPath, ...rest] = process.argv.slice(2);
const deg = Number((rest.includes('--deg') ? rest[rest.indexOf('--deg') + 1] : 60) || 60);
const buf = fs.readFileSync(file);
const loader = new GLTFLoader();
loader.register((p) => new VRMLoaderPlugin(p));
const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
const vrm = gltf.userData.vrm;
gltf.scene.updateMatrixWorld(true);

let meshes = 0;
gltf.scene.traverse((o) => { if (o.isSkinnedMesh) meshes++; });
console.log('LOAD', JSON.stringify({ file: file.split('/').pop(), meta: vrm.meta?.metaVersion,
  humanBones: Object.keys(vrm.humanoid?.humanBones || {}).length, skinned: meshes }));

// 去掉 `Normalized_` / `DEF-` 前缀、分隔符，以及 Blender 重名后缀（`.001` / glb 里的 `001`）：
// Koharu 实测权重全在 `DEF-forearm.L.001` 这类孪生骨上，不归一化就会「筛到 0 个」然后 SKIP。
const norm = (n) => String(n).replace(/^Normalized_/, '').replace(/^DEF-/, '')
  .replace(/[._]/g, '').replace(/\d{3}$/, '').toLowerCase();
const node = vrm.humanoid?.getNormalizedBoneNode(boneName) || gltf.scene.getObjectByName(boneName);
if (!node) { console.log('SKIN BONE-MISSING ' + boneName); process.exit(2); }
// 采样范围 = 该骨**及其后代**：`DEF-forearm.L.001` 是续段子骨，转父骨时它一起转，
// 只按「自己承重」取样会把合法的串联链误判成空链（2026-12-10 实测踩过）。
const subtree = new Set();
(() => { const walk = (o) => { subtree.add(norm(o.name)); o.children.forEach(walk); }; walk(node); })();
const target = norm(node.name);
const pick = [];
gltf.scene.traverse((o) => {
  if (!o.isSkinnedMesh) return;
  const si = o.geometry.attributes.skinIndex, sw = o.geometry.attributes.skinWeight;
  const bones = o.skeleton.bones;
  for (let i = 0; i < si.count && pick.length < 600; i++) {
    let best = -1, bw = 0;
    for (let k = 0; k < 4; k++) { const w = sw.getComponent(i, k); if (w > bw) { bw = w; best = si.getComponent(i, k); } }
    const bn = norm(bones[best]?.name || '');
    // 不设权重阈值：孪生骨/混合权重会让「w>0.8」筛到 0 个而 SKIP（假阴性）。取最大权重落点即可，
    // 位移幅度另由 max/mean 两列表达。
    if (subtree.has(bn) && bw > 0) pick.push({ o, i });
  }
});
if (!pick.length) {
  console.log('SKIN SKIP 目标骨子树没有支配顶点——不判定，别当通过: ' + boneName);
  process.exit(3);
}
const pos = (s) => { const v = new THREE.Vector3(); s.o.getVertexPosition(s.i, v); return s.o.localToWorld(v); };
const before = pick.map(pos);

node.rotation.z += deg * Math.PI / 180;
vrm.update(1 / 60);                                 // normalized→raw
gltf.scene.updateMatrixWorld(true);
gltf.scene.traverse((o) => { if (o.isSkinnedMesh) o.skeleton.update(); });   // boneMatrices

const after = pick.map(pos);
let max = 0, sum = 0, moved = 0, nan = 0;
for (let i = 0; i < pick.length; i++) {
  if (!Number.isFinite(after[i].x)) { nan++; continue; }
  const d = after[i].distanceTo(before[i]) * 1000;
  max = Math.max(max, d); sum += d; if (d > 1) moved++;
}
const rep = { bone: node.name, deg, sampled: pick.length, moved_gt1mm: moved,
  max_mm: +max.toFixed(2), mean_mm: +(sum / pick.length).toFixed(2), nan };
console.log('SKIN', JSON.stringify(rep));
if (outPath) fs.writeFileSync(outPath, JSON.stringify(rep, null, 1));
process.exit(nan === 0 && moved > 0 ? 0 : 1);
