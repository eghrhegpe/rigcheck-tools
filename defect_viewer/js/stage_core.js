/* stage_core.js — 3D 舞台共享底座：renderer 兜底 / DPR 封顶 / resize 去抖。细节见 OPTIMIZATION_LOG.md */
import * as THREE from 'three';
import { watchWebGLContext } from './webgl_context_ui.js';

export function createBaseStage({ canvas, scene, camera, controls, minSize = 120, onResize = null, afterRenderer = null }) {
  let renderer = null, unavailable = '';
  let contextWatch = null;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  } catch (e) {
    unavailable = String((e && e.message) || e || 'WebGL 不可用');
  }
  if (renderer) {
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    contextWatch = watchWebGLContext(canvas, renderer, canvas.parentElement);
    afterRenderer?.(renderer);
  }

  function resize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    const w = Math.max(minSize, Math.floor(rect.width));
    const h = Math.max(minSize, Math.floor(rect.height));
    if (renderer) renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    onResize?.();
  }
  let _rp = 0;
  addEventListener('resize', () => { cancelAnimationFrame(_rp); _rp = requestAnimationFrame(resize); });
  resize();

  return { renderer, unavailable, contextWatch, resize };
}
