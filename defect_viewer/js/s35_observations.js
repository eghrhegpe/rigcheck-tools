// S3.5 桥接「AI 观察」只读数据（2026-12-06）。
// 观察不是裁定：只接受挂在 fv_* 检查项下的可见线索；缺项/坏路径一律丢弃，
// 不猜、不补、不把观察混进 verdict。纯函数，方便 node 单测。
const CHECK_RE = /^fv_[a-z0-9_]+$/;
const VIEWS = new Set(['front', 'back', 'side', 'q34', 'full']);
const CONF = new Set(['high', 'medium', 'low', 'unknown']);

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

export function obsViewLabel(view) {
  return OBS_VIEW_LABEL[view] || '未标视角';
}

export function obsConfLabel(conf) {
  return OBS_CONF_LABEL[conf] || OBS_CONF_LABEL.unknown;
}
