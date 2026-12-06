// S3.5 桥接「AI 观察」只读数据（2026-12-06）。
// 观察不是裁定：只接受挂在 fv_* 检查项下的可见线索；缺项/坏路径一律丢弃，
// 不猜、不补、不把观察混进 verdict。纯函数，方便 node 单测。
const CHECK_RE = /^fv_[a-z0-9_]+$/;
const VIEWS = new Set(['front', 'back', 'side', 'q34', 'full']);
const CONF = new Set(['high', 'medium', 'low', 'unknown']);
const CONF_RANK = { high: 0, medium: 1, low: 2, unknown: 3 };

export const OBS_VIEW_LABEL = {
  front: '正面', back: '背面', side: '侧面', q34: '四分之三', full: '全视图',
};
export const OBS_CONF_LABEL = {
  high: '高', medium: '中', low: '低', unknown: '未标',
};

function relPath(raw) {
  const s = String(raw || '').replace(/\\/g, '/').trim();
  if (!s || s.startsWith('/') || /^[a-z]:/i.test(s) || s.split('/').includes('..')) return '';
  return s;
}

export function normalizeS35Observations(raw) {
  if (!Array.isArray(raw)) return [];
  const out = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const check_id = String(item.check_id || '').trim();
    if (!CHECK_RE.test(check_id)) continue;
    const finding = String(item.finding || '').trim().slice(0, 180);
    if (!finding) continue;
    const view = VIEWS.has(item.view) ? item.view : '';
    const confidence = CONF.has(item.confidence) ? item.confidence : 'unknown';
    out.push({
      check_id,
      view,
      region: String(item.region || '').trim().slice(0, 80),
      finding,
      confidence,
      evidence: relPath(item.evidence),
    });
    if (out.length >= 12) break;   // 防止一张表把面板刷爆
  }
  return out;
}

// 同一检查项的多条观察收成一组：主行只露置信度最高的一条，其余折叠。
// 组按首次出现排序；组内按 high→medium→low→unknown 稳定排序，不改变同档先后。
export function groupS35Observations(list) {
  if (!Array.isArray(list)) return [];
  const by = new Map();
  for (const o of list) {
    if (!o || !CHECK_RE.test(String(o.check_id || ''))) continue;
    if (!by.has(o.check_id)) by.set(o.check_id, []);
    by.get(o.check_id).push(o);
  }
  return Array.from(by, ([check_id, items]) => ({
    check_id,
    items: items.slice().sort((a, b) =>
      (CONF_RANK[a.confidence] ?? CONF_RANK.unknown) - (CONF_RANK[b.confidence] ?? CONF_RANK.unknown)),
  }));
}

// 一条检查项的备注：把该组观察合成 prompt 默认值，去重并限长，避免默认值刷屏。
export function obsNoteFor(items, max = 160) {
  if (!Array.isArray(items)) return '';
  const seen = new Set();
  const parts = [];
  for (const o of items) {
    const finding = String(o?.finding || '').trim();
    if (!finding) continue;
    const region = String(o?.region || '').trim();
    const part = region ? `${finding}（${region}）` : finding;
    if (seen.has(part)) continue;
    seen.add(part);
    parts.push(part);
  }
  const text = parts.join('；');
  const cap = Math.max(1, Number(max) || 160);
  return text.length <= cap ? text : `${text.slice(0, cap - 1).trimEnd()}…`;
}

export function obsViewLabel(view) {
  return OBS_VIEW_LABEL[view] || '未标视角';
}

export function obsConfLabel(conf) {
  return OBS_CONF_LABEL[conf] || OBS_CONF_LABEL.unknown;
}
