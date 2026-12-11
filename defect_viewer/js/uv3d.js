/* UV 的 3D 判读：宽屏与数据并排、窄屏单列；离开就停画。 */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { fetchJson } from './fetch_json.js';
import { watchWebGLContext } from './webgl_context_ui.js';

const CSS = `
.uv-3d-card { margin:10px 0 12px; border:1px solid var(--line); border-radius:8px; overflow:hidden; background:#0d141d; }
.uv-read-split { display:grid; grid-template-columns:minmax(0,1.15fr) minmax(360px,.85fr);
  gap:14px; align-items:stretch; }
.uv-read-split .uv-3d-card { display:flex; flex-direction:column; }
.uv-read-split .uv-3d-card .uv-3d-wrap { flex:0 1 auto; min-height:300px; height:min(360px, 44vh); }
.uv-read-data { min-width:0; }
.uv-read-data .uv-q:first-child { margin-top:0; }
@media (max-width:1200px) { .uv-read-split { grid-template-columns:1fr; } }
.uv-3d-head { display:flex; align-items:center; gap:10px; flex-wrap:wrap; padding:7px 10px;
  border-bottom:1px solid var(--line); background:#111822; font-size:11px; }
.uv-3d-head b { color:var(--tx); font-size:12px; }
.uv-3d-head .dim { color:var(--dim); }
.uv-3d-src { font-size:10px; color:#9fb2c6; border:1px solid #2b4a5e; border-radius:999px;
  padding:1px 7px; background:#101a24; white-space:nowrap; }
.uv-3d-src.has-pbr { color:#7fd6a5; border-color:#2b6b4f; background:#10241a; }
.uv-2d-modes { display:inline-flex; border:1px solid #2b4a5e; border-radius:999px; overflow:hidden;
  background:#101a24; }
.uv-2d-modes button { font:inherit; font-size:10px; padding:2px 8px; border:0; border-right:1px solid #2b4a5e;
  background:transparent; color:#9fb2c6; cursor:pointer; }
.uv-2d-modes button:last-child { border-right:0; }
.uv-2d-modes button[aria-pressed="true"] { background:#1e455c; color:#8fe3ff; }
.uv-2d-modes button:disabled { opacity:.35; cursor:not-allowed; }
.uv-3d-tip { margin-left:auto; color:var(--dim); font-size:10px; }
.uv-3d-jumps { display:inline-flex; gap:3px; flex-wrap:wrap; }
.uv-3d-jumps button { background:#16222f; color:#c3d6e6; border:1px solid var(--line);
  border-radius:4px; padding:2px 6px; font-size:10px; cursor:pointer; }
.uv-3d-jumps button:hover { border-color:#4b7f93; color:#8fe3ff; }
.uv-3d-wrap { position:relative; height:300px; }
.uv-3d-wrap canvas { display:block; width:100%; height:100%; }
.uv-3d-pair { display:grid; grid-template-columns:1fr 1fr; gap:1px; background:var(--line); height:360px; }
.uv-3d-pair .uv-2d-pane, .uv-3d-pair .uv-3d-pane { position:relative; min-width:0; overflow:hidden; background:#0d141d; }
.uv-3d-pair .uv-2d-pane { align-self:stretch; }
.uv-3d-pair .uv-2d-pane canvas, .uv-3d-pair .uv-3d-pane canvas { position:absolute; inset:0; width:100%; height:100%; }
.uv-2d-hint { position:absolute; left:8px; top:6px; z-index:2; padding:3px 6px; border-radius:4px;
  background:#0b1018cc; color:#9fb2c6; font-size:10px; pointer-events:none; }
.uv-2d-hint.right { left:auto; right:8px; }
.uv-2d-note { position:absolute; left:8px; bottom:6px; z-index:2; max-width:calc(100% - 16px);
  padding:4px 7px; border-radius:4px; background:#0b1018cc; color:#c3d6e6; font-size:10px;
  line-height:1.45; pointer-events:none; }
.uv-2d-note.bad { color:#ffb0b0; }
@media (max-width:760px) {
  .uv-3d-pair { grid-template-columns:1fr; grid-template-rows:1fr 1fr; height:520px; }
  .uv-read-split .uv-3d-card .uv-3d-pair { height:520px; flex:none; }
}
.uv-3d-note { position:absolute; left:10px; top:8px; max-width:calc(100% - 20px);
  padding:5px 8px; border-radius:5px; background:#0b1018dd; color:#9fb2c6;
  font-size:10px; line-height:1.5; pointer-events:none; }
.uv-3d-note.err { color:#ffb0b0; border:1px solid #7d3535; }
.uv-trunc-note { margin:8px 10px 0; padding:6px 9px; border:1px solid var(--warn-line); border-radius:6px;
  background:var(--warn-bg); color:var(--warn-tx); font-size:11px; line-height:1.5; }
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

export function createUv3d(canvas, note, onPick, onIslandPick, onData) {
  injectCss();
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  } catch (e) {
    if (note) {
      note.hidden = false;
      note.classList.add('err');
      note.textContent = '3D 视图不可用：当前环境没有 WebGL；2D UV 与读数照常可用。';
    }
    canvas.setAttribute('aria-label', '3D 视图不可用：当前环境没有 WebGL（2D UV 与读数照常可用）');
    let token = 0;
    return {
      async setData(meshUrl) {
        const my = ++token;
        try {
          const d = normalizeMeshData(await fetchJson(meshUrl, { timeout: 20000 }));
          if (my !== token) return;
          onData?.(d);
        } catch (err) {
          if (my !== token) return;
          onData?.({ error: '几何接口不可达：' + (err?.message || err) });
        }
      },
      setHot() {}, setSelectedIsland() {}, setIslandMap() {}, clear() {}, dispose() {},
    };
  }
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const contextWatch = watchWebGLContext(canvas, renderer, canvas.parentElement);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0d141d);
  const camera = new THREE.PerspectiveCamera(42, 1, 0.02, 100);
  camera.position.set(2.35, 0.18, 0);
  // 竖画布（窄 pane）水平 FOV 会塌到 ~18°，模型角宽 ~37° 直接被裁——按宽高比把机位推远，
  // 保证水平半 FOV 始终容得下归一化后的 1.6 单位宽模型。
  let fitDist = 2.35;
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.target.set(0, 0, 0);
  scene.add(new THREE.HemisphereLight(0xdfe8f2, 0x2a2622, 1.2));
  const keyLight = new THREE.DirectionalLight(0xffffff, 1.15);
  keyLight.position.set(2.6, 3.2, 2.2);
  scene.add(keyLight);

  let mesh = null, marks = [], sel = -1, token = 0, hot = [], colors = [], transform = null;
  let triIsland = null, islandCount = 0, selectedIsland = -1, overlay = null;
  let disposed = false, dirty = true;
  const showNote = (text, err) => {
    if (!note) return;
    note.textContent = text;
    note.hidden = !text;
    note.classList.toggle('err', !!err);
  };

  function clearOverlay() {
    if (!overlay) return;
    scene.remove(overlay);
    overlay.geometry.dispose();
    overlay.material.dispose();
    overlay = null;
  }

  function clear() {
    clearOverlay();
    dirty = true;
    if (mesh) {
      scene.remove(mesh);
      for (const k of ['map', 'normalMap', 'roughnessMap', 'metalnessMap']) mesh.material[k]?.dispose();
      mesh.geometry.dispose(); mesh.material.dispose(); mesh = null;
    }
    marks.forEach(m => { scene.remove(m); m.material.map?.dispose(); m.material.dispose(); });
    marks = []; sel = -1; hot = []; colors = []; triIsland = null; islandCount = 0; selectedIsland = -1;
  }

  function setMarks(points, cols, picked) {
    if (!mesh) return;
    hot = points || []; colors = cols || []; sel = picked ?? -1;
    marks.forEach(m => { scene.remove(m); m.material.map?.dispose(); m.material.dispose(); });
    const zFront = 0.04;
    dirty = true;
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
    dirty = true;
    const r = canvas.parentElement?.getBoundingClientRect();
    if (!r) return;
    const w = Math.max(160, Math.floor(r.width)), h = Math.max(160, Math.floor(r.height));
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    // 机位随宽高比外推：模型归一化后最宽 ~1.6 单位（半径 ~0.8+标记），水平半 FOV = atan(tan(21°)·aspect)。
    // 窄 pane（aspect<1）水平 FOV 塌到 ~18°，模型角宽 ~37° 被横向裁——按 tan(halfW) 反推所需距离，
    // 保证 0.8/sin(halfW) 容得下。aspect≥1 时维持原机位 2.35。
    const halfW = Math.atan(Math.tan(THREE.MathUtils.degToRad(21)) * camera.aspect);
    const dist = Math.max(2.35, 0.8 / Math.max(Math.tan(halfW), 1e-3));
    if (Math.abs(dist - fitDist) > 0.05) {
      const dir = camera.position.clone().normalize();
      camera.position.copy(dir.multiplyScalar(dist));
      fitDist = dist;
      controls.update();
    }
    camera.updateProjectionMatrix();
  }
  const ro = new ResizeObserver(resize);
  if (canvas.parentElement) ro.observe(canvas.parentElement);
  resize();

  let raf = 0;
  const loop = () => {
    if (disposed) return;
    raf = requestAnimationFrame(loop);
    if (document.visibilityState === 'hidden' || canvas.offsetParent === null) return;
    const moved = controls.update();
    if (!moved && !dirty) return;
    renderer.render(scene, camera);
    dirty = false;
  };
  loop();

  function setHot(i) { setMarks(hot, colors, i); }

  function setSelectedIsland(id) {
    selectedIsland = Number.isInteger(id) ? id : -1;
    clearOverlay();
    dirty = true;
    if (!mesh || !triIsland) return;
    const mat = mesh.material;
    if (selectedIsland < 0) {
      mat.transparent = false; mat.opacity = 1; mat.needsUpdate = true;
      canvas.dataset.island = '';
      return;
    }
    const idx = mesh.geometry.index?.array;
    const pos = mesh.geometry.attributes.position?.array;
    if (!idx || !pos) return;
    const arr = [];
    let faces = 0;
    for (let t = 0; t < triIsland.length; t++) {
      if (triIsland[t] !== selectedIsland) continue;
      for (let k = 0; k < 3; k++) {
        const vi = idx[t * 3 + k] * 3;
        arr.push(pos[vi], pos[vi + 1], pos[vi + 2]);
      }
      faces++;
    }
    if (!arr.length) return;
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(arr, 3));
    const m = new THREE.MeshBasicMaterial({ color: 0xffd166, side: THREE.DoubleSide,
      transparent: true, opacity: 0.92, depthWrite: false, polygonOffset: true,
      polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
    overlay = new THREE.Mesh(g, m);
    overlay.renderOrder = 3;
    scene.add(overlay);
    mat.transparent = true; mat.opacity = 0.28; mat.needsUpdate = true;
    canvas.dataset.island = String(selectedIsland);
    canvas.dataset.islandFaces = String(faces);
  }

  function setIslandMap(map, count) {
    triIsland = map || null;
    islandCount = count || 0;
    setSelectedIsland(-1);
  }

  function decodeB64(b64, Type) {
    const bin = atob(b64 || '');
    const u8 = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
    return new Type(u8.buffer);
  }

  function normalizeMeshData(d) {
    if (d?.encoding !== 'f32b64') return d;
    return {
      ...d,
      positions: decodeB64(d.positions_b64, Float32Array),
      uvs: decodeB64(d.uvs_b64, Float32Array),
      indices: decodeB64(d.indices_b64, Uint32Array),
    };
  }

  async function setData(meshUrl, textureUrl, points, colors) {
    const my = ++token;
    const keepSel = sel;
    clear();
    sel = keepSel;
    showNote('几何读取中…');
    let d;
    try {
      d = normalizeMeshData(await fetchJson(meshUrl, { timeout: 20000 }));
    } catch (e) {
      if (my !== token || disposed) return;
      const msg = '几何接口不可达：' + (e?.message || e);
      showNote(msg, true);
      onData?.({ error: msg });
      return;
    }
    if (my !== token || disposed) return;
    if (d.error) {
      showNote(d.error, true);
      onData?.(d);
      return;
    }
    applyMeshData(d, textureUrl, points, colors, my);
    onData?.(d);
  }

  function loadPbrMaps(pbr, mat, my) {
    const loader = new THREE.TextureLoader();
    const maxAniso = renderer.capabilities.getMaxAnisotropy?.() || 1;
    const take = (slot, srgb, assign) => {
      const url = pbr.slots?.[slot];
      if (!url) return;
      loader.load(url, t => {
        if (my !== token || disposed || !mesh || mesh.material !== mat) { t.dispose(); return; }
        t.flipY = false;    // 与 glTF 的 UV 原点一致
        t.colorSpace = srgb ? THREE.SRGBColorSpace : (THREE.NoColorSpace || THREE.LinearSRGBColorSpace);
        t.anisotropy = Math.min(8, maxAniso);
        assign(t);
        mat.needsUpdate = true;
        dirty = true;
      }, undefined, () => {
        if (slot === 'basecolor' && my === token && mesh?.material === mat) {
          showNote('PBR BaseColor 挂不上；3D 暂用白模，密度/成本读数不受影响。', true);
        }
      });
    };
    take('basecolor', true, t => { mat.map = t; });
    take('normal', false, t => { mat.normalMap = t; mat.normalScale.set(1, 1); });
    take('roughness', false, t => { mat.roughnessMap = t; });
    take('metallic', false, t => { mat.metalnessMap = t; });
  }

  function applyMeshData(d, textureUrl, points, colors, my) {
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
    // three r187 setIndex 只对普通 Array 自动包 BufferAttribute；TypedArray 会被原样赋值，
    // 渲染器读 index.array 得 undefined → createBuffer 崩「byteLength of undefined」。必须显式包。
    geo.setIndex(new THREE.BufferAttribute(d.indices, 1));
    geo.computeVertexNormals();
    const pbr = d.pbr;
    let mat;
    if (pbr?.slots?.basecolor) {
      mat = new THREE.MeshStandardMaterial({
        color: 0xffffff, side: THREE.DoubleSide,
        roughness: pbr.slots.roughness ? 1 : 0.82,
        metalness: pbr.slots.metallic ? 1 : 0.0,
      });
      loadPbrMaps(pbr, mat, my);
      canvas.dataset.pbr = pbr.res || 'pbr';
      canvas.dataset.pbrComplete = pbr.complete ? '1' : '0';
    } else {
      mat = new THREE.MeshLambertMaterial({ color: 0xdfe6ef, side: THREE.DoubleSide });
      canvas.dataset.pbr = '';
      canvas.dataset.pbrComplete = '';
    }
    mesh = new THREE.Mesh(geo, mat);
    scene.add(mesh);
    dirty = true;
    showNote(`${d.vertices.toLocaleString()} 顶点 · ${d.triangles.toLocaleString()} 三角`);
    if (!pbr?.slots?.basecolor && textureUrl) {
      new THREE.TextureLoader().load(textureUrl, t => {
        if (my !== token || disposed || !mesh) { t.dispose(); return; }
        t.colorSpace = THREE.SRGBColorSpace;
        t.flipY = false;   // glTF UV 原点左上，Canvas PNG 也是左上
        mat.map = t; mat.needsUpdate = true;
        dirty = true;
      }, undefined, () => showNote('岛分色图挂不上（PNG 不在盘？）；白模仍可转，颜色档请按 2D 分色图读。', true));
    }
    setMarks(points, colors, sel);
  }

  function setMeshData(d, textureUrl, points, colors) {
    const my = ++token;
    clear();
    applyMeshData(normalizeMeshData(d), textureUrl, points, colors, my);
    onData?.(d);
  }

  let down = null, downHitMark = false;
  const rayFromEvent = e => {
    const r = canvas.getBoundingClientRect();
    const p = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1,
                                -((e.clientY - r.top) / r.height) * 2 + 1);
    const ray = new THREE.Raycaster();
    ray.setFromCamera(p, camera);
    return ray;
  };
  canvas.addEventListener('pointerdown', e => {
    down = { x: e.clientX, y: e.clientY }; downHitMark = false;
    if (!marks.length) return;
    const hit = rayFromEvent(e).intersectObjects(marks, false)[0];
    if (hit && typeof onPick === 'function') {
      downHitMark = true;
      onPick(hit.object.userData.i);
    }
  });
  canvas.addEventListener('pointerup', e => {
    const d0 = down; down = null;
    if (!d0 || downHitMark || !mesh || !triIsland) return;
    if (Math.hypot(e.clientX - d0.x, e.clientY - d0.y) > 5) return;   // 拖动旋转不算点击
    const hit = rayFromEvent(e).intersectObject(mesh, false)[0];
    if (!hit || hit.faceIndex == null) return;
    const island = triIsland[hit.faceIndex];
    if (island != null && typeof onIslandPick === 'function') onIslandPick(island);
  });
  canvas.addEventListener('pointercancel', () => { down = null; downHitMark = false; });

  return {
    setData, setMeshData, setMarks, setHot, setIslandMap, setSelectedIsland, clear, resize,
    dispose() { disposed = true; cancelAnimationFrame(raf); contextWatch.dispose(); ro.disconnect(); clear(); controls.dispose(); renderer.dispose(); }
  };
}
