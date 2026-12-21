/* 顶栏资产级判决胶囊：六档状态 + 素材态，与首页徽标同口径，常驻可见。 */
import { statusClass, statusLabel } from './util.js';

export function topVerdict(a) {
  if (!a) return { hidden: true, cls: '', label: '', title: '' };
  if (a.material && !a.status) {
    return {
      hidden: false, cls: 'mat', label: '素材',
      title: `${a.material.reason || '已标素材（不走验收）'} · 摘标记：run.py material --asset … --remove`,
    };
  }
  const st = String(a.status || '').toUpperCase();
  if (!st) return { hidden: true, cls: '', label: '', title: '' };
  const gate = a.gate_verdict && a.gate_verdict !== '—' ? ` · 结构闸 ${a.gate_verdict}` : '';
  return {
    hidden: false, cls: statusClass(st), label: statusLabel(st),
    title: `资产状态 ${st}${gate}`,
  };
}

/* 窄屏只缩短显示，不改 select 的实际资产目录、无障碍名称或证据身份。 */
export function compactAssetLabel(dir) {
  const full = String(dir || '').trim();
  const separator = full.indexOf('-');
  const name = (separator > 0 ? full.slice(separator + 1).trim() : full) || full;
  const chars = [...name];
  if (chars.length <= 7) return name || '选择资产';
  return `…${chars.slice(-6).join('')}`;
}
