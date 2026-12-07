// defect_viewer 跨文件全局量的类型声明（2026-12-04，配套 js/ 类型闸门）。
// 只给 `tsc --checkJs` 用，不参与运行、不被打包、不会被 import——浏览器永远看不到本文件。
// 本文件刻意**没有任何顶层 import/export**：这样它才是全局脚本，`interface Window` 才 merge 进
// 全局 Window、`declare module` 才是真空声明（放进模块文件会变成 module augmentation 而失效）。
//
// 为什么要有：js/ 模块里会写 `window.__S35 = payload` 这类跨文件共享量，未声明时 checkJs 报
// 「Property '__S35' does not exist on type 'Window'」，逐处 `/** @type {any} */` 会把类型退化成 any；
// 在这里集中声明一次，读写两侧都拿到类型，将来 app.js 纳入检查时同一份声明继续有效。

// three 走 shorthand ambient 声明：vendor/three.module.js 是打包产物，tsc 从它推断出来的类型
// 既慢又不准（整包 546 条内部报错，还会把 DirectionalLight 的 position 推丢）。这里直接认它
// 为 any 模块——three 的用法正确性归 js-syntax 与人工，不归类型检查。
declare module 'three';
declare module 'three/addons/*';

interface Window {
  /** S3.5 桥接卡快照（uv.js 写，app.js snapshot() 以 s35 字段外露）。 */
  __S35?: Record<string, unknown>;
  /** 查看器调试日志出口（app.js 顶层注册，index.html 的兜底钩子也读）。 */
  __vlog?: (...args: unknown[]) => void;
  /** 结构化快照：脚本读 `window.__viewerState` 判当前页/资产/模式。 */
  __viewerState?: Record<string, unknown>;
  /** 页面实际加载的 three REVISION（app.js 写，doctor 与 /api/status.viewer.three 对拍）。 */
  __viewerThreeRev?: string;
  /** 概览页「新建资产」跳素材页时置位的一次性意图。 */
  __pendingNewForm?: boolean;
  /** 运行时读数 API（contract.json 的 js_api 段逐个锁成员）。 */
  __V?: Record<string, (...args: any[]) => any>;
  /** 形变页 tab 声明 ↔ DOM 对账结果（defect_tabs.js wireDefectTabs 写，走查脚本读）。 */
  __dTabAudit?: string[];
  /** 锐评工作区 tab 对账结果（同 __dTabAudit 口径，app.js 顶层写）。 */
  __cTabAudit?: string[];
}
