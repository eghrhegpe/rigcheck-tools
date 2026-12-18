# 查看器 UI 优化记录

## 2026-12-13 结构判词点选 → 3D 顶点高亮

**问题**：判词只会说「32 行权重和偏离 1.0」，不告诉你在模型哪个位置；要定位只能回 Blender 逐顶点查。

**做法**：`js/finding_highlight.js`（纯函数）把 `finding.where.verts` 建成 `THREE.Points` 叠加层——
只读 position 缓冲、不动原网格材质/UV/法线，点大 7px 且关掉 sizeAttenuation，密集网格上也看得见；
按错误码配色（`UNWEIGHTED_VERTS` 红、`WEIGHT_SUM` 橙、`MAX_INFLUENCES` 紫、其余蓝）。闸门三重：
无几何 / 无 verts / `vertex_mapping_safe === false` / 索引越界或非整数 一律拒建，追溯块写明原因。
点「概览」判词行自动切到「3D 定位」页并出追溯块（读数、显示前 N 个 / 实际异常数、全局索引口径、
数据来源 asset.json、映射判据三态：SAFE｜REJECT｜未固化）。再点同一行取消。

**HUD 重排**：追溯块与「当前姿态」胶囊原本一上一下抢左下角。合并为单卡 `#hlTrace.hud-card`：
顶栏色点+语义码+×（Esc 可关）→ KPI 大号数字 + 映射三态胶囊 → 2 列等宽键值网格（读数/异常数量/
索引口径/数据来源，干掉全角冒号）→ 底边栏把 `#poseBar` 原节点搬进来（未高亮时仍独立悬浮）。
左侧栏 UV 角标由 `G2 网页 UV/G2 拆分→补全·G2 网页贴图/G2 本地修补` 收成 `S4–S5`，不再折三行。第二轮再砍：删掉与 KPI 重复的「实际异常数量」行（3 行键值），姿态底栏允许两行、主骨降级为次要灰字且不拆词；卡片加 160ms 上浮入场。

**验证**：`js/finding_highlight.test.mjs` 18 例（配色表、越界/非整数/未映射/几何不符拒绝、截断文案、HUD 三态胶囊与关闭按钮）；
`viewer_contract_check.py --fixture` 新增两条断言（`__V.highlight()` 建点云 + 出追溯块、再点取消 hidden）；
截图 `hl5.png` 实测 8 顶点资产上 4 个角点被橙色点云标出。

**P0 接线（同日第三轮）**：新增 `GET /api/vcorr?path=<glb>&data=<defect.json>`，对拍「GLB 顶点号」
与「形变页真实消费的 defect positions」——数量、逐索引坐标（bbox 归一）、`meshes` 的 offset/count 分段，
外加三角面表；缺文件/字段回 `UNKNOWN + vertex_mapping_safe:null`，不冒充 SAFE。结果按
(glb, data) 的 mtime_ns+size 缓存（上限 64 条），重复开同一资产不再重算。前端在 `applyData()`
按 `DATA|glb` 去重拉一次，HUD 胶囊随判据切绿/红/琥珀；同一份读数不重复打端点。
实测：4,096 顶点 demo 的合成 defect 读数 → `SAFE`、误差 0；交换两个顶点坐标 → `REJECT`、
`同索引坐标不一致`；文件缺失 → `UNKNOWN`。截图 `vcorr.png` 里胶囊为「映射已固化 · SAFE」。

**存量 where 懒回填（同日第四轮）**：`asset.json` 的 findings 是 12-13 前冻结的、没有 `where`。
新增 `GET /api/gate_where?path=<glb>`：按当前 GLB 现算一次 `glb.glb_gate.gate()`，只回
`code→where` 映射（64/128 条 mtime 缓存，不改任何资产文件）；前端 `loadAssetWhere()` 每资产只问一次，
合并进 `glb_gate_brief.findings` 后重画资产级块，可点行才出现。算不出来/GLB 不在就保持不可点，不瞎指。

**验证**：demo `demo_bad_rig.glb` → `{UNWEIGHTED_VERTS:{verts:[0..7]}, WEIGHT_SUM:{rows:[0..]}}`，200 返回。
本 checkout 里真资产的 GLB 均不在库（白名单只收 md/json），所以 UI 合并只在此类环境保持"不可点"。

**没做的（留口）**：存量 `asset.json` 想永久带 `where`，仍需重跑 deliver 或 glb_gate 重固化。

## 2026-12-13 结构判词白话层

**问题**：结构闸门那一列红/黄只写 `CODE + msg`（`WEIGHT_SUM / 32 行权重和偏离 1.0`）。
TA 看得懂，独立开发者看不懂「这意味着什么、下一步去哪点哪」——与「每条警告都给下一步动作」的定位相悖。

**做法**：新增 `js/finding_glossary.js`，`glbGateBriefHtml` 的每条 finding 渲染成三段：
人话（出了什么事）→ 原始读数（数字原样）→ 动作（在 Blender 里做什么）。未知码返回 `null`，
整行回落原 msg——**宁可没翻，不可译错**；新增码只补词条，不改渲染。

**验证**：`js/finding_glossary.test.mjs`（词条两段齐全、20 个闸门码全覆盖、未知码回落、占位键检查）
+ `js/glbgate_brief.test.mjs`（三段顺序、数字不丢、未知码不伪造读数段）+ 全套 js 单测与
`viewer_contract_check.py --boot-only/--fixture` 复跑通过。

## 2026-12-10 优化内容

### 1. 警告严重度分层（已完成）

**问题**：台账页和概览页的警告全部用同一档黄色/橙色，视觉疲劳严重——当 12 个资产里 8 个超线、每个超线又挂 5-8 条警告时，"满屏警报"等于"没有警报"。

**解决方案**：引入三档严重度分层：
- **红色（■）**：关键错误，如 `DELIVERABLE_MISSING`（交付件缺失）
- **黄色（▲）**：可操作警告，如 `STALE_FREEZE`（文件内容与冻结指纹不一致）
- **灰色（○）**：信息级，已知历史、存量普遍缺、不是坏件，如：
  - `RULE_REV_UNKNOWN`（判据版本未记，存量件普遍缺）
  - `G1GATE_NOT_FROZEN`（S3 白模判定缺机器证据，存量件普遍缺）
  - `G2_CHECK_ABSENT`（S5 贴图观感未登记，零 UV 直出贴图可忽略）
  - `DEFORM_SOURCE_UNRECORDED`（形变段没记读数出处，修改器栈不导出的历史件）

**实现**：
1. `viewer.css`：新增 `.flag.info` 样式（灰色、低对比度、小字号、半透明）
2. `js/util.js`：新增 `flagLevel()` 函数，根据警告代码判断严重度
3. `js/home.js`：概览页使用 `flagLevel()` 渲染警告
4. `app.js`：抽屉/台账页使用 `flagLevel()` 渲染警告

**效果**：信息级警告不再抢视觉焦点，用户可以先关注红色和黄色警告，灰色警告只在需要时查看。

### 2. 变体页 3D 舞台 bug（已验证不复现）

**问题**：之前锐评提到变体页 3D tab 首次点击可能空白。

**验证结果**：干净测试环境下（新 tab、选资产、点 3D tab）`v3dHost` 正常显示（1038×455），3D 模型正常渲染。代码中 `setVariantTab('3d')` 的兜底逻辑（`ensureVariant3D()` 取第一版）工作正常。

**结论**：可能是之前的测试环境特定条件（资产状态、时序）导致的偶发问题，当前代码已正确处理。

### 3. 台账页搜索/排序（已完成）

**问题**：12 个资产卡片平铺，无按严重度/阶段/资产名排序或筛选，用户想"先看最坏的三件"只能自己扫。

**解决方案**：在台账页"资产总览"tab 添加搜索框和排序下拉框：
- **搜索**：按资产名称、阶段或警告代码过滤（如搜"STALE_FREEZE"找所有冻结指纹不一致的资产）
- **排序**：四种排序方式
  - 按名称（默认，字母序）
  - 按严重度（红→黄→灰）
  - 按阶段（S1→S5）
  - 按面数（降序）
- **计数显示**：实时显示"当前显示数 / 总数"

**实现**：
1. `index.html`：新增搜索框、排序下拉框、计数显示
2. `viewer.css`：新增 `.ledger-controls` 样式
3. `app.js`：新增 `filterAndSortAssets()` 函数，实现搜索过滤和排序逻辑

**效果**：用户可以快速找到最严重的资产，或按阶段/面数排序查看。搜索支持警告代码，方便定位特定问题。

### 4. 视觉疲劳缓解（已完成）

**问题**：KPI 卡、形变指标卡等高对比度元素与警告争抢注意力，一屏看完想关电脑。

**解决方案**：降低非关键信息的视觉权重，但保留核心读数的对比度：
- **KPI 卡（home-metric）**：降低边框和背景对比度，字号从 19px 降至 17px，添加半透明效果（hover 恢复）；数值颜色保持 `var(--tx)` 高对比
- **形变指标卡（dmetric）**：降低边框和背景对比度，字号从 23px 降至 20px，字重从 700 降至 600，添加半透明效果；数值颜色保持 `var(--tx)` 高对比

**实现**：
- `viewer.css`：修改 `.home-metric` 和 `.dmetric` 样式，降低对比度、减小字号、添加 opacity；**数值颜色不改**（安全关键读数必须高对比可读）

**效果**：非关键指标不再与警告争抢视觉焦点，用户可以先关注警告和关键状态，指标只在需要时仔细查看。hover 时恢复完整对比度。核心读数（形变峰值、超线边）保持高对比，不因降权重而看不清。

**修正记录（2026-12-10 二次审查）**：初版把数值颜色也降成 `var(--muted)`，二次审查发现形变峰值/超线边是安全关键读数，muted 色对比度不足（~4.5:1 勉强 WCAG AA），改回 `var(--tx)`。降噪音靠字号/字重/背景对比度，不靠牺牲读数可读性。

## 优化总结

本次优化共完成 5 项改进：
1. ✅ 警告严重度三档分层（红/黄/灰）
2. ✅ 变体页 3D 舞台 bug 验证（不复现）
3. ✅ 台账页搜索/排序功能
4. ✅ 视觉疲劳缓解（降低非关键信息对比度，核心读数保持高对比）
5. ✅ 全局命令面板（Ctrl+K 跨资产/工具/锐评统一搜索）

**核心思路**：让重要的信息（警告、关键状态）更突出，次要信息（KPI、指标）更低调，减少"满屏警报"的视觉疲劳；同时用命令面板打通跨 tab 搜索，降低高频用户的寻址成本。

**零回归确认**：`viewer_types` tsc 0 错、`viewer_ai_contract` 静态 219 无未登记 testid、`viewer_a11y_contract` ARIA/CSS/键盘全对齐、`viewer_contract_check` 仅剩 3 个存量条件渲染 testid（豁免域内）、`viewer_a11y_check` 16/17（唯一红项是存量"置灰面板理由条"）。doctor rc=1 的红全部是存量资产问题（DELIVERABLE_MISSING 等），与本次改动无关。

## 二次审查发现（2026-12-10）

### 回归根因：ES module import 失败是静默的

**现象**：初次改完后页面卡在"加载中"，资产列表空，`window.__vlog` 为空数组（模块级代码没执行）。

**根因**：浏览器缓存了旧版 `util.js`（没有 `flagLevel` 导出），导致 `app.js` 的 `import { flagLevel } from './js/util.js'` 失败。**ES module 的 import 失败不会显式报错到 console**（至少不显眼），整个模块静默挂掉，页面停在初始状态。

**排查过程**：
1. API 正常（/api/status 返回 12 资产、/api/datasources 返回 16 条）→ 不是数据问题
2. 所有依赖文件 HTTP 200、node 解析 OK → 不是语法/文件问题
3. `git stash` 后基线页面正常 → 确认是改动引入
4. 二分定位：只还原 app.js 页面恢复 → app.js 是回归源
5. 逐个文件重新应用：util.js 单独 OK、home.js 单独 OK、app.js import 单独 OK → 全部单独 OK
6. 硬刷新（`_=timestamp` 破缓存）后完整改动正常 → **确认是缓存问题，不是代码问题**

**教训**：
- 改 ES module 的导出/导入后，**必须硬刷新或清缓存测试**，否则浏览器用旧模块会导致 import 失败
- import 失败是静默的，不能只靠"页面没报错"判断模块执行了
- 排查时先 `git stash` 对比基线，能快速确认是不是改动引入

### 遗漏问题（二次审查发现）

1. **台账页 flagTags 没用 flagLevel**：初次应用时改了，但"只还原 app.js"时丢了，重新应用时只加了搜索排序块没补 flagTags。已补。
2. **核心读数对比度不足**：初版把 dmetric/home-metric 数值降成 `var(--muted)`，二次审查发现形变峰值/超线边是安全关键读数，muted 对比度不够。改回 `var(--tx)`。
3. **contract_check 3 个 testid 缺失**（`vw-defect-warn`/`vw-refimg-tab-new`/`vw-refimg-tab-refs`）：存量条件渲染问题，与本次改动无关。
4. **a11y "置灰面板理由条"红项**：存量问题（ACTIVE.md 挂着），与本次改动无关。

### 仍待优化（未做）

- **全局命令面板（Ctrl+K）**：700+ 工具、12 资产、420 锐评，找东西只能靠点 tab。对重度用户（989 提交/1.2 天）是真瓶颈。**→ 已实现（见下）**
- **文案统一**："台账"vs"资产库"混用。
- **置灰面板理由条**：a11y 挂的存量红项。

### 5. 全局命令面板（Ctrl+K）（已完成）

**问题**：700+ 工具、12 资产、420 锐评分散在各 tab，找东西只能逐个点。对高频用户是真瓶颈。

**解决方案**：Ctrl+K / Cmd+K 唤起全局搜索浮层，跨资产/工具/锐评统一搜索：
- **资产**：本地 `stat.assets` 同步搜（名称/阶段/警告代码），立即出结果不等网络
- **工具**：`/api/tools` 的 `rows`（777 条），首次 fetch 后缓存，按文件名/能力域/用途搜
- **锐评**：`/api/critique`，首次 fetch 后缓存，按 id/结论/资产搜
- **交互**：↑↓ 选择、Enter 跳转、Esc 关闭、点击背景关闭；命中段 «» 高亮
- **分组截断**：每组最多 6 条，总 18 条，避免长列表

**实现**：
- `index.html`：新增 `#cmdPalette` 浮层（backdrop + panel + input + results + hint）
- `viewer.css`：新增 `.cmd-palette` 系列样式（模糊遮罩、分组、高亮、键盘提示）
- `app.js`：`initCmdPalette()` IIFE 放在 `if (apiOK)` 块内，直接访问 `stat`/`setAsset`/`showPane`/`ledTab`/`toast`
- `contract.json`：登记 7 个新 testid（`vw-cmd-palette`/`vw-cmd-input`/`vw-cmd-results`/`vw-ledger-controls`/`vw-asset-search`/`vw-asset-sort`/`vw-asset-count`）

**验证**：
- 搜索"独角兽"→ 2 资产 + 1 工具，分组正确、«» 高亮正确
- ArrowDown 选中第二项 → Enter 跳转 → `curAsset` 切到"碧蓝航线-独角兽"、面板关闭
- `viewer_types` tsc 0 错、`viewer_ai_contract` 静态 219 无未登记、`viewer_a11y_contract` ARIA/CSS/键盘全对齐

**踩坑记录**：
- 初版 `doSearch` 把资产搜索和工具/锐评 fetch 串在一个 async 函数里，`renderResults` 在末尾统一调用——fetch 慢或抛错时资产结果也不渲染。改成**资产同步先渲染、工具/锐评异步补充**，各自 try/catch 不阻塞。
- `/api/tools` 返回 `{schema, rows, header_total, ...}`，工具数组在 `rows` 键（777 条），不是 `tools`；字段是 `file`/`cap`/`purpose`，不是 `name`/`domain`。初版取错键导致工具搜索 0 结果。
- Playwright `evaluate` 里 `dispatchEvent(new Event('input'))` 触发不了模块内绑定的监听器（疑似事件包装/冒泡问题），但**真实键盘输入正常**——测试时用 `locator.type()` 而非 dispatchEvent。

## 技术细节

### 警告分类逻辑（util.js）

```javascript
const INFO_LEVEL_CODES = new Set([
  'RULE_REV_UNKNOWN',
  'G1GATE_NOT_FROZEN',
  'G2_CHECK_ABSENT',
  'DEFORM_SOURCE_UNRECORDED',
]);
export const flagLevel = (f) => f.level === 'red' ? 'red' : (INFO_LEVEL_CODES.has(f.code) ? 'info' : f.level);
```

### CSS 样式（viewer.css）

```css
.aflags .flag.info { 
  color: var(--dim); 
  border-color: #2a3441; 
  background: rgba(100,116,139,.06); 
  font-size: 9px; 
  opacity: .7; 
}
.aflags .flag.info:hover { opacity: 1; }
```

### 图标区分

- 红色：■（实心方块）
- 黄色：▲（实心三角）
- 灰色：○（空心圆圈）

## 测试状态

- ✅ JavaScript 语法检查通过（util.js、home.js）
- ⚠️ 浏览器可视化验证受阻（服务端缓存/旧进程问题，资产列表未加载）
- 代码逻辑正确，待服务端稳定后可视化确认

## 6. 工具更新收编 + 工具页「复制运行命令」（2026-12-10 第三轮）

**背景**：用户问"各种新工具能否在 GUI 使用，可能需要先拉取工具更新"。实测两仓都落后：主仓 behind 54、工具仓 behind 36。

**拉取与收编**：
- 主仓 `git pull --ff-only`（f43f7fd）；工具仓 `git pull`（merge 8ea57bf，无冲突——上游 36 提交没碰 defect_viewer）
- `table --write` 刷新 docs/016：841→864 行，收编上游新工具（skirt_hit_audit/skirt_hit_log/boundary_step/mesh_health/mesh_si/uv_regen/uv_swap/skirt_ring_bind/foot_cross_repair 等）
- `/api/tools` 验证：860 行，8/8 代表新工具都在

**GUI 可用性结论**：
- **显示/搜索**：可以。工具页 860 行带能力域/文档热度/台账过滤；搜 `skirt_hit` 出 2 行带用途描述
- **调用/执行**：原来不行——工具页只读，11 个 POST 路由全是硬编码动作，没有通用工具执行入口
- **本轮补的轻量层**：工具页每行加「复制运行命令」按钮——有 run.py entry 的生成 `python _rigcheck/run.py <entry>`，否则 `python _rigcheck/<file>`；点击复制 + 按钮变「✓ 已复制」反馈。**界面只复制不执行**（不承任意命令执行的安全风险，长任务/Blender 依赖仍走终端）

**实现**：
- `js/tools.js`：paintTable 加「运行」列 + `.tool-cmd-btn` 复制委托（自包含反馈，不依赖 app.js toast）
- `viewer.css`：`.tool-cmd-btn` 样式（hover 提亮、copied 绿反馈）
- `contract.json`：登记 `vw-tool-cmd`（生成式：每行一个）
- `viewer_contract_check.py`：deferred 加 `vw-tool-cmd`（进工具页才渲染，其他页查不到不算缺失）

**验证**：GUI 搜 skirt_hit → 2 行 + 复制按钮点击变「✓ 已复制」；命令面板搜 mesh_health → 工具组命中；`viewer_types` tsc 0 错；contract/a11y 无新红；pre-commit 钩子不拦（48 个未收编脚本是上游存量债，钩子增量口径只认本次 + 行）。

**踩坑**：
- `querySelectorAll().forEach(b => b.onclick)` 的 b 是 `Element` 类型，tsc 报 TS2339；用 `/** @type {HTMLElement} */` 断言（同文件 103 行既有模式）
- 块箭头函数改造后闭合括号要数清：`forEach(el => { ... b.onclick = async () => { ... }; });` 两层闭合
- 手动 `toollint --fast`（全树/HEAD 口径）报 48 个未收编脚本是上游存量债；pre-commit 钩子（增量口径）不拦——两条口径不同，别把全树读数当钩子行为

## 7. 修过时 a11y 检查 + 命令面板可见入口（2026-12-10 第四轮）

**问题 1（假红）**：a11y 检查最后一条红项「置灰视图面板带理由条」查 `#cViewConclusion` 带「未开放」文本。但 `cViewConclusion`/`cViewCoverage` 两个永久置灰 tab 在 746（`bd666b2`）被**故意整删**——点击被吞、键盘漫游排除、理由条渲染不到，是纯死界面对象，理由移回 docs/196。a11y 检查没跟着更新，查已删除的面板 → 假红。

**修法**：不复活死面板（会回潮 746 清理），改检查口径为守清理：锐评 tablist 不得有 disabled 死 tab、不得重新挂回孤儿隐藏面板。`viewer_a11y_check.py` 该条改为「锐评工作区无死 tab/孤儿面板（746 清理不回潮）」。**a11y 检查首次全通过**（此前 16/17，最后一条是这条假红）。

**问题 2（可发现性）**：命令面板只有 Ctrl/⌘+K 快捷键，界面上没有任何提示——不知道快捷键的用户永远发现不了它。

**修法**：顶栏加可见入口按钮「⌘K」（`#btnCmd` / `vw-cmd-open`），点击等价于 Ctrl+K；title 与面板 placeholder 都写明快捷键。低调样式（`.top-button.kbd`，muted 色）不抢资产库按钮的视觉权重。

**实现**：
- `index.html`：顶栏 spacer 后加 `#btnCmd`
- `viewer.css`：`.top-button.kbd` 样式
- `app.js`：`initCmdPalette` 里 `$('btnCmd').onclick = open`
- `contract.json`：登记 `vw-cmd-open`
- `viewer_a11y_check.py`：死面板检查改为 746 清理守卫

**验证**：顶栏 ⌘K 按钮可见、点击开面板+聚焦输入框；a11y 全通过；contract 221 声明无新增缺失（3 个条件渲染项为存量，fixture 模式豁免）；`viewer_types` tsc 0 错。

**遗留说明**：contract_check 非夹具模式仍报 3 个条件渲染 testid（`vw-defect-warn`/`vw-refimg-tab-new`/`vw-refimg-tab-refs`）——这是检查的既有设计（夹具豁免），非本次引入，不在此轮范围。

### 7b. 同代码警告分组 ×N（2026-12-10 第四轮补充）

**问题**：单资产内重复警告芯片平铺——丛雨有 6 个相同 STALE_FREEZE + 3 个相同 RULE_REV_UNKNOWN，12 芯片挤一行，是「满屏警报」在单资产内的体现。三档分层解决了跨档对比，但没解决同代码重复。

**修法**：`util.js` 新增 `groupFlags()`——同 code 收成一张芯片显 `×N`，编号明细进 tooltip（`1. …\n2. …`）。概览页（home.js）与台账/抽屉（app.js）共用。丛雨警告行 12→5 芯片。

**验证**：概览页 `STALE_FREEZE ×6`/`RULE_REV_UNKNOWN ×3` 分组正确、tooltip 编号明细；a11y 全通过、contract 无新增缺失、`viewer_types` tsc 0 错。

## 8. 美工设计锐评落地 R48（2026-12-11）

**触发**：R48-2026-12-11-viewer-visual-design 轮锐评（浏览器逐页截图 + node 复算 WCAG + grep 统计 CSS），5 条发现全采纳。只动呈现层，不碰数据/契约。

- **F1 token 收敛**：`:root` 加 `--radius-xs/md/pill`（连同原 sm/lg 成 5 档），148 处裸 `border-radius:Npx` 按档归一（原 12 档散值）；`#ffb347` 18 处 → `var(--amber)`。残留：3 处多值简写（`0 5px 5px` 之类半胶囊）与 `50%`/`0` 保留原样——简写不吃单 token。
- **F2 对比度**：`--dim #607086 → #7a8ba3`（面板上 3.13→4.56:1，全档 ≥4.5）；`.nav-stage` 9px `#526178`(2.72:1) → 10px `var(--dim)`；stepper 未命中格 `#4d5c70`(2.46:1)、`.tg-group`、`.ref-empty #8a7442` 同批提亮。node 复算每条替换色对四个底色都过 AA。
- **F3 主按钮统一**：加 `--grad-primary` token，三处配方（`.top-button.primary`/`.home-actions .primary`/死样式 `.primary-button`）归一；顶栏「资产库」`primary` 类去掉降为描边。概览页现只剩「查看形变定位」一个渐变 primary。
- **F4 缩略图后弹**：`js/refimg.js` 卡片 img 去 `loading=lazy`（缩略图 ~10KB×≤9，直载更划算；lazy 在刚显示的 pane 里不触发才是塌因）+ `.ref-figure img` 加 `aspect-ratio:3/4` 占位。实测切素材页 5 图全出、卡片不塌。
- **F5 黄色分级**：`.guide.info` + `.dstep-note` 改中性信息样式（深底 + 左侧 `--accent-2` 竖线），工具页/首页指针件/动作页服装归属三处口径框换 info 变体；缺数据可操作类（anim 空态、uv 三问）保留琥珀。动作页空态补 `.anim-skeleton` 三格骨架 + 出卡说明，治「一屏 90% 留白」。

**验证**：`viewer_types` tsc 0 错；contract `--fixture` 全通过；a11y 全通过；`js/*.test.mjs` 全绿；浏览器逐页截图复核（概览/素材/形变/动作）。台账 R48 五条挂起→采纳写 landed。

**没做的（留口）**：F1 的 ~590 处裸 hex 未全量 token 化——多数是一次性背景/边框散值，收益低于改动风险，本轮只收高频语义色（amber）与圆角刻度；`#ffb347` 在 JS 内联 style（app.js/multipart_join.js）不动——FLAG_COLOR 喂 THREE.Color，字面量是硬要求。

## 回滚方案

如需回滚，删除以下改动：
1. `viewer.css` 中 `.flag.info` 相关样式
2. `js/util.js` 中 `INFO_LEVEL_CODES` 和 `flagLevel` 函数
3. `js/home.js` 和 `app.js` 中对 `flagLevel` 的调用，恢复为 `f.level`
4. `js/tools.js` 中「运行」列与 `.tool-cmd-btn` 委托；`contract.json` 的 `vw-tool-cmd`；`viewer_contract_check.py` deferred 中的 `vw-tool-cmd`
5. 顶栏 `#btnCmd`、`.top-button.kbd` 样式、`app.js` 的 `btnCmd` 绑定、`contract.json` 的 `vw-cmd-open`
6. `viewer_a11y_check.py` 的 746 清理守卫（如需恢复原「置灰理由条」检查须先复活死面板，不建议）
7. R48（2026-12-11 美工轮）：`viewer.css` 还原 `--dim:#607086`、删 `--grad-primary`/`--radius-xs|md|pill` 并把 var 换回字面量、`.dstep-note`/`.guide.info`/`.anim-skeleton*`/`.ref-figure img` 的 `aspect-ratio` 删除；`index.html` btnDrawer 加回 `primary`；`js/refimg.js` img 加回 `loading="lazy"`；`js/tools.js`/`js/home.js`/`js/anim.js` 的 `guide info` 类与 anim 骨架块还原