/* 空态文案只有一份：没源、加载失败、不是缺陷导出，三种都说清原因。 */
import { matchAssetDefect as matchImpl } from './match.js';
import { glbStemOf, matchNote } from './configs.js';

const REASON_MAX = 120;

export function statsEmpty(args = {}) {
  const {
    D = {}, DATA = '', curAsset = null, metas, esc = String, matchAssetDefect,
  } = args;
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
    const why = String(D.load_error).slice(0, REASON_MAX);
    return {
      kind: 'load_error',
      text: `⚠ 数据加载失败：${DATA}${why ? `（${esc(why)}）` : ''}。请到「数据源」选可用项。`,
    };
  }

  if (!D.positions || !D.positions.length) {
    return {
      kind: 'not_defect',
      html: `<div class="row"><span>数据</span><b style="font-weight:400">${esc((DATA || '').split('/').pop())}</b></div>`
        + '<span class="warn">⚠ 这不是缺陷导出（无网格/姿态快照），3D 视口与 UV 面板无内容。'
        + '缺陷数据 = 数据源页带「姿态·最坏 mm」的项。</span>',
    };
  }

  return null;
}
