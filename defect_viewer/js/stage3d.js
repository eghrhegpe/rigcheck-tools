// defect_viewer 舞台层（拆分第二批，2026-11-30）——从 app.js 原样外提，行为零改动。
// 只管「创建后不再变的固定设施」：renderer / scene / camera / OrbitControls / 灯光 / 地面网格 /
// resize 接线 / prefers-reduced-motion 阻尼联动。
// 叠加层绘制、射线拾取、渲染循环体、quad 同框都留在 app.js——它们与数据层（D/姿态）和
// a11y 静态契约（contract.json 的 js_patterns 要 grep app.js 文本）强耦合，别搬进来。
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

export function createStage(canvas) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  // 2026-12-06：主舞台同样封顶 2；3x 屏全量 DPR 是 9 倍片元，视觉收益远小于 GPU 代价。
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0d1117);
  const camera = new THREE.PerspectiveCamera(45, 1, 0.05, 50);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  // 154：系统要求「减少动效」时关掉相机阻尼（CSS 侧的过渡由 index.html 的媒体查询管）
  const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const applyMotionPref = () => { controls.enableDamping = !reduceMotion.matches; };
  reduceMotion.addEventListener?.('change', applyMotionPref);
  applyMotionPref();
  scene.add(new THREE.HemisphereLight(0xdfe8f2, 0x2a2622, 1.1));
  const sun = new THREE.DirectionalLight(0xffffff, 1.4);
  sun.position.set(1.5, 2.5, 1.2);
  scene.add(sun);
  const grid = new THREE.GridHelper(2, 20, 0x2a323d, 0x20262e);
  scene.add(grid);

  /* ---------- 相机取景 ---------- */
  function resize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    const w = Math.max(120, Math.floor(rect.width));
    const h = Math.max(120, Math.floor(rect.height));
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  // R14：拖拽窗口每个 resize 事件都做一次强制布局读取——rAF 去重，一帧最多量一次；
  // 导出的 resize 本体保持同步（调用方 requestAnimationFrame(resize) 的语义不变）。
  let _rp = 0;
  addEventListener('resize', () => { cancelAnimationFrame(_rp); _rp = requestAnimationFrame(resize); });
  resize();

  // grid 交给调用方：X 光模式下要整块隐藏（app.js 的 #tXray），此前只建不导出 → 那行 `grid.visible`
  // 成了悬空引用，点了就 ReferenceError（2026-12-04 用 tsc --checkJs 的 TS2304 抓出来）。
  return { renderer, scene, camera, controls, resize, grid };
}
