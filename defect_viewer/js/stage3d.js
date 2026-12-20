/* 3D 舞台：渲染器、场景、相机、轨道控制、灯光、地面；没有 WebGL 时只关 3D。 */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { createBaseStage } from './stage_core.js';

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

  const base = createBaseStage({ canvas, camera, minSize: 120 });

  function dispose() {
    reduceMotion.removeEventListener?.('change', applyMotionPref);
    controls.dispose();
    grid.geometry.dispose();
    grid.material.dispose();
    base.dispose();
  }
  return { dispose, renderer: base.renderer, scene, camera, controls, resize: base.resize, grid, unavailable: base.unavailable };
}
