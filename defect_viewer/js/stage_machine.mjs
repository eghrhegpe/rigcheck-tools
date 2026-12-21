/* stage_machine.mjs — 渐进舞台状态机：合法迁移表 + 有界审计历史。
   状态机只接受表内迁移；非法迁移不改状态，记入 violations 供调用方与验收追责。 */

export const STAGE_STATES = Object.freeze([
  'EMPTY', 'IDENTITY_RESERVED', 'FULL_GEOMETRY_PREPARING', 'PREVIEW_VISIBLE',
  'FULL_GEOMETRY_READY', 'ATOMIC_COMMIT', 'READY', 'ERROR',
]);

export const STAGE_TRANSITIONS = Object.freeze({
  EMPTY: Object.freeze(['IDENTITY_RESERVED']),
  IDENTITY_RESERVED: Object.freeze(['IDENTITY_RESERVED', 'FULL_GEOMETRY_PREPARING', 'ERROR']),
  FULL_GEOMETRY_PREPARING: Object.freeze(['IDENTITY_RESERVED', 'PREVIEW_VISIBLE', 'FULL_GEOMETRY_READY', 'ERROR']),
  PREVIEW_VISIBLE: Object.freeze(['IDENTITY_RESERVED', 'FULL_GEOMETRY_PREPARING', 'FULL_GEOMETRY_READY', 'ERROR']),
  FULL_GEOMETRY_READY: Object.freeze(['IDENTITY_RESERVED', 'ATOMIC_COMMIT', 'ERROR']),
  ATOMIC_COMMIT: Object.freeze(['IDENTITY_RESERVED', 'READY', 'ERROR']),
  READY: Object.freeze(['IDENTITY_RESERVED', 'READY', 'ATOMIC_COMMIT']),
  ERROR: Object.freeze(['IDENTITY_RESERVED']),
});

export function stageTransitionAllowed(from, to) {
  return Array.isArray(STAGE_TRANSITIONS[from]) && STAGE_TRANSITIONS[from].includes(to);
}

const FIELDS = ['state', 'seq', 'asset_id', 'version_id', 'source_hash', 'evidence_id', 'error'];

export function createStageMachine({ now = () => performance.now(), historyLimit = 64,
  violationLimit = 16 } = {}) {
  let cur = {state: 'EMPTY', seq: 0, asset_id: null, version_id: null, source_hash: null,
    evidence_id: null, error: null};
  const history = [];
  const violations = [];

  function move(nextState, patch = {}) {
    const t = Math.round(now() * 10) / 10;
    if (!STAGE_STATES.includes(nextState) || !stageTransitionAllowed(cur.state, nextState)) {
      violations.push({from: cur.state, to: String(nextState),
        seq: patch.seq ?? cur.seq, t});
      if (violations.length > violationLimit) violations.splice(0, violations.length - violationLimit);
      return false;
    }
    const next = {...cur, ...patch, state: nextState};
    cur = {};
    for (const k of FIELDS) cur[k] = next[k] === undefined ? null : next[k];
    history.push({state: cur.state, seq: cur.seq, asset_id: cur.asset_id,
      version_id: cur.version_id, source_hash: cur.source_hash,
      evidence_id: cur.evidence_id, error: cur.error, t});
    if (history.length > historyLimit) history.splice(0, history.length - historyLimit);
    return true;
  }

  function snapshot() {
    return {...cur, history: history.map(x => ({...x})), violations: violations.map(x => ({...x}))};
  }

  return {move, snapshot};
}