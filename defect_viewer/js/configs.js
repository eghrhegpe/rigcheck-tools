// defect_viewer 配置表（拆分第四批，2026-11-30）——从 app.js 原样外提，行为零改动。
// 准入标准：纯数据 / 只读派生，不读 app.js 的模块级可变状态。
// 额外收益：原先「声明必须跟着 curTab 走，放后面撞 TDZ」（app.js 163 注释）的讲究
// 对 import 绑定不存在——跨文件的导入在任何顶层语句执行前就已就绪。
// 依赖状态的函数（sevCss/applyGating 等读 gate/curAsset）留在 app.js，表在这里只放数据。

/* ---------- 阶段轴置灰（F8）：页起始阶段 > a.pointer → 灰 + tooltip 给原因与下一步（141 红线⑤显示原因不报错） ---------- */
export const STAGE_MIN = { variant: 1, defect: 2, anim: 4, uv: 5 };
// R12-F2：每页给解锁命令，别让用户去底栏猜（底栏是资产级 action，不是本页入口）
export const STAGE_CMD = {
  variant: 'python _rigcheck\\run.py status .   # 变体登记见 docs/119 §五',
  defect:  'python _rigcheck\\run.py deliver --asset X --blend x.blend --glb x.glb --out 资产\\asset.json --poses',
  anim:    'python _rigcheck\\anim_defect_export.py <指针 glb> --out reports/defect/<资产>/animdefect_<名>.json',
  uv:      'python _rigcheck\\glb_uv_peek.py <指针 glb> --out reports/uv/<资产>/...',
};

/* ---------- 阶段轴页面元数据（副标题文案） ---------- */
export const PANESET = ['overview', 'refimg', 'variant', 'defect', 'anim', 'uv', 'ledger'];
// 描述只留「这页看什么」，阶段看左栏、资产看顶栏、入口看台账/顶栏，不再重复陈述。
export const PAGE_META = {
  overview: [null, '当前资产', '现状 · 关键读数 · 下一步'],
  refimg: [null, '参考图与输入素材', '立绘 / 四视图 / 手办图 / 线稿'],
  variant: [null, '白模变体', '生成端变体 · 拓扑与焊接健康 · 分件预期'],
  // 163：rail 叫「形变」、页内叫「缺陷定位」是同一页两个名字（用户反馈看不懂怎么操作）。
  // 统一成「形变定位」，副标题直接写三步路径。
  defect: [null, '形变定位', '先看结论 → 点姿态进 3D 对准最坏边 → 读数表逐边核对'],
  anim: [null, '动作验收', '动画段 · 逐帧最坏形变'],
  uv: [null, '贴图与 UV', 'UV 岛 · texel · 贴图尺寸'],
  ledger: [null, '资产与读数台账', '全库状态 · 进门分析 · 读数来源'],
};

/* ---------- 形变页三 tab（163）：键 → 按钮 id / testid / 容器 id / 标签 的唯一声明。
   与变体页 V_TAB_SPECS 同形，但 DOM 仍静态写在 index.html：这三个 tab 恒定可用、不门控，
   从数组生成 DOM 只会把 testid 推成动态项（164 正在 doctor 里补这步），这里换不来任何好处。
   数组驱动治的是另一件事——原先「键→按钮」「键→容器」映射在 setDefectTab、点击接线、方向键漫游
   三处各写一份，加一个 tab 要改四遍。静态 DOM 没法靠生成保证一致，故 app.js 补 auditDefectTabs() 对账。 ---------- */
export const D_TAB_SPECS = [
  { key: 'overview', id: 'dTabOverview', testid: 'vw-defect-tab-overview', panel: 'dViewOverview', label: '概览' },
  { key: '3d',       id: 'dTab3D',       testid: 'vw-defect-tab-3d',       panel: 'dViewStage',    label: '3D 定位' },
  { key: 'table',    id: 'dTabTable',    testid: 'vw-defect-tab-table',    panel: 'dViewTable',    label: '读数表' },
];
export const D_TAB_BY_KEY = Object.fromEntries(D_TAB_SPECS.map(s => [s.key, s]));

/* ---------- 变体页五 tab（161）：概览=分色缩略图 / 3D=单版白模 / 4模同框=2×2 / 数据表=矩阵 / 分件预期=逐件体检。
   164：五 tab 的唯一声明。DOM 生成、显隐映射、方向键漫游、能力门控全读这一份——
   之前散在 index.html 按钮块 / V_TABS / setVariantTab.on / vtabKeys.ids 四处，
   加一个 tab 要改四处，漏一处就出深链不同步（161/162 都栽过）。 ---------- */
export const V_TAB_SPECS = [
  { key: 'overview', id: 'vTabOverview', testid: 'vw-variant-tab-overview', label: '概览',     panel: 'vViewOverview', stage: false },
  { key: '3d',       id: 'vTab3D',       testid: 'vw-variant-tab-3d',       label: '3D',       panel: 'vViewStage',    stage: true  },
  { key: 'quad',     id: 'quadBtn',      testid: 'vw-quad-btn',              label: '4模同框', panel: 'vViewStage',    stage: true  },
  { key: 'data',     id: 'vTabData',     testid: 'vw-variant-tab-data',      label: '数据表',   panel: 'vViewData',     stage: false },
  { key: 'parts',    id: 'vTabParts',    testid: 'vw-variant-tab-parts',     label: '分件预期', panel: 'vViewParts',    stage: false },
];
export const V_TABS = V_TAB_SPECS.map(s => s.key);
export const V_TAB_BY_KEY = Object.fromEntries(V_TAB_SPECS.map(s => [s.key, s]));

/* ---------- 白模借视口（162）：变体页只镜像这两个显示开关，不参与颜色编码（着色走 vMode 单选） ---------- */
export const VMIRROR = { vMesh: 'tMesh', vWire: 'tWire' };

/* ---------- 参考图页：一个角色的全套输入图，按 Tripo 四框语义归位 ---------- */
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

/* ---------- UV 热区（165）：归一化身高五带标签，零新指标 ---------- */
export const BAND5 = ['脚', '腿/臀', '胸/腰', '颈/肩', '头/顶'];

/* ---------- 资产 ↔ defect/animdefect 匹配的纯数据与纯函数（R13-F2/F3）。
   matchAssetDefect 读模块级 metas，留在 app.js；这里只放归属标签与取 stem 的纯函数。 ---------- */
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

/* ---------- 无障碍（154）：可聚焦元素选择器（focus trap 与抽屉 Tab 圈定共用） ---------- */
export const FOCUSABLE_SEL = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';

/* ---------- 调色标尺：mm/gate 比值 → 颜色锚点（对数标尺，1×黄 8×紫）。
   sevColor() 读模块级 gate，留 app.js；这里只放标尺数据。 ---------- */
export const STOPS = [[1, 0xffd23f], [2, 0xff8c42], [4, 0xe5484d], [8, 0xc81e6e]];
