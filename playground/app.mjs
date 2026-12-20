import {trialStatus} from "./semantics.mjs";
import {imageSize} from './inspectMaterial.mjs';
import {joinCategory,joinTrial,compareJoinCandidates,rigidRotationDeg,JOIN_STRATEGIES,adaptiveJoin,joinRisk, compareJoins, seamChains, seamAlignment, uvBoundaries, boundarySelection, segmentDistance, faceScale, UV_RAMP, UV_HEAT_HEX, uvProjection, pickUvFace, filterIslands, islandRows, rankIslands, islandDensity, islandScaleOverlay} from './inspectMesh.mjs';
import {inspect, report, maxBytes} from './inspect.mjs';
import {inspectObjText} from './inspectObj.mjs';
import {applyJoinModel} from './joinExport.mjs';
import {viewer} from './view.mjs';

const $ = id => document.getElementById(id);
const words = {
  front:['Front','正面'],side:['Right','右侧'],backView:['Back','背面'],
  fineScale:['High contrast','增强对比'],stretch:['Texture stretch','贴图拉伸'], density:['Texel density','纹素密度'],
  stretchKey:['Area-based scale · Blue compressed · 1× median · Red stretched','面积折算 · 蓝色压缩 · 1× 中位 · 红色拉伸'],
  densityKey:['Blue low · Center median · Red high','蓝色低密度 · 中间为中位数 · 红色高密度'],
  readFace:['Click a triangle to inspect · Gray means unavailable','点击三角面查看读数 · 灰色表示无有效读数'],
  noScale:['No usable UV and image dimensions','没有可用的 UV 和贴图尺寸'],
  noValue:['Unavailable','无有效读数'],
  marks:['Markers','标记'],shading:['3D display','3D 显示'],solid:['Inspection','检查材质'],baseColor:['Base color','真实底色'],
  checker:['Checkerboard','棋盘格'],heat:['UV heatmap','UV 缺陷热力图'],pickColor:['Choose image','选择贴图'],
  heatKey:['Purple: overlap or crossing · Red: collapsed / needle · Amber: distortion / outside · Blue: other · Gray: no UV',
    '紫色 重叠或穿插 · 红色 塌陷或针状 · 黄色 畸变或越界 · 蓝色 其他 · 灰色 无 UV'],
  noOverlap:['Overlap skipped','重叠已跳过'],gray:['Gray indicates missing UVs or texture','灰色表示缺少 UV 或贴图'],
  decoding:['Loading base color…','正在读取底色图…'],pickHint:['Choose the OBJ base color','请选择 OBJ 底色图'],

  title:['3D asset inspection','3D 资产体检'],
  privacy:['Drop a GLB, VRM or OBJ into the viewport or open a file. Your model stays in this browser.','拖入 GLB、VRM 或 OBJ，或打开文件。模型只在浏览器本地处理。'],
  demo:['Load demo','载入示例'],open:['Open GLB/VRM/OBJ','打开 GLB/VRM/OBJ'],drop:['Drop one GLB, VRM or OBJ','松开以检查 GLB、VRM 或 OBJ'],
  wire:['Wireframe','线框'],bend:['Illustrative bend','弯曲示意'],report:['Inspection','检查报告'],
  previewLabel:['Local inspection and trials · not formal acceptance','本地检查与试算 · 不等于正式验收'],
  undoPreview:['Undo last preview edit','撤销上次试改'],
  editedReport:['↓ Download edited preview report JSON','↓ 下载试改后的诊断 JSON'],
  previewObj:['Only this tab changes. Refreshing or opening another file discards preview edits.',
    '只改当前标签页的预览。刷新或打开其他文件会丢弃试改，源文件不变。'],
  previewReadOnly:['Read-only preview. Applying UV trials is available for OBJ only.',
    '当前只读。只有 OBJ 可以把 UV 试算应用到预览。'],
  previewApplied:['Applied to preview · UV islands ','已应用到预览 · UV 岛 '],
  previewUndone:['Undid last preview edit · UV islands ','已撤销上次试改 · UV 岛 '],
  preset:['Target','目标'],save:['↓  Export JSON','↓  导出 JSON'],docs:['Full CLI guide ↗','完整 CLI 指南 ↗'],
  limits:['Supported files and limits','支持范围与限制'],
  vertices:['Vertices','顶点'],tri:['Triangles','三角面'],bones:['Joints','骨骼'],parts:['Primitives','图元'],
  issues:['Findings','检查发现'],none:['No issues in checked items','已检查项未见异常'],
  skipped:['No weight data. Weight checks skipped.','没有权重数据，已跳过权重检查。'],
  crossing:['Static triangle crossings','静态穿插面组数'],
  skippedCrossing:['Skipped (compute limit)','已跳过（计算量超限）'],
  subset:['Partial check • Geometry budgets, topology, UV structure, material and texture structure, skin weights, animation structure and VRM humanoid mapping. Deformation, poses, rendered appearance and animation playback are not tested.','局部检查 · 覆盖几何预算、拓扑、UV 结构、材质贴图结构、蒙皮权重、动画结构与 VRM 人形骨骼映射，未检测形变、姿态、渲染观感与动画播放。'],
  support:['Up to 96 MiB. Uncompressed GLB 2.0 triangle meshes (geometry, topology, UV structure, PNG/JPEG texture dimensions, skin weights and animation channels), VRM files (GLB container plus humanoid mapping check; rendered appearance, expressions and spring physics are not evaluated) and OBJ polygon meshes (geometry, triangulated faces, topology and vt UV structure; vn counted only). First node per mesh, base positions only. UV previews use compatible embedded base colors or an OBJ image you choose. No skin deformation or automatic external downloads. The bend changes the demo display only. For repeated meshes, multiple skins or non-indexed triangles, verify with the CLI.','上限 96 MiB。支持未压缩 GLB 2.0 三角网格（几何、拓扑、UV 结构、PNG/JPEG 贴图尺寸、蒙皮权重与动画通道）、VRM 文件（按 GLB 容器读取并检查人形骨骼映射，不评估渲染观感、表情与弹簧物理）与 OBJ 多边形网格（几何、三角化面、拓扑与 vt UV 结构，法线仅计数）。每个网格显示首个节点的基础几何，UV 预览支持兼容的内嵌底色图或手动选择的 OBJ 贴图。不做蒙皮变形，不自动下载外部文件。弯曲仅为示例显示效果。重复实例、多套骨架或无索引网格请另用 CLI 核实。'],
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
  objMeta:['OBJ geometry and vt UV structure are checked; normals are counted only. Choose a local base color in the UV preview.','OBJ 检查几何与 vt UV 结构，法线仅计数。可在 UV 预览中选择本地底色图。'],
  vrmMeta:['VRM {version} · humanoid {mapped} mapped · required missing {missing} · invalid nodes {invalid} · expressions {expressions} · spring chains {springs}','VRM {version} · 人形骨骼 {mapped} 已映射 · 必填缺失 {missing} · 无效节点 {invalid} · 表情 {expressions} · 弹簧链 {springs}'],
  topoMeta:['Topology: {boundary} boundary edges · {nonmanifold} non-manifold edges · {degenerate} degenerate faces','拓扑：边界边 {boundary} · 非流形边 {nonmanifold} · 退化面 {degenerate}'],
  uvMeta:['UV: {triangles}/{total} tris · {islands} islands · coverage {coverage}% · degenerate {degenerate} · overlap {overlap}%','UV：{triangles}/{total} 三角面 · {islands} 个岛 · 覆盖 {coverage}% · 退化 {degenerate} · 重叠 {overlap}%'],
  uvMetaNoOverlap:['UV: {triangles}/{total} tris · {islands} islands · coverage {coverage}% · degenerate {degenerate} · overlap skipped','UV：{triangles}/{total} 三角面 · {islands} 个岛 · 覆盖 {coverage}% · 退化 {degenerate} · 重叠已跳过'],
  matMeta:['Materials: {materials} · textures {textures} · images {images} · {texels}M texel ≈ {vram} MiB','材质：{materials} · 纹理 {textures} · 图像 {images} · {texels}M texel ≈ {vram} MiB'],
  densityMeta:['Texel density: median {median} px/m · island worst {worst} · blur {blur} · spread {spread}×','纹素密度：中位 {median} px/m · 最稀岛 {worst} · 低密度岛 {blur} · 极差 {spread}×'],
  qualityMeta:['UV quality: {distorted} distorted · {needle} needle · {outCanvas} out of canvas · {flipped} flipped','UV 质量：畸变 {distorted} · 针状 {needle} · 越界 {outCanvas} · 翻绕 {flipped}'],
  animMeta:['Animations: {count} · {channels} channels · {maxKeys} max keys · {duration}s','动画：{count} 段 · {channels} 通道 · 最长 {maxKeys} 帧 · 时长 {duration}s'],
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
  SELFINT_CROSSING:['Intersecting triangles','三角面穿插','Review strict crossings in the static mesh. Separate parts may intersect intentionally.','检查静态网格中的穿插。独立部件之间可能有意相交。'],
  ANIM_CONSTANT:['Constant animation','常量动画','An animation has only one keyframe on every channel, so playback will not move.','某段动画所有通道只有 1 帧关键帧，播放时不会动。'],
  DEGENERATE_FACES:['Degenerate faces','退化面','Faces have repeated vertices or zero area. Clean them before delivery.','存在重复顶点或面积为零的面，交付前清理或合并。'],
  NONMANIFOLD_EDGES:['Non-manifold edges','非流形边','Edges shared by more than two faces can break solid operations and some engines.','被三个以上面共用的边会破坏实体操作，部分引擎也可能报错。'],
  UV_ABSENT:['No UV coordinates','没有 UV 坐标','The model has no texture coordinates. Texturing and baking require UVs.','模型没有纹理坐标，贴图与烘焙前需要先展 UV。'],
  UV_DEGENERATE:['Degenerate UV faces','UV 塌陷面','More than 0.1% of UV faces have near-zero area and receive no texels.','超过 0.1% 的 UV 面面积接近零，在贴图上拿不到纹素。'],
  UV_OVERLAP:['Overlapping UV faces','UV 重叠','UV faces from the same material overlap significantly. Fix the layout before baking.','同一材质下有较多 UV 面重叠，烘焙前需修正布局。'],
  UV_OUT_OF_CANVAS:['UV outside canvas','UV 超出画布','Some UV corners fall outside the 0-1 canvas. Repack or tile them intentionally.','部分 UV 角点超出 0-1 画布，需重排或确认是否为有意平铺。'],
  UV_NEEDLE:['Needle UV faces','针状 UV 面','Thin UV triangles waste texels and can flicker after filtering.','UV 三角形过窄会浪费纹素并导致采样闪烁。'],
  UV_DISTORTED:['Distorted UV faces','UV 拉伸面','The 3D-to-UV area ratio is far from the model median. Check stretching or compression.','3D 面积与 UV 面积比例明显偏离全模型中位数，可能存在拉伸或压缩。'],
  UV_FLIPPED:['Flipped UV winding','UV 绕序翻折','Some UV triangles have negative signed area. This is common with V-axis export differences.','部分 UV 三角形有向面积为负，可能来自 V 轴导出方向差异。'],
  UV_TEXEL_BLUR_MAJOR:['Major blurry islands','大面积低密度岛','Low-density islands cover enough surface to blur in close views. Expand their UV area.','低密度岛覆盖面积足以在近景发糊，需要扩大 UV 或降低细节。'],
  UV_TEXEL_BLUR_MINOR:['Minor blurry islands','小面积低密度岛','Small low-density islands were found. Review only if this part is close-up.','发现小面积低密度岛，仅在特写部位需要处理。'],
  UV_TEXEL_SPREAD:['Texel density spread','纹素密度极差大','p90/p10 density differs by more than 3x, so some areas are blurry while others are dense.','p90/p10 密度差超过 3 倍，局部可能同时存在糊与过密。'],
  TEXTURE_EXTERNAL:['External texture reference','外链贴图','The GLB points outside the binary. The browser cannot verify those image bytes.','GLB 引用了外部贴图，浏览器无法验证这些图像字节。'],
  TEXTURE_REF_BROKEN:['Broken texture reference','贴图引用无效','A material slot points to a missing texture or image index.','材质槽位指向不存在的纹理或图像索引。'],
  TEXTURE_REF_UNVERIFIED:['Unverified texture source','贴图来源未验证','A compressed or extension texture source was found but not decoded in the browser.','发现扩展或压缩贴图来源，浏览器未解码验证。'],
  IMAGE_SIZE_UNKNOWN:['Unknown image size','贴图尺寸未知','An embedded image header could not be read, so texel cost is partial.','内嵌图像头无法读取，纹素成本只统计已验证部分。'],
  TEXTURE_NON_POT:['Non power-of-two texture','非 2 的幂贴图','An embedded image edge is not a power of two. Some engines require mip padding.','内嵌贴图边长不是 2 的幂，部分引擎需要额外处理。'],
  PBR_INCOMPLETE:['Incomplete PBR maps','PBR 贴图不齐','A textured material is missing baseColor or metallicRoughness.','带贴图的材质缺少 baseColor 或 metallicRoughness。'],
  DRAWCALL_WARN:['Many materials','材质数偏高','Each material can add a draw call. Consider atlas or material merge.','每个材质可能增加 draw call，可考虑合图集或合并材质。'],
  DRAWCALL_BAD:['Material fragmentation','材质碎片化','More than 50 materials usually fragment rendering and batching.','超过 50 个材质通常会碎片化渲染与合批。'],
  NO_TEXTURES:['No embedded textures','没有内嵌贴图','The model has materials but no image bytes. This is normal for a white model.','模型有材质但没有内嵌图像字节，白模属正常情况。'],
  ANIM_TARGET_INVALID:['Invalid animation target','动画目标无效','A channel points to a missing node, sampler or unsupported path.','动画通道指向缺失节点、采样器或不受支持的路径。'],
  ANIM_TIMES:['Invalid animation times','动画时间轴异常','Sampler input times are not strictly increasing.','采样器输入时间未严格递增。'],
  ANIM_OUTPUT_COUNT:['Animation output mismatch','动画输出数量不符','Output accessor count does not match the interpolation and key count.','输出 accessor 数量与插值方式或关键帧数量不符。'],
  ANIM_QUAT_ZERO:['Zero rotation keyframe','零旋转关键帧','A rotation quaternion has zero length and cannot be interpolated.','旋转四元数长度为零，无法插值。'],
  ANIM_QUAT_NORM:['Unnormalized rotation','旋转四元数未归一','A rotation quaternion differs from unit length by more than 1%.','旋转四元数长度偏离单位长度超过 1%。'],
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
  updateShade();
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
// Left: sample locations in UV space. Right: the selected triangle(s), fitted together.
function islandRanking(panel, session, selectIsland) {
  const {model} = session;
  const metrics = {
    stretch:['Median stretch','拉伸中位数'], area:['UV area','UV 面积'],
    density:['Density','纹素密度'], defects:['Defect faces','缺陷面数']
  };
  const box = node('section',undefined,'islandRank');
  const title = node('h3',['UV island ranking','UV 岛排行榜'][lang]);
  const bar = node('div',undefined,'uvControls');
  const metric = node('select');
  metric.setAttribute('aria-label',['Sort by','排序指标'][lang]);
  for (const [key,names] of Object.entries(metrics)) metric.add(new Option(names[lang],key));
  metric.value = session.sortKey ?? 'defects';
  const direction = node('button'), locate = node('button');
  const list = node('div',undefined,'rankList');
  const foot = node('div',undefined,'uvControls');
  const back = node('button',['Previous page','上一页'][lang]);
  const more = node('button',['Next page','下一页'][lang]);
  const count = node('span'), note = node('p');
  bar.append(metric,direction,locate);
  foot.append(back,count,more);
  const filters = node('div',undefined,'islandFilters');
  const bounds = {};
  for (const [key,name] of [['Area',metrics.area],['Stretch',metrics.stretch]]) {
    filters.append(node('span',name[lang]));
    for (const edge of ['min','max']) {
      const input = node('input');
      input.type = 'number'; input.min = '0'; input.step = 'any';
      input.placeholder = edge==='min' ? ['Min','下限'][lang] : ['Max','上限'][lang];
      input.setAttribute('aria-label',name[lang]+' '+input.placeholder);
      input.oninput = applyFilters;
      bounds[edge+key] = input;
      filters.append(input);
    }
  }
  const overlap = node('select');
  overlap.setAttribute('aria-label',['UV overlap','UV 重叠'][lang]);
  for (const [value,label] of Object.entries({
    '':['Any overlap status','全部重叠状态'],yes:['Overlapping','有重叠'],
    no:['No overlap detected','未发现重叠'],unknown:['Unchecked','未检查']
  })) overlap.add(new Option(label[lang],value));
  overlap.onchange = applyFilters;
  const reset = node('button',['Reset filters','重置筛选'][lang]);
  reset.onclick = () => {
    for (const input of Object.values(bounds)) input.value = '';
    overlap.value = '';
    applyFilters();
  };
  const actions = node('div',undefined,'uvControls');
  const total = node('span'), all = node('button',['Select matches','全选结果'][lang]);
  const clear = node('button',['Clear','清空选择'][lang]);
  const checked = new Set();
  function sync() {
    selectIsland(checked.size ? checked.values().next().value[0] : selectedChart[0],checked);
    render();
  }
  function applyFilters() {
    if (checked.size) { checked.clear(); sync(); }
    sort();
  }
  all.onclick = () => {
    for (const row of sorted) checked.add(row.chart);
    sync();
    if (matchMedia('(max-width:880px)').matches) revealUV();
  };
  clear.onclick = () => { checked.clear(); sync(); };
  actions.append(overlap,reset,total,all,clear);
  box.append(title,bar,filters,actions,list,foot,note);
  panel.append(box);
  const size = 6;
  let page = 0, rows, sorted, pixels, selectedChart;
  function render() {
    const key = metric.value;
    const start = page*size;
    const unit = model.uvs===undefined ? ' px/m' : [' px/unit',' px/单位'][lang];
    list.replaceChildren(...sorted.slice(start,start+size).map((row,i)=>{
      const button = node('button');
      const suffix = {stretch:'×',area:'',density:unit,defects:[' faces',' 面'][lang]}[key];
      const value = row[key];
      const text = Number.isFinite(value) ? (key==='defects' ? value : +value.toPrecision(4))+suffix : '—';
      button.setAttribute('aria-pressed',row.chart===selectedChart);
      button.append(node('span',start+i+1),node('b','#'+row.id),node('span',text));
      button.onclick = () => {
        selectIsland(row.chart[0]);
        list.children[i]?.lastChild.focus({preventScroll:true});
        if (matchMedia("(max-width:880px)").matches) revealUV();
      };
      const line = node('div',undefined,'rankRow');
      const check = node('input');
      check.type = 'checkbox';
      check.checked = checked.has(row.chart);
      check.setAttribute('aria-label',['Select island ','选岛 '][lang]+row.id);
      check.onchange = () => {
        if (check.checked) checked.add(row.chart);
        else checked.delete(row.chart);
        sync();
        list.children[i]?.firstChild.focus({preventScroll:true});
      };
      line.append(check,button);
      return line;
    }));
    total.textContent = sorted.length+' / '+rows.length+' · '+['Selected ','已选 '][lang]+checked.size;
    all.disabled = !sorted.length;
    clear.disabled = !checked.size;
    locate.disabled = !sorted.some(row=>row.chart===selectedChart);
    const pages = Math.ceil(sorted.length/size);
    count.textContent = (page+1)+' / '+pages;
    back.disabled = !page;
    more.disabled = page+1===pages;
    foot.hidden = pages<=1;
    note.textContent = !sorted.length ? ['No matching islands','没有符合条件的岛'][lang] : key==='defects' ? ['Unique faces marked on the heatmap','按热图标记的三角面去重计数'][lang] :
      key==='density' && !Number.isFinite(sorted[0].density) ?
        (model.uvs!==undefined ? t('pickHint') : t('noScale')) : '';
  }
  function sort() {
    session.sortKey = metric.value;
    const query = {overlap:overlap.value};
    for (const [key,input] of Object.entries(bounds)) {
      if (input.value!=='') query[key] = input.valueAsNumber;
    }
    sorted = rankIslands(filterIslands(rows,query),metric.value,session.sortAsc);
    page = 0;
    direction.textContent = session.sortAsc ? ['↑ Asc','↑ 升序'][lang] : ['↓ Desc','↓ 降序'][lang];
    render();
  }
  function reveal() {
    const rank = sorted.findIndex(row=>row.chart===selectedChart);
    if (rank>=0) page = Math.floor(rank/size);
    render();
  }
  locate.textContent = ['Selected','当前岛'][lang];
  locate.onclick = reveal;
  metric.onchange = sort;
  direction.onclick = () => { session.sortAsc = !session.sortAsc; sort(); };
  back.onclick = () => { page--; render(); };
  more.onclick = () => { page++; render(); };
  return (chart,selection) => {
    const resetSelection = selection===null && checked.size;
    if (resetSelection) checked.clear();
    const changed = selectedChart && chart!==selectedChart;
    selectedChart = chart;
    if (!rows || pixels!==session.pixels) {
      pixels = session.pixels;
      rows = islandRows(model,pixels);
      sort();
    }
    if (changed && !selection) reveal();
    else if (resetSelection) render();
  };
}

// Draw both original islands and a rigid candidate using the same UV orientation.
function drawJoin(canvas,a,b,edges,fit,obj,risk) {
  const ctx=canvas.getContext('2d');
  ctx.clearRect(0,0,640,320);
  const moved=risk?.charts?.[1]??b.map(({uv})=>({uv:[...fit.transform(uv[0],uv[1]),
    ...fit.transform(uv[2],uv[3]),...fit.transform(uv[4],uv[5])]}));
  for (const left of [0,320]) {
    const project=uvProjection((left && risk?.charts?risk.charts[0]:a).concat(left?moved:b),left,false,obj);
    ctx.save();
    ctx.beginPath(); ctx.rect(left,0,320,320); ctx.clip();
    for (const other of [false,true]) {
      const chart=left && risk?.charts?risk.charts[+other]:other?b:a;
      const point=(uv,i)=>other && left && !risk?.charts ? project(...fit.transform(uv[i],uv[i+1])) : project(uv[i],uv[i+1]);
      ctx.fillStyle=ctx.strokeStyle=other?'#b285ff':'#27ced2';
      ctx.globalAlpha=0.57;
      ctx.lineWidth=0.65;
      for (let i=0;i<chart.length;i+=128) {
        ctx.beginPath();
        for (const {uv} of chart.slice(i,i+128)) {
          ctx.moveTo(...point(uv,0)); ctx.lineTo(...point(uv,2)); ctx.lineTo(...point(uv,4)); ctx.closePath();
        }
        ctx.fill(); ctx.stroke();
      }
      ctx.globalAlpha=1;
      ctx.lineWidth=other?2:5;
      ctx.strokeStyle=other?'#ff477e':'#ffb52b';
      ctx.beginPath();
      for (const side of edges) {
        const s=other?side.mate:side;
        const coords=left && risk?.mapped?risk.mapped.get(s.face):s.face.uv;
        ctx.moveTo(...point(coords,s.i*2)); ctx.lineTo(...point(coords,s.j*2));
      }
      ctx.stroke();
    }
    if (left && risk) {
      ctx.fillStyle='#ff332c';
      for (const poly of risk.polygons) {
        ctx.beginPath();
        for (const [x,y] of poly) ctx.lineTo(...project(x,y));
        ctx.closePath(); ctx.fill();
      }
    }
    ctx.restore();
  }
}

function selectJoinPreview(mode, paint, check, show) {
  paint();
  show(mode === 'rigid' ? null : check());
}

function loadJoinPreview(session, next, feedback) {
  session.editFeedback=feedback;
  session.model=next;
  session.edgeIndex=session.edgeXYZ=session.freeFace=null;
  session.activeCharts=[];
  view.load(next,bent);
  view.showMarks(true);
  changeShade();
  draw();
}

function undoPreviewJoin(session) {
  if (!session || !view) return false;
  const previous=session.undo?.pop();
  if (!previous) return false;
  loadJoinPreview(session,previous,'previewUndone');
  return true;
}

function renderPreviewState(session) {
  const edited=!!session.undo?.length;
  $('previewState').hidden=false;
  $('undoPreview').hidden=!edited;
  $('undoPreview').disabled=!edited;
  const feedback=session.editFeedback;
  $('previewFeedback').textContent=feedback
    ? t(feedback)+session.model.uvScales.islandStats.size+[' · source file unchanged',' · 源文件不变'][lang]
    : t(session.model.uvs===undefined?'previewReadOnly':'previewObj');
  $('name').textContent=session.name+(edited?[' · edited preview',' · 试改预览'][lang]:'');
  $('save').textContent=t(edited?'editedReport':'save');
}
$('undoPreview').onclick=()=>{
  if (!undoPreviewJoin(current)) return;
  if ($('undoPreview').hidden) $('open').focus({preventScroll:true});
};

function seamTools(session, selectIsland, paint, project) {
  const {model}=session;
  const box=node('div',undefined,'seamTools');
  const toggle=node('button',['UV boundaries','UV 接缝'][lang]);
  const summary=node('p'), reading=node('p'), bar=node('div',undefined,'uvControls');
  const neighbors=node('select'), mate=node('button',['Other side','跳到另一侧'][lang]);
  const focus=node('button',['Focus edge','聚焦缝边'][lang]);
  const legend=node('p',['Amber · seam / cyan · open / purple · uncertain. Pick an edge in either view.',
    '橙色接缝 · 青色开放边 · 紫色待确认。点击 UV 或 3D 边线定位。'][lang]);
  const unit=model.uvs===undefined?' m':[' units',' 模型单位'][lang];
  const length=n=>Number(n.toPrecision(4))+unit;
  const id=chart=>model.uvScales.islandStats.get(chart).id;
  const uv=(s,k,fn)=>fn(s.face.uv[k*2],s.face.uv[k*2+1]);
  neighbors.setAttribute('aria-label',['Adjacent island','相邻岛'][lang]);
  bar.append(neighbors,focus,mate);
  box.append(toggle,summary,bar,reading,legend);
  const candidate=node('div',undefined,'joinPreview');
  const chainSelect=node('select'), stats=node('p'), quality=node('p');
  chainSelect.setAttribute('aria-label',['Continuous seam chain','连续接缝链'][lang]);
  const canvas=node('canvas');
  canvas.width=640; canvas.height=320;
  canvas.setAttribute('aria-label',['Original and rigidly aligned UV islands','原始 UV 岛与刚性对齐预览'][lang]);
  const captions=node('div',undefined,'uvCaptions');
  captions.append(node('span',['Original','原始位置'][lang]),node('span',['Rigid fit','刚性对齐'][lang]));
  const riskText=node('p',undefined,'joinRisk');
  const experiment=node('button',['Compare local relaxation','对比局部松弛'][lang]);
  const comparison=node('div',undefined,'joinCompare');
  comparison.setAttribute('aria-live','polite');
  const names=lang?['刚性对齐','中点吸附','局部松弛']:['Rigid fit','Midpoint','Local relax'];
  function caption(name) {
    captions.lastChild.textContent=name;
    canvas.setAttribute('aria-label',captions.firstChild.textContent+' / '+name);
  }
  const trialText=node('p',undefined,'joinRisk');
  const apply=node('button',['Apply to this preview','应用到本次预览'][lang]);
  apply.hidden=true;
  const editNote=node('p',undefined,'joinRisk');
  editNote.setAttribute('aria-live','polite');
  const hint=node('p',['Red shows cross-island overlap summed by triangle pair. Trial also checks post-snap same-bank overlap, every other island, distortion and texture rotation. Applying a trial changes only this preview, not the source OBJ. Undo restores the previous preview.',
    '红色为两岛间交区，按三角面交叠面积累加。试算另查吸附后同岛重叠、其余所有岛冲突、畸变与纹理旋转。试算通过只读展示，应用只修改当前预览，源 OBJ 不变；撤销可恢复上一版预览。'][lang]);
  candidate.append(node('h3',['Join candidate','合岛候选预览'][lang]),stats,chainSelect,quality,riskText,trialText,apply,editNote,experiment,comparison,captions,canvas,hint);
  candidate.hidden=true;
  const rank=node('button',['Rank joins','候选排序'][lang]);
  const results=node('div',undefined,'joinResults');
  const batch=node('button',['Search all joins','批量自适应搜索'][lang]);
  const stop=node('button',['Stop search','停止搜索'][lang]);
  stop.hidden=true;
  const strategy=node('select');
  strategy.setAttribute('aria-label',['Join strategy','合岛策略'][lang]);
  const strategyNames={longest:['Longest seam','最长缝优先'][lang],lowRisk:['Lower risk','低风险优先'][lang],gain:['Actual gain','实际收益优先'][lang]};
  for (const key of JOIN_STRATEGIES) strategy.append(new Option(strategyNames[key],key));
  strategy.value='lowRisk';
  const rankNotes={
    longest:['Longest seam first, risk as tiebreak.','最长缝优先，风险次序位。'],
    lowRisk:['Fewer flipped or degenerate faces, then less relative overlap, then longer seams.','依次优先翻转及退化面少、相对重叠小、可减缝长大。'],
    gain:['Seam length relative to the smaller island area first, risk as tiebreak.','优先按缝长占较小岛面积的相对收益，风险次序位。']
  };
  strategy.onchange=()=>{ if (results.dataset.mode==='rank' && charts.length===1 && data) scan(false); };
  bar.append(strategy,rank,batch,stop);
  box.append(candidate,results);
  const obj=model.uvs!==undefined;
  const pct=n=>Number((n*100).toPrecision(3))+'%';
  const issueCount=r=>r.flips+r.collapsed+r.degenerate;
  let run=0;
  function busy(value) {
    rank.disabled=batch.disabled=value;
    stop.hidden=!value;
  }
  stop.onclick=()=>{
    run++;
    busy(false);
    results.textContent=['Search stopped','搜索已停止'][lang];
  };
  rank.onclick=()=>scan(false);
  batch.onclick=()=>scan(true);
  async function scan(adaptive) {
    const labels=lang?['可尝试','存在风险','建议放弃']:['Try','Risk','Skip'];
    const counts=[0,0,0];
    let potential=0;
    const token=++run, source=data, a=charts[0], ranked=[];
    let skipped=0, processed=0, last=performance.now(), remaining=4000000;
    busy(true);
    results.replaceChildren();
    const cancelled=()=>token!==run || !box.isConnected;
    async function pause() {
      if (performance.now()-last>24 && !cancelled()) {
        results.textContent=['Checking ','正在计算 '][lang]+(processed+skipped);
        await new Promise(resolve=>setTimeout(resolve,0));
        last=performance.now();
      }
    }
    for (const [b,sides] of source.neighbors) {
      for (const chain of seamChains(sides,model.uvScales.stretch).chains) {
        await pause();
        if (cancelled()) return;
        // Bound repeated scans of a large source chart across many neighbors.
        const faces=a.length+b.length,cost=faces*(adaptive?14:1);
        if (cost>remaining || (adaptive && faces>30000)) { skipped++; continue; }
        remaining-=cost;
        const fit=seamAlignment(chain.edges);
        if (adaptive) {
          // Retain scalar readings only. Rebuild the overlay on selection.
          const read=(mode,passes,strength)=>{
            const r=joinRisk(a,b,chain,fit,session.edgeXYZ,obj,false,2000000,mode,passes,strength);
            if (!r) return null;
            const {area,ratio,flips,collapsed,degenerate,distortion}=r;
            return {area,ratio,flips,collapsed,degenerate,distortion};
          };
          const rigid=read('rigid'),snap=read('snap');
          const result=await adaptiveJoin(rigid,snap,async(passes,strength)=>{
            await pause();
            return cancelled()?null:read('relax',passes,strength);
          });
          if (cancelled()) return;
          const category=joinCategory(result,rigid);
          if (category===3) {skipped++;continue;}
          counts[category]++;
          if (category===0) potential+=chain.length;
          const {best,passes,strength,flips,collapsed,overlap}=result;
          const detail=category===2?
            ['Rejected trials · flips / collapses / overlap ','排除组数 · 翻转 / 退化 / 重叠恶化 '][lang]+[flips,collapsed,overlap].join('/') :
            (passes?passes+[' passes · ',' 轮 · '][lang]+pct(strength):['Midpoint','中点吸附'][lang])+
            [' · overlap ',' · 重叠 '][lang]+pct(best.ratio)+[' · degenerate ',' · 原退化 '][lang]+best.degenerate;
          ranked.push({b,chain,category,detail});
        } else {
          const risk=joinRisk(a,b,chain,fit,session.edgeXYZ,obj);
          if (!risk) {skipped++;continue;}
          const areaA=model.uvScales.islandStats.get(a).uvArea;
          const areaB=model.uvScales.islandStats.get(b).uvArea;
          const scale=Math.sqrt(Math.min(areaA,areaB));
          const benefit=scale>0 ? chain.length/scale : 0;
          ranked.push({a,b,chain,risk,fit,benefit});
        }
        processed++;
      }
    }
    ranked.sort(adaptive?(x,y)=>x.category-y.category || y.chain.length-x.chain.length:
      (x,y)=>compareJoinCandidates(strategy.value,x,y));
    results.dataset.mode=adaptive?'adaptive':'rank';
    busy(false);
    const head=node('p',adaptive?
      labels.map((label,i)=>label+' '+counts[i]).join(' · ')+[' · unchecked ',' · 未算完 '][lang]+skipped+
      [' · Potential seam reduction ≤ ',' · 潜在减缝上限 '][lang]+length(potential)+
      ['. Independent trials only. Combined joins and global overlap unchecked.',
       '。仅累加可尝试链，单独试算，未验证组合及全局重叠。'][lang]:
      ranked.length+[' ranked · ',' 条已排序 · '][lang]+skipped+
      [' unchecked. ',' 条未计算。'][lang]+rankNotes[strategy.value][lang]);
    const list=node('div',undefined,'uvControls');
    const more=node('button',['Show more','显示更多'][lang]);
    let shown=0,visible=ranked;
    more.onclick=()=>{
      for (const {b,chain,risk,category,detail} of visible.slice(shown,shown+6)) {
        const button=node('button',(++shown)+' · #'+id(b)+' · '+length(chain.length)+
          (adaptive?' · '+labels[category]+' · '+detail:
            [' · overlap ',' · 重叠 '][lang]+pct(risk.ratio)+[' · flagged ',' · 风险面 '][lang]+issueCount(risk)+
            [' · rot ',' · 旋转 '][lang]+Math.abs(rigidRotationDeg(fit)??0).toFixed(1)+'°'));
        button.onclick=()=>{
          choose(chain.edges[0]);
          if (adaptive) {
            experiment.click();
            comparison.querySelector('.adaptiveSearch')?.click();
          }
          candidate.scrollIntoView({block:'nearest'});
        };
        list.append(button);
      }
      more.hidden=shown>=visible.length;
    };
    results.replaceChildren(head,list,more);
    if (adaptive) {
      const filter=node('select');
      filter.setAttribute('aria-label',['Join category','合岛分类'][lang]);
      filter.append(new Option(['All candidates','全部候选'][lang],'-1'),
        ...labels.map((label,i)=>new Option(label+' ('+counts[i]+')',String(i))));
      filter.onchange=()=>{
        visible=filter.value==='-1'?ranked:ranked.filter(r=>r.category===Number(filter.value));
        shown=0;
        list.replaceChildren();
        more.onclick();
      };
      list.before(filter);
    }
    more.onclick();
  };
  let charts=[], data, active, zoom, groups=[], analysis, displayed, highlighted;
  function analyze(side) {
    apply.hidden=apply.disabled=true;
    apply.onclick=null;
    editNote.textContent='';
    highlighted=null;
    candidate.hidden=true;
    if (!side?.mate || side.chart===side.mate.chart) return;
    const a=side.chart,b=side.mate.chart;
    if (analysis?.a!==a || analysis?.b!==b) {
      const sides=session.edgeIndex.get(a).filter(s=>s.mate?.chart===b);
      analysis={a,b,...seamChains(sides,model.uvScales.stretch)};
    }
    if (analysis!==displayed) {
      displayed=analysis;
      chainSelect.replaceChildren(...analysis.chains.map((chain,i)=>new Option(
        ['Chain ','链 '][lang]+(i+1)+' / '+analysis.chains.length+' · '+length(chain.length)+
        ' · '+chain.edges.length+[' edges',' 边'][lang]+(chain.closed?[' · loop',' · 闭环'][lang]:''),String(i))));
    }
    const {chains,shared,continuity}=analysis;
    const index=chains.findIndex(chain=>chain.edges.includes(side));
    if (index<0) return;
    const chain=chains[index], fit=seamAlignment(chain.edges);
    highlighted=new Set(chain.edges.map(s=>s.edge));
    candidate.hidden=false;
    chainSelect.value=String(index);
    stats.textContent='#'+id(a)+' ↔ #'+id(b)+[' · Shared ',' · 共享 '][lang]+length(shared)+
      [' · Longest share ',' · 最长链占比 '][lang]+(100*continuity).toFixed(1)+'%';
    quality.textContent=['Chain · length-weighted median stretch ','本链拉伸中位数（按边长加权） '][lang]+
      chain.stretch.map((n,i)=>'#'+id(i?b:a)+' '+(n?n.toFixed(3)+'×':'—')).join(' / ')+
      (fit ? [' · UV endpoint RMS ',' · UV 端点均方根误差 '][lang]+fit.rms.toPrecision(3) :
        [' · No unique rigid fit',' · 无法确定对齐方向'][lang]);
    captions.hidden=canvas.hidden=!fit;
    const risk=joinRisk(a,b,chain,fit,session.edgeXYZ,obj,true);
    let trialOthers=null, trialAdjacent=null;
    if (fit) {
      const skip=new Set([...a,...b]), near=new Set();
      for (const chart of [a,b]) for (const side of session.edgeIndex?.get(chart) ?? []) {
        const other=side.mate?.chart;
        if (other && !skip.has(other)) near.add(other);
      }
      trialOthers=[]; trialAdjacent=[];
      for (const face of model.uvScales.faceById) if (face && !skip.has(face))
        (near.has(model.uvScales.islandOf.get(face)) ? trialAdjacent : trialOthers).push({uv:face.uv});
    }
    let pending=null;
    function showTrial(result,prefix='') {
      pending=result?.accepted && obj ? result : null;
      apply.hidden=!pending;
      apply.disabled=!pending;
      const base=trialStatus(result,lang);
      if (!result) {trialText.textContent=prefix+base;return;}
      const m=result.metrics;
      trialText.textContent=prefix+base+(result.accepted && m ? [
        ' · snap overlap '+pct(m.ratio)+' · self '+m.selfArea.toPrecision(3)+
        ' · other islands '+m.thirdArea.toPrecision(3)+
        (m.neighborArea>0?' · adjacent '+m.neighborArea.toPrecision(3):'')+
        ' · rotation '+m.rotationDeg.toFixed(1)+'°'+' · face ratio '+m.maxFaceRatio.toFixed(2),
        ' · 吸附后重叠 '+pct(m.ratio)+' · 同岛重叠 '+m.selfArea.toPrecision(3)+
        ' · 他岛冲突 '+m.thirdArea.toPrecision(3)+
        (m.neighborArea>0?' · 相邻岛边界 '+m.neighborArea.toPrecision(3):'')+
        ' · 旋转 '+m.rotationDeg.toFixed(1)+'°'+' · 最差面面积比 '+m.maxFaceRatio.toFixed(2)][lang] : '');
    }
    apply.onclick=()=>{
      if (!pending || candidate.hidden || !apply.isConnected || session.model!==model || !view) return;
      const updates=pending.updates??[];
      if (!updates.length) {editNote.textContent=['Trial has no UV updates','试算没有可应用的 UV 修改'][lang];return;}
      let next;
      try { next=applyJoinModel(model,updates).model; }
      catch (e) {editNote.textContent=['Apply failed: ','应用失败：'][lang]+e.message;return;}
      (session.undo??=[]).push(model);
      loadJoinPreview(session,next,'previewApplied');
    };
    const checked=(mode,passes,strength)=>joinTrial(a,b,chain,fit,session.edgeXYZ,
      {obj,others:trialOthers,adjacent:trialAdjacent,mode,passes,strength});
    const noJoin=['Rigid preview only · no join','仅刚性预览 · 不合岛'][lang];
    riskText.textContent=risk ? [
      'Potential reduction '+length(chain.length)+' · UV overlap '+risk.area.toPrecision(3)+
        ' ('+pct(risk.ratio)+' of smaller island) · Snap flips '+risk.flips+
        ' · New collapses '+risk.collapsed+' · Existing degeneracies '+risk.degenerate,
      '可减缝长上限 '+length(chain.length)+' · UV 重叠面积 '+risk.area.toPrecision(3)+
        '（占较小岛 '+pct(risk.ratio)+'） · 吸附翻转 '+risk.flips+
        ' 面 · 新增退化 '+risk.collapsed+' 面 · 原有退化 '+risk.degenerate+' 面'
    ][lang] : ['Unchecked · invalid fit or calculation limit','未计算 · 无有效对齐或超出计算上限'][lang];
    if (risk && risk.pairs>risk.polygons.length)
      riskText.textContent+=[' · Partial overlay',' · 仅绘制部分交区'][lang];
    const snapPreview=fit && joinRisk(a,b,chain,fit,session.edgeXYZ,obj,true,2000000,'snap');
    const trialMode=snapPreview?'snap':'rigid';
    selectJoinPreview(trialMode,()=>{
      caption(names[snapPreview?1:0]);
      if (fit) drawJoin(canvas,a,b,chain.edges,fit,obj,snapPreview||risk);
    },()=>checked('snap'),result=>showTrial(result));
    comparison.replaceChildren();
    experiment.hidden=!risk;
    experiment.disabled=false;
    experiment.onclick=()=>{
      experiment.disabled=true;
      if (a.length+b.length>30000) {
        comparison.textContent=['Preview limited to 30,000 faces','两岛合计超过 3 万面，跳过松弛预览'][lang];
        return;
      }
      comparison.append(node('p',[
        'Four passes with fixed seam. Overlap / flips / new collapses / sum of absolute UV area changes divided by original area.',
        '固定缝边，扩散位移四轮。依次为跨岛重叠面积 / 翻转面 / 新退化面 / 逐面 UV 面积绝对变化之和占原总面积比例。'][lang]));
      const buttons=[],samples=[];
      let selection=0;
      for (const [i,mode] of ['rigid','snap','relax'].entries()) {
        const r=joinRisk(a,b,chain,fit,session.edgeXYZ,obj,true,2000000,mode);
        samples.push(r);
        const label=r?[r.area.toPrecision(7),r.flips,r.collapsed,pct(r.distortion)].join(' / ')+
          (r.pairs>r.polygons.length?[' · Partial overlay',' · 交区未画全'][lang]:''):['Limit exceeded','超出计算上限'][lang];
        const button=node('button',names[i]+' · '+label);
        button.disabled=!r;
        button.onclick=()=>{
          for (const item of buttons) item.setAttribute('aria-pressed',String(item===button));
          selection++;
          selectJoinPreview(mode,()=>{
            caption(names[i]);
            drawJoin(canvas,a,b,chain.edges,fit,obj,r);
          },()=>checked(mode),(result)=>{
            showTrial(result);
            if (mode==='rigid') trialText.textContent=noJoin;
          });
        };
        buttons.push(button);
        comparison.append(button);
      }
      const search=node('button',['Adaptive search','自适应搜索'][lang],'adaptiveSearch');
      const report=node('p',undefined,'adaptiveReport');
      comparison.append(search,report);
      const [rigid,snap]=samples;
      search.disabled=!rigid || !snap;
      buttons.find(b=>!b.disabled)?.click();
      search.onclick=async()=>{
        search.disabled=true;
        const choice=++selection;
        showTrial(null);
        const isSearchCurrent=()=>search.isConnected&&!candidate.hidden&&choice===selection;
        const result=await adaptiveJoin(rigid,snap,async(passes,strength,n)=>{
          if (!isSearchCurrent()) return null;
          search.textContent=['Searching ','搜索中 '][lang]+(n+1)+'/12';
          await new Promise(resolve=>setTimeout(resolve,0));
          if (!isSearchCurrent()) return null;
          return joinRisk(a,b,chain,fit,session.edgeXYZ,obj,true,2000000,'relax',passes,strength);
        });
        if (!isSearchCurrent()) {
          if (search.isConnected) {
            search.disabled=false;
            search.textContent=['Adaptive search','自适应搜索'][lang];
          }
          return;
        }
        const {best,passes,strength,total,flips,collapsed,overlap,unchecked}=result;
        search.textContent=['Search complete','搜索完成'][lang];
        const fallback=best===rigid?0:best===snap?1:-1;
        const action=fallback===0?['No join · rigid only','不合岛，回退到刚性对齐'][lang]:
          fallback===1?['Keep midpoint','保留中点吸附'][lang]:
          passes+[' passes · ',' 轮 · 强度 '][lang]+pct(strength);
        report.textContent=action+' · '+total+[' trials. Excluded by first issue: flips ',' 组。按首个原因排除，翻转 '][lang]+
          flips+[' · collapse ',' · 退化 '][lang]+collapsed+[' · overlap ',' · 重叠恶化 '][lang]+overlap+
          [' · unchecked ',' · 未计算 '][lang]+unchecked+
          ['. Overlap must satisfy both baselines, then prefer less overlap and lower area change.',
           '。重叠须不超过刚性和吸附两者，优先降低重叠，再比较面积变化。'][lang];
        if (fallback>=0) {
          buttons[fallback].click();
          return;
        }
        const winner=node('button',action+' · '+[best.area.toPrecision(7),best.flips,best.collapsed,pct(best.distortion)].join(' / ')+
          (best.pairs>best.polygons.length?[' · Partial overlay',' · 交区未画全'][lang]:''));
        winner.onclick=()=>{
          for (const item of buttons) item.setAttribute('aria-pressed',String(item===winner));
          selection++;
          selectJoinPreview('relax',()=>{
            caption(action);
            drawJoin(canvas,a,b,chain.edges,fit,obj,best);
          },()=>checked('relax',passes,strength),
          result=>showTrial(result,action+[' · trial ',' · 试算 '][lang]));
        };
        buttons.push(winner);
        comparison.append(winner);
        winner.click();
      };
    };
  }
  chainSelect.onchange=()=>choose(analysis.chains[Number(chainSelect.value)].edges[0]);
  function choose(side) {
    active=side;
    mate.disabled=!side?.mate;
    focus.disabled=!side;
    neighbors.value=String(groups.findIndex(([chart])=>chart===side?.mate?.chart));
    reading.textContent=side ? '#'+id(side.chart)+' · F'+side.face.id+
      (side.mate ? ' ↔ #'+id(side.mate.chart)+' · F'+side.mate.face.id :
        side.edge.kind==='open' ? [' · open',' · 开放边'][lang] : [' · uncertain',' · 待确认'][lang])+
      ' · '+length(side.edge.length) : '';
    analyze(side);
    view.setEdges(data.sides,session.edgeXYZ,side,highlighted);
    paint();
  }
  function update(selection) {
    charts=selection;
    run++; results.replaceChildren();
    stop.hidden=true;
    batch.hidden=rank.hidden=selection.length!==1;
    const on=!!session.edgesOn;
    toggle.setAttribute('aria-pressed',on);
    bar.hidden=summary.hidden=reading.hidden=legend.hidden=!on;
    active=data=null;
    candidate.hidden=true; highlighted=null;
    if (!on) { paint(); return; }
    session.edgeXYZ ??= view.positions();
    session.edgeIndex ??= uvBoundaries(model.uvScales,session.edgeXYZ,model.uvs!==undefined);
    data=boundarySelection(session.edgeIndex,charts);
    groups=[...data.neighbors].map(([chart,sides])=>[chart,sides,sides.reduce((n,s)=>n+s.edge.length,0)])
      .sort((a,b)=>b[2]-a[2]);
    summary.textContent=['Seams ','接缝 '][lang]+length(data.length)+[' · Open ',' · 开放边 '][lang]+
      length(data.open)+[' · Uncertain ',' · 待确认 '][lang]+data.ambiguous;
    neighbors.replaceChildren(new Option(['Neighbors','相邻岛'][lang]+' ('+groups.length+')','-1'),
      ...groups.map(([chart,,n],i)=>new Option('#'+id(chart)+' · '+length(n),String(i))));
    neighbors.disabled=batch.disabled=rank.disabled=!groups.length;
    choose(null);
  }
  toggle.onclick=()=>{
    session.edgesOn=!session.edgesOn;
    update(charts);
    if (!session.edgesOn) view.setEdges();
  };
  neighbors.onchange=()=>{
    const sides=groups[Number(neighbors.value)]?.[1];
    if (!sides) return choose(null);
    // A batch neighbor can border several selected islands. Preview one pair.
    const lengths=new Map();
    for (const s of sides) lengths.set(s.chart,(lengths.get(s.chart)??0)+s.edge.length);
    const source=[...lengths].sort((a,b)=>b[1]-a[1])[0][0];
    const pair=sides.filter(s=>s.chart===source);
    analysis={a:source,b:pair[0].mate.chart,...seamChains(pair,model.uvScales.stretch)};
    const longest=analysis.chains[0];
    choose(longest.edges.reduce((a,b)=>a.edge.length>=b.edge.length?a:b));
  };
  mate.onclick=()=>{
    const target=active.mate;
    selectIsland(target.face);
    choose(target);
  };
  focus.onclick=()=>view.focusEdge();
  function draw(ctx,detail) {
    zoom=detail;
    if (!data) return;
    for (const [left,fn] of [[0,project],[320,zoom]]) {
      ctx.save();
      ctx.beginPath(); ctx.rect(left,0,320,320); ctx.clip();
      for (const [kind,color] of [['open','#18cde6'],['ambiguous','#ac61ff'],['seam','#ffab12']]) {
        ctx.beginPath(); ctx.strokeStyle=color; ctx.lineWidth=left?2.5:1.4;
        for (const s of data.sides) if (s.edge.kind===kind) {
          ctx.moveTo(...uv(s,s.i,fn)); ctx.lineTo(...uv(s,s.j,fn));
        }
        ctx.stroke();
      }
      if (highlighted) {
        ctx.strokeStyle='#ff477e'; ctx.lineWidth=3;
        ctx.beginPath();
        for (const side of analysis.chains[Number(chainSelect.value)].edges)
          for (const s of [side,side.mate]) {
            ctx.moveTo(...uv(s,s.i,fn)); ctx.lineTo(...uv(s,s.j,fn));
          }
        ctx.stroke();
      }
      for (const s of [active,active?.mate]) if (s) {
        const a=uv(s,s.i,fn), b=uv(s,s.j,fn);
        ctx.strokeStyle=s===active?'#ff245f':'#7847ff';
        ctx.lineWidth=5; ctx.beginPath(); ctx.moveTo(...a); ctx.lineTo(...b); ctx.stroke();
        ctx.beginPath(); ctx.arc(...a,6,0,2*Math.PI); ctx.stroke();
      }
      ctx.restore();
    }
  }
  function pick(x,y) {
    if (!data) return false;
    const fn=x>320?zoom:project;
    let best=8, hit;
    for (const s of data.sides) {
      const d=segmentDistance(x,y,uv(s,s.i,fn),uv(s,s.j,fn));
      if (d<best) {best=d;hit=s;}
    }
    if (hit) choose(hit);
    return !!hit;
  }
  function pick3D(event) {
    const side=data?.sides[view.pickEdge(event)];
    if (side) choose(side);
    return !!side;
  }
  return {box,update,draw,pick,pick3D};
}

function uvNavigator(detail, samples, model, code) {
  const obj = model.uvs !== undefined;
  const session = current;
  const map = node('canvas');
  map.width = 640; map.height = 320; map.className = 'uvLocator';
  const free = !!session.explore;
  const allCharts = free ? [...model.uvScales.islandStats.keys()] : [];
  const hint = free ? ['Click the UV layout or a visible model face. Use the arrows to browse every island.',
    '点击左侧 UV 全图或模型表面选岛，也可用箭头逐岛查看。'][lang] : ['Pick a UV dot, click any UV island, or click the model. Detail on right.',
    '点选 UV 圆点、任意 UV 岛或 3D 模型，右侧为局部放大。'][lang];
  map.setAttribute('aria-label',hint);
  const ctx = map.getContext('2d');
  const styles = getComputedStyle(map);
  const color = key => styles.getPropertyValue('--'+key).trim();
  const label = node('p','');
  label.setAttribute('aria-live','polite');
  const islandInfo = node('p','');
  islandInfo.setAttribute('aria-live','polite');
  const prev = node('button',['Previous sample','上一个样本'][lang]);
  const next = node('button',['Next sample','下一个样本'][lang]);
  const reset = node('button',['Overview','全景'][lang]);
  const faces = samples.flat();
  view?.setSamples(faces);
  const [loU,hiU,loV,hiV] = model.uv.bbox;
  const project = uvProjection([{uv:[loU,loV,hiU,hiV]}],0,true,obj);
  const wire = node('button',['UV wireframe','UV 线框'][lang]);
  const texture = node('button',['Base color','底色贴图'][lang]);
  const status = node('p','');
  const choose = node('button',['Choose base color','选择底色贴图'][lang]);
  const file = node('input');
  file.type = 'file'; file.accept = 'image/png,image/jpeg'; file.hidden = true;
  choose.onclick = () => file.click();
  file.onchange = () => {
    const image = file.files[0];
    if (!image) return;
    if (image.size > maxBytes) { status.textContent = t('size'); return; }
    session.localColor = image;
    view?.clearColors(); updateShade();
    texture.setAttribute('aria-pressed','true');
    paint();
  };
  for (const button of [wire,texture]) {
    button.setAttribute('aria-pressed','true');
    button.onclick = () => {
      button.setAttribute('aria-pressed',button.getAttribute('aria-pressed') !== 'true');
      paint();
    };
  }
  function wireLayer(material, left, x,y,sx,sy) {
    if (!left && session.overview?.material===material) return session.overview.canvas;
    const canvas = node('canvas');
    canvas.width = canvas.height = 320;
    const pen = canvas.getContext('2d');
    pen.strokeStyle = color('accent');
    pen.lineWidth = left ? 1.5 : 0.7;
    pen.lineJoin = 'round';
    let count = 0;
    for (const layer of model.uvLayers) {
      if (layer.material!==material) continue;
      const {uv,indices} = layer;
      const n = indices?.length ?? uv.length/2;
      for (let i=0;i+2<n;i+=3) {
        const a=indices?.[i] ?? i, b=indices?.[i+1] ?? i+1, c=indices?.[i+2] ?? i+2;
        if (a<0 || b<0 || c<0) continue;
        const ax=x+sx*uv[a*2], bx=x+sx*uv[b*2], cx=x+sx*uv[c*2];
        if (Math.max(ax,bx,cx)<0 || Math.min(ax,bx,cx)>320) continue;
        const ay=y+sy*uv[a*2+1], by=y+sy*uv[b*2+1], cy=y+sy*uv[c*2+1];
        if (Math.max(ay,by,cy)<0 || Math.min(ay,by,cy)>320) continue;
        pen.moveTo(ax,ay); pen.lineTo(bx,by); pen.lineTo(cx,cy); pen.closePath();
        if (++count%512===0) { pen.stroke(); pen.beginPath(); }
      }
    }
    pen.stroke();
    if (!left) session.overview = {material,canvas};
    return canvas;
  }
  function bitmap(material) {
    const source = obj ? session.localColor : model.baseColors.get(material);
    if (!source) {
      status.textContent = obj ? ['Choose the matching OBJ base color.','可选择 OBJ 配套底色图。'][lang] :
        ['No compatible embedded UV0 base color.','没有可直接叠加的内嵌 UV0 底色图。'][lang];
      return;
    }
    if (session.source !== source) {
      session.image?.close();
      session.image = null;
      session.source = source;
      session.decoding = createImageBitmap(obj ? source : new Blob([source])).then(image=>{
        if (current!==session || session.source!==source) { image.close(); return; }
        session.image = image;
      }).catch(()=>{});
    }
    if (session.image) {
      status.textContent = (obj ? source.name : ['Material ','材质 '][lang]+material) +
        ' · '+session.image.width+' × '+session.image.height;
      return session.image;
    }
    status.textContent = ['Decoding…','解码中…'][lang];
    session.decoding.then(()=>{
      if (!map.isConnected || session.source!==source || texture.getAttribute('aria-pressed')==='false') return;
      if (session.image) paint();
      else status.textContent = ['Image decoding failed','贴图解码失败'][lang];
    });
  }
  function background(projector,left,material,image) {
    ctx.save();
    ctx.beginPath(); ctx.rect(left,0,320,320); ctx.clip();
    const [x,y] = projector(0,0), [u,v] = projector(1,1);
    if (image) ctx.drawImage(image,x,Math.min(y,v),u-x,Math.abs(v-y));
    if (wire.getAttribute('aria-pressed')==='true') {
      ctx.globalAlpha = left ? 0.7 : 0.35;
      ctx.drawImage(wireLayer(material,left,x-left,y,u-x,v-y),left,0);
    }
    ctx.restore();
  }
  const dots = samples.map(([{uv}])=>project((uv[0]+uv[2]+uv[4])/3,(uv[1]+uv[3]+uv[5])/3));
  const island = node('button',['Whole island','整岛定位'][lang]);
  island.setAttribute('aria-pressed',String(!!session.wholeIsland));
  island.onclick = () => {
    session.wholeIsland = !session.wholeIsland;
    island.setAttribute('aria-pressed',String(session.wholeIsland));
    if (!picked) return show(index);
    present([picked]);
    session.activeCharts = session.wholeIsland ? charts : [];
    updateShade();
  };
  let batchActive = false;
  let index = 0, pair = samples[0], context = [], charts = [], picked = null;
  function paintIslandInfo() {
    if (free && charts.length>1) {
      const area = charts.reduce((n,c)=>n+model.uvScales.islandStats.get(c).uvArea,0);
      islandInfo.textContent = ['Total UV area ','UV 面积合计 '][lang]+area.toPrecision(4);
      return;
    }
    const stats = charts.map(chart=>model.uvScales.islandStats.get(chart));
    islandInfo.textContent = stats.map((stat,i) => {
      const stretch = stat.stretch ? stat.stretch.toFixed(2)+'×' : '—';
      const value = islandDensity(stat,model,session.pixels);
      const density = value ? Math.round(value)+(obj ? [' px/unit',' px/单位'][lang] : ' px/m') : '—';
      const chart = charts[i];
      const flagged = chart.reduce((n,f)=>n+Number(model.uvHeat.has(f.id)),0);
      return ['Island ','岛 '][lang]+'#'+stat.id+' · '+stat.faces+[' faces',' 面'][lang]+
        ' · UV '+stat.uvArea.toPrecision(3)+' · '+['stretch ','拉伸 '][lang]+stretch+
        ' · '+['density ','密度 '][lang]+density+
        ' · '+['heat-marked faces ','热图标记面 '][lang]+flagged+
        (stat.crossings ? ' · '+stat.crossings+[' crossings',' 穿插'][lang] : '');
    }).join('  /  ');
    const mode = $('shading')?.value;
    if (session.wholeIsland && mode &&
        stats.some(stat => mode==='stretch' ? stat.stretch : mode==='density' && islandDensity(stat,model,session.pixels)))
      islandInfo.textContent += [' · island shading',' · 按岛着色'][lang];
  }
  function present(triangles,selection) {
    pair = triangles;
    charts = selection?.size ? [...selection] : [...new Set(pair.map(f=>model.uvScales.islandOf.get(f)).filter(Boolean))];
    context = session.wholeIsland ? charts.flat().filter(f=>!pair.includes(f)) : [];
    if (seams) seams.update(charts);
    else paint();
    paintIslandInfo();
    session.probeId = pair[0].id;
    session.readFace?.(session.probeId);
    if (view?.mark(pair.concat(context).flatMap(f=>f.verts),true,pair.length*3)) view.focus();
  }
  function show(i) {
    index = (i+samples.length)%samples.length;
    session.sampleCode = code; session.sampleIndex = index;
    picked = null;
    present(samples[index]);
    session.activeCharts = session.wholeIsland ? charts : [];
    updateShade();
  }
  function selectIsland(face,selection=null) {
    const chart = face && model.uvScales.islandOf.get(face);
    if (!chart) return false;
    session.wholeIsland = true;
    island.setAttribute('aria-pressed','true');
    if (free) {
      session.freeFace = face;
      position.textContent = model.uvScales.islandStats.get(chart).id+' / '+allCharts.length;
    }
    picked = face;
    batchActive = !!selection?.size;
    island.disabled = batchActive || !!session.isolation;
    present([face],selection);
    session.activeCharts = charts;
    ranking?.(chart,selection);
    updateShade();
    return true;
  }
  function paint() {
    const material = pair[0].material ?? 0;
    const zoom = uvProjection(pair.concat(context),320,false,obj);
    status.textContent = '';
    const image = texture.getAttribute('aria-pressed')==='true' ? bitmap(material) : null;
    ctx.clearRect(0,0,640,320);
    background(project,0,material,image);
    background(zoom,320,material,image);
    ctx.strokeStyle = color('muted');
    ctx.lineWidth = 2;
    const [x,y] = project(0,0), [u,v] = project(1,1);
    ctx.strokeRect(x,y,u-x,v-y);
    ctx.strokeRect(322,2,316,316);
    if (session.wholeIsland) {
      ctx.fillStyle = color('accent');
      ctx.globalAlpha = 0.36;
      const highlighted = free ? pair.concat(context) : context;
      for (const transform of [project,zoom]) {
        ctx.beginPath();
        // Bound path tessellation cost when selecting thousands of islands.
        let pending = 0;
        for (const {uv} of highlighted) {
          ctx.moveTo(...transform(uv[0],uv[1]));
          ctx.lineTo(...transform(uv[2],uv[3]));
          ctx.lineTo(...transform(uv[4],uv[5]));
          ctx.closePath();
          if (++pending===128) { ctx.fill(); ctx.beginPath(); pending=0; }
        }
        if (pending) ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
    ctx.save();
    ctx.beginPath(); ctx.rect(0,0,320,320); ctx.clip();
    for (const [id, level] of model.uvHeat ?? []) {
      const face = model.uvScales.faceById?.[id];
      if (!face?.uv?.some(Number.isFinite)) continue;
      ctx.beginPath();
      for (let k=0;k<6;k+=2) {
        const point = project(face.uv[k],face.uv[k+1]);
        if (k) ctx.lineTo(...point); else ctx.moveTo(...point);
      }
      ctx.closePath();
      ctx.globalAlpha = level === 3 ? 0.7 : 0.45;
      ctx.fillStyle = UV_HEAT_HEX[level] ?? UV_HEAT_HEX[0];
      ctx.fill();
    }
    ctx.restore();
    for (const j of dots.length ? [...dots.keys(),index] : []) {
      const [a,b] = dots[j];
      ctx.beginPath(); ctx.arc(a,b,j===index?9:5,0,2*Math.PI);
      ctx.fillStyle = color(j===index?'red':'accent'); ctx.fill();
    }
    for (const [j,face] of pair.entries()) {
      ctx.beginPath();
      for (let k=0;k<6;k+=2) {
        const point = zoom(face.uv[k],face.uv[k+1]);
        if (k) ctx.lineTo(...point); else ctx.moveTo(...point);
        ctx.fillStyle = color(j?'amber':'red');
        ctx.fillRect(point[0]-4,point[1]-4,8,8);
      }
      ctx.closePath(); ctx.globalAlpha = 0.3; ctx.fill(); ctx.globalAlpha = 1;
      ctx.strokeStyle = ctx.fillStyle; ctx.lineWidth = 4; ctx.stroke();
    }
    seams?.draw(ctx,zoom);
    label.textContent = free && charts.length>1 ? ['Batch selection','批量选择'][lang] : picked ?
      ['Island pick','岛选择'][lang]+' · '+['face ','面 '][lang]+'#'+pair[0].id :
      ['Sample ','样本 '][lang]+(index+1)+' / '+samples.length+
        [' · Triangle ',' · 三角面 '][lang]+pair.map(f=>'#'+f.id).join(' + ');
    if (session.wholeIsland) label.textContent += ' · '+charts.length+
      [' island(s) · ',' 岛 · '][lang]+(context.length+pair.length)+[' faces',' 面'][lang];
  }
  map.onclick = e => {
    const x = e.offsetX*640/map.clientWidth, y = e.offsetY*320/map.clientHeight;
    if (seams?.pick(x,y) || x>320) return;
    let best = 20, hit = -1;
    dots.forEach(([u,v],i)=>{
      const d = Math.hypot(x-u,y-v);
      if (d<best) { best=d; hit=i; }
    });
    if (hit>=0) show(hit);
    else {
      const id = pickUvFace(model.uvLayers,x,y,project);
      if (id !== null) selectIsland(model.uvScales.faceById?.[id]);
    }
  };
  let down;
  $('model').onpointerdown = e => { down = [e.clientX,e.clientY]; };
  $('model').onclick = e => {
    if (!down || Math.hypot(e.clientX-down[0],e.clientY-down[1])>4) return;
    if (seams?.pick3D(e)) return;
    const id = view?.pickFace(e,free);
    const hit = samples.findIndex(pair=>pair.some(f=>f.id===id));
    if (hit>=0) show(hit);
    else if (id !== null && id !== undefined) selectIsland(model.uvScales.faceById?.[id]);
  };
  prev.onclick = () => show(index-1);
  next.onclick = () => show(index+1);
  reset.onclick = () => view?.home();
  session.repaintUV = paint;
  const position = node('b');
  const captions = node('div',undefined,'uvCaptions');
  captions.append(node('span',['UV layout','UV 全图'][lang]),node('span',['Detail','局部放大'][lang]));
  detail.append(label,islandInfo,captions,map);
  const controls = node('div',undefined,'uvControls');
  detail.append(controls,node('p',hint),status);
  if (free) {
    const step = delta => {
      const i = model.uvScales.islandStats.get(charts[0]).id-1;
      selectIsland(allCharts[(i+delta+allCharts.length)%allCharts.length][0]);
    };
    prev.textContent = ['← Previous island','← 上一岛'][lang];
    next.textContent = ['Next island →','下一岛 →'][lang];
    prev.onclick = () => step(-1);
    next.onclick = () => step(1);
    if (allCharts.length>1) controls.append(prev,position,next);
  } else if (samples.length>1) controls.append(prev,next);
  if (view) controls.append(reset);
  controls.append(island,wire,texture);
  if (obj) controls.append(choose,file);
  if (free && view) {
    const tools = node('div',undefined,'uvControls isolation');
    const scope = node('select');
    scope.setAttribute('aria-label',['3D visibility','3D 可见范围'][lang]);
    for (const [value,names] of Object.entries({
      '':['Full model','完整模型'],only:['Selected only','仅看选中'],ghost:['Ghost surroundings','周边半透明']
    })) scope.add(new Option(names[lang],value));
    scope.value = session.isolation ?? '';
    scope.onchange = () => {
      session.isolation = scope.value;
      if (scope.value && !session.wholeIsland) island.click();
      else updateShade();
      island.disabled = !!scope.value || batchActive;
      if (scope.value) view.focus();
    };
    tools.append(scope);
    for (const mode of ['color','checker']) {
      const button = node('button',t(mode==='color'?'baseColor':'checker'));
      button.dataset.shade = mode;
      button.onclick = () => {
        $('shading').value = mode;
        if (mode==='color' && obj && !session.localColor) file.click();
        changeShade();
      };
      tools.append(button);
    }
    detail.insertBefore(tools,controls);
  }
  const seams = free && view && !bent ? seamTools(session,selectIsland,paint,project) : null;
  if (seams) detail.append(seams.box);
  const ranking = free ? islandRanking(detail,session,selectIsland) : null;
  session.refreshStats = () => {
    paintIslandInfo();
    ranking?.(charts[0]);
  };
  if (free) selectIsland(session.freeFace ?? allCharts.reduce((a,b)=>a.length>=b.length?a:b)[0]);
  else show(session.sampleCode===code ? session.sampleIndex : 0);
}

const groups = {
  all:['All','全部'], mesh:['Geometry','几何'], uv:['UV','UV'], rig:['Rig','绑定'],
  surface:['Materials','材质'], motion:['Animation','动画'], budget:['Budget','预算']
};
function category({code}) {
  if (code.endsWith('_BUDGET') || code.startsWith('DRAWCALL_')) return 'budget';
  if (code.startsWith('UV_')) return 'uv';
  if (code.startsWith('ANIM_')) return 'motion';
  if (/^(TEXTURE_|NO_TEXTURES|IMAGE_|PBR_)/.test(code)) return 'surface';
  if (/^(SELFINT_|DEGENERATE_|NONMANIFOLD_)/.test(code)) return 'mesh';
  return 'rig';
}

// Filters only change navigation. Keep the complete report for export.
function leaveExplorer() {
  if (!current.explore) return;
  current.explore = false;
  current.isolation = '';
  current.wholeIsland = current.previousWhole;
}

function filterFindings(items) {
  const counts = {all:items.length};
  for (const item of items) {
    const key = category(item);
    counts[key] = (counts[key] ?? 0)+1;
  }
  if (!counts[current.group]) current.group = 'all';
  const keys = Object.keys(groups).filter(key=>counts[key]);
  $('groups').hidden = keys.length<3;
  $('groups').replaceChildren(...keys.map((key,i)=>{
    const button = node('button',groups[key][lang]+' '+counts[key]);
    button.setAttribute('aria-pressed',key===current.group);
    button.onclick = () => {
      if (current.group===key && !current.explore) return;
      leaveExplorer();
      current.group=key; selected=0; view?.home(); draw(); revealUV();
      $('groups').children[i].focus({preventScroll:true});
    };
    return button;
  }));
  return current.group==='all' ? items : items.filter(f=>category(f)===current.group);
}

function revealUV() {
  const panel = $('uvPanel');
  if (panel.hidden) return;
  const mobile = matchMedia('(max-width:880px)').matches;
  const target = mobile && current.explore ? panel.querySelector('.uvLocator') : panel;
  target.scrollIntoView({block:mobile?'end':'start'});
}

function draw() {
  $('model').onclick = $('model').onpointerdown = null;
  if (!current) return;
  view?.setEdges();
  current.repaintUV = current.refreshStats = null;
  const hadCharts = current.activeCharts?.length;
  current.activeCharts = [];
  current.probeId = undefined;
  const {model,name} = current;
  renderPreviewState(current);
  const explore = $('exploreUV');
  explore.hidden = !model.uvScales?.islandStats?.size;
  explore.textContent = current.explore ? ['Return to findings','返回缺陷定位'][lang] :
    ['Explore UV islands','自由选岛'][lang]+' · '+(model.uvScales?.islandStats?.size ?? 0);
  explore.setAttribute('aria-pressed',!!current.explore);
  explore.onclick = () => {
    if (current.explore) leaveExplorer();
    else {
      current.previousWhole = current.wholeIsland;
      current.explore = true;
    }
    view?.home(); draw(); revealUV();
  };
  const result = report(model,$('preset').value,rules,name);
  current.result = result;
  const b = result.budget;
  let items = [...result.findings];
  if (b.tri > b.tri_limit) items.push({code:'TRI_BUDGET',level:b.verdict==='BLOCKED'?'FAIL':'WARN',value:'+'+num(b.tri-b.tri_limit)});
  if (b.bones_verdict==='WARN') items.push({code:'BONE_BUDGET',level:'WARN',value:'+'+num(b.bones-b.bones_limit)});
  $('stats').replaceChildren(...['vertices','tri','bones','parts'].map((key,i)=>{
    const el = node('div',t(key));
    el.prepend(node('b',num([model.vertices,b.tri,b.bones,model.parts.length][i])));
    return el;
  }));
  $('budget').replaceChildren(meter('tri',b.tri,b.tri_limit), meter('bones',b.bones,b.bones_limit));
  items = filterFindings(items);
  $('headline').textContent = items.length ? t('issues') : t('none');
  $('count').textContent = items.length ? String(items.length) : '';
  selected = Math.max(0, Math.min(items.length-1,selected));
  $('items').replaceChildren(...items.map((f,i)=>{
    const el = node('button');
    el.setAttribute('aria-pressed',!current.explore && i===selected);
    el.append(node('small',f.level,f.level.toLowerCase()),node('span',descriptions[f.code][lang]),
      node('b',f.where?.count ?? f.value ?? (f.pct ? f.pct.toFixed(1)+'%' : '')));
    el.onclick = () => {
      leaveExplorer();
      selected=i; view?.home(); draw(); revealUV(); $('items').children[i].focus({preventScroll:true}); };
    return el;
  }));
  const f = current.explore ? null : items[selected], ids = f?.where?.verts ?? f?.where?.rows ?? [];
  view?.setSamples(null);
  const mapped = view?.mark(ids);
  $('legend').className = ids.length && mapped ? 'marked' : '';
  $('legend').textContent = !view ? t('graphics') : !mapped ?
    ['Vertex mapping unavailable', '顶点映射不可用'][lang] : (ids.length ? ids.length+' '+t('pins')+' · ' : '')+t('drag');
  const cross = model.selfIntersection;
  const detail = $('detail');
  detail.replaceChildren();
  const panel = $('uvPanel');
  panel.replaceChildren();
  panel.hidden = !current.explore;
  if (current.explore) uvNavigator(panel,[],model,null);
  if (f) {
    detail.append(node('code',f.code),node('p',descriptions[f.code][lang+2]));
    const samples = model.uvSamples?.[f.code];
    if (samples?.length) {
      panel.hidden = false;
      panel.append(node('h3',descriptions[f.code][lang]));
      uvNavigator(panel,samples,model,f.code);
    } else current.sampleCode = null;
    if (view && f.code === 'SELFINT_CROSSING' && cross?.samples?.length) {
      const pairs = cross.samples;
      const label = node('p','');
      label.setAttribute('aria-live','polite');
      const prev = node('button',['Previous pair','上一对'][lang]);
      const next = node('button',['Next pair','下一对'][lang]);
      const back = node('button',['Overview','全景'][lang]);
      let index = 0;
      function showPair(i) {
        index = (i + pairs.length) % pairs.length;
        const ok = view.mark(pairs[index],true);
        label.textContent = ok ? (['Sample','样本'][lang] + ' ' + (index+1) + ' / ' + pairs.length +
          [' of ',' · 总计 '][lang] + num(cross.pairs)) : ['Mapping unavailable','映射不可用'][lang];
        if (ok) view.focus();
      }
      prev.onclick = () => showPair(index-1);
      next.onclick = () => showPair(index+1);
      back.onclick = () => view.home();
      detail.append(label);
      if (pairs.length > 1) detail.append(prev,next);
      detail.append(back);
      showPair(0);
    }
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
  if (cross) detail.append(node('p', t('crossing') + ' · ' + (cross.skipped ? t('skippedCrossing') : num(cross.pairs))));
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
    detail.append(node('p', fill(t('animMeta'), {count:num(a.count), channels:num(a.channels),
      maxKeys:num(a.maxKeys), duration:a.duration.toFixed(2)})));
  }
  if (model.material?.materials) {
    const m = model.material;
    detail.append(node('p', fill(t('matMeta'), {materials:num(m.materials), textures:num(m.textures),
      images:num(m.images), texels:(m.totalTexels / 1e6).toFixed(1), vram:num(m.vramMb)})));
  }
  if (model.uv?.texel) {
    const d = model.uv.texel, isl = d.islands;
    detail.append(node('p', fill(t('densityMeta'), {median:Math.round(d.median),
      worst:Math.round(isl?.worst ?? 0), blur:num(isl?.blurred ?? 0), spread:d.spreadX.toFixed(1)})));
  }
  if (model.uv?.quality) {
    const q = model.uv.quality;
    detail.append(node('p', fill(t('qualityMeta'), {distorted:num(q.distorted), needle:num(q.needle),
      outCanvas:num(q.outCanvas), flipped:num(q.flipped)})));
  }
  if (hadCharts && panel.hidden) updateShade();
  detail.hidden = !detail.children.length;
  $('scope').textContent = t('subset');
  $('save').disabled = false;
}
let shadeTicket = 0;
function measure(value) {
  return value>0 && Number.isFinite(value) ? String(+value.toPrecision(4)) : t('noValue');
}
function showScale(scale, mode, model) {
  const valid = scale?.reference>0;
  $('scaleKey').hidden = !valid;
  $('fineScale').hidden = !valid;
  current.readFace = null;
  if (!valid) return;
  const unit = mode==='stretch' ? '×' : model.uvs===undefined ? ' px/m' : [' px/unit',' px/单位'][lang];
  $('shadeInfo').textContent = mode==='stretch' ? t('stretchKey') : t('densityKey')+unit;
  $('scaleBar').style.background = 'linear-gradient(to right,'+UV_RAMP.join(',')+')';
  $('scaleTicks').replaceChildren(...[-1,-0.5,0,0.5,1].map((step,i)=>
    node('span',(i===0?'≤':i===4?'≥':'')+measure(2**(step*scale.octaves)*scale.reference)+(mode==='stretch'?'×':''))));
  $('faceReading').textContent = t('readFace');
  current.readFace = id => {
    current.probeId = id;
    const value = scale.value(id);
    $('faceReading').textContent = id===undefined ? t('readFace') :
      '#'+id+' · '+measure(value)+(value>0 ? unit : '');
  };
  if (current.probeId!==undefined) current.readFace(current.probeId);
}
$('fineScale').onclick = () => {
  $('fineScale').setAttribute('aria-pressed',$('fineScale').getAttribute('aria-pressed')!=='true');
  updateShade();
};
let probeDown;
$('model').addEventListener('pointerdown',e=>{probeDown=[e.clientX,e.clientY];});
$('model').addEventListener('click',e=>{
  if (!current?.readFace || !probeDown || Math.hypot(e.clientX-probeDown[0],e.clientY-probeDown[1])>4) return;
  current.readFace(view.pickFace(e,true));
});
async function updateShade() {
  if (!current || !view) return;
  const {model,localColor} = current;
  const mode = $('shading').value;
  for (const button of document.querySelectorAll('.isolation [data-shade]'))
    button.setAttribute('aria-pressed',button.dataset.shade===mode);
  const info = $('shadeInfo');
  info.textContent = mode==='color' ? t('decoding') : '';
  const ticket = ++shadeTicket;
  showScale(null);
  if ((mode==='density' || current.refreshStats) && localColor && current.measuredFile!==localColor) {
    const bytes = await localColor.arrayBuffer().catch(()=>null);
    if (ticket!==shadeTicket) return;
    const size = bytes && imageSize(new DataView(bytes),0,bytes.byteLength);
    current.pixels = size ? Math.sqrt(size.w*size.h) : 0;
    current.measuredFile = localColor;
  }
  current.refreshStats?.();
  const scale = faceScale(model,mode,current.pixels);
  if (scale) scale.octaves = $('fineScale').getAttribute('aria-pressed')==='true' ? 0.5 : 2;
  const islandMode = !!(scale && current.wholeIsland && current.activeCharts?.length &&
    islandScaleOverlay(scale, model, mode, current.activeCharts,current.pixels));
  const count = await view.shade(mode,model,localColor,scale,current.explore && current.isolation,current.activeCharts);
  if (ticket!==shadeTicket) return;
  if (scale) {
    showScale(scale,mode,model);
    if (!(scale.reference>0)) info.textContent = model.uvs!==undefined && !localColor ? t('pickHint') : t('noScale');
    else if (islandMode) info.textContent += [' · island shading',' · 按岛着色'][lang];
  }
  if (count===undefined || current.model!==model || $('shading').value!==mode) return;
  if (mode==='heat') info.textContent = t('heatKey') + (model.uv.overlapSkipped ? ' · '+t('noOverlap') : '');
  if (mode==='checker') info.textContent = ['64 × 64 · Gray means no UV','64 × 64 · 灰色表示无 UV'][lang];
  if (mode==='color') info.textContent = model.uvs!==undefined && !localColor ? t('pickHint') :
    count+' / '+model.parts.length+' '+t('parts')+' · '+t('gray');
}
function changeShade() {
  const wire = $('shading').value==='solid';
  if (($('wire').getAttribute('aria-pressed')==='true')!==wire) $('wire').click();
  updateShade();
}
$('shading').onchange = changeShade;
$('pickColor').onclick = () => $('colorFile').click();
$('colorFile').onchange = e => {
  const file = e.target.files[0];
  e.target.value='';
  if (!file || current?.model.uvs===undefined) return;
  if (file.size>maxBytes) { error(t('size')); return; }
  current.localColor = file;
  view.clearColors();
  if ($('shading').value!=='density') $('shading').value = 'color';
  changeShade();
  current.repaintUV?.();
};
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
    current?.image?.close();
    current = {model,name:file?.name ?? 'demo_bad_rig.glb'};
    $('shading').disabled = !view || !model.uv?.triangles;
    $('shading').value = 'solid';
    $('pickColor').hidden = !isObj || $('shading').disabled;
    if (view) {
      $('marks').setAttribute('aria-pressed','true');
      view.showMarks(true);
      changeShade();
    }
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
  for (const id of ['wire','marks','bend','plus','minus','home','front','side','backView']) $(id).disabled = true;
}
rules = await fetch('./rules.json').then(r=>r.json());
for (const key of Object.keys(rules.tiers)) $('preset').add(new Option(key.toUpperCase(),key));
$('preset').value = 'quest';
$('preset').onchange = () => {selected=0; draw();};
$('lang').onclick = () => {lang=1-lang; translate();};
$('marks').onclick = () => {
  const visible = $('marks').getAttribute('aria-pressed')!=='true';
  $('marks').setAttribute('aria-pressed',visible);
  view.showMarks(visible);
};
$('wire').onclick = () => $('wire').setAttribute('aria-pressed',view.toggle());
$('front').onclick = () => view.orient(0,1);
$('side').onclick = () => view.orient(1,0);
$('backView').onclick = () => view.orient(0,-1);
$('home').onclick = () => { view.home(); };
$('plus').onclick = () => view.zoom(0.8);
$('minus').onclick = () => view.zoom(1.25);
$('bend').onclick = () => {
  if (!current) return;
  bent = !bent; view.load(current.model,bent); updateShade(); $('bend').setAttribute('aria-pressed',bent); draw();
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
