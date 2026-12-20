/* stage_core.js — 3D 舞台共享底座：renderer 兜底 / DPR 封顶 / resize 去抖。细节见 OPTIMIZATION_LOG.md */
import * as THREE from 'three';
import { watchWebGLContext } from './webgl_context_ui.js';

export function createBaseStage({ canvas, camera, alpha = false, target = null, minSize = 120, onResize = null, afterRenderer = null }) {
  let renderer = null, unavailable = '';
  let contextWatch = null;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha });
  } catch (e) {
    unavailable = String((e && e.message) || e || 'WebGL 不可用');
  }
  if (renderer) {
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    contextWatch = watchWebGLContext(canvas, renderer, canvas.parentElement);
    afterRenderer?.(renderer);
  }

  let disposed = false;
  function resize() {
    const host = target ?? canvas.parentElement;
    if (disposed || !host) return;
    const rect = host.getBoundingClientRect();
    const w = Math.max(minSize, Math.floor(rect.width));
    const h = Math.max(minSize, Math.floor(rect.height));
    if (renderer) renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    onResize?.(w, h);
  }
  let _rp = 0;
  function scheduleResize() {
    cancelAnimationFrame(_rp);
    _rp = requestAnimationFrame(resize);
  }
  addEventListener('resize', scheduleResize);
  function dispose() {
    if (disposed) return;
    disposed = true;
    removeEventListener('resize', scheduleResize);
    cancelAnimationFrame(_rp);
    contextWatch?.dispose();
    renderer?.dispose();
  }
  resize();

  return { renderer, unavailable, contextWatch, resize, dispose };
}
