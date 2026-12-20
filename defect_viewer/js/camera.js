// Distance to fit a bounding sphere in the narrower perspective field of view.
export function fitDistance(camera, radius, minimum = 0) {
  const slope = Math.tan(camera.fov * Math.PI / 360) * Math.min(1, camera.aspect) / camera.zoom;
  return Math.max(minimum, radius / Math.sin(Math.atan(slope)), radius + camera.near);
}

export function aim(camera, controls, target, distance, direction) {
  const dir = direction?.clone() ?? camera.position.clone().sub(controls.target);
  if (!dir.lengthSq()) dir.set(0, 0, 1);
  camera.position.copy(target).addScaledVector(dir.normalize(), distance);
  controls.target.copy(target);
  controls.update();
}

export function standardView(camera, controls, center, radius, which, front = '+Z') {
  const axes = { '+X':[1,0,0], '-X':[-1,0,0], '+Y':[0,1,0], '-Y':[0,-1,0], '+Z':[0,0,1], '-Z':[0,0,-1] };
  const dir = center.clone().fromArray(Object.hasOwn(axes, front) ? axes[front] : axes['+Z']);
  camera.up.set(0, 1, 0);
  if (which === 'top') {
    dir.set(0, 1, 0);
    camera.up.set(0, 0, -1);
  } else if (which === 'side') {
    dir.crossVectors(camera.up, dir);
    if (!dir.lengthSq()) dir.set(1, 0, 0);
  } else {
    if (which === 'back') dir.negate();
    if (dir.y) camera.up.set(0, 0, -dir.y);
  }
  const r = Math.max(radius, 1e-3);
  aim(camera, controls, center, fitDistance(camera, r, r * 2.6), dir);
}

export function captureView(camera, controls) {
  return { position: camera.position.clone(), target: controls.target.clone(), up: camera.up.clone() };
}

export function restoreView(camera, controls, state) {
  camera.position.copy(state.position);
  camera.up.copy(state.up);
  controls.target.copy(state.target);
  controls.update();
}
