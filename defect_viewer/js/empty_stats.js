// 空态三支（无源 / 加载失败 / 非缺陷导出）的单源——2026-12-06（docs/1032）。
//
// 拆前：loadJson() 与 renderStats() 各写一套文案，而 loadJson 之后必然跟 renderStats()
// （app.js 3316→3320、3997→4000），于是 renderStats 的版本总是赢：
//   ① no_source 的第一句只闪一帧（两套措辞并存）；
//   ② load_error 的原因 e 被吞掉——用户只看到「失败了」，看不到 HTTP 503 / JSON 解析错。
// 现在两处都调本模块，文案只有一份，原因保留（截 120 字）。
//
// 准入标准同 util.js：不读模块顶层可变状态、无副作用；import 图只依赖 configs.js / match.js。
// 唯一可变输入 metas 显式入参（与 js/match.js 同一约定：漏传即抛，不静默降级）。
import { matchAssetDefect as matchImpl } from './match.js';
import { glbStemOf, matchNote } from './configs.js';

const REASON_MAX = 120;

/**
 * @param {{D?:object, DATA?:string, curAsset?:object|null, metas?:Array,
 *          esc?:(s:string)=>string, matchAssetDefect?:Function}} o
 * @returns {null | {kind:'no_source'|'load_error'|'not_defect', text?:string, html?:string}}
 *   null = 不是空态（正常读数，caller 走行表）。
 */
export function statsEmpty({
  D = {}, DATA = '', curAsset = null, metas, esc = String, matchAssetDefect,
} = {}) {
  const match = matchAssetDefect || ((a, prefix) => matchImpl(a, prefix, metas));

  if (D.no_source) {
    if (!curAsset) return { kind: 'no_source', text: '未选资产、未选数据源：3D 保持空白。' };
    const hit = match(curAsset, 'defect_');
    if (!hit.meta) {
      return {
        kind: 'no_source',
        text: `⛔ ${matchNote(hit.how)}（指针件 ${glbStemOf(curAsset) || '无 GLB'}）：3D 保持空白。`
          + ` 补跑：python _rigcheck\\run.py deliver --asset ${curAsset.dir} --blend … --glb …`
          + ` --out ${curAsset.dir}\\asset.json --poses`,
      };
    }
    return {
      kind: 'no_source',
      text: `本资产匹配到 ${hit.meta.name}（${matchNote(hit.how)}）——到「数据源」点它载入 3D。`,
    };
  }

  if (D.load_error) {
    // 原因要留：原来这一句在 renderStats 里已被抹成「失败了」，看不出 HTTP 503 还是 JSON 坏。
    const why = String(D.load_error).slice(0, REASON_MAX);
    return {
      kind: 'load_error',
      text: `⚠ 数据加载失败：${DATA}${why ? `（${esc(why)}）` : ''}。请到「数据源」选可用项。`,
    };
  }

  if (!D.positions || !D.positions.length) {
    // 非缺陷导出（体检/轮廓对照等 B 层读数被直接打开）：无网格快照，别给一屏 NaN。
    return {
      kind: 'not_defect',
      html: `<div class="row"><span>数据</span><b style="font-weight:400">${esc((DATA || '').split('/').pop())}</b></div>`
        + '<span class="warn">⚠ 这不是缺陷导出（无网格/姿态快照），3D 视口与 UV 面板无内容。'
        + '缺陷数据 = 数据源页带「姿态·最坏 mm」的项。</span>',
    };
  }

  return null;
}
