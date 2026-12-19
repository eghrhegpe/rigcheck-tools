/* stage_core.js — 3D 舞台的共享底座（V1 抽取，docs 见 defect_viewer/OPTIMIZATION_LOG.md）
 *
 * 收拢原来在 stage3d.js / uv3d.js 各写一遍的三件事：
 *   1) WebGLRenderer 构造 try/catch——无 GPU 环境不抛、返回 renderer:null + unavailable 原因；
 *   2) 有 renderer 才设 DPR（封顶 2）并挂 watchWebGLContext；
 *   3) 按父容器尺寸 resize + camera.aspect 同步 + 窗口 resize 去抖。
 *
 * 调用方自带 scene/camera/controls（机位、FOV、灯光因页面而异，不做统一）。
 * onResize 钩子在每次尺寸变化后调用，供 uv3d 的「按宽高比推远机位」逻辑挂接；
 * 不传则只做通用 aspect 同步。
 *
 * 负控守卫：tests/test_viewer_nogl.py（构造兜底、null+原因、返回体、
 * resize 不裸调 setSize、DPR 封顶）与 test_regression.py 的
 * TestViewerWebGLContextUi（watchWebGLContext 挂接）。改动本文件必须复跑两者。
 */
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
