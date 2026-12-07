/* 3D 舞台：渲染器、场景、相机、轨道控制、灯光、地面；没有 WebGL 时只关 3D。 */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { watchWebGLContext } from './webgl_context_ui.js';

export function createStage(canvas) {
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0d1117);
  const camera = new THREE.PerspectiveCamera(45, 1, 0.05, 50);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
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

  let renderer = null, unavailable = '';
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  } catch (e) {
    unavailable = String((e && e.message) || e || 'WebGL 不可用');
  }
  if (renderer) {
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    watchWebGLContext(canvas, renderer, canvas.parentElement);
  }

  function resize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    const w = Math.max(120, Math.floor(rect.width));
    const h = Math.max(120, Math.floor(rect.height));
    if (renderer) renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  let _rp = 0;
  addEventListener('resize', () => { cancelAnimationFrame(_rp); _rp = requestAnimationFrame(resize); });
  resize();

  return { renderer, scene, camera, controls, resize, grid, unavailable };
}
