import {segmentDistance, partitionIslandCorners, UV_RAMP, rampPosition} from './inspectMesh.mjs';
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
  let group, pins, wire = true, marks = true;
  const crossing = [0xff5679, 0xffd452].map(color => new T.MeshBasicMaterial({
    color, side:T.DoubleSide, transparent:true, opacity:0.84, depthTest:false, depthWrite:false
  }));
  crossing.push(new T.MeshBasicMaterial({color:0x67e8f9, side:T.DoubleSide,
    transparent:true, opacity:0.32, depthTest:true, depthWrite:false,
    polygonOffset:true, polygonOffsetFactor:-2, polygonOffsetUnits:-2}));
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

  const basic = {side:T.DoubleSide, polygonOffset:true, polygonOffsetFactor:1, polygonOffsetUnits:1};
  const ghost = new T.MeshBasicMaterial({color:0x94b6c8,transparent:true,opacity:0.14,
    depthWrite:false,side:T.FrontSide});
  const isolatedSolid = new T.MeshStandardMaterial({...basic,color:0x79bcca,roughness:0.7});
  const hidden = new T.MeshBasicMaterial({visible:false});
  let isolated = null;
  const absent = new T.MeshBasicMaterial({...basic,color:0x787f89});
  const heat = new T.MeshLambertMaterial({...basic,vertexColors:true});
  // Unlit ramp keeps the same numeric value the same color on either side of a mesh.
  const rampMaterial = new T.MeshBasicMaterial({...basic,vertexColors:true,toneMapped:false});
  const stops = UV_RAMP.map(hex=>new T.Color(hex).convertLinearToSRGB());
  const ramp = Array.from({length:1025},(_,i)=>{
    const t = i/256, k = Math.min(3,Math.floor(t));
    return stops[k].clone().lerp(stops[k+1],t-k).convertSRGBToLinear();
  });
  const palette = [0x296899,0xffbf39,0xff405c,0xb275ff].map(c=>new T.Color(c));
  const tile = document.createElement('canvas');
  tile.width = tile.height = 64;
  const brush = tile.getContext('2d');
  brush.fillStyle = '#edf3fa'; brush.fillRect(0,0,64,64);
  brush.fillStyle = '#283342'; brush.fillRect(0,0,32,32); brush.fillRect(32,32,32,32);
  function mapped(map) {
    map.colorSpace = T.SRGBColorSpace;
    map.wrapS = map.wrapT = T.RepeatWrapping;
    map.anisotropy = Math.min(4,renderer.capabilities.getMaxAnisotropy());
    return new T.MeshBasicMaterial({...basic,map});
  }
  const checker = mapped(new T.CanvasTexture(tile));
  checker.map.repeat.set(32,32);
  const baseMaterials = new Map();
  function clearColors() {
    for (const mat of baseMaterials.values()) {
      mat.map.dispose(); mat.map.image.close(); mat.dispose();
    }
    baseMaterials.clear();
  }
  function releaseGroup() {
    clearColors();
    for (const item of group?.children ?? []) {
      item.geometry.dispose();
      item.children[1]?.geometry.dispose();
    }
  }
  // Keep the indexed surface intact for picking. Expand display corners for OBJ
  // seams and face-constant heat colors; missing UVs share a single gray draw.
  function overlay(item,layer,firstFace,model) {
    const source = item.geometry;
    const pos = source.attributes.position;
    const n = source.index?.count ?? pos.count;
    const xyz = new Float32Array(n*3), uv = new Float32Array(n*2), rgb = new Float32Array(n*3);
    const faceIds = new Uint32Array(n/3);
    let front = 0, back = n;
    for (let i=0;i<n;i+=3) {
      const valid = !layer.indices || (layer.indices[i]>=0 && layer.indices[i+1]>=0 && layer.indices[i+2]>=0);
      const dst = valid ? front : (back-=3);
      if (valid) front+=3;
      faceIds[dst/3] = firstFace+i/3;
      for (let j=0;j<3;j++) {
        const vi = source.index?.getX(i+j) ?? i+j;
        const ti = layer.indices?.[i+j] ?? i+j;
        const k = dst+j;
        xyz[k*3]=pos.getX(vi); xyz[k*3+1]=pos.getY(vi); xyz[k*3+2]=pos.getZ(vi);
        if (!valid) continue;
        uv[k*2]=layer.uv[ti*2];
        uv[k*2+1]=model.uvs===undefined ? layer.uv[ti*2+1] : 1-layer.uv[ti*2+1];

      }
    }
    const g = new T.BufferGeometry();
    g.setAttribute('position',new T.BufferAttribute(xyz,3));
    g.computeVertexNormals();
    g.setAttribute('uv',new T.BufferAttribute(uv,2));
    g.setAttribute('color',new T.BufferAttribute(rgb,3));
    if (front) g.addGroup(0,front,0);
    if (back<n) g.addGroup(back,n-back,1);
    const mesh = new T.Mesh(g,[absent,absent]);
    mesh.userData.faceIds = faceIds.subarray(0,front/3);
    item.add(mesh);
    return mesh;
  }
  let generation = 0;
  function paintFaces(mesh,model,scale) {
    const attr = mesh.geometry.attributes.color;
    const ids = mesh.userData.faceIds;
    for (let i=0;i<ids.length;i++) {
      const id = ids[i];
      let color;
      if (scale) {
        const pos = rampPosition(scale.value(id),scale.reference,scale.octaves);
        color = pos===null ? absent.color : ramp[Math.round(pos*1024)];
      } else color = palette[model.uvHeat.get(id) ?? 0];
      for (let j=0;j<3;j++) color.toArray(attr.array,i*9+j*3);
    }
    attr.needsUpdate = true;
  }
  function isolateMesh(mesh,grid,context) {
    const g = mesh.geometry, ids = mesh.userData.faceIds;
    const n = g.attributes.position.count;
    if (!isolated && !mesh.userData.partitioned) return;
    g.clearGroups();
    if (isolated) {
      if (!g.index) g.setIndex(new T.BufferAttribute(new Uint32Array(n),1));
      const end = partitionIslandCorners(g.index.array,ids,isolated);
      if (end) g.addGroup(0,end,0);
      if (end<n && context===ghost) g.addGroup(end,n-end,1);
      mesh.material[1] = context;
      grid.geometry = g;
      grid.material = [lines,hidden];
    } else {
      for (let i=0;i<n;i++) g.index.array[i]=i;
      const end = ids.length*3;
      if (end) g.addGroup(0,end,0);
      if (end<n) g.addGroup(end,n-end,1);
      mesh.material[1] = absent;
      grid.geometry = grid.parent.geometry;
      grid.material = lines;
    }
    g.index.needsUpdate = true;
    mesh.userData.partitioned = !!isolated;
  }
  async function shade(mode,model,localColor,scale,isolation,charts) {
    const ticket = ++generation;
    isolated = isolation && charts?.length ? new Set(charts.flat().map(f=>f.id)) : null;
    const context = isolation==='ghost' ? ghost : hidden;
    if (pins) pins.visible = marks && !isolated;
    const active = !!isolated || mode !== 'solid';
    surface.visible = !active;
    let firstFace = 0;
    const pending = new Map();
    for (const [i,item] of group.children.entries()) {
      item.userData.firstFace = firstFace;
      const layer = model.parts[i].uvLayer;
      item.material = active && !layer ? (isolated ? context : absent) : surface;
      const grid = item.children[0];
      grid.visible = wire && (!isolated || !!layer);
      let mesh = item.children[1];
      if (active && layer) {
        mesh ??= overlay(item,layer,firstFace,model);
        const source = localColor ?? model.baseColors?.get(layer.material);
        if (scale || mode==='heat') paintFaces(mesh,model,scale);
        mesh.material[0] = mode==='solid' ? isolatedSolid : scale ? rampMaterial : mode==='heat' ? heat : mode==='checker' ? checker : baseMaterials.get(source) ?? absent;
        if (mode==='color' && source && !baseMaterials.has(source)) {
          if (!pending.has(source)) pending.set(source,[]);
          pending.get(source).push(mesh);
        }
      }
      if (mesh) {
        isolateMesh(mesh,grid,context);
        mesh.visible = active;
      }
      firstFace += (item.geometry.index?.count ?? item.geometry.attributes.position.count)/3;
    }
    render();
    for (const [source,meshes] of pending) {
      if (ticket!==generation) return;
      let image;
      try { image = await createImageBitmap(source instanceof Blob ? source : new Blob([source])); }
      catch { continue; }
      if (ticket!==generation) { image.close(); return; }
      const map = new T.Texture(image);
      map.flipY = false;
      map.needsUpdate = true;
      const mat = mapped(map);
      baseMaterials.set(source,mat);
      for (const mesh of meshes) mesh.material[0] = mat;
      render();
    }
    if (ticket!==generation) return;
    return group.children.filter(item=>item.children[1] && item.children[1].material[0]!==absent).length;
  }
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
      releaseGroup();
    }
    generation++; isolated = null; surface.visible = true;
    next.userData.vertices = model.vertices;
    group = next; scene.add(group); home(); mark([]);
  }
  function mark(ids, faces=false, evidenceCount=ids.length) {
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
        if (evidenceCount === 6) geometry.addGroup(3,3,1);
        if (points.length > evidenceCount)
          geometry.addGroup(evidenceCount,points.length-evidenceCount,2);
        pins = new T.Mesh(geometry,crossing);
      } else pins = new T.Points(geometry,dot);
      pins.visible = marks && !isolated;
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
    markers.visible = marks;
    markers.userData.ids = faces.map(f=>f.id);
    markers.renderOrder = 9;
    scene.add(markers);
  }
  // Raycast only the mesh surfaces, excluding wireframe children and overlays.
  function pickFace(event, exact=false) {
    if (!group || (!marks && !exact)) return;
    const rect = canvas.getBoundingClientRect();
    const ray = new T.Raycaster();
    ray.setFromCamera(new T.Vector2(2*(event.clientX-rect.left)/rect.width-1,
      1-2*(event.clientY-rect.top)/rect.height),camera);
    const hit = ray.intersectObjects(group.children,false).find(h=>
      !isolated || isolated.has(h.object.userData.firstFace+h.faceIndex));
    const ids = exact ? [] : markers?.userData.ids ?? [];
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
      if (item === hit.object) return exact || ids.includes(id) ? id : nearest;
      id += (item.geometry.index ?? item.geometry.attributes.position).count / 3;
    }
  }
  function positions() {
    const xyz=new Float32Array(group.userData.vertices*3);
    for (const item of group.children)
      xyz.set(item.geometry.attributes.position.array,item.userData.base*3);
    return xyz;
  }
  let boundaries, endpoints;
  const edgeInk = new T.LineBasicMaterial({vertexColors:true,transparent:true,depthTest:false,depthWrite:false});
  const edgeDots = new T.PointsMaterial({color:0xff4277,size:9,sizeAttenuation:false,
    transparent:true,depthTest:false,depthWrite:false});
  function setEdges(sides=[],xyz,active,highlighted) {
    for (const object of [boundaries,endpoints]) if (object) {
      scene.remove(object);
      object.geometry.dispose();
    }
    boundaries=endpoints=null;
    if (sides.length) {
      const points=[], colors=[];
      const point=(side,k)=>new T.Vector3().fromArray(xyz,side.face.verts[k]*3).applyMatrix4(group.matrixWorld);
      for (const side of sides) {
        const color=new T.Color(side===active || side===active?.mate || highlighted?.has(side.edge) ? 0xff4277 :
          side.mate ? 0xffb52b : side.edge.kind==='open' ? 0x34e5fc : 0xbf81ff);
        colors.push(...color.toArray(),...color.toArray());
        points.push(point(side,side.i),point(side,side.j));
      }
      const geometry=new T.BufferGeometry().setFromPoints(points);
      geometry.setAttribute('color',new T.Float32BufferAttribute(colors,3));
      boundaries=new T.LineSegments(geometry,edgeInk);
      boundaries.renderOrder=15;
      scene.add(boundaries);
      if (active) {
        endpoints=new T.Points(new T.BufferGeometry().setFromPoints(
          [point(active,active.i),point(active,active.j)]),edgeDots);
        endpoints.renderOrder=16;
        scene.add(endpoints);
      }
    }
    render();
  }
  function pickEdge(event) {
    if (!boundaries) return -1;
    const rect=canvas.getBoundingClientRect(), pos=boundaries.geometry.attributes.position;
    const screen=i=>{
      const p=new T.Vector3().fromBufferAttribute(pos,i).project(camera);
      return Math.abs(p.z)>1 ? null : [(p.x+1)*rect.width/2,(1-p.y)*rect.height/2];
    };
    let best=7, hit=-1;
    for (let i=0;i<pos.count;i+=2) {
      const a=screen(i), b=screen(i+1);
      if (!a || !b) continue;
      const d=segmentDistance(event.clientX-rect.left,event.clientY-rect.top,a,b);
      if (d<best) {best=d;hit=i/2;}
    }
    return hit;
  }
  function focusEdge() {
    if (!endpoints) return;
    const sphere=new T.Box3().setFromObject(endpoints).getBoundingSphere(new T.Sphere());
    aim(camera,controls,sphere.center,Math.max(0.005,sphere.radius*10/Math.min(1,camera.aspect)));
    render();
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
  function showMarks(value) {
    marks = value;
    if (markers) markers.visible = marks;
    if (pins) pins.visible = marks && !isolated;
    render();
  }
  function toggle() {
    wire = !wire;
    for (const child of group.children) child.children[0].visible = wire && (!isolated || !!child.children[1]);
    render(); return wire;
  }
  function orient(x,z) {
    aim(camera,controls,controls.target,camera.position.distanceTo(controls.target),new T.Vector3(x,0,z));
    render();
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
    setEdges(); edgeInk.dispose(); edgeDots.dispose();
    observer.disconnect();
    canvas.onkeydown = null;
    controls.removeEventListener('change', render);
    controls.dispose();
    generation++; releaseGroup();
    rampMaterial.dispose(); checker.map.dispose(); checker.dispose(); heat.dispose(); absent.dispose();
    setSamples(null);
    sampleMaterial.dispose();
    pins?.geometry.dispose();
    dot.map.dispose();
    for (const material of [surface, lines, dot, ghost, isolatedSolid, hidden, ...crossing]) material.dispose();
    base.dispose();
  }
  return {positions,setEdges,pickEdge,focusEdge,load, showMarks, shade, clearColors, home, mark, setSamples, pickFace, focus, orient, toggle, zoom, dispose};
}
