/* 查看器的常量与文案表：阶段轴、tab、色标、码表、阈值，改词改值只来这里。 */
import { UV_BLUR_PX_PER_M, UV_AMPLE_PX_PER_M, UV_OVER_PX_PER_M,
  UV_ISLAND_GATE, BONES_MIN, BUDGET_TIERS, GATE_HEIGHT_RATIO,
  RATIO_BAND_SMOOTH, RATIO_BAND_DOABLE, RATIO_BAND_HARD_SPLIT,
  BAND_EDGES as BAND_EDGES_JUDGE, BAND_NAMES as BAND_NAMES_JUDGE,
  FLAG_SPEC as FLAG_SPEC_JUDGE,
  UV_CODES, TEX_CODES, UV_REV, TEX_REV } from './readout_contract.js';
export { UV_BLUR_PX_PER_M, UV_AMPLE_PX_PER_M, UV_OVER_PX_PER_M,
  UV_ISLAND_GATE, BONES_MIN, BUDGET_TIERS, GATE_HEIGHT_RATIO,
  RATIO_BAND_SMOOTH, RATIO_BAND_DOABLE, RATIO_BAND_HARD_SPLIT,
  BAND_EDGES_JUDGE as BAND_EDGES,
  UV_CODES, TEX_CODES, UV_REV, TEX_REV };

/* 页门控：U 台账走 stage_lanes.U_PAGE_MIN（U1/U2/U3）；旧 S 件回退到这里的 pointer 门。
   别把这里的数字当阶段真源——它只服务还没迁到 U 号的存量件。 */
export const STAGE_MIN = { variant: 2, defect: 4, anim: 4, uv: 3.5 };
export const STAGE_CMD = {
  variant: 'python _rigcheck\\run.py status .   # 变体登记见 docs/119 §五',
  defect:  'python _rigcheck\\run.py deliver --asset X --blend x.blend --glb x.glb --out 资产\\asset.json --poses',
  anim:    'python _rigcheck\\anim_defect_export.py <指针 glb> --out reports/defect/<资产>/animdefect_<名>.json',
  uv:      'python _rigcheck\\glb_uv_peek.py <指针 glb> --out reports/uv/<资产>/...',
};

/* 阶段轴的副标题文案。 */
export const PANESET = ['overview', 'refimg', 'variant', 'uv', 'defect', 'anim', 'tools', 'ledger'];
export const R_TAB_SPECS = [
  { key: 'refs', testid: 'vw-refimg-tab-refs', panel: 'refViewRefs', label: '参考图' },
  { key: 'new',  testid: 'vw-refimg-tab-new',  panel: 'refViewNew',  label: '新建资产' },
];

export const UV_TAB_SPECS = [
  { key: 'read',    testid: 'vw-uv-tab-read',    panel: 'uvViewRead',    label: 'UV 检查' },
  { key: 'bridge',  testid: 'vw-uv-tab-bridge',  panel: 'uvViewBridge',  label: '阶段概览' },
  { key: 'area',    testid: 'vw-uv-tab-area',    panel: 'uvViewArea',    label: '选版' },
  { key: 'locate',  testid: 'vw-uv-tab-locate',  panel: 'uvViewLocate',  label: '定位' },
  { key: 'texture', testid: 'vw-uv-tab-texture', panel: 'uvViewTexture', label: 'G2 贴图' },
];
export const PAGE_META = {
  overview: [null, '当前资产', '现状 · 关键读数 · 下一步', []],
  refimg: [null, '参考图与输入素材', '立绘 / 四视图 / 手办图 / 线稿', R_TAB_SPECS],
  variant: [null, '白模变体', '生成端变体 · 拓扑与焊接健康 · 分件预期', []],
  defect: [null, '形变定位', '先看结论 → 点姿态进 3D 对准最坏边 → 读数表逐边核对', []],
  anim: [null, '动作验收', '动画段 · 逐帧最坏形变', []],
  uv: [null, 'UV 与贴图', 'UV 检查（3D+读数）→ 阶段概览（准入）→ G2 贴图；拆分件跳过 UV 直接贴图', UV_TAB_SPECS],
  ledger: [null, '资产与读数台账', '全库状态 · 进门分析 · 读数来源 · 锐评台账', []],
  tools: [null, '工具清单', '全部脚本 · 能力域 / 在用状态 / 用途，数据取自 docs/016 生成块', []],
};

/* 形变页三个 tab 的键、按钮、容器，一处声明。 */
export const D_TAB_SPECS = [
  { key: 'overview', id: 'dTabOverview', testid: 'vw-defect-tab-overview', panel: 'dViewOverview', label: '概览' },
  { key: '3d',       id: 'dTab3D',       testid: 'vw-defect-tab-3d',       panel: 'dViewStage',    label: '3D 定位' },
  { key: 'table',    id: 'dTabTable',    testid: 'vw-defect-tab-table',    panel: 'dViewTable',    label: '读数表' },
];
export const D_TAB_BY_KEY = Object.fromEntries(D_TAB_SPECS.map(s => [s.key, s]));

/* 变体页五个 tab：概览、3D、多模同框（取前 4 版 2×2）、数据表、分件预期。 */
export const V_TAB_SPECS = [
  { key: 'overview', id: 'vTabOverview', testid: 'vw-variant-tab-overview', label: '概览',     panel: 'vViewOverview', stage: false },
  { key: '3d',       id: 'vTab3D',       testid: 'vw-variant-tab-3d',       label: '3D',       panel: 'vViewStage',    stage: true  },
  { key: 'quad',     id: 'quadBtn',      testid: 'vw-quad-btn',              label: '多模同框', panel: 'vViewStage',    stage: true  },
  { key: 'data',     id: 'vTabData',     testid: 'vw-variant-tab-data',      label: '数据表',   panel: 'vViewData',     stage: false },
  { key: 'parts',    id: 'vTabParts',    testid: 'vw-variant-tab-parts',     label: '分件预期', panel: 'vViewParts',    stage: false },
];
export const V_TABS = V_TAB_SPECS.map(s => s.key);
export const V_TAB_BY_KEY = Object.fromEntries(V_TAB_SPECS.map(s => [s.key, s]));

/* 形变页三个 tab 的键、按钮、容器，一处声明。 */
export const C_TAB_SPECS = [
  { key: 'queue', id: 'cTabQueue', testid: 'vw-crit-tab-queue', panel: 'cViewQueue', label: '销账队列', live: true },
];
export const C_TAB_BY_KEY = Object.fromEntries(C_TAB_SPECS.map(s => [s.key, s]));

/* 每页的 3D 只认自己的着色模式，不串页。 */
export const V_STAGE_MODES = {
  variant: ['clay', 'edge', 'comp', 'sus', 'flags', 'band'],
  uv:      ['clay', 'uvdensity'],   // 素模看几何 / 密度看 UV；白模判据色不进 UV
};
export const vModeAllowed = (stage, mode) =>
  (V_STAGE_MODES[stage] || V_STAGE_MODES.variant).includes(mode);

/* 白模只镜像两个显示开关，颜色由单选决定。 */
export const VMIRROR = { vMesh: 'tMesh', vWire: 'tWire' };

/* 参考图页按 Tripo 四框的语义归位。 */
export const ROLE_LABEL = {
  art: ['原始立绘', '设定基准图。refs.character_art 指向它；overlay 轮廓对照也用它当底'],
  figma: ['手办图', '贴图投影喂图：去描边、部件单色、无杂阴影（教程 405 炼图）'],
  lineart: ['生成线稿', '喂 Tripo 生成网格：clean lineart + flat colors + 浅灰底（教程 107）'],
  front: ['正面', 'Tripo 输入框「前」'],
  left: ['左侧', 'Tripo 输入框「左」（含「侧面」名）'],
  right: ['右侧', 'Tripo 输入框「右」'],
  back: ['背面', 'Tripo 输入框「后」（含「后视图」名）'],
  sheet: ['组合图', '三视图/多视图拼图（横板），生成端比对用，不进 Tripo 四框'],
  tpose: ['T 姿', 'T-pose 参考（生成端摆位用，不进四框）'],
};
export const REF_ORDER = ['art', 'front', 'left', 'right', 'back', 'sheet', 'figma', 'lineart', 'tpose'];

/* UV 热区按身高分五带，不新增指标。 */
export const BAND5 = BAND_NAMES_JUDGE;

/* UV 页三问的判词三轨与码表。 */
export const UV_Q = [
  { key: 'method', code: 'check_method', testid: 'vw-uv-q-method',
    title: '① 取色方式 · 能不能直接在这套 UV 上取色',
    ask: '看有没有 UV、岛数多少。岛数只决定用哪种取色法，不是质量分。' },
  { key: 'quality', code: 'check_quality', testid: 'vw-uv-q-quality',
    title: '② 清晰度 · 贴到人身上会不会糊',
    ask: '看会糊的岛占多少表面、最大的岛最糊多少；岛数多少本身不是问题。' },
  { key: 'cost', code: 'check_cost', testid: 'vw-uv-q-cost',
    title: '③ 贴图成本 · 占多少显存、几张图',
    ask: '看材质数、贴图像素和显存；贴图边长要合规。' },
];
export const UV_DISPOSE = {
  NO_UV: '零 UV → 当前件没有 UV 可贴图。G2 贴图：单网格走网页 Smart UV（G2 网页 UV，Save 后导出 UV-only 件），拆分件直接拆分补全（G2 拆分→补全）→网页贴图（G2 网页贴图）（602/730）。',
  SAMPLE_FORBIDDEN: '别在本地做采样型取色（立绘投影/岛均值/反投烘）。要花纹回 Tripo 重出；只做部件分色就走结构型逐岛平涂（106，不受岛数限制）。',
  SAMPLE_OK: '岛数在闸门内：可岛选拆件、可反投烘。先跑 `uv_peek.py`（OBJ）或 `glb_uv_peek.py` 复核重叠面积比再动手。',
  BLUR_MAJOR: '大面积会糊 → 给该部位扩 UV 占比或单独出局部贴图；修不了就写进 `asset.json` 的 known_limits（`tools/asset/manifest.py --note`）。',
  BLUR_MINOR: '碎贴片低密度（占表面 <0.5%）→ 肉眼不可见，留档不修；别为它重展 UV。',
  NO_TEX: '无贴图 → 密度不可算，属正常态（灰模交付/白模）。贴图由生成端 / G2 网页贴图（G2 网页贴图）提供。',
  DRAWCALL_BAD: '材质严重碎片化 → 回生成端把贴图落到单图集（拆件可以，逐件小贴图 = 蜂窝 UV + N 个 draw call，119 §五）。',
  DRAWCALL_WARN: '材质数偏高 → 考虑合图集；先确认不是被盖住的静物件。',
  NON_POT: '实测贴图边长不符项目 2 的幂要求，按目标平台尺寸要求检查。',
  IMAGE_SIZE_UNKNOWN: '探针没有测到全部纹理尺寸；先检查来源与格式，不把未知当成非 2 的幂。',
  OK: '本轨无红线，不必动。',
};
/* 极差只作说明，不再单列一码。 */
export const UV_CODE_CLASS = { PASS: 'ok', BLUR_MINOR: 'warn', NO_TEX: 'warn',
  SAMPLE_FORBIDDEN: 'warn', SAMPLE_OK: 'ok', NO_UV: 'bad', BLUR_MAJOR: 'bad',
  NON_POT: 'bad', IMAGE_SIZE_UNKNOWN: 'warn', DRAWCALL_WARN: 'warn', DRAWCALL_BAD: 'bad', OK: 'ok' };
/* 没登记的码不许默认判绿，要显式说不知道。 */
export const uvDispose = code => (code in UV_DISPOSE ? UV_DISPOSE[code]
  : `未知判据码 ${code}（前端处置表缺项）——重跑 \`toollint.py --write-viewer-contract\` 并补 configs.js`);

export const TEX_Q = [
  { key: 'slots', code: 'check_slots', testid: 'vw-tex-q-slots',
    title: '① 槽位 · 每个材质挂了哪几张 PBR 贴图',
    ask: '看 baseColor/metalRough（必选）与 normal/emissive/occlusion（可选）齐不齐；外链未 pack 显式报。' },
  { key: 'cost', code: 'check_cost', testid: 'vw-tex-q-cost',
    title: '② 成本 · 引擎侧付的是 draw call 还是显存',
    ask: '看材质数（≈draw call）、每张贴图尺寸与 2 的幂、内嵌图的 RGBA8 基础层估算。' },
];
export const TEX_DISPOSE = {
  NO_IMAGE: '零贴图 → 灰模/白模态，属正常（芳乃私服 v4-uv 同款）。贴图等生成端（AGENTS 生成侧入口）。',
  EXTERNAL_IMG: '外链贴图未 pack → GLB 里只有 uri 引用、读不到字节，引擎可能丢贴图。回生成端重导成 pack 内嵌。',
  NON_POT: '实测贴图边长不符项目 2 的幂要求，按目标平台尺寸要求检查。',
  IMAGE_SIZE_UNKNOWN: '有内嵌图尺寸未验证，先检查图像头或格式；已知成本只覆盖测到的图片。',
  BROKEN_TEXTURE_REF: '材质槽已声明，但纹理或图像引用无效；检查报告标出的槽位。',
  TEXTURE_SOURCE_UNVERIFIED: '只找到扩展贴图来源，当前探针未验证该来源；不能据此判定贴图损坏。',
  PBR_INCOMPLETE: '缺少项目要求的 baseColor 或 metalRough 贴图槽；glTF 本身也允许用材质常量。',
  DRAWCALL_BAD: '材质严重碎片化 → 回生成端把贴图落到单图集（逐件小贴图 = 蜂窝 UV + N draw call，119 §五）。',
  DRAWCALL_WARN: '材质数偏高 → 考虑合图集；先确认不是被盖住的静物件。',
  OK: '结构无红线。normal/emissive 缺失只登记（生成端 --enable-pbr 进 GLB 普遍只给 baseColor+metalRough），不判负。',
};
export const TEX_CODE_CLASS = { NO_IMAGE: 'warn', EXTERNAL_IMG: 'bad', NON_POT: 'bad', IMAGE_SIZE_UNKNOWN: 'warn',
  PBR_INCOMPLETE: 'bad', BROKEN_TEXTURE_REF: 'bad', TEXTURE_SOURCE_UNVERIFIED: 'warn', DRAWCALL_WARN: 'warn', DRAWCALL_BAD: 'bad', OK: 'ok' };
/* 没登记的码不许默认判绿，要显式说不知道。 */
export const texDispose = code => (code in TEX_DISPOSE ? TEX_DISPOSE[code]
  : `未知判据码 ${code}（前端处置表缺项）——重跑 \`toollint.py --write-viewer-contract\` 并补 configs.js`);

/* UV 热区按身高分五带，不新增指标。 */
export const UV_HOT_COLORS = { blur: '#e24b4a', ample: '#ba7517', rich: '#378add', over: '#7bd88f' };
export const UV_HOT_LEGEND = { blur: `会糊 <${UV_BLUR_PX_PER_M} px/m`, ample: `临界 <${UV_AMPLE_PX_PER_M} px/m`,
  rich: `富余 <${UV_OVER_PX_PER_M} px/m`, over: `过密 ≥${UV_OVER_PX_PER_M} px/m` };

export const UV_DISPOSE_METHOD_MUTED =
  '本仓库交付件恒 >200 岛（Tripo 件实测 404~6,549），这一行只登记「本地不做采样型取色」（贴图由生成端 / G2 网页贴图 G2 网页贴图 提供）；不构成红线，也不进主判词。';

export const glbStemOf = a => (((a?.files || {}).glb || {}).raw || '')
  .split(/[\\/]/).pop().replace(/\.[^.]+$/, '');
export const jsonStemOf = (name, prefix) => (name || '').replace(prefix, '').replace(/\.json$/, '');
export const MATCH_NOTE = {
  exact: '指针件精确匹配',
  older: '同资产最新读数（非指针件，先核对版本）',
  none: '本资产无{kind}读数',
  'no-glb': '本资产无指针 GLB',
  'no-asset': '未选资产',
  foreign: '跨资产读数（勿据此判读本资产）',
  unknown: '归属未知（读数里认不出资产目录）',
};
export const matchNote = (how, kind = 'defect') => (MATCH_NOTE[how] || how).replace('{kind}', kind);

export const FOCUSABLE_SEL = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';

export const STOPS = [[1, 0xffd23f], [2, 0xff8c42], [4, 0xe5484d], [8, 0xc81e6e]];
export const SEV_HEX = STOPS.map(([, c]) => '#' + c.toString(16).padStart(6, '0'));

const FLAG_STYLE = {
  3: { color: '#e24b4a', actionColor: '#ff8c42' },   // 碎裂
  4: { color: '#ef9f27', actionColor: '#ff8c42' },   // 开壳
  2: { color: '#85b7eb', actionColor: '#85b7eb' },   // 负体积
  5: { color: '#b18cf0', actionColor: '#b18cf0' },   // 非流形
  1: { color: '#fac775', actionColor: '#fac775' },   // 薄壳
};
export const FLAG_SPEC = FLAG_SPEC_JUDGE.map(s => {
  const style = FLAG_STYLE[s.code];
  if (!style) throw new Error(`FLAG_SPEC code ${s.code} 缺显示色：补 configs.js FLAG_STYLE`);
  return { ...s, ...style };
});

/* 分级色（单一事实源 = _rigcheck/part_peek.py severity_of）：前端只显示，不重判。 */
export const SEV_COLOR = { ERR: '#e5484d', WARN: '#ef9f27', STRUCT: '#e8590c', INFO: '#b18cf0', OK: '#3a5c46' };
export const SEV_NAME = { ERR: '错误', WARN: '警告', STRUCT: '结构破损', INFO: '读数', OK: '健康' };
export const SEV_RANK = { ERR: 3, WARN: 2, STRUCT: 2, INFO: 1, OK: 0 };

export const FLAG_HEALTHY = { code: 0, name: '健康', color: '#3a5c46' };
export const FLAG_UNKNOWN = { code: 6, name: '未识别', color: '#ff4fd8' };
export const VOL_NA = { code: 7, name: '体积不适用', color: '#8b93a1' };
export const FLAG_NAME = { [FLAG_HEALTHY.code]: FLAG_HEALTHY.name, [FLAG_UNKNOWN.code]: FLAG_UNKNOWN.name,
  [VOL_NA.code]: VOL_NA.name,
  ...Object.fromEntries(FLAG_SPEC.map(s => [s.code, s.name])) };
export const FLAG_COLOR = { [FLAG_HEALTHY.code]: FLAG_HEALTHY.color, [FLAG_UNKNOWN.code]: FLAG_UNKNOWN.color,
  [VOL_NA.code]: VOL_NA.color,
  ...Object.fromEntries(FLAG_SPEC.map(s => [s.code, s.color])) };
export const flagCodeOf = suspect => {
  const s = (suspect || '').trim().toLowerCase();
  if (!s) return FLAG_HEALTHY.code;
  const hit = FLAG_SPEC.find(sp => sp.tokens.some(t => s.includes(t)));
  return hit ? hit.code : FLAG_UNKNOWN.code;          // 非空但不命中 = 未识别，不落健康
};
export const PART_ACTION_OK = { label: '健康', color: '#7bd88f', rank: 9 };
export const PART_ACTION_UNKNOWN = { label: '未识别', color: FLAG_UNKNOWN.color, rank: 8 };
export const PART_ACTION_SHELL = { label: '正常薄壳', color: '#fac775', rank: 4 };
export const partActionWeight = act => {
  if (!act) return 0;
  const maxRank = Math.max(...FLAG_SPEC.map(s => s.rank));
  if (act.rank <= maxRank) return maxRank + 1 - act.rank;
  return act.rank === PART_ACTION_OK.rank ? 0 : 1;
};
export const FRESH_MARK = { stale: '旧件读数', missing: '源件丢失', unpinned: '无指纹', rev_skew: '旧判据读数', rev_retyped: '判据换义·不可比' };
export const PART_TERMS = {
  component: { short: '连通块', full: '连通块（焊 0.1mm 拓扑壳）' },
  semantic:  { short: '语义部件', full: '语义部件（G2 拆分补全（G2 拆分→补全）节点序）' },
  binding:   { short: '绑定级部件', full: '绑定级部件（U1 splitgate）' },
};
export const partTerm = k => (PART_TERMS[k] || PART_TERMS.component).short;
export const TOPO_SHELL = new Set(['disc', 'annulus', 'tube']);
export const TOPO_NAME = {
  closed: '闭合', closed_messy: '闭合·高亏格', disc: '单片', annulus: '环带',
  tube: '筒', multi: '多开口',
};
export const TOPO_DESC = {
  closed: 'b=0, χ=2（球面）', closed_messy: 'b=0 但 χ≠2（高亏格/内部壳）',
  disc: 'b=1, χ≥1 一片开放面（边界是裁边）', annulus: 'b=1, χ≤0 环带/丝带',
  tube: 'b=2, χ=0 筒（裙摆/袖筒）', multi: '多开口（b≥3 或 b=2 且 χ≠0）',
};
export const PART_ACTIONS = FLAG_SPEC.reduce((acc, s) =>
  (acc.some(a => a.label === s.action) ? acc : [...acc, { label: s.action, color: s.actionColor, rank: s.rank }]), []);
export const PART_ACTION_LABELS = [...new Set([...PART_ACTIONS.map(a => a.label), PART_ACTION_UNKNOWN.label])];
export const partActionOf = p => {
  const s = (p && p.suspect) || '';
  if (!s.trim()) {
    if (p && TOPO_SHELL.has(p.topo)) return PART_ACTION_SHELL;   // 开放薄面：正常件，不占可疑
    return PART_ACTION_OK;
  }
  const hit = FLAG_SPEC.find(sp => sp.tokens.some(t => s.toLowerCase().includes(t)));
  return hit ? { label: hit.action, color: hit.actionColor, rank: hit.rank } : PART_ACTION_UNKNOWN;
};

