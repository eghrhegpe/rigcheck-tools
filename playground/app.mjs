import {inspect, report, maxBytes} from './inspect.mjs';
import {inspectObjText} from './inspectObj.mjs';
import {viewer} from './view.mjs';

const $ = id => document.getElementById(id);
const words = {
  title:['Inspect a GLB, VRM or OBJ','检查 GLB/VRM/OBJ 模型'],
  privacy:['Drop a GLB, VRM or OBJ into the viewport or open a file. Your model stays in this browser.','拖入 GLB、VRM 或 OBJ，或打开文件。模型只在浏览器本地处理。'],
  demo:['Load demo','载入示例'],open:['Open GLB/VRM/OBJ','打开 GLB/VRM/OBJ'],drop:['Drop one GLB, VRM or OBJ','松开以检查 GLB、VRM 或 OBJ'],
  wire:['Wireframe','线框'],bend:['Illustrative bend','弯曲示意'],report:['Inspection','检查报告'],
  preset:['Target','目标'],save:['↓  Export JSON','↓  导出 JSON'],docs:['Full CLI guide ↗','完整 CLI 指南 ↗'],
  limits:['Supported files and limits','支持范围与限制'],
  vertices:['Vertices','顶点'],tri:['Triangles','三角面'],bones:['Joints','骨骼'],parts:['Primitives','图元'],
  issues:['Findings','检查发现'],none:['No issues in checked items','已检查项未见异常'],
  skipped:['No weight data. Weight checks skipped.','没有权重数据，已跳过权重检查。'],
  subset:['Partial check • Geometry budgets, topology, UV structure, skin weights and VRM humanoid mapping. Deformation, poses and animation playback are not tested.','局部检查 · 覆盖几何预算、拓扑、UV 结构、蒙皮权重与 VRM 人形骨骼映射，未检测形变、姿态与动画播放。'],
  support:['Up to 96 MiB. Uncompressed GLB 2.0 triangle meshes (geometry, topology, UV structure, skin weights and animation key counts), VRM files (GLB container plus humanoid mapping check; materials, expressions and spring physics are not evaluated) and OBJ polygon meshes (geometry, triangulated faces, topology and vt UV structure; vn counted only). First node per mesh, base positions only. No textures, skin deformation or external files. The bend changes the demo display only. For repeated meshes, multiple skins or non-indexed triangles, verify with the CLI.','上限 96 MiB。支持未压缩 GLB 2.0 三角网格（几何、拓扑、UV 结构、蒙皮权重与动画关键帧计数）、VRM 文件（按 GLB 容器读取并检查人形骨骼映射，不评估材质、表情与弹簧物理）与 OBJ 多边形网格（几何、三角化面、拓扑与 vt UV 结构，法线仅计数）。每个网格显示首个节点的基础几何，无贴图、蒙皮变形或外部文件。弯曲仅为示例显示效果。重复实例、多套骨架或无索引网格请另用 CLI 核实。'],
  drag:['Drag to orbit · Scroll to zoom','拖动旋转 · 滚轮缩放'],focus:['Focus on vertices','聚焦顶点'],
  pins:['highlighted','个已标记'],home:['Reset view','重置视角'],plus:['Zoom in','放大'],minus:['Zoom out','缩小'],
  model:['3D mesh. Use arrow keys to orbit.','三维网格，方向键旋转。'],
  size:['File or mesh exceeds preview limits.','文件或网格超过预览上限。'],
  invalid:['Could not read the file. Check it and try again.','无法读取该文件，请检查后重试。'],
  format:['Unsupported format. Use an uncompressed GLB 2.0, VRM or a plain OBJ.','暂不支持此格式，请使用未压缩 GLB 2.0、VRM 或纯 OBJ。'],
  old:['Showing the previous model.','仍显示上一个模型。'],
  missing:['Weights checked on','已检查权重的顶点'],multi:['Multiple skins. Per-skin mapping and dominance skipped.','多套骨架，已跳过逐骨架映射与主导权重检查。'],
  plain:['Non-indexed triangles counted from positions.','无索引三角形按顶点数计算。'],
  graphics:['3D preview unavailable. Check WebGL 2 support. Reports still work.','三维预览不可用，请检查 WebGL 2 支持。仍可查看报告。'],
  demoError:['Cannot load demo. Restart the preview server.','无法载入示例，请重启预览服务。'],
  objMeta:['OBJ geometry and vt UV structure are checked; normals are counted only. Textures are not rendered.','OBJ 检查几何与 vt UV 结构，法线仅计数，不渲染贴图。'],
  vrmMeta:['VRM {version} · humanoid {mapped} mapped · required missing {missing} · invalid nodes {invalid} · expressions {expressions} · spring chains {springs}','VRM {version} · 人形骨骼 {mapped} 已映射 · 必填缺失 {missing} · 无效节点 {invalid} · 表情 {expressions} · 弹簧链 {springs}'],
  topoMeta:['Topology: {boundary} boundary edges · {nonmanifold} non-manifold edges · {degenerate} degenerate faces','拓扑：边界边 {boundary} · 非流形边 {nonmanifold} · 退化面 {degenerate}'],
  uvMeta:['UV: {triangles}/{total} tris · {islands} islands · coverage {coverage}% · degenerate {degenerate} · overlap {overlap}%','UV：{triangles}/{total} 三角面 · {islands} 个岛 · 覆盖 {coverage}% · 退化 {degenerate} · 重叠 {overlap}%'],
  uvMetaNoOverlap:['UV: {triangles}/{total} tris · {islands} islands · coverage {coverage}% · degenerate {degenerate} · overlap skipped','UV：{triangles}/{total} 三角面 · {islands} 个岛 · 覆盖 {coverage}% · 退化 {degenerate} · 重叠已跳过'],
  animMeta:['Animations: {count} · {channels} channels · {maxKeys} max keys','动画：{count} 段 · {channels} 通道 · 最长 {maxKeys} 帧'],
};
const descriptions = {
  UNWEIGHTED_VERTS:['Unweighted vertices','无权重顶点','These vertices have no bone influence. Assign them to deform bones before normalizing.','这些顶点没有骨骼影响。先分配到变形骨骼，再归一化。'],
  WEIGHT_SUM:['Weight sum mismatch','权重和异常','The sum differs from 1 by more than 0.01. Fix zero rows first, then normalize.','权重和与 1 的偏差超过 0.01。先修复零权重，再归一化。'],
  TOO_DOMINANT:['Dominant joint','单骨权重集中','Check whether this much of the mesh should move with one joint.','确认网格是否应由这根骨骼集中驱动。'],
  TRI_BUDGET:['Triangle budget','面数超限','Review the target or reduce geometry before binding.','核实目标档位，必要时先减面再绑定。'],
  BONE_BUDGET:['Joint budget','骨骼超限','Review unused joints or change the target.','检查冗余骨骼或调整目标档位。'],
  RIG_NO_SKIN:['Missing skin','缺少蒙皮','Export skin bindings with the mesh.','导出网格时保留蒙皮绑定。'],
  RIG_NO_JOINTS:['Missing joint indices','缺少骨骼索引','Export JOINTS_0 with WEIGHTS_0.','将 JOINTS_0 和 WEIGHTS_0 一同导出。'],
  RIG_NO_WEIGHTS:['Missing weights','缺少权重','Export WEIGHTS_0 with JOINTS_0.','将 WEIGHTS_0 和 JOINTS_0 一同导出。'],
  RIG_EMPTY_SKIN:['Empty skin','空蒙皮','Check the exported skeleton.','检查导出的骨架。'],
  JOINT_INDEX_OOR:['Invalid joint index','骨骼索引越界','Check joint indices against skin.joints.','将骨骼索引与 skin.joints 核对。'],
  VRM_EXT_MISSING:['Missing VRM extension','缺少 VRM 扩展','A .vrm file needs the VRM or VRMC_vrm extension. Export it from a VRM exporter.','.vrm 文件需要 VRM 或 VRMC_vrm 扩展，请用 VRM 导出器重新导出。'],
  VRM_HUMANOID_MISSING:['Missing humanoid bones','缺少人形必需骨','VRM requires 15 humanoid bones. Map the missing bones before delivery.','VRM 要求 15 根必需人形骨，交付前补全映射。'],
  VRM_HUMANOID_OOR:['Invalid humanoid bone node','人形骨骼节点无效','A humanoid bone points to a missing or out-of-range node. Fix the mapping.','有人形骨骼指向不存在或越界的节点，请修正映射。'],
  JOINTS_1:['Second weight set','存在第二组权重','JOINTS_1/WEIGHTS_1 gives a vertex more than 4 influences. Many importers keep only the first set.','JOINTS_1/WEIGHTS_1 让单顶点超过 4 根骨影响，很多导入器只保留第一组。'],
  MAX_INFLUENCES:['Too many influences','单顶点骨影响过多','Some vertices are influenced by more than 4 bones. Engines may drop the extra groups.','部分顶点受超过 4 根骨影响，引擎可能截断多余的权重组。'],
  MULTI_SKIN_ANATOMY:['Multiple skins','多套蒙皮','This model uses multiple skins. Per-skin checks may be incomplete.','模型使用了多套蒙皮，逐骨架检查可能不完整。'],
  JOINT_PALETTE:['Joint palette over 256','骨骼调色板超 256','The skins declare more than 256 joints. Some engines split or reject the mesh.','蒙皮声明的关节超过 256 个，部分引擎会拆分或拒绝导入。'],
  ANIM_CONSTANT:['Constant animation','常量动画','An animation has at most 2 keyframes on every channel, so playback will not move.','某段动画所有通道最多只有 2 帧关键帧，播放时不会动。'],
  DEGENERATE_FACES:['Degenerate faces','退化面','Faces have repeated vertices or zero area. Clean them before delivery.','存在重复顶点或面积为零的面，交付前清理或合并。'],
  NONMANIFOLD_EDGES:['Non-manifold edges','非流形边','Edges shared by more than two faces can break solid operations and some engines.','被三个以上面共用的边会破坏实体操作，部分引擎也可能报错。'],
  UV_ABSENT:['No UV coordinates','没有 UV 坐标','The model has no texture coordinates. Texturing and baking require UVs.','模型没有纹理坐标，贴图与烘焙前需要先展 UV。'],
  UV_DEGENERATE:['Degenerate UV faces','UV 塌陷面','More than 0.1% of UV faces have near-zero area and receive no texels.','超过 0.1% 的 UV 面面积接近零，在贴图上拿不到纹素。'],
  UV_OVERLAP:['Overlapping UV faces','UV 重叠','UV faces from the same material overlap significantly. Fix the layout before baking.','同一材质下有较多 UV 面重叠，烘焙前需修正布局。'],
  VERT_BUDGET:['Vertex budget','顶点预算','More than 200,000 vertices. Review the realtime vertex budget.','顶点数超过 200,000，核实实时预算。'],
};
let lang = 1, view, rules, current, selected = 0, bent = true, sequence = 0;
const t = k => words[k][lang];
const num = n => n.toLocaleString('en-US');
const fill = (text,vars) => text.replace(/\{(\w+)\}/g,(_,k)=>vars[k]);
function node(tag,text,cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function error(message) {
  $('error').textContent = message;
  $('error').hidden = !message;
}
function translate() {
  document.documentElement.lang = lang ? 'zh-CN' : 'en';
  $('lang').textContent = lang ? 'English' : '中文';
  for (const el of document.querySelectorAll('[data-t]')) el.textContent = t(el.dataset.t);
  for (const id of ['plus','minus','home','model']) {
    $(id).title = t(id); $(id).setAttribute('aria-label',t(id));
  }
  $('limits').textContent = t('support');
  draw();
}
function meter(key,n,max) {
  const box = node('div'), line = node('div',undefined,'meter');
  line.append(node('span',t(key)),node('b',num(n)+' / '+(max ? num(max) : '—')));
  const track = node('div',undefined,'track');
  const fill = node('div',undefined,max && n>max ? 'warn':'ok');
  fill.style.width = (max ? Math.min(100,100*n/max) : 0)+'%';
  track.append(fill); box.append(line,track);
  return box;
}
function draw() {
  if (!current) return;
  const {model,name} = current;
  const result = report(model,$('preset').value,rules,name);
  current.result = result;
  const b = result.budget, items = [...result.findings];
  if (b.tri > b.tri_limit) items.push({code:'TRI_BUDGET',level:b.verdict==='BLOCKED'?'FAIL':'WARN',value:'+'+num(b.tri-b.tri_limit)});
  if (b.bones_verdict==='WARN') items.push({code:'BONE_BUDGET',level:'WARN',value:'+'+num(b.bones-b.bones_limit)});
  $('stats').replaceChildren(...['vertices','tri','bones','parts'].map((key,i)=>{
    const el = node('div',t(key));
    el.prepend(node('b',num([model.vertices,b.tri,b.bones,model.parts.length][i])));
    return el;
  }));
  $('budget').replaceChildren(meter('tri',b.tri,b.tri_limit), meter('bones',b.bones,b.bones_limit));
  $('headline').textContent = items.length ? t('issues') : t('none');
  $('count').textContent = items.length ? String(items.length) : '';
  selected = Math.max(0, Math.min(items.length-1,selected));
  $('items').replaceChildren(...items.map((f,i)=>{
    const el = node('button');
    el.setAttribute('aria-pressed',i===selected);
    el.append(node('small',f.level,f.level.toLowerCase()),node('span',descriptions[f.code][lang]),
      node('b',f.where?.count ?? f.value ?? (f.pct ? f.pct.toFixed(1)+'%' : '')));
    el.onclick = () => { selected=i; view?.home(); draw(); $('items').children[i].focus({preventScroll:true}); };
    return el;
  }));
  const f = items[selected], ids = f?.where?.verts ?? f?.where?.rows ?? [];
  const mapped = view?.mark(ids);
  $('legend').className = ids.length && mapped ? 'marked' : '';
  $('legend').textContent = !view ? t('graphics') : !mapped ?
    ['Vertex mapping unavailable', '顶点映射不可用'][lang] : (ids.length ? ids.length+' '+t('pins')+' · ' : '')+t('drag');
  const detail = $('detail');
  detail.replaceChildren();
  if (f) {
    detail.append(node('code',f.code),node('p',descriptions[f.code][lang+2]));
    if (f.where?.anims) detail.append(node('p',f.where.anims.join(', ')));
    if (f.where?.bones) detail.append(node('p',f.where.bones.join(', ')));
    if (ids.length && mapped) {
      const focus = node('button',t('focus')+' ↗');
      let restore;
      focus.onclick = () => {
        if (restore) {
          restore();
          restore = null;
        } else restore = view.focus();
        focus.textContent = restore ? ['Return to previous view', '返回原视角'][lang] : t('focus')+' ↗';
      };
      detail.append(focus);
    }
  }
  if (model.weighted < model.vertices) detail.append(node('p',model.weighted ?
    t('missing')+' '+model.weighted+' / '+model.vertices : t('skipped')));
  if (model.multiple) detail.append(node('p',t('multi')));
  if (model.unindexed) detail.append(node('p',t('plain')));
  if (model.uvs !== undefined) {
    detail.append(node('p', `${t('objMeta')} (vt ${num(model.uvs)} · vn ${num(model.normals)})`));
  }
  if (model.vrm) {
    const v = model.vrm;
    detail.append(node('p', fill(t('vrmMeta'), {version:v.version, mapped:num(v.humanoid.mapped),
      missing:v.humanoid.missing.length, invalid:v.humanoid.invalid.length,
      expressions:num(v.expressions), springs:num(v.springs)})));
  }
  if (model.topology) {
    const tp = model.topology;
    detail.append(node('p', fill(t('topoMeta'), {boundary:num(tp.boundaryEdges),
      nonmanifold:num(tp.nonmanifoldEdges), degenerate:num(tp.degenerate)})));
  }
  if (model.uv?.triangles) {
    const u = model.uv;
    let line = fill(t(u.overlap ? 'uvMeta' : 'uvMetaNoOverlap'), {
      triangles:num(u.triangles), total:num(model.tri), islands:num(u.islands),
      coverage:(100*u.coverage).toFixed(1), degenerate:num(u.degenerate),
      overlap:u.overlap ? (100*u.overlap.areaFrac).toFixed(2) : '—'});
    if (u.overlap?.verdict === 'DUST') line += lang ? '（尘埃级）' : ' (dust)';
    detail.append(node('p', line));
  }
  if (model.animations) {
    const a = model.animations;
    detail.append(node('p', fill(t('animMeta'), {count:num(a.count), channels:num(a.channels), maxKeys:num(a.maxKeys)})));
  }
  detail.hidden = !detail.children.length;
  $('scope').textContent = t('subset');
  $('save').disabled = false;
}
async function open(file) {
  const ticket = ++sequence;
  try {
    const isObj = !!file && /\.obj$/i.test(file.name);
    const isVrm = !!file && /\.vrm(\.glb)?$/i.test(file.name);
    if (file && !/(\.glb|\.vrm|\.obj)$/i.test(file.name)) throw Error('format');
    if (file && file.size > maxBytes) throw Error('size');
    const data = file ? await file.arrayBuffer() : await fetch('./demo_bad_rig.glb').then(r=>r.arrayBuffer());
    if (ticket !== sequence) return;
    const model = isObj ? inspectObjText(new TextDecoder().decode(data)) : inspect(data,isVrm);
    view?.load(model,!file);
    current = {model,name:file?.name ?? 'demo_bad_rig.glb'};
    selected = 0; bent = !file;
    $('bend').hidden = !!file || isObj;
    $('bend').setAttribute('aria-pressed',bent);
    $('name').textContent = current.name;
    $('fmt').textContent = isObj ? 'OBJ' : (isVrm || model.vrm) ? 'VRM' : 'GLB';
    $('size').textContent = (data.byteLength/1024).toLocaleString('en-US',{maximumFractionDigits:0})+' KiB';
    draw(); error('');
  } catch (e) {
    if (ticket !== sequence) return;
    error((file ? t(['size','format'].includes(e.message) ? e.message : 'invalid') : t('demoError'))+
          (current ? ' '+t('old') : ''));
  }
}
translate();
try { view = viewer($('model')); } catch {
  for (const id of ['wire','bend','plus','minus','home']) $(id).disabled = true;
}
rules = await fetch('./rules.json').then(r=>r.json());
for (const key of Object.keys(rules.tiers)) $('preset').add(new Option(key.toUpperCase(),key));
$('preset').value = 'quest';
$('preset').onchange = () => {selected=0; draw();};
$('lang').onclick = () => {lang=1-lang; translate();};
$('wire').onclick = () => $('wire').setAttribute('aria-pressed',view.toggle());
$('home').onclick = () => { view.home(); draw(); };
$('plus').onclick = () => view.zoom(0.8);
$('minus').onclick = () => view.zoom(1.25);
$('bend').onclick = () => {
  if (!current) return;
  bent = !bent; view.load(current.model,bent); $('bend').setAttribute('aria-pressed',bent); draw();
};
$('demo').onclick = () => open(null);
$('open').onclick = () => $('file').click();
$('file').onchange = e => {const file = e.target.files[0]; if (file) open(file); e.target.value='';};
window.ondragover = e => {e.preventDefault(); $('drop').hidden=false;};
window.ondragleave = e => {if (!e.relatedTarget) $('drop').hidden=true;};
window.ondrop = e => {
  e.preventDefault(); $('drop').hidden=true;
  if (e.dataTransfer.files.length===1) open(e.dataTransfer.files[0]);
  else error(t('drop'));
};
$('save').onclick = () => {
  const url = URL.createObjectURL(new Blob([JSON.stringify(current.result,null,2)],{type:'application/json'}));
  const link = node('a'); link.href = url; link.download = 'rigcheck-playground.json'; link.click();
  setTimeout(()=>URL.revokeObjectURL(url),3000);
};
await open(null);
