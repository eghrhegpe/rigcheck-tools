// defect_viewer 配置表（拆分第四批，2026-11-30）——从 app.js 原样外提，行为零改动。
// 准入标准：纯数据 / 只读派生，不读 app.js 的模块级可变状态。
// 额外收益：原先「声明必须跟着 curTab 走，放后面撞 TDZ」（app.js 163 注释）的讲究
// 对 import 绑定不存在——跨文件的导入在任何顶层语句执行前就已就绪。
// 依赖状态的函数（sevCss/applyGating 等读 gate/curAsset）留在 app.js，表在这里只放数据。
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

/* ---------- 阶段轴置灰（F8）：页起始阶段 > a.pointer → 灰 + tooltip 给原因与下一步（141 红线⑤显示原因不报错） ---------- */
// 阶段码对齐教程层（skill 决策表 + docs/018 七站）：S1 参考图 / S2 生成 / S3 体检选版 /
// S4 绑骨 / S5 贴图。旧值 variant:1, defect:2 整体偏一位，rail 与概览路径图各说各话。
// 形变属 S4（绑骨/形变闸门，s4-rigging.md）：读的是 deliver --poses 出库后的带权重 GLB 探针，
// 白模阶段（S3）无骨架无权重，根本没有形变读数——旧值 3 是硬凑，已修正。
// UV 页流程位置 S3.5（绑骨前的 UV→贴图桥，web-uv-texture.md + 硬规矩⑥）：判据属 S5 本地精修，
// 但门控认「有没有 UV 读数」（195），不看 stage——此处 STAGE_MIN.uv 只作文档标记，applyGating 对 uv 走独立分支。
// 12-04：texture 并入 UV 页后不再单独门控（原按 texture_reports===0 置灰，全库皆灰无区分度）。
export const STAGE_MIN = { variant: 2, defect: 4, anim: 4, uv: 3.5 };
// R12-F2：每页给解锁命令，别让用户去底栏猜（底栏是资产级 action，不是本页入口）
export const STAGE_CMD = {
  variant: 'python _rigcheck\\run.py status .   # 变体登记见 docs/119 §五',
  defect:  'python _rigcheck\\run.py deliver --asset X --blend x.blend --glb x.glb --out 资产\\asset.json --poses',
  anim:    'python _rigcheck\\anim_defect_export.py <指针 glb> --out reports/defect/<资产>/animdefect_<名>.json',
  uv:      'python _rigcheck\\glb_uv_peek.py <指针 glb> --out reports/uv/<资产>/...',
};

/* ---------- 阶段轴页面元数据（副标题文案） ---------- */
// 顺序与 rail 一致（UV 是绑骨前 S3.5 桥，排在形变/动作 S4 之前）。
// 12-04：贴图材质并入 UV 页折叠区，PANESET 不再有 texture（旧 tab 全库 0 份读数）。
// 12-06：合页保留，但命名明确成两道工序——UV 只属整模分支，贴图是共同下游（docs/730）。
export const PANESET = ['overview', 'refimg', 'variant', 'uv', 'defect', 'anim', 'ledger'];
// 描述只留「这页看什么」，阶段看左栏、资产看顶栏、入口看台账/顶栏，不再重复陈述。
// 第 4 项 tabs：页内视图 tab 上提到标题栏 #pageTabs（12-04）。只声明有子视图的页；
// 其余页留空 → 标题栏不渲染 tablist，不占位。键→按钮/testid/容器的唯一声明。
export const R_TAB_SPECS = [
  { key: 'refs', testid: 'vw-refimg-tab-refs', panel: 'refViewRefs', label: '参考图' },
  { key: 'new',  testid: 'vw-refimg-tab-new',  panel: 'refViewNew',  label: '新建资产' },
];

// 12-04 UV 页五 tab（按数据源分，不是按阅读链分）：判读=GLB 三问主线 / S3.5 桥接=人工登记卡 /
// 源选版=OBJ 面积预算 / 定位=热区+网格分块 / S5 贴图=texture 读数。折叠藏不掉数据，平级视图用 tab 分开。
// 与 V_TAB_SPECS/R_TAB_SPECS 同范式——testid 字面量只在这里声明一次（契约门禁要求）。
export const UV_TAB_SPECS = [
  { key: 'read',    testid: 'vw-uv-tab-read',    panel: 'uvViewRead',    label: '判读' },
  { key: 'bridge',  testid: 'vw-uv-tab-bridge',  panel: 'uvViewBridge',  label: 'S3.5 桥接' },
  { key: 'area',    testid: 'vw-uv-tab-area',    panel: 'uvViewArea',    label: '源选版' },
  { key: 'locate',  testid: 'vw-uv-tab-locate',  panel: 'uvViewLocate',  label: '定位' },
  { key: 'texture', testid: 'vw-uv-tab-texture', panel: 'uvViewTexture', label: 'S5 贴图' },
];
export const PAGE_META = {
  overview: [null, '当前资产', '现状 · 关键读数 · 下一步', []],
  refimg: [null, '参考图与输入素材', '立绘 / 四视图 / 手办图 / 线稿', R_TAB_SPECS],
  variant: [null, '白模变体', '生成端变体 · 拓扑与焊接健康 · 分件预期', []],
  // 163：rail 叫「形变」、页内叫「缺陷定位」是同一页两个名字（用户反馈看不懂怎么操作）。
  // 统一成「形变定位」，副标题直接写三步路径。
  defect: [null, '形变定位', '先看结论 → 点姿态进 3D 对准最坏边 → 读数表逐边核对', []],
  anim: [null, '动作验收', '动画段 · 逐帧最坏形变', []],
  uv: [null, 'UV 与贴图', '两道工序：S3.5 UV 判读/桥接 → S5 贴图；拆分件跳过 UV 直接贴图', UV_TAB_SPECS],
  ledger: [null, '资产与读数台账', '全库状态 · 进门分析 · 读数来源 · 锐评台账', []],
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

/* ---------- 锐评工作区视图（196/746）：当前仅销账队列。
   与 D_TAB_SPECS/V_TAB_SPECS 同形范式：键 → 按钮 id / testid / 容器 id / 标签 的唯一声明。
   **当前只有「销账队列」一个视图**（docs/196 否决三个视图并做；746 清掉两个永久置灰 tab：
   点击被吞、键盘漫游排除、深链只认 live，连理由条都渲染不到，是纯死界面对象；理由移回 196）。
   DOM 仍静态写在 index.html（与形变页三 tab 同判据——数组生成只会把 testid 推成
   动态项，治不了「键→按钮/容器」映射散写，故沿用 app.js 的 audit 对账）。
   `live` 标记视图是否可出数，将来加视图时复用。 ---------- */
export const C_TAB_SPECS = [
  { key: 'queue', id: 'cTabQueue', testid: 'vw-crit-tab-queue', panel: 'cViewQueue', label: '销账队列', live: true },
];
export const C_TAB_BY_KEY = Object.fromEntries(C_TAB_SPECS.map(s => [s.key, s]));

/* ---------- 每页 3D 只认自己的模式（2026-12-06） ----------
   白模页与 UV 就地预览共用单例 #viewport，但着色模式必须分槽：白模页不再出现 UV 密度，
   UV 预览也只认 UV 密度。切页时由 app.js 恢复各自上次的模式，不能把 UV 色带到白模上。
   形变/动作另有 dmode，不在这张表里。 */
export const V_STAGE_MODES = {
  variant: ['clay', 'comp', 'sus', 'flags', 'band'],
  uv:      ['clay', 'uvdensity'],   // 素模看几何 / 密度看 UV；白模判据色不进 UV
};
export const vModeAllowed = (stage, mode) =>
  (V_STAGE_MODES[stage] || V_STAGE_MODES.variant).includes(mode);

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

/* ---------- UV 热区（165）：归一化身高五带标签，零新指标 ----------
   阈值与名称都不在前端手抄：rigcheck_util.BAND_EDGES/BAND_NAMES → 生成件 → 这里（docs/211）。
   part_peek.band_label 用同一份，处理器的件归属和热区标签不会再各说各话。 */
export const BAND5 = BAND_NAMES_JUDGE;

/* ---------- UV 页三问（docs/139 五轮，REV 2026-12-01b 起的判词三轨）----------
   纯数据：块标题、这一问到底在决定什么、各 code 的处置文案。app.js 只做编排与读数拼装。
   旧页面把 9 个数排成一行 + 一句 16/16 全相同的判词，用户反馈「不知道验证什么」——
   三问各自管一个决定，互不覆盖，所以拆成三块，每块一句结论 + 一句下一步。 */
export const UV_Q = [
  { key: 'method', code: 'check_method', testid: 'vw-uv-q-method',
    title: '① 方法 · 这套 UV 允不允许本地取色',
    ask: '看 vt（有没有 UV）与岛数。岛数只决定「用哪种取色法」，不是质量分。' },
  { key: 'quality', code: 'check_quality', testid: 'vw-uv-q-quality',
    title: '② 观感 · 贴到人身上哪里会糊',
    ask: '看低密度岛合计占表面的面积与大岛最糊 px/m；岛数多少本身不算红线。' },
  { key: 'cost', code: 'check_cost', testid: 'vw-uv-q-cost',
    title: '③ 成本 · 引擎侧付的是 draw call 还是显存',
    ask: '看材质数（≈draw call）、总 texel→显存(RGBA8)、贴图边长是否 2 的幂。' },
];
export const UV_DISPOSE = {
  NO_UV: '零 UV → 当前件没有 UV 可贴图。单网格走 S3.5a 网页 Smart UV（Save 后导出 UV-only 件），拆分件直接 S3.5b（602/730）。',
  SAMPLE_FORBIDDEN: '别在本地做采样型取色（立绘投影/岛均值/反投烘）。要花纹回 Tripo 重出；只做部件分色就走结构型逐岛平涂（106，不受岛数限制）。',
  SAMPLE_OK: '岛数在闸门内：可岛选拆件、可反投烘。先跑 `uv_peek.py`（OBJ）或 `glb_uv_peek.py` 复核重叠面积比再动手。',
  BLUR_MAJOR: '大面积会糊 → 给该部位扩 UV 占比或单独出局部贴图；修不了就写进 `asset.json` 的 known_limits（`manifest.py --note`）。',
  BLUR_MINOR: '碎贴片低密度（占表面 <0.5%）→ 肉眼不可见，留档不修；别为它重展 UV。',
  NO_TEX: '无贴图 → 密度不可算，属正常态（灰模交付/白模）。贴图由生成端/S3.5b 提供。',
  DRAWCALL_BAD: '材质严重碎片化 → 回生成端把贴图落到单图集（拆件可以，逐件小贴图 = 蜂窝 UV + N 个 draw call，119 §五）。',
  DRAWCALL_WARN: '材质数偏高 → 考虑合图集；先确认不是被盖住的静物件。',
  NON_POT: '贴图边长非 2 的幂 → mipmap 不生效（AGENTS 贴图硬规矩），回生成端重出 2 的幂尺寸。',
  OK: '本轨无红线，不必动。',
};
/* SPREAD 键已删（2026-12-02）：glb_uv_peek 从 2026-12-01b 起就不发这个码（极差只作观感轨说明文字，
   故意不进判词排序，见该文件 :222 注释）——留着 = 死键，且 toollint/uv-codes 按探针码表比对，多键即红。 */
export const UV_CODE_CLASS = { PASS: 'ok', BLUR_MINOR: 'warn', NO_TEX: 'warn',
  SAMPLE_FORBIDDEN: 'warn', SAMPLE_OK: 'ok', NO_UV: 'bad', BLUR_MAJOR: 'bad',
  NON_POT: 'bad', DRAWCALL_WARN: 'warn', DRAWCALL_BAD: 'bad', OK: 'ok' };
/* 未知码不许静默变绿（C1 收口）：旧写法 `UV_DISPOSE[c.code] || UV_DISPOSE.OK` 在探针加新码而
   前端忘补时，会把红线渲染成「本轨无红线，不必动」——比报错更坏。这里回一句显式警示，
   同时 toollint/uv-codes 已在提交面拦住「码表缺项」，运行时兜底只防旧读数。 */
export const uvDispose = code => (code in UV_DISPOSE ? UV_DISPOSE[code]
  : `未知判据码 ${code}（前端处置表缺项）——重跑 \`toollint.py --write-viewer-contract\` 并补 configs.js`);

/* ---------- 贴图页两问（docs/210，REV 2026-12-01a）：PBR 槽位 / 成本。 ----------
   与 UV 三问分工：UV 页量「UV 结构」（岛数/密度），本页量「贴图与材质结构」（槽位齐不齐/外链闭合/尺寸）。
   两问互不覆盖：① 槽位决定引擎里有没有凹凸/自发光（此前 grep 零命中，纯靠人眼会漏）；
   ② 成本决定 draw call/显存/2 的幂。缺 normal/emissive 是普遍现象（生成端 --enable-pbr 进 GLB 只剩 3 张），
   只报不判负——所以 ① 不设 pass/fail，缺哪项显式列出。 */
export const TEX_Q = [
  { key: 'slots', code: 'check_slots', testid: 'vw-tex-q-slots',
    title: '① 槽位 · 每个材质挂了哪几张 PBR 贴图',
    ask: '看 baseColor/metalRough（必选）与 normal/emissive/occlusion（可选）齐不齐；外链未 pack 显式报。' },
  { key: 'cost', code: 'check_cost', testid: 'vw-tex-q-cost',
    title: '② 成本 · 引擎侧付的是 draw call 还是显存',
    ask: '看材质数（≈draw call）、每张贴图尺寸与 2 的幂、总 texel→显存(RGBA8)。' },
];
export const TEX_DISPOSE = {
  NO_IMAGE: '零贴图 → 灰模/白模态，属正常（芳乃私服 v4-uv 同款）。贴图等生成端（AGENTS 生成侧入口）。',
  EXTERNAL_IMG: '外链贴图未 pack → GLB 里只有 uri 引用、读不到字节，引擎可能丢贴图。回生成端重导成 pack 内嵌。',
  NON_POT: '贴图边长非 2 的幂 → mipmap 不生效，多远都吃最高精度。回生成端重出 2 的幂尺寸。',
  PBR_INCOMPLETE: 'baseColor 或 metalRough 缺 → 引擎渲不出正确色/粗糙度（glTF 必选槽位）。回生成端补。',
  DRAWCALL_BAD: '材质严重碎片化 → 回生成端把贴图落到单图集（逐件小贴图 = 蜂窝 UV + N draw call，119 §五）。',
  DRAWCALL_WARN: '材质数偏高 → 考虑合图集；先确认不是被盖住的静物件。',
  OK: '结构无红线。normal/emissive 缺失只登记（生成端 --enable-pbr 进 GLB 普遍只给 baseColor+metalRough），不判负。',
};
export const TEX_CODE_CLASS = { NO_IMAGE: 'warn', EXTERNAL_IMG: 'bad', NON_POT: 'bad',
  PBR_INCOMPLETE: 'bad', DRAWCALL_WARN: 'warn', DRAWCALL_BAD: 'bad', OK: 'ok' };
/* 同 uvDispose：未知码不许静默变绿（贴图页那侧同族坑，1448 行旧写法 `|| TEX_DISPOSE.OK`）。 */
export const texDispose = code => (code in TEX_DISPOSE ? TEX_DISPOSE[code]
  : `未知判据码 ${code}（前端处置表缺项）——重跑 \`toollint.py --write-viewer-contract\` 并补 configs.js`);

/* ---------- UV 热区配色（195）：绝对阈值分档，与 _rigcheck/glb_uv_peek.py 的 --uvmap band 同档同色 ----------
   **只为显示，不参与判定**：判据单源是 rigcheck_util 的 UV_BLUR_PX_PER_M / UV_AMPLE_PX_PER_M，
   本文件只 import 生成件 readout_contract.js（toollint --write-viewer-contract 写），
   读数的 island_density.blur_px_per_m 优先于生成值。
   旧版热区按「相对中位数比值」着色（<0.08 红 / <0.15 橙），在 median 6.5 万 px/m 的件上
   把 6,936px/m（会糊线的 13.9 倍）判成橙色临界——同页岛分色图判蓝=富余，两张图互相打脸。 */
export const UV_HOT_COLORS = { blur: '#e24b4a', ample: '#ba7517', rich: '#378add', over: '#7bd88f' };
export const UV_HOT_LEGEND = { blur: `会糊 <${UV_BLUR_PX_PER_M}`, ample: `临界 <${UV_AMPLE_PX_PER_M}`,
  rich: `富余 <${UV_OVER_PX_PER_M}`, over: `过密 ≥${UV_OVER_PX_PER_M}` };

/* ①方法轨在存量件上是常量（16/16 份读数 SAMPLE_FORBIDDEN：Tripo 件最低 404 岛 vs 闸门 200）。
   判词本身仍由探针给，这里只换「下一步」的呈现口径——别对已带生成端贴图的交付件喊去重做取色。 */
export const UV_DISPOSE_METHOD_MUTED =
  '本仓库交付件恒 >200 岛（Tripo 件实测 404~6,549），这一行只登记「本地不做采样型取色」（贴图由生成端/S3.5b 提供）；不构成红线，也不进主判词。';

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
/* 四档文字色阶从 STOPS 派生（2026-12-02）：app.js 的 sevCss 与姿态列表曾各手抄一份同串 hex，
   顶档还抄成了 '#ff7bd5'——与 STOPS / index.html 图例的 #c81e6e 分叉（C7）。
   SEV_HEX[0..3] = 1×/2×/4×/8× 档；改 STOPS 这里自动跟上，别再在别处写第五个色值。 */
export const SEV_HEX = STOPS.map(([, c]) => '#' + c.toString(16).padStart(6, '0'));

/* ---------- 可疑件判据类别（161/162，2026-12-01 收成生成件） ----------
   判据本体在 rigcheck_util.FLAG_SPEC（obj_three 用 flag_of 生成逐顶点 flags）；
   readout_contract.js 由 toollint --write-viewer-contract 生成，前端只 import，不再手抄。
   本文件只保留显示色 FLAG_STYLE（按 code 合并）——判据值改 Python，改完重跑生成命令。
   **主类别 = 最需处置项，不取「第一个 token」**：part_peek 的 suspect 是多 flag 拼接
   （「负体积 碎97%」），取首项会让 3D 分色（蓝=负体积）与「处置」列（回生成端补面）判成两类
   ——存量 41 份 parts.json / 2381 件实测分叉 363 件（15.2%）。
   6 = 未识别：非空却一条都不命中时必须显式可见，别静默当健康（新类别串会伪装成深绿）。
   tokens 用 includes 匹配，容忍前后缀与百分数（「开壳94%」「非流形3%」）。 ---------- */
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
export const FLAG_HEALTHY = { code: 0, name: '健康', color: '#3a5c46' };
// 未识别的色刻意不在判据六色里：洋红在色轮上与暖色/蓝/紫都分得开，也不同于「可疑件」橙红。
export const FLAG_UNKNOWN = { code: 6, name: '未识别', color: '#ff4fd8' };
/* 体积判据不适用（2026-12-01 对齐 docs/709）：开壳/薄壳件的「体积」取决于怎么补洞，符号无定义
   （存量 637 个负体积件 632 个是开壳/薄壳）。part_peek 记 vol_na=1、不进 suspect——它既不是
   「负体积」也不是「健康」，中性灰单独一色，别让它伪装成深绿 ✓。只在 part 逐件读数里出现。 */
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
/* 处置视图（显示排序用，不是新指标）：只把 part_peek 现成的类别映射到处置口径（碎/开壳 合并补面）。 */
export const PART_ACTION_OK = { label: '健康', color: '#7bd88f', rank: 9 };
export const PART_ACTION_UNKNOWN = { label: '未识别', color: FLAG_UNKNOWN.color, rank: 8 };
/* 开放薄面（docs/712 落地）：b/χ 判出的单片/环带/筒，视觉抽查全是正常布片（头饰/丝带/裙摆），
   part_peek 不把它们写进 suspect；这里给一个「正常薄壳」处置——带标签但不占可疑件。 */
export const PART_ACTION_SHELL = { label: '正常薄壳', color: '#fac775', rank: 4 };
/* 处置排序权重（docs/211）：从 FLAG_SPEC.rank 派生——rank 小 = 严重。
   maxRank+1-rank 与原先 app.js 手抄的 4/3/2/1 逐档等价；哨兵档（薄壳 4 / 未识别 8 /
   健康 9）不进真判据档，薄壳与未识别占 1、健康 0。新增类别时自动跟着 FLAG_SPEC 走。 */
export const partActionWeight = act => {
  if (!act) return 0;
  const maxRank = Math.max(...FLAG_SPEC.map(s => s.rank));
  if (act.rank <= maxRank) return maxRank + 1 - act.rank;
  return act.rank === PART_ACTION_OK.rank ? 0 : 1;
};
/* 12-06 口径三分：同一张图里有三种「部件」，禁止再用单字「件」混称。
   component（连通块）= part_peek 焊 0.1mm 后的拓扑壳，3D 分色/逐块表/可疑判词都用它；
   semantic（语义部件）= S4b 云端拆件的节点序（GLB node / OBJ o），multipart 表用它；
   binding（绑定级部件）= U1 splitgate 的 ≥8 件/材质分家/眼件独立，验收页用它。
   三者数量、件序、判据都不同，不能按「件号」跨表对读（docs/1025）。 */
export const PART_TERMS = {
  component: { short: '连通块', full: '连通块（焊 0.1mm 拓扑壳）' },
  semantic:  { short: '语义部件', full: '语义部件（S4b 拆件节点序）' },
  binding:   { short: '绑定级部件', full: '绑定级部件（U1 splitgate）' },
};
// 未知口径一律回落「连通块」：宁可按拓扑壳读，也不能再吐回单字「件」。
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
/* 处置候选的文案枚举（顺序 = FLAG_SPEC 出现序 + 未识别兜底）。
   app.js 两处「按处置计数」原先各抄一份 ['回生成端补面','本地翻法线','本地修边','正常薄壳','未识别']，
   改 FLAG_SPEC.action 措辞时这两句会静默漏项（213 同族：判据改了，抄的那份不跟）。 */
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

