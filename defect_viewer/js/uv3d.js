// UV 判读页的 three 视图（2026-12-04）——把「当前选中的 GLB 读数件」渲染成 3D 热力图。
// 与变体页 obj_three 白模是两回事：这里吃 /api/uvmesh（同源交付 GLB 的 POSITION/UV），
// 纹理直接挂 glb_uv_peek 出的岛分色图，颜色与 2D 分色图/热区点同档同色。
// 独立 WebGL context + 独立 canvas，不借 #viewport——UV 与变体两页可并存，互不抢单例舞台。
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

// 样式随模块注入一次（viewer.css 由他会话并行改，独立作用域避免互相踩）。
const CSS = `
.uv-3d-card { margin:10px 0 12px; border:1px solid var(--line); border-radius:8px; overflow:hidden; background:#0d141d; }
/* 12-06：宽屏把「3D 判读」与「三问数据」并排，数据不再被 3D 卡压到首屏以下；窄屏仍单列。 */
.uv-read-split { display:grid; grid-template-columns:minmax(0,1.15fr) minmax(360px,.85fr);
  gap:14px; align-items:stretch; }
.uv-read-split .uv-3d-card { display:flex; flex-direction:column; }
.uv-read-split .uv-3d-card .uv-3d-wrap { flex:1 1 auto; min-height:300px; height:auto; }
.uv-read-data { min-width:0; }
.uv-read-data .uv-q:first-child { margin-top:0; }
@media (max-width:1200px) { .uv-read-split { grid-template-columns:1fr; } }
.uv-3d-head { display:flex; align-items:center; gap:10px; flex-wrap:wrap; padding:7px 10px;
  border-bottom:1px solid var(--line); background:#111822; font-size:11px; }
.uv-3d-head b { color:var(--tx); font-size:12px; }
.uv-3d-head .dim { color:var(--dim); }
.uv-3d-tip { margin-left:auto; color:var(--dim); font-size:10px; }
.uv-3d-jumps { display:inline-flex; gap:3px; flex-wrap:wrap; }
.uv-3d-jumps button { background:#16222f; color:#c3d6e6; border:1px solid var(--line);
  border-radius:4px; padding:2px 6px; font-size:10px; cursor:pointer; }
.uv-3d-jumps button:hover { border-color:#4b7f93; color:#8fe3ff; }
.uv-3d-wrap { position:relative; height:300px; }
.uv-3d-wrap canvas { display:block; width:100%; height:100%; }
.uv-3d-note { position:absolute; left:10px; top:8px; max-width:calc(100% - 20px);
  padding:5px 8px; border-radius:5px; background:#0b1018dd; color:#9fb2c6;
  font-size:10px; line-height:1.5; pointer-events:none; }
.uv-3d-note.err { color:#ffb0b0; border:1px solid #7d3535; }
.uv-3d-foot { padding:6px 10px; border-top:1px solid var(--line); color:var(--dim); font-size:10px; line-height:1.5; }
.uv-3d-foot i { display:inline-block; width:9px; height:9px; border-radius:2px; margin:0 3px 0 8px; vertical-align:-1px; }
`;
let _cssInjected = false;
function injectCss() {
  if (_cssInjected) return;
  const s = document.createElement('style');
  s.textContent = CSS;
  document.head.appendChild(s);
  _cssInjected = true;
}

/** 编号圆点：canvas texture + Sprite，不写文字进 DOM，旋转相机时始终朝屏幕。 */
function marker(n, color, sel) {
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const g = c.getContext('2d');
  g.beginPath(); g.arc(32, 32, 27, 0, Math.PI * 2);
  g.fillStyle = color; g.fill();
  g.lineWidth = sel ? 8 : 4; g.strokeStyle = sel ? '#ffffff' : '#0b1018'; g.stroke();
  g.fillStyle = '#08101a'; g.font = 'bold 30px sans-serif';
  g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillText(String(n + 1), 32, 34);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: t, depthTest: false, transparent: true }));
  sp.scale.setScalar(sel ? 0.19 : 0.145);
  sp.renderOrder = 10;
  sp.userData.i = n;
  return sp;
}

export function createUv3d(canvas, note, onPick) {
  injectCss();
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0d141d);
  const camera = new THREE.PerspectiveCamera(42, 1, 0.02, 100);
  // Tripo 交付件实测面朝 ±X（app.js 变体页同口径）：默认从 +X 看正面，+Z 看会是侧身。
  // 用户仍可拖动绕到背面；这里只决定进页第一眼的取景。
  camera.position.set(2.35, 0.18, 0);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.target.set(0, 0, 0);
  scene.add(new THREE.HemisphereLight(0xdfe8f2, 0x2a2622, 1.2));
  // 12-06：判读 3D 原用 MeshBasic 纯白平涂，无 uvmap 时只剩一块白剪影；补主光+Lambert，
  // 让几何起伏可见。有 uvmap 时仍按纹理着色，只是多了受光面，不换成另一种判据色。
  const keyLight = new THREE.DirectionalLight(0xffffff, 1.15);
  keyLight.position.set(2.6, 3.2, 2.2);
  scene.add(keyLight);

  let mesh = null, marks = [], sel = -1, token = 0, hot = [], colors = [], transform = null;
  let disposed = false;
  const showNote = (text, err) => {
    if (!note) return;
    note.textContent = text;
    note.hidden = !text;
    note.classList.toggle('err', !!err);
  };

  function clear() {
    if (mesh) { scene.remove(mesh); mesh.geometry.dispose(); mesh.material.map?.dispose(); mesh.material.dispose(); mesh = null; }
    marks.forEach(m => { scene.remove(m); m.material.map?.dispose(); m.material.dispose(); });
    marks = []; sel = -1; hot = []; colors = [];
  }

  /** 只换热区标记（点选/换源），不动几何——避免每次点一下都重新拉一遍 GLB。 */
  function setMarks(points, cols, picked) {
    if (!mesh) return;
    hot = points || []; colors = cols || []; sel = picked ?? -1;
    marks.forEach(m => { scene.remove(m); m.material.map?.dispose(); m.material.dispose(); });
    // z 只比模型中心前一点：透视相机从 +Z 看，推到 bbox 前沿会让圆点明显飘在身体外。
    // depthTest=false 已保证不被模型挡住，无需靠加大 z 抢可见性。
    const zFront = 0.04;
    marks = hot.map((h, k) => {
      const xyz = h.xyz || [0, 0, 0];
      const color = colors[k] || '#ff6b6b';
      const sp = marker(k, color, k === sel);
      sp.position.set((xyz[0] - (transform?.ctr?.[0] ?? 0)) * (transform?.scale ?? 1),
                      (xyz[1] - (transform?.ctr?.[1] ?? 0)) * (transform?.scale ?? 1), zFront);
      sp.userData.color = color;
      scene.add(sp);
      return sp;
    });
    canvas.dataset.marks = String(marks.length);   // 诊断口：WebGL 内的点数从 DOM 可读，便于 harness 断言
  }

  function resize() {
    const r = canvas.parentElement?.getBoundingClientRect();
    if (!r) return;
    const w = Math.max(160, Math.floor(r.width)), h = Math.max(160, Math.floor(r.height));
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  const ro = new ResizeObserver(resize);
  if (canvas.parentElement) ro.observe(canvas.parentElement);
  resize();

  let raf = 0;
  const loop = () => {
    if (disposed) return;
    controls.update();
    renderer.render(scene, camera);
    raf = requestAnimationFrame(loop);
  };
  loop();

  function setHot(i) { setMarks(hot, colors, i); }

  async function setData(meshUrl, textureUrl, points, colors) {
    const my = ++token;
    const keepSel = sel;
    clear();
    sel = keepSel;
    showNote('几何读取中…');
    let d;
    try {
      const resp = await fetch(meshUrl);
      d = await resp.json();
    } catch (e) { showNote('几何接口不可达：' + (e?.message || e), true); return; }
    if (my !== token || disposed) return;
    if (d.error) { showNote(d.error, true); return; }
    // bbox 归一化：平移到中心、最长边缩到 1.6，相机取景固定；热区点用同一变换，
    // 与 _uv_hot_view 的正交投影同口径（都基于同一份 GLB bbox）。
    const [lo, hi] = d.bbox || [[0, 0, 0], [1, 1, 1]];
    const ctr = [0, 1, 2].map(k => (lo[k] + hi[k]) / 2);
    const span = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1e-6);
    const scale = 1.6 / span;
    transform = { ctr, lo, hi, span, scale };
    const pos = new Float32Array(d.positions.length);
    for (let i = 0; i < d.positions.length; i += 3) {
      pos[i] = (d.positions[i] - ctr[0]) * scale;
      pos[i + 1] = (d.positions[i + 1] - ctr[1]) * scale;
      pos[i + 2] = (d.positions[i + 2] - ctr[2]) * scale;
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('uv', new THREE.Float32BufferAttribute(d.uvs, 2));
    geo.setIndex(d.indices);
    geo.computeVertexNormals();
    const mat = new THREE.MeshLambertMaterial({ color: 0xdfe6ef, side: THREE.DoubleSide });
    mesh = new THREE.Mesh(geo, mat);
    scene.add(mesh);
    showNote(`${d.stem} · ${d.vertices.toLocaleString()} 顶点 / ${d.triangles.toLocaleString()} 三角 · `
      + (d.match === 'rigged' ? `几何取自改名同件 ${d.source}（原输入件已不在盘）` : '同源交付 GLB'));
    if (textureUrl) {
      new THREE.TextureLoader().load(textureUrl, t => {
        if (my !== token || disposed || !mesh) { t.dispose(); return; }
        t.colorSpace = THREE.SRGBColorSpace;
        t.flipY = false;   // glTF UV 原点左上，Canvas PNG 也是左上
        mat.map = t; mat.needsUpdate = true;
      }, undefined, () => showNote('岛分色图挂不上（PNG 不在盘？）；白模仍可转，颜色档请按 2D 分色图读。', true));
    }
    // 热区：同一份 worst_islands_world 的米坐标，与模型同变换；z 推到相机侧保证不被模型挡住。
    setMarks(points, colors, sel);
  }

  canvas.addEventListener('pointerdown', e => {
    if (!marks.length) return;
    const r = canvas.getBoundingClientRect();
    const p = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1,
                                -((e.clientY - r.top) / r.height) * 2 + 1);
    const ray = new THREE.Raycaster();
    ray.setFromCamera(p, camera);
    const hit = ray.intersectObjects(marks, false)[0];
    if (hit && typeof onPick === 'function') onPick(hit.object.userData.i);
  });

  return {
    setData, setMarks, setHot, clear, resize,
    dispose() { disposed = true; cancelAnimationFrame(raf); ro.disconnect(); clear(); controls.dispose(); renderer.dispose(); }
  };
}
