import {locateVertices} from './selection.js';
import {aim, captureView, fitDistance, restoreView} from './camera.js';
import {createBaseStage} from './stage_core.js';
import * as T from 'three';
import {OrbitControls} from './OrbitControls.js';

export function viewer(canvas) {
  const scene = new T.Scene(), camera = new T.PerspectiveCamera(36, 1, 0.001, 100);
  let previousAspect = 0;
  const base = createBaseStage({canvas, camera, alpha:true, target:canvas, minSize:1,
    onResize() {
      if (!previousAspect) return;
      const ratio = Math.min(1, previousAspect) / Math.min(1, camera.aspect);
      previousAspect = camera.aspect;
      if (ratio !== 1) aim(camera, controls, controls.target, controls.getDistance() * ratio);
      render();
    }
  });
  const {renderer} = base;
  if (!renderer) {
    base.dispose();
    throw Error(base.unavailable);
  }
  const controls = new OrbitControls(camera, canvas);
  controls.minDistance = 0.08;
  controls.maxDistance = 25;
  const render = () => renderer.render(scene, camera);
  controls.addEventListener('change', render);
  scene.add(new T.HemisphereLight(0xeaffff,0x6474c8,1.65));
  const key = new T.DirectionalLight(0xfffaff,2.1);
  key.position.set(3,5,4);
  scene.add(key);
  let group, pins, wire = true;
  const crossing = [0xff5679, 0xffd452].map(color => new T.MeshBasicMaterial({
    color, side:T.DoubleSide, transparent:true, opacity:0.84, depthTest:false, depthWrite:false
  }));
  const surface = new T.MeshStandardMaterial({side:T.DoubleSide,vertexColors:true,roughness:0.7});
  const lines = new T.MeshBasicMaterial({color:0x102943,wireframe:true,transparent:true,opacity:0.42});
  surface.polygonOffset = true;
  surface.polygonOffsetFactor = surface.polygonOffsetUnits = 1;
  const icon = document.createElement('canvas');
  icon.width = icon.height = 64;
  const ctx = icon.getContext('2d');
  for (const [radius, color] of [[32,'#fb718546'],[22,'#351729'],[17,'#ff5679'],[9,'white']]) {
    ctx.beginPath(); ctx.arc(32,32,radius,0,Math.PI*2); ctx.fillStyle = color; ctx.fill();
  }
  const dot = new T.PointsMaterial({map:new T.CanvasTexture(icon), transparent:true,
    depthTest:false, depthWrite:false, sizeAttenuation:false, size:17});
  function home() {
    aim(camera, controls, new T.Vector3(), fitDistance(camera, 1, 3.75 / Math.min(1, camera.aspect)), new T.Vector3(0,0,1));
    render();
  }
  previousAspect = camera.aspect;
  const observer = new ResizeObserver(base.resize);
  observer.observe(canvas);

  function load(model,bend) {
    const next = new T.Group();
    const parents = new Map(), transforms = new Map();
    model.nodes.forEach((n,i) => {
      for (const child of n.children || []) {
        if (!model.nodes[child] || parents.has(child)) throw Error('invalid');
        parents.set(child,i);
      }
      if (n.mesh !== undefined && !transforms.has(n.mesh)) transforms.set(n.mesh,i);
    });
    function matrix(index,depth=0) {
      if (index === undefined) return new T.Matrix4();
      if (depth > 128) throw Error('invalid');
      const n = model.nodes[index];
      const local = n.matrix ? new T.Matrix4().fromArray(n.matrix) : new T.Matrix4().compose(
        new T.Vector3().fromArray(n.translation ?? [0,0,0]),
        new T.Quaternion().fromArray(n.rotation ?? [0,0,0,1]),
        new T.Vector3().fromArray(n.scale ?? [1,1,1]));
      return matrix(parents.get(index),depth+1).multiply(local);
    }
    for (const part of model.parts) {
      const geo = new T.BufferGeometry();
      const pos = new T.BufferAttribute(part.position.slice(),3);
      const colors = new Float32Array(part.position.length);
      const a = new T.Color(0x4656be), b = new T.Color(0x48e4eb), color = new T.Color();
      for (let i=0; i<pos.count; i++) {
        const u = pos.getX(i), v = pos.getY(i);
        if (bend) {
          // Demo-only display coordinates. Counts and locations always use the original GLB.
          const x = (u-0.5)*2.3, z = (0.5-v)*1.85;
          const y = 0.32*Math.sin(5*u+3*v) + 0.19*Math.cos(8*v-2*u) + 0.13*Math.sin(9*u-4*v);
          pos.setXYZ(i,x,y,z);
          color.copy(a).lerp(b,0.5+0.46*Math.sin(4*u-2*v+0.3));
        } else color.set(0x79bcca);
        color.toArray(colors,i*3);
      }
      geo.setAttribute('position',pos);
      geo.setAttribute('color',new T.BufferAttribute(colors,3));
      if (part.indices) geo.setIndex(new T.BufferAttribute(part.indices,1));
      if (bend) { geo.rotateY(-0.42); geo.rotateX(0.69); }
      else geo.applyMatrix4(matrix(transforms.get(part.mesh)));
      geo.computeVertexNormals();
      const item = new T.Mesh(geo,surface);
      item.userData.base = part.base;
      const grid = new T.Mesh(geo,lines);
      grid.visible = wire;
      item.add(grid); next.add(item);
    }
    const bounds = new T.Box3().setFromObject(next);
    const scale = 2 / Math.max(...bounds.getSize(new T.Vector3()).toArray());
    if (!Number.isFinite(scale) || scale <= 0) throw Error('invalid');
    next.position.copy(bounds.getCenter(new T.Vector3())).multiplyScalar(-scale);
    next.scale.setScalar(scale); next.updateMatrixWorld();
    if (group) {
      scene.remove(group);
      for (const item of group.children) item.geometry.dispose();
    }
    next.userData.vertices = model.vertices;
    group = next; scene.add(group); home(); mark([]);
  }
  function mark(ids, faces=false) {
    if (pins) { scene.remove(pins); pins.geometry.dispose(); pins = null; }
    if (!ids.length) { render(); return true; }
    const spans = group.children.map(item => ({
      base:item.userData.base, count:item.geometry.attributes.position.count
    }));
    const hits = locateVertices(ids, spans, group.userData.vertices);
    if (!hits) { render(); return false; }
    const points = hits.map(([part, local]) => new T.Vector3()
      .fromBufferAttribute(group.children[part].geometry.attributes.position, local)
      .applyMatrix4(group.matrixWorld));
    if (points.length) {
      const geometry = new T.BufferGeometry().setFromPoints(points);
      if (faces) {
        geometry.addGroup(0,3,0);
        if (points.length === 6) geometry.addGroup(3,3,1);
        pins = new T.Mesh(geometry,crossing);
      } else pins = new T.Points(geometry,dot);
      pins.renderOrder = 10; scene.add(pins);
    }
    render();
    return true;
  }
  const sampleMaterial = new T.PointsMaterial({color:0x67e8f9, size:7, sizeAttenuation:false,
    transparent:true, opacity:0.85, depthTest:false, depthWrite:false});
  let markers;
  function setSamples(faces) {
    if (markers) {
      scene.remove(markers);
      markers.geometry.dispose();
      markers = null;
    }
    if (!faces?.length) return;
    const spans = group.children.map(item => ({
      base:item.userData.base, count:item.geometry.attributes.position.count
    }));
    const hits = locateVertices(faces.flatMap(f=>f.verts), spans, group.userData.vertices);
    if (!hits) return;
    const points = faces.map((face,i)=>{
      const center = new T.Vector3();
      for (const [part,local] of hits.slice(i*3,i*3+3))
        center.add(new T.Vector3().fromBufferAttribute(group.children[part].geometry.attributes.position,local));
      return center.divideScalar(3).applyMatrix4(group.matrixWorld);
    });
    markers = new T.Points(new T.BufferGeometry().setFromPoints(points),sampleMaterial);
    markers.userData.ids = faces.map(f=>f.id);
    markers.renderOrder = 9;
    scene.add(markers);
  }
  // Raycast only the mesh surfaces, excluding wireframe children and overlays.
  function pickFace(event) {
    if (!group) return;
    const rect = canvas.getBoundingClientRect();
    const ray = new T.Raycaster();
    ray.setFromCamera(new T.Vector2(2*(event.clientX-rect.left)/rect.width-1,
      1-2*(event.clientY-rect.top)/rect.height),camera);
    const [hit] = ray.intersectObjects(group.children,false);
    const ids = markers?.userData.ids ?? [];
    let nearest, distance = 8;
    const pt = new T.Vector3();
    for (let i=0;i<ids.length;i++) {
      pt.fromBufferAttribute(markers.geometry.attributes.position,i).project(camera);
      if (Math.abs(pt.z)>1) continue;
      const d = Math.hypot((pt.x+1)*rect.width/2-event.clientX+rect.left,
        (1-pt.y)*rect.height/2-event.clientY+rect.top);
      if (d<distance) { nearest=ids[i]; distance=d; }
    }
    if (!hit) return nearest;
    let id = hit.faceIndex;
    for (const item of group.children) {
      if (item === hit.object) return ids.includes(id) ? id : nearest;
      id += (item.geometry.index ?? item.geometry.attributes.position).count / 3;
    }
  }
  function focus() {
    if (!pins) return;
    const sphere = new T.Box3().setFromObject(pins).getBoundingSphere(new T.Sphere());
    const state = captureView(camera, controls);
    const aspect = camera.aspect;
    aim(camera, controls, sphere.center, fitDistance(camera, sphere.radius,
      Math.max(pins.isMesh ? 0.08 : 0.22, sphere.radius * 4.7 / Math.min(1, camera.aspect))));
    render();
    return () => {
      restoreView(camera, controls, state);
      if (aspect !== camera.aspect) aim(camera, controls, state.target,
        controls.getDistance() * Math.min(1, aspect) / Math.min(1, camera.aspect));
      render();
    };
  }
  function toggle() {
    wire = !wire;
    for (const child of group.children) child.children[0].visible = wire;
    render(); return wire;
  }
  function zoom(amount) {
    camera.position.sub(controls.target).multiplyScalar(amount).add(controls.target);
    controls.update(); render();
  }
  canvas.onkeydown = event => {
    const step = {ArrowLeft:[-0.12,0],ArrowRight:[0.12,0],ArrowUp:[0,-0.12],ArrowDown:[0,0.12]}[event.key];
    if (!step) return;
    event.preventDefault();
    const offset = new T.Spherical().setFromVector3(camera.position.clone().sub(controls.target));
    offset.theta += step[0]; offset.phi += step[1]; offset.makeSafe();
    camera.position.setFromSpherical(offset).add(controls.target);
    controls.update(); render();
  };
  function dispose() {
    observer.disconnect();
    canvas.onkeydown = null;
    controls.removeEventListener('change', render);
    controls.dispose();
    for (const item of group?.children ?? []) item.geometry.dispose();
    setSamples(null);
    sampleMaterial.dispose();
    pins?.geometry.dispose();
    dot.map.dispose();
    for (const material of [surface, lines, dot, ...crossing]) material.dispose();
    base.dispose();
  }
  return {load, home, mark, setSamples, pickFace, focus, toggle, zoom, dispose};
}
