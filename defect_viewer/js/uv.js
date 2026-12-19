/* 贴图与 UV 判读页：先看交付件（GLB 三问），再看生成源和面积预算。 */
import { esc, uvReadKind } from './util.js';
import { normalizeG2Observations, groupG2Observations, obsNoteFor,
  obsViewLabel, obsConfLabel } from './g2_observations.js';
import { scopeRows, outfitTag, scopeNote } from './outfit_scope.js';
import { matchUvFaces } from './selection.js';
import { createUv3d } from './uv3d.js';
import { computeUvIslands, hitUvTriangle } from './uv_islands.js';
import { cacheGet, cacheSet, cacheDel, cachedJson, cacheEpoch } from './cache.js';
import { fetchJson } from './fetch_json.js';
import { UV_Q, UV_DISPOSE, UV_CODE_CLASS, uvDispose,
  UV_HOT_COLORS, UV_HOT_LEGEND, UV_ISLAND_GATE, UV_REV,
  UV_BLUR_PX_PER_M, UV_AMPLE_PX_PER_M, UV_OVER_PX_PER_M,
  BAND5, BAND_EDGES, glbStemOf } from './configs.js';

export function renderFaceSelection(host, source, d, triIsland, count, isCurrent, selectUvIsland, proof) {
  if (!host) return;
  host.replaceChildren();
  host.hidden = !source;
  if (!source) return;
  const result = matchUvFaces(source, d, triIsland, count, proof);
  if (!result.ok) {
    host.textContent = 'G1 自相交面无法定位到 UV 岛 · ' + result.reason;
    return;
  }
  host.textContent = (source.sha === d.src_sha ? 'G1 自相交面涉及 ' :
    '跨版本几何对应（仅定位，当前版本需另跑 G1）· ') + result.islands.length + ' 个 UV 岛 · ';
  for (const id of result.islands) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'sum-link';
    button.textContent = '岛 #' + (id + 1);
    button.onclick = () => {
      if (!isCurrent()) {
        selectUvIsland(-1);
        host.hidden = true;
        return;
      }
      selectUvIsland(id);
    };
    host.append(button);
  }
  selectUvIsland(result.islands[0]);
}

export function createUvPane(ctx) {
  const { $, noAsset, hdrAge, vlog, drawUV, bandLabel } = ctx;
  let _uvSel = 0, _uvManual = null;   // _uvManual={dir,stem}：手动选中后不再被自动退档弹回
  let _uvScopeOutfit = null;
  let _areaScoped = [];               // 面积预算「版本 1/2/3」按钮对应的过滤后列表（3D 预览按对象取，不按原始下标）
  let _uvHotSrc = 0, _uvHotIdx = 0, _uvHotDir = null;
  let _uv3d = null, _uv3dCanvas = null, _uv3dCtx = null;
  let _uv2dCanvas = null, _uv2dData = null, _uvIslandTri = null, _uvIslandCount = 0,
      _uvIslandCounts = [], _uvIslandSel = -1, _uv2dRO = null;
  let _uvReadoutIslands = null, _uvReadoutVt = null, _uvMeshTruncated = false;   // 读数真值与 /api/uvmesh 截断标记
  let _uv2dMode = 'uv', _uv2dTex = null, _uv2dTexUrl = '';
  let _uvRenderSeq = 0;
  const UV_REV_EXPECT = UV_REV;

/* 贴图观感登记：UV 与贴图读数对上，供选版参考。 */
  async function renderG2Bridge(dir, uvReports) {
    const publish = payload => { window.__G2 = payload; };
    const empty = msg => {
      publish({ asset: dir || null, registered: false, note: msg, checks: [] });
      return { label: '未登记', html: `<div class="g2-bridge empty" data-testid="vw-g2-bridge">
      <b>阶段概览</b><span class="uv-stage-tag st-g2" data-testid="vw-uv-stage-g2">UV→贴图 准入</span> <span class="g2-st missing">未登记</span> · ${esc(msg)}。
      还没有阶段概览表；现在只能看 S5 本地判据，不能确认 UV→贴图桥走完。</div>`, src: '' };
    };
    if (!dir) return empty('未选资产');
    let cj = null;
    try {
      const q = n => '/api/auxjson?dir=' + encodeURIComponent(dir) + '&name=' + encodeURIComponent(n);
      cj = await cachedJson('g2', dir, q('G2贴图观感.json'));
    } catch (e) { return empty('读取失败：' + (e?.message || e)); }
    if (!cj || !Array.isArray(cj.checks)) return empty(cj?.error || '文件不存在或结构不符');
    const curOutfit = ctx.curOutfit();
    if (cj.outfit && curOutfit && cj.outfit !== curOutfit) {
      publish({ asset: dir, outfit: cj.outfit || null, registered: true,
                outfit_mismatch: true, checks: [] });
      return { label: '服装不符', html: `<div class="g2-bridge empty" data-testid="vw-g2-bridge">
      <b>阶段概览</b><span class="uv-stage-tag st-g2" data-testid="vw-uv-stage-g2">UV→贴图 准入</span> · 本卡登记的是 <b>${esc(cj.outfit)}</b>，当前看 <b>${esc(curOutfit)}</b>。
      切到「${esc(cj.outfit)}」看这套的检查。</div>`, src: '' };
    }
    const list = cj.checks.filter(c => !c.outfit || !curOutfit || c.outfit === curOutfit);
    const obs = normalizeG2Observations(cj.observations);
    const passed = list.filter(c => c.status === 'pass').length;
    const src = cj.authoritative_source || '';
    const preview = String(cj.authoritative_preview || '').trim();
    const firstSeg = preview.replace(/\\/g, '/').split('/')[0];
    const outfitNames = (ctx.curAsset()?.outfits || []).map(o => o?.name || o).filter(Boolean);
    const crossOutfit = !!cj.outfit && !!firstSeg && firstSeg !== cj.outfit
      && outfitNames.includes(firstSeg);
    const previewOk = !!preview && !!dir && !crossOutfit && (!cj.outfit || cj.outfit === curOutfit);
    const previewUrl = previewOk
      ? '/' + [dir, ...preview.replace(/\\/g, '/').split('/').filter(Boolean)]
          .map(encodeURIComponent).join('/')
      : '';
    const srcBase = src.split(/[\\/]/).pop();
    const stem = srcBase.replace(/\.(glb|obj|fbx)$/i, '').toLowerCase();
    const DECISION_SPECS = {
      delight: { label: '贴图前去光照', aria: '贴图前去光照：开 / 关 / 两版都出' },
      texture_res: { label: '贴图分辨率', aria: '贴图分辨率：2K / 4K / 8K' },
    };
    const CHECK_LABELS = {
      utilization: 'UV 空间利用率',
      seam_visible: '可见区接缝位置',
      pbr_set: 'PBR 四件套',
    };
    const isDecision = c => !!DECISION_SPECS[String(c?.id || '')];
    const checkLabel = c => isDecision(c) ? DECISION_SPECS[c.id].label
      : (CHECK_LABELS[c.id] || c.label || c.id);
    publish({ asset: dir, outfit: cj.outfit || null, registered: true,
              updated: cj.updated || null, authoritative_source: src || null,
              authoritative_preview: preview || null,
              observations: obs,
              checks: list.map(c => ({ id: c.id || null, label: checkLabel(c),
                kind: isDecision(c) ? 'decision' : 'check',
                status: c.status || null, verdict: c.verdict || null,
                verdict_label: c.verdict_label || null,
                verdict_at: c.verdict_at || null,
                verdict_by: c.verdict_by || null,
                verdict_note: c.verdict_note || null,
                decision: c.decision || null,
                decision_label: c.decision_label || null,
                decision_at: c.decision_at || null,
                decision_by: c.decision_by || null })) });
    let xcheck = '';
    if (passed === list.length && list.length && uvReports) {
      const hit = stem && uvReports.some(x => (x.file || '').toLowerCase().startsWith(stem));
      if (!hit) xcheck = `<div class="g2-row" data-testid="vw-g2-xcheck" style="color:#c81e6e">
        <span class="g2-st missing">!</span>
        <span class="g2-body"><b>读数缺位</b> · 检查都通过了，但权威源 <code>${esc(stem || '(空)')}</code>
        在读数表里找不到——先在盘点里补跑这件。</span></div>`;
    }
    const MARK = { pass: '✓', partial: '~', missing: '!', na: '—' };
    const VOTE = [['complete', '没问题'], ['suspect', '有嫌疑'], ['uncertain', '不确定']];
    const DECIDE = {
      delight: [
        ['on', '开', '开：去掉参考图烘焙光，拿干净底色'],
        ['off', '关', '关：保留参考图光照/渐变'],
        ['both', '两版', '两版都出：干净底色 + 保留光照'],
      ],
      texture_res: [
        ['2k', '2K', '2K：原型/轻量版'],
        ['4k', '4K', '4K：常规正式角色'],
        ['8k', '8K', '8K：主角特写/精修源'],
      ],
    };
    const decisionRow = c => {
      const spec = DECISION_SPECS[c.id];
      const cur = c.decision || '';
      const btns = (DECIDE[c.id] || []).map(([st, label, tip]) =>
        `<button type="button" class="g2-vbtn${cur === st ? ' on' : ''}" data-testid="vw-g2-decision"
          data-id="${esc(c.id)}" data-state="${st}" aria-pressed="${cur === st ? 'true' : 'false'}"
          title="${esc(tip)}">${label}</button>`).join('');
      const meta = c.decision_at
        ? `<span class="g2-vmeta">${esc(String(c.decision_at).replace('T', ' ').slice(0, 16))}${c.decision_by ? ' · ' + esc(c.decision_by) : ''}</span>`
        : '';
      return `<span class="g2-votes g2-decide" role="group" aria-label="${esc(spec.aria)}">${btns}${meta}</span>`;
    };
    const voteRow = c => {
      if (isDecision(c)) return decisionRow(c);
      if (!/^fv_/.test(String(c.id || ''))) {
        return c.id === 'fourview'
          ? `<span class="g2-vmeta">旧版汇总项——按 skill 五项拆成 fv_* id 后逐项判定（docs/1007）</span>` : '';
      }
      const cur = c.verdict || '';
      const btns = VOTE.map(([st, label]) =>
        `<button type="button" class="g2-vbtn${cur === st ? ' on' : ''}" data-testid="vw-g2-verdict"
          data-id="${esc(c.id)}" data-state="${st}" aria-pressed="${cur === st ? 'true' : 'false'}"
          >${label}</button>`).join('');
      const meta = c.verdict_at
        ? `<span class="g2-vmeta">${esc(String(c.verdict_at).replace('T', ' ').slice(0, 16))}${c.verdict_by ? ' · ' + esc(c.verdict_by) : ''}</span>`
        : '';
      return `<span class="g2-votes" role="group" aria-label="${esc(c.label || c.id)} 目视三态">${btns}${meta}</span>`;
    };
    const controlRow = c => {
      if (c.id === 'utilization') {
        const val = Number.isFinite(+c.utilization) ? ` value="${esc(String(c.utilization))}"` : '';
        return `<span class="g2-input" data-testid="vw-g2-util">
          <input type="number" min="0" max="100" step="0.1"${val}
            placeholder="Utilization %" aria-label="UV 空间利用率百分数" data-g2-util-input>
          <button type="button" data-g2-util-save>记录</button></span>`;
      }
      if (c.id === 'pbr_set') {
        return `<span class="g2-input" data-testid="vw-g2-pbr">
          <button type="button" data-g2-pbr-scan>查散图</button>
          <span class="g2-scan" data-g2-pbr-result></span></span>`;
      }
      return '';
    };
    const obsBlock = (() => {
      const fv = list.filter(c => /^fv_/.test(String(c.id || '')));
      if (!fv.length) return '';
      const head = extra => `<div class="g2-obs-head"><b>AI 观察</b>
        <span class="g2-obs-tag">不参与通过计数</span>${extra}</div>`;
      if (!obs.length) {
        return `<div class="g2-obs" data-testid="vw-g2-obs">
          ${head('<span class="g2-obs-empty">未看这版</span>')}
          <div class="g2-obs-note">只报可见线索；没读图就保持未看。</div></div>`;
      }
      const labelOf = new Map(list.map(c => [String(c.id || ''), c.label || c.id]));
      const evOf = o => o.evidence
        ? '/' + [dir, ...o.evidence.split('/').filter(Boolean)].map(encodeURIComponent).join('/')
        : '';
      const groups = groupG2Observations(obs);
      const items = groups.map(g => {
        const label = labelOf.get(g.check_id) || g.check_id;
        const [first, ...rest] = g.items;
        const note = obsNoteFor(g.items);
        const ev = evOf(first);
        const restHtml = rest.length
          ? `<details class="g2-obs-rest"><summary title="展开这组的其余观察">展开其余 ${rest.length} 条</summary>
            ${rest.map(o => {
              const ev2 = evOf(o);
              return `<div class="g2-obs-rest-line">
                <span class="g2-obs-meta">${esc(obsViewLabel(o.view))}${o.region ? ' · ' + esc(o.region) : ''}</span>
                <span>${esc(o.finding)}</span>
                <span class="g2-obs-conf">置信 ${esc(obsConfLabel(o.confidence))}</span>
                ${ev2 ? `<a href="${esc(ev2)}" target="_blank" rel="noopener">证据</a>` : ''}
              </div>`;
            }).join('')}</details>`
          : '';
        return `<div class="g2-obs-item" data-check="${esc(g.check_id)}" data-note="${esc(note)}">
          <div class="g2-obs-line">
            <div class="g2-obs-main"><b>${esc(label)}</b>
              <span class="g2-obs-meta">${esc(obsViewLabel(first.view))}${first.region ? ' · ' + esc(first.region) : ''}</span>
              <span class="g2-obs-finding">${esc(first.finding)}</span>
              <span class="g2-obs-conf">置信 ${esc(obsConfLabel(first.confidence))}</span></div>
            <div class="g2-obs-acts"><button type="button" data-obs-note
              aria-label="预填 ${g.items.length} 条观察备注：${esc(label)}"
              title="点三态时把这条观察预填进备注；不替你选">预填备注</button>
              ${ev ? `<a href="${esc(ev)}" target="_blank" rel="noopener" data-obs-evidence
                aria-label="打开观察证据：${esc(label)}"
                title="打开这条观察对应的截图或证据文件">看证据</a>` : ''}</div>
          </div>
          ${restHtml}
        </div>`;
      }).join('');
      return `<div class="g2-obs" data-testid="vw-g2-obs">
        ${head(`<span class="g2-obs-total">${obs.length} 条 · ${groups.length} 项</span>`)}
        <div class="g2-obs-list">${items}</div></div>`;
    })();
    const STATE = { pass: '已通过', partial: '部分完成', missing: '待判', na: '不适用' };
    const pbrSlotText = c => c.status === 'pass' ? '槽位齐'
      : c.status === 'partial' ? '2K 齐 / 4K 缺' : 'GLB 缺件';
    const pbrPlanText = c => c.status === 'pass' ? '齐'
      : c.status === 'partial' ? '2K 齐' : 'GLB 缺件';
    const pbrTone = c => c.status === 'pass' ? 'pass'
      : c.status === 'partial' ? 'partial' : 'missing';
    const stateLabel = c => {
      if (isDecision(c)) return c.status === 'pass' ? '已定' : '未定';
      if (c.id === 'pbr_set') return pbrSlotText(c);
      if (c.id === 'utilization') return c.status === 'pass' ? '已记录' : '待读数';
      if (c.id === 'seam_visible') return c.status === 'pass' ? '已检查' : '待检查';
      return STATE[c.status] || '待判';
    };
    const rows = list.map(c => `<div class="g2-row" data-testid="vw-g2-row" data-check="${esc(c.id || '')}" data-kind="${isDecision(c) ? 'decision' : 'check'}">
      <span class="g2-st ${esc(c.status || 'missing')}">${MARK[c.status] || '!'}</span>
      <span class="g2-body"><b>${esc(checkLabel(c))}</b>
        <span class="g2-state ${esc(c.status || 'missing')}">${stateLabel(c)}</span>
        ${voteRow(c)}
        ${controlRow(c)}
        <details class="g2-more"><summary>详情${c.how ? '与补法' : ''}</summary>
          <p>${esc(c.detail || '—')}</p>${c.how ? `<p>补法：${esc(c.how)}</p>` : ''}</details>
      </span></div>`).join('');
    const byId = new Map(list.map(c => [String(c.id || ''), c]));
    const fvRows = list.filter(c => /^fv_/.test(String(c.id || '')));
    const fvPassed = fvRows.filter(c => c.status === 'pass').length;
    // 目视进度只看 fv_*；decision/产物项另计，不能混成一个「已确认」。
    const g2Label = fvRows.length
      ? `目视 ${fvPassed}/${fvRows.length} · 全项 ${passed}/${list.length}`
      : `${passed}/${list.length} 检查项`;
    const decisionText = id => {
      const c = byId.get(id);
      const label = { delight: { on: '开', off: '关', both: '两版' },
        texture_res: { '2k': '2K', '4k': '4K', '8k': '8K' } }[id] || {};
      return c?.decision ? (label[c.decision] || String(c.decision))
        : (c?.decision_label ? String(c.decision_label).split('：').pop() : '未定');
    };
    const planRows = [
      ['去光照', decisionText('delight'), byId.get('delight')?.status === 'pass' ? 'pass' : 'missing'],
      ['分辨率', decisionText('texture_res'), byId.get('texture_res')?.status === 'pass' ? 'pass' : 'missing'],
      ['PBR 槽位', pbrPlanText(byId.get('pbr_set') || {}), pbrTone(byId.get('pbr_set') || {})],
      ['接缝', byId.get('seam_visible')?.status === 'pass' ? '已检查' : '待检查',
        byId.get('seam_visible')?.status === 'pass' ? 'pass' : 'missing'],
      ['四视图观感', `${fvPassed}/${fvRows.length || 0} 已判`,
        fvRows.length && fvPassed === fvRows.length ? 'pass' : (fvPassed ? 'partial' : 'missing')],
    ];
    const planHtml = planRows.map(([label, value, tone]) => `<div class="g2-plan-row">
      <span class="g2-plan-dot ${tone}"></span><span>${esc(label)}</span><b>${esc(value)}</b></div>`).join('');
    const previewBlock = crossOutfit
      ? `<div class="g2-preview bad" data-testid="vw-g2-preview-bad">
        <b>预览图已挡下</b> · 登记路径首段 <code>${esc(firstSeg)}</code> 是另一套衣服，但本卡归属 <b>${esc(cj.outfit)}</b>；请改成当前服装的预览图。</div>`
      : previewUrl
        ? `<div class="g2-preview" data-testid="vw-g2-preview">
          <a href="${esc(previewUrl)}" target="_blank" rel="noopener" title="打开原图">
            <img src="${esc(previewUrl)}" alt="G2 贴图（G2 网页 UV/网页贴图）权威源登记预览图" loading="lazy"></a>
          <span class="g2-preview-note">登记预览 · <b>${esc(cj.outfit || '全资产')}</b></span></div>`
        : `<div class="g2-art-empty">未登记预览图</div>`;
    return {
      label: g2Label,
      html: `<section class="g2-bridge" data-testid="vw-g2-bridge">
      <div class="g2-grid">
        <section class="g2-card g2-main">
          <h4>检查结果 · ${g2Label}
            <span class="uv-stage-tag st-g2" data-testid="vw-uv-stage-g2">UV→贴图 准入</span>
            <span class="g2-note">目视只计 fv_* 三态；全项含决策/产物检查。</span></h4>
          ${obsBlock}
          ${xcheck}
          ${rows}
        </section>
        <aside class="g2-side">
          <section class="g2-card g2-plan">
            <h5>下一步</h5>
            ${planHtml}
            <div class="g2-constraint" data-testid="vw-g2-retrywin">
              <b>局部重试已关闭</b> · 进 UV/贴图后不能再回白模局部重试；缺件记限制或回生成端重做一版。</div>
          </section>
          <section class="g2-card g2-artifacts">
            <h5>已识别产物</h5>
            ${src ? `<div class="g2-art-src"><span>权威源</span><code title="${esc(src)}" aria-label="权威源 ${esc(src)}">${esc(srcBase || src)}</code></div>` : '<div class="g2-art-empty">未登记权威源</div>'}
            ${stem ? `<button type="button" class="g2-goto" data-testid="vw-g2-goto" data-stem="${esc(stem)}">在判读页看这版 →</button>` : ''}
            ${previewBlock}
          </section>
        </aside>
      </div></section>`,
      src: stem, previewUrl
    };
  }

/* UV 面积预算：按连通壳与纹素密度，回答「哪个部位会更清楚」。 */
  function renderAreaBudgets(uv, outfit) {
    _areaScoped = [];
    const sc = scopeRows(uv.area_budgets || [], outfit);
    const abs = sc.rows;
    const hiddenNote = scopeNote(sc.hidden, '面积读数', outfit, 'vw-uv-hidden-area');
    if (!abs.length) return hiddenNote
      ? `<section class="uv-area" data-testid="vw-uv-area-wrap">${hiddenNote}</section>` : '';
    const items = abs.slice(0, 3);   // 本服装最多 3 版横评；更多去 reports 仓翻
    _areaScoped = items;             // 按钮 data-i 是过滤后下标，3D 预览必须按对象取
    const html = items.map((ab, k) => {
      const jpath = ab.jsonpath || ('_rigcheck/reports/uv/' + (ctx.curAsset()?.dir || '') + '/' + (ab.file || '').replace(/\.obj$/i, '') + '.json');
      const png = '/' + jpath.replace(/\.json$/, '.png');
      const t = ab.totals || {};
      const dens = (ab.density_median_4k_px_per_cm != null) ? ab.density_median_4k_px_per_cm : '—';
      const densPm = typeof dens === 'number' ? Math.round(dens * 100).toLocaleString() : '—';
      const shells = (ab.shells || []).slice();
      const top = shells.slice(0, 8);
      const frags = shells.filter(s => (s.flags || []).includes('FACE_FRAGMENT_SHELL'))
        .map(s => `#${s.shell}（${(s.area3_share * 100).toFixed(2)}%）`);
      const flagLabel = f => ({ MANY_ISLANDS_SMALL: '岛多而小', FACE_FRAGMENT_SHELL: '上部碎块' })[f] || f;
      const hasFlags = top.some(s => (s.flags || []).length);
      const hasDensity = top.some(s => s.density_rel_median != null && Math.abs(s.density_rel_median - 1) > 0.02);
      const row = s => `<tr class="uv-area-row" data-shell="${s.shell}" tabindex="0"
          aria-label="连通块 ${s.shell}，点击在 3D 里高亮" title="点击在 3D 里高亮这个连通块"><td>#${s.shell}</td><td>${(s.area3_share * 100).toFixed(2)}%</td>
          <td>${(s.uv_footprint_share * 100).toFixed(2)}%</td>
          ${hasDensity ? `<td>${s.density_rel_median == null ? '—' : Number(s.density_rel_median).toFixed(2) + '×'}</td>` : ''}
          <td>${s.uv_islands}</td>${hasFlags ? `<td>${(s.flags || []).map(flagLabel).join('、') || ''}</td>` : ''}</tr>`;
      return `<div class="uv-area-item" data-i="${k}" ${k ? 'hidden' : ''}>
      <h4>${esc(outfitTag(ab))} <span class="dim">${t.shells ?? '—'} 个连通块 · ${t.uv_islands ?? '—'} 个 UV 岛 · 整件密度中位 ${densPm} px/m（4K）</span></h4>
      <div class="uv-area-legend" data-testid="vw-uv-area-legend" hidden>颜色越暖，3D 面积越大；红色是上部碎块候选。</div>
      <button type="button" class="uv-resbar-i" data-open-area3d="${k}" data-testid="vw-uv-area3d-open"
        title="在 3D 里看这份面积分配的连通块着色，与下表同源">在 3D 里看 →</button>
      <div class="uv-area-note">按占 3D 面积排序；编号对应 3D 连通块，点行可高亮。整件密度按连通块算，和判读页的岛级密度不是同一把尺。</div>
      <img class="uv-area-img" data-testid="vw-uv-area-img" src="${esc(png)}" width="520"
        alt="连通块三视图：每个 0.1mm 焊后连通块一色，蓝小黄大，上部碎块候选标红">
      <table class="pt uv-tbl"><tr><th scope="col">连通块</th><th scope="col">占 3D 面积</th><th scope="col">占 UV</th>${hasDensity ? '<th scope="col">密度倍率</th>' : ''}<th scope="col">UV 岛</th>${hasFlags ? '<th scope="col">提示</th>' : ''}</tr>
      ${top.map(row).join('')}</table>
      ${shells.length > top.length ? `<div class="uv-area-more">仅列前 ${top.length} 个，共 ${shells.length} 个连通块。</div>` : ''}
      <div class="uv-area-frag">${frags.length
        ? `上部碎块：${esc(frags.join(' · '))}。贴图时给这块留足像素。`
        : '没有上部碎块候选。'}</div>
      </div>`;
    }).join('');
    const pick = items.length > 1
      ? `<div class="uv-area-pick" role="group" aria-label="面积预算版切换">
         ${items.map((ab, k) => `<button type="button" class="${k ? 'uv-area-goto' : 'uv-area-goto on'}" data-testid="vw-uv-area-btn" data-i="${k}"
           title="${esc(ab.file || '')}">${esc(outfitTag(ab))} · ${esc(String(ab.file || '').split('/').pop().replace(/\.obj$/i, '').slice(0, 20))}</button>`).join('')}
         <span class="dim">${esc(outfit || '未选')} · ${items.length} 版可选，点击切换</span></div>` : '';
    return `<section class="uv-area" data-testid="vw-uv-area-wrap">
      <h4>UV 面积分配 <span class="dim">${esc(outfit || '未选')} · 哪几块最占 UV</span></h4>
      ${hiddenNote}${pick}${html}</section>`;
  }

/* OBJ 源的读数只作参考，GLB 交付件才算数。 */
  function renderObjSources(uv, outfit) {
    const all = uv.reports || [];
    const sc = scopeRows(all.filter(x => uvReadKind(x) === 'source'), outfit);
    const objs = sc.rows;
    const hiddenNote = scopeNote(sc.hidden, '生成源读数', outfit, 'vw-uv-hidden-obj');
    if (!objs.length) return hiddenNote
      ? `<section class="uv-objsrc" data-testid="vw-uv-objsrc">${hiddenNote}</section>` : '';
    objs.sort((a, b) => String(a.file || '').localeCompare(String(b.file || '')));
    const num = v => v == null ? '—' : Number(v).toLocaleString();
    const rows = objs.map(x => {
      const name = String(x.file || '').split('/').pop().replace(/_uv\.json$/, '');
      return `<tr data-testid="vw-uv-obj-row"><td>${esc(name)}</td><td>${num(x.uv_islands)}</td>
        <td>${num(x.vt)}</td></tr>`;
    }).join('');
    const groups = {};
    objs.forEach(x => {
      const name = String(x.file || '').split('/').pop().replace(/_uv\.json$/, '');
      const key = name.replace(/[-_]v\d+.*$/i, '') || name;
      groups[key] = (groups[key] || 0) + 1;
    });
    const gtxt = Object.entries(groups).map(([k, n]) => `${esc(k)} ×${n}`).join(' · ');
    return `<section class="uv-objsrc" data-testid="vw-uv-objsrc">
      <h4>生成源 UV 读数 · ${esc(outfit || '全资产')} <span class="dim">${objs.length} 份 · 只有 UV 岛与顶点</span></h4>
      ${hiddenNote}
      <div class="uv-objsrc-note">这些是生成阶段的旧读数，只用来看 UV 岛数；判断贴图糊不糊，看上方可选版本。</div>
      <details class="uv-objsrc-more"><summary>展开 ${objs.length} 份生成源读数</summary>
        <div class="uv-objsrc-groups">${gtxt}</div>
        <table class="pt uv-tbl"><tr><th scope="col">生成源文件</th><th scope="col">UV 岛</th><th scope="col">UV 顶点</th></tr>${rows}</table>
      </details>
    </section>`;
  }

/* 先定产物，再判这一版。 */
/* UV 检查先认生成源；文件名是唯一可靠标识。 */
  const uvFileStem = x => String(x?.file || '').split('/').pop()
    .replace(/\.(glb|obj|fbx)$/i, '').toLowerCase();
  const uvStageOf = x => {
    const name = String(x?.file || ''), stem = uvFileStem(x);
    if (/(^|[-_])uv([-_.]|$)/i.test(stem) || /智能uv/i.test(name)) return 'source';
    if (/(^|[-_])[248]k(pbr)?([-_.]|$)/i.test(stem) || /pbr/i.test(stem)) return 'texture';
    if (/\.obj$/i.test(name)) return 'obj';
    return 'other';
  };
  const uvStageLabel = x => ({ source: '生成源', texture: '贴图后', obj: '生成源 OBJ' }[uvStageOf(x)] || '');
  const CODE_LABEL = {
    PASS: '通过', OK: '通过', SAMPLE_OK: '可直接取色', SAMPLE_FORBIDDEN: '不做本地取色',
    NO_UV: '没有 UV', NO_TEX: '没有贴图', BLUR_MAJOR: '大面积会糊', BLUR_MINOR: '少量会糊',
    DRAWCALL_BAD: '材质太碎', DRAWCALL_WARN: '材质偏碎', NON_POT: '尺寸不合规', IMAGE_SIZE_UNKNOWN: '尺寸未验证',
  };
  const codeLabel = code => CODE_LABEL[code] || code || '—';

  function renderThreeqPicker(rows, outfit) {
    if (!rows.length) return '';
    const want = (glbStemOf(ctx.curAsset()) || '').toLowerCase();
    const stemOf = x => (x.file || '').split('/').pop().replace(/\.glb$/i, '').toLowerCase();
    const isPtr = x => !!want && stemOf(x) === want;
    const num = (v, d = 0) => v == null ? '—'
      : Number(v).toLocaleString(undefined, { maximumFractionDigits: d });
    const tex = x => {
      if (!x.tex_desc || x.tex_desc === '无') return '无';
      const res = /4096/.test(x.tex_desc) ? '4K' : /2048/.test(x.tex_desc) ? '2K' : x.tex_desc;
      return `${res} · ${x.textures ?? 1} 张`;
    };
    const stageRank = x => uvStageOf(x) === 'source' ? 0 : (uvStageOf(x) === 'texture' ? 2 : 1);
    const order = rows.map((x, i) => ({ x, i }))
      .sort((a, b) => stageRank(a.x) - stageRank(b.x)
        || (isPtr(b.x) ? 1 : 0) - (isPtr(a.x) ? 1 : 0) || a.i - b.i);
    const bodyRows = order.map(({ x, i }) => {
      const s = x.island_density || {};
      const cc = UV_CODE_CLASS[x.verdict_code] || 'warn';
      const stage = uvStageOf(x);
      return `<tr data-testid="vw-uv-row" data-i="${i}" class="${i === _uvSel ? 'on' : ''}" tabindex="0"
          aria-label="${esc(x.file || '')} 的 UV 读数，${esc(uvStageLabel(x) || '读数件')}，结论 ${esc(codeLabel(x.verdict_code))}，回车选为判读件">
        <td>${esc(x.file || '?')}
          ${stage === 'source' ? '<span class="uv-stage-tag st-src">生成源</span>' : ''}
          ${stage === 'texture' ? '<span class="uv-stage-tag st-tex">贴图后</span>' : ''}
          ${isPtr(x) ? ' <b>默认件</b>' : ''}</td>
        <td>${num(x.uv_islands)}</td><td>${num(s.median, 1)}</td>
        <td>${num(s.blurred_lt500)}（${s.blur_area_pct ?? '—'}%）</td>
        <td>${num(s.worst_major, 1)}</td>
        <td>${tex(x)}</td>
        <td>${x.materials}</td><td>${x.vram_mb == null || x.tex_desc === '无' ? '—' : num(x.vram_mb, 1) + ' MB'}</td>
        <td class="code ${cc}" title="判据码 ${esc(x.verdict_code || '—')}">${esc(codeLabel(x.verdict_code))}</td>
        <td>${i === _uvSel ? '<b>当前判读</b>' : '<button type="button" data-pick="' + i + '">判读这版</button>'}</td></tr>`;
    }).join('');
    return `<section class="uv-threeq-pick" data-testid="vw-uv-threeq-pick">
      <h4>生成源先选，贴图后对照 <span class="dim">${esc(outfit || '全服装')} · ${rows.length} 版</span></h4>
      <div class="uv-objsrc-note">UV 检查默认生成源；2K/4K 是贴图后件，只用来对照密度和成本。</div>
      <table class="pt uv-tbl" data-testid="vw-uv-table"><tr>
        <th scope="col">版本</th><th scope="col">UV 岛</th><th scope="col">岛级密度中位 (px/m)</th><th scope="col">低密度岛</th><th scope="col">大岛最糊 (px/m)</th>
        <th scope="col">贴图</th><th scope="col">材质数</th><th scope="col">显存</th><th scope="col">结论</th><th scope="col"></th></tr>
        ${bodyRows}</table>
    </section>`;
  }

/* 缺图退到占位图，页面上不留破图。 */
  function bindUvExtras(body) {
    body.querySelectorAll('[data-testid="vw-uv-map"]').forEach(map => {
      map.onerror = () => {
        map.hidden = true;
        const h = body.querySelector('.uv-map-missing');
        if (h) h.hidden = false;
      };
    });
    body.querySelectorAll('[data-testid="vw-uv-area-img"]').forEach(img => {
      const legend = img.parentElement.querySelector('.uv-area-legend');
      const show = () => { img.hidden = false; if (legend) legend.hidden = false; };
      const hide = () => { img.hidden = true; if (legend) legend.hidden = true; };
      img.onload = show; img.onerror = hide;
      if (img.complete) (img.naturalWidth ? show() : hide());
    });
    body.querySelectorAll('[data-testid="vw-uv-area-btn"]').forEach(b => {
      b.onclick = () => {
        const i = +b.dataset.i;
        body.querySelectorAll('.uv-area-item').forEach(it => {
          it.hidden = (+it.dataset.i !== i);
        });
        body.querySelectorAll('[data-testid="vw-uv-area-btn"]').forEach(x => {
          x.classList.toggle('on', +x.dataset.i === i);
        });
        if (!ctx.$('uvArea3dHost')?.hidden && _areaScoped[i]) ctx.openArea3DPreview?.(_areaScoped[i]);
      };
    });
    body.querySelectorAll('[data-open-area3d]').forEach(b => {
      b.onclick = () => { const ab = _areaScoped[+b.dataset.openArea3d]; if (ab) ctx.openArea3DPreview?.(ab); };
    });
    body.querySelectorAll('.uv-area-item').forEach(item => {
      const ab = _areaScoped[+item.dataset.i];
      item.querySelectorAll('tr[data-shell]').forEach(tr => {
        const open = () => { if (ab) ctx.openArea3DPreview?.(ab, +tr.dataset.shell); };
        tr.onclick = open;
        tr.onkeydown = e => {
          if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); }
        };
      });
    });
  }

/* 顶部导航条：三问、桥接、定位、贴图各就各位。 */
  function resourceBar(g2, uv, outfit) {
    const nArea = scopeRows(uv.area_budgets || [], outfit).rows.length;
    const nVer = scopeRows((uv.reports || []).filter(x => uvReadKind(x) === 'threeq'), outfit).rows.length;
    const g2Txt = g2?.label || '未登记';
    // 兼容两种 label：有 fv_* 时「目视 a/b · 全项 c/d」，否则「c/d 检查项」。
    const m = /^目视 (\d+)\/(\d+) · 全项 (\d+)\/(\d+)$/.exec(g2Txt);
    const m2 = /^(\d+)\/(\d+) 检查项$/.exec(g2Txt);
    const cls = m ? (m[1] === m[2] ? 'ok' : 'warn')
      : m2 ? (m2[1] === m2[2] ? 'ok' : 'warn') : 'off';
    const g2Disp = m ? `目视 ${m[1]}/${m[2]} · 全项 ${m[3]}/${m[4]}`
      : m2 ? `${m2[1]}/${m2[2]} 项` : g2Txt;
    return `<div class="uv-resbar" data-testid="vw-uv-resource-bar">
      <span class="uv-resbar-t">当前服装（${esc(outfit || '未选')}）UV 资源</span>
      <button type="button" class="uv-resbar-i ${cls}" data-gototab="bridge" data-testid="vw-uv-resbar-g2"
        title="切到阶段概览看准入条件">阶段概览 <b>${esc(g2Disp)}</b> →</button>
      <button type="button" class="uv-resbar-i ${nVer ? 'ok' : (nArea ? 'ok' : 'off')}" data-gototab="area"
        data-testid="vw-uv-resbar-area" title="切到选版 tab 看可选版本、面积分配与生成源读数">选版 <b>${nVer ? nVer + ' 版可选' : (nArea ? nArea + ' 份面积读数' : '无读数')}</b> →</button>
    </div>`;
  }

/* 导航条只切 tab，不改读数选中。 */
  function bindResourceBar(host) {
    host.querySelectorAll('[data-gototab]').forEach(b => {
      b.onclick = () => ctx.setUvTab?.(b.dataset.gototab);
    });
    host.querySelectorAll('[data-open-uv3d]').forEach(b => {
      b.onclick = () => ctx.openUVDensityPreview?.();
    });
  }

/* 2D 岛与 3D 面双向选中。 */
  function uv2dBox(w, h) {
    const pad = Math.max(10, Math.min(w, h) * 0.04);
    const size = Math.max(1, Math.min(w, h) - pad * 2);
    return { ox: (w - size) / 2, oy: (h - size) / 2, size };
  }

  function syncUv2dModes(host = document) {
    const hasTex = !!_uv2dData?.pbr?.slots?.basecolor;
    host.querySelectorAll('[data-uv2d-mode]').forEach(el => {
      const b = /** @type {HTMLButtonElement} */ (el);   // 选择器命中的是按钮，不是任意 Element
      const mode = b.dataset.uv2dMode;
      const can = mode === 'uv' || hasTex;
      b.setAttribute('aria-pressed', mode === _uv2dMode ? 'true' : 'false');
      b.disabled = !can;
      b.title = can ? (mode === 'uv' ? '只看 UV 线框'
        : mode === 'tex' ? '只看 2K PBR 贴图' : '贴图 + UV 线框叠看')
        : '这版没有同源 PBR 贴图';
    });
  }

  function setUv2dMode(mode) {
    if (!['uv', 'tex', 'mix'].includes(mode)) return;
    if (mode !== 'uv' && !_uv2dData?.pbr?.slots?.basecolor) return;
    _uv2dMode = mode;
    syncUv2dModes(document);
    drawUv2D();
  }

  function drawUv2D() {
    const c = _uv2dCanvas, d = _uv2dData;
    if (!c || !d) return;
    const w = c.clientWidth, h = c.clientHeight;
    if (!w || !h) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
      c.width = Math.round(w * dpr); c.height = Math.round(h * dpr);
    }
    const g = c.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    g.fillStyle = '#0d141d'; g.fillRect(0, 0, w, h);
    const { ox, oy, size } = uv2dBox(w, h);
    const X = u => ox + u * size, Y = v => oy + (1 - v) * size;
    const idx = d.indices, uv = d.uvs, tri = _uvIslandTri;
    if (!idx || !uv || !tri) return;
    const n = tri.length;
    const hasTex = !!_uv2dTex;
    const showTex = hasTex && (_uv2dMode === 'tex' || _uv2dMode === 'mix');
    if (showTex) {
      g.save();
      g.globalAlpha = _uv2dMode === 'tex' ? 1 : 0.62;
      g.translate(ox, oy + size);
      g.scale(1, -1);
      g.drawImage(_uv2dTex, 0, 0, size, size);
      g.restore();
    }
    if (!hasTex || _uv2dMode !== 'tex') {
      g.beginPath();
      for (let t = 0; t < n; t++) {
        const a = idx[t * 3], b = idx[t * 3 + 1], c0 = idx[t * 3 + 2];
        g.moveTo(X(uv[a * 2]), Y(uv[a * 2 + 1]));
        g.lineTo(X(uv[b * 2]), Y(uv[b * 2 + 1]));
        g.lineTo(X(uv[c0 * 2]), Y(uv[c0 * 2 + 1]));
        g.closePath();
      }
      g.strokeStyle = _uv2dMode === 'mix' ? 'rgba(190, 215, 238, .62)' : 'rgba(166, 190, 214, .42)';
      g.lineWidth = _uv2dMode === 'mix' ? 1.0 : 0.9;
      g.stroke();
    }
    if (_uvIslandSel >= 0) {
      g.beginPath();
      for (let t = 0; t < n; t++) {
        if (tri[t] !== _uvIslandSel) continue;
        const a = idx[t * 3], b = idx[t * 3 + 1], c0 = idx[t * 3 + 2];
        g.moveTo(X(uv[a * 2]), Y(uv[a * 2 + 1]));
        g.lineTo(X(uv[b * 2]), Y(uv[b * 2 + 1]));
        g.lineTo(X(uv[c0 * 2]), Y(uv[c0 * 2 + 1]));
        g.closePath();
      }
      g.fillStyle = 'rgba(255, 209, 102, .38)';
      g.fill();
      g.strokeStyle = '#ffd166';
      g.lineWidth = 1.2;
      g.stroke();
    }
    c.dataset.islands = String(_uvIslandCount);
    c.dataset.island = String(_uvIslandSel);
    c.dataset.mode = _uv2dMode;
    c.dataset.tex = _uv2dTex ? '1' : '0';
    const note = $('uv2dPairNote');
    if (note) {
      note.classList.remove('bad');
      const truncated = _uvMeshTruncated;
      const same = !truncated && _uvReadoutIslands != null && _uvIslandCount === _uvReadoutIslands;
      const label = truncated ? `2D 可见子集 ${_uvIslandCount}（截断）`
        : same ? `UV 岛 ${_uvIslandCount}`
        : `2D 连通块 ${_uvIslandCount}`;
      const truth = _uvReadoutIslands != null && (truncated || _uvReadoutIslands !== _uvIslandCount)
        ? (truncated ? ` · 整件读数 ${_uvReadoutIslands} 岛` : ` · 读数岛 ${_uvReadoutIslands}`)
        : '';
      note.title = 'UV 岛口径（）：UV 顶点 =（世界位置, UV）量化后相同；三角形经共享 UV 顶点连通。'
        + ' 整件数只认 glb_uv_peek 的 uv_islands；2D 在截断/节点变换时只作可见子集近似。';
      note.textContent = _uvIslandSel >= 0
        ? `已选岛 #${_uvIslandSel + 1} / ${_uvIslandCount}${truncated ? '（2D 可见子集）' : ''} · ${_uvIslandCounts[_uvIslandSel] || 0} 面${truth}`
        : `${label} · 点岛，右侧角色同步高亮${truth}`;
    }
    c.style.cursor = 'crosshair';
  }

  function selectUvIsland(id) {
    _uvIslandSel = Number.isInteger(id) ? id : -1;
    drawUv2D();
    _uv3d?.setSelectedIsland(_uvIslandSel);
  }

  async function showFaceSelection(d) {
    const host = $('uvFaceSelection'), source = ctx.faceSelection?.(), seq = _uvRenderSeq;
    const current = () => seq === _uvRenderSeq && ctx.faceSelection?.() === source &&
      _uv2dData === d && host === $('uvFaceSelection');
    let proof;
    if (host && source?.obj && source.dir === ctx.curAsset()?.dir && _uvIslandTri &&
        d.src_sha && source.sha !== d.src_sha && d.truncated === false && d.stem &&
        source.indices?.length === d.indices?.length) {
      host.hidden = false;
      host.textContent = '正在核对跨版本三角面…';
      const query = new URLSearchParams({dir:source.dir, obj:source.obj, uv_stem:d.stem});
      try {
        proof = await fetchJson('/api/g1-evidence?' + query, {cache:'no-store'});
      } catch {
        if (current()) host.textContent = '跨版本核对请求失败，未定位';
        return;
      }
      if (!current()) return;
    }
    renderFaceSelection(host, source, d, _uvIslandTri, _uvIslandCount,
      current, selectUvIsland, proof);
  }

  function buildUv2D(d) {
    const c = $('uv2dPairCanvas');
    if (!c) return;
    _uv2dCanvas = c; _uv2dData = d; _uvIslandSel = -1;
    _uvMeshTruncated = !!d.truncated;
    const texUrl = d.pbr?.slots?.basecolor || '';
    if (texUrl !== _uv2dTexUrl) {
      _uv2dTexUrl = texUrl; _uv2dTex = null;
      if (texUrl) {
        const im = new Image();
        im.decoding = 'async';
        im.onload = () => {
          if (_uv2dTexUrl !== texUrl) return;
          _uv2dTex = im;
          drawUv2D();
        };
        im.onerror = () => { if (_uv2dTexUrl === texUrl) { _uv2dTex = null; drawUv2D(); } };
        im.src = texUrl;
      }
    }
    if (!texUrl && (_uv2dMode === 'tex' || _uv2dMode === 'mix')) _uv2dMode = 'uv';
    const src = $('uv3dSrc');
    if (src) {
      const pbr = d.pbr;
      src.textContent = pbr?.slots?.basecolor
        ? `3D ${pbr.res || ''} ${pbr.complete ? 'PBR' : 'BaseColor'}`.replace(/\s+/g, ' ').trim()
        : '3D 白模';
      src.classList.toggle('has-pbr', !!pbr?.slots?.basecolor);
      src.title = pbr?.folder ? `贴图来自 ${pbr.stem}（${pbr.folder}）` : '该件没有同版本 PBR 散图';
    }
    const r = computeUvIslands(d);
    _uvIslandTri = r.tri; _uvIslandCount = r.count; _uvIslandCounts = r.counts;
    if (!_uvIslandTri) showFaceSelection(d);
    const truncNote = $('uvTruncNote');
    if (truncNote) {
      truncNote.hidden = !_uvMeshTruncated;
      truncNote.textContent = _uvMeshTruncated
        ? `几何截断：只载入 ${Number(d.vertices || 0).toLocaleString()}${_uvReadoutVt ? ` / ${Number(_uvReadoutVt).toLocaleString()}` : ''} UV 顶点`
          + `${_uvReadoutVt ? `（${Math.round((d.vertices || 0) / _uvReadoutVt * 100)}%）` : ''}；2D 可见子集 ${_uvIslandCount} 个连通块，`
          + `${_uvReadoutIslands != null ? `整件 ${_uvReadoutIslands} 岛以 glb_uv_peek 读数为准。` : '整件岛数以读数页为准。'}`
        : '';
    }
    if (!_uvIslandTri) {
      const note = $('uv2dPairNote');
      if (note) { note.classList.add('bad'); note.textContent = d.error || '没有可读 UV'; }
      if (truncNote) truncNote.hidden = true;
      return;
    }
    _uv3d?.setIslandMap(_uvIslandTri, _uvIslandCount);
    showFaceSelection(d);
    syncUv2dModes(document);
    drawUv2D();
    if (_uv2dRO) _uv2dRO.disconnect();
    _uv2dRO = new ResizeObserver(() => drawUv2D());
    _uv2dRO.observe(c.parentElement);
    c.onpointerup = e => {
      const r = c.getBoundingClientRect();
      const { ox, oy, size } = uv2dBox(r.width, r.height);
      const u = (e.clientX - r.left - ox) / size;
      const v = 1 - (e.clientY - r.top - oy) / size;
      const t = hitUvTriangle(d, u, v);
      if (t >= 0 && _uvIslandTri) selectUvIsland(_uvIslandTri[t]);
    };
  }

  async function renderUVPane() {
    const seq = ++_uvRenderSeq;
    const curAsset = ctx.curAsset();
    const dir = curAsset?.dir;
    $('uvAsset').textContent = dir ? '读数拉取中…' : '未选资产';
    const body = $('uvBody');
    if (!dir) return noAsset(body, 'uvAsset');
    const outfit = ctx.curOutfit() || '';
    if (_uvScopeOutfit !== outfit) { _uvSel = 0; _uvManual = null; _uvScopeOutfit = outfit; }
    if (!cacheGet('uv', dir)) {
      const epoch = cacheEpoch();
      cacheSet('uv', dir, fetchJson('/api/uv?dir=' + encodeURIComponent(dir), { timeout: 15000 })
        .catch(e => {
          if (epoch === cacheEpoch()) cacheDel('uv', dir);
          vlog('uv ' + dir, false, e);
          return { error: '接口不可达：' + (e?.message || e) };
        })
        .then(v => {
          if (epoch !== cacheEpoch()) return v;
          if (v && !v.error) cacheSet('uv', dir, v); else cacheDel('uv', dir);
          return v;
        }));
    }
    const uv = await cacheGet('uv', dir);
    if (seq !== _uvRenderSeq || dir !== ctx.curAsset()?.dir) return;
    hdrAge('uvAsset', dir, 'uv', dir);
    const bridge = $('uvBridgeBody'), area = $('uvAreaBody');
    bridge.innerHTML = ''; area.innerHTML = '';
    if (uv.error) { body.innerHTML = `<div class="irep">⚠ ${uv.error}</div>`; renderUVHot([], dir); _uv3d?.clear(); _uv3dCtx = null; return; }
    const rs0 = uv.reports || [];
    const threeqAll = rs0.filter(x => uvReadKind(x) === 'threeq');
    const scoped = scopeRows(threeqAll, outfit);
    const rs = scoped.rows;
    const skipped = rs0.length - threeqAll.length;
    const scopeBits = [
      skipped ? `${skipped} 份旧版源读数（不含贴图/密度）在「选版」` : '',
      scoped.hidden ? `${scoped.hidden} 份其他服装读数未显示` : '',
    ].filter(Boolean);
    const skipNote = scopeBits.length
      ? `<details class="uv-scope" data-testid="vw-uv-hidden-threeq"><summary>读数范围 · ${esc(outfit || '未选')}</summary>
         <p>${scopeBits.map(esc).join('；')}。</p></details>`
      : '';
    const g2 = await renderG2Bridge(dir, rs);
    if (seq !== _uvRenderSeq || dir !== ctx.curAsset()?.dir) return;
    bridge.innerHTML = g2.html;
    if (!rs.length) {
      area.innerHTML = renderAreaBudgets(uv, outfit) + renderObjSources(uv, outfit);
      bindUvExtras(area);   // 面积预算缺图 onerror / 版切换（PNG 不进库）
      body.innerHTML = `${resourceBar(g2, uv, outfit)}${skipNote}<div class="guide">当前服装「${esc(outfit || '未选')}」尚无三问读数（有贴图/密度字段的 GLB 读数）。登记：<br>
      <code>python _rigcheck\\variant_scan.py --asset "${dir}"</code>（认 files.glb 指针跑 glb_uv_peek --json）<br>
      白模/零 UV 件属正常形态——G2 贴图：单网格走网页 Smart UV（G2 网页 UV），拆分件走拆分补全→网页贴图（G2 拆分→补全→网页贴图；602/730）；本页等带贴图 GLB 交付件。</div>`;
      renderUVHot([], dir);
      _uv3d?.clear(); _uv3dCtx = null;   // 同源 3D 也收起来，别留上一件的几何
      bindResourceBar(body);
      return;
    }
    const want = (glbStemOf(curAsset) || '').toLowerCase();
    const stemOf = x => (x.file || '').split('/').pop().replace(/\.glb$/i, '').toLowerCase();
    const isPtr = x => !!want && stemOf(x) === want;
    const uvRank = x => {
      const stage = uvStageOf(x);
      if (stage === 'source') return isPtr(x) ? 0 : 1;
      if (isPtr(x)) return 2;
      return stage === 'texture' ? 4 : 3;
    };
    if (_uvManual && _uvManual.dir !== dir) _uvManual = null;
    if (_uvManual) {
      const mi = rs.findIndex(x => stemOf(x) === _uvManual.stem);
      if (mi >= 0) _uvSel = mi;
    } else {
      let best = -1;
      rs.forEach((x, i) => { if (best < 0 || uvRank(x) < uvRank(rs[best])) best = i; });
      if (best >= 0) _uvSel = best;
      else _uvSel = 0;
    }
    const r = rs[_uvSel];
    _uvReadoutIslands = r.uv_islands ?? null;
    _uvReadoutVt = r.vt ?? null;
    area.innerHTML = renderThreeqPicker(rs, outfit) + renderAreaBudgets(uv, outfit) + renderObjSources(uv, outfit);
    bindUvExtras(area);
    const ptrRow = rs.find(isPtr);
    const switched = want && !isPtr(r) && !!ptrRow && uvStageOf(ptrRow) !== 'source';   // 指针是贴图后/其他件时 disclosure
    const revBad = !!UV_REV_EXPECT && (r.rev || '') !== UV_REV_EXPECT;
    const isl = r.island_density || {};
    const fmt = (v, d = 0) => v == null ? '—'
      : Number(v).toLocaleString(undefined, { maximumFractionDigits: d });
    const resOf = x => {
      const t = String(x?.tex_desc || '').replace(/x/gi, '×');
      return /4096/.test(t) ? '4K' : /2048/.test(t) ? '2K' : (t || '对照');
    };
    const pbrTwin = rs.find(x => x !== r && (x.textures || 0) >= 3
      && (!x.outfit || !r.outfit || x.outfit === r.outfit));
    const densityR = (isl.median == null && pbrTwin?.island_density?.median != null) ? pbrTwin : r;
    const disl = densityR.island_density || {}, dtd = densityR.texel_density_px_per_m || {};
    // PASS 只覆盖 UV 布局/方法时，别把「密度未测」也染成绿色通过。
    const noDensityPass = !r.textures && !pbrTwin && r.verdict_code === 'PASS' && disl.median == null;
    const pbrRes = resOf(pbrTwin);
    const costR = (r.total_texels == null && pbrTwin?.total_texels != null) ? pbrTwin : r;
    const costRes = resOf(costR);
    const texDesc = String(r.tex_desc || '').replace(/x/gi, '×');
    const texRes = resOf(r);
    const plain = {
      method: c0 => c0.code === 'SAMPLE_FORBIDDEN'
        ? `岛数 ${fmt(r.uv_islands)}，超过 200 的采样上限；这套 UV 不做网页本地取色，贴图由生成端提供。`
        : c0.code === 'NO_UV' ? '这件没有 UV，暂时不能进入贴图。'
        : '这套 UV 可以直接进入取色和贴图。',
      quality: () => isl.median == null
        ? (pbrTwin
          ? `生成源 GLB 本身无贴图；同源 ${pbrRes} PBR 已生成，3D 显示这版贴图，密度读数取 ${pbrRes} PBR（岛级中位 ${fmt(disl.median, 1)} px/m）。`
          : '生成源本身不带贴图，密度不可算；先看 2D UV 布局和岛结构，2K/4K 只作密度对照。')
        : (isl.blurred_lt500 || 0) === 0
          ? `没有低于 500 px/m 的岛；最糊的大岛 ${fmt(isl.worst_major, 1)} px/m，贴到身上不会明显糊。`
          : `有 ${fmt(isl.blurred_lt500)} 个低密度岛，约占表面 ${isl.blur_area_pct ?? '—'}%；最糊的大岛 ${fmt(isl.worst_major, 1)} px/m。`,
      cost: () => r.total_texels == null || !r.textures
        ? (pbrTwin
          ? `生成源 GLB 无贴图；同源 ${pbrRes} PBR 有 ${pbrTwin.textures} 张，成本见该版读数。`
          : '生成源无贴图，成本看 2K/4K 对照件。')
        : `${texRes} 贴图 ${r.textures ?? 1} 张，显存约 ${fmt(r.vram_mb, 1)} MB。`,
    };
    const tile = (label, value, unit, tone) => `<div class="uv-metric${tone ? ' ' + tone : ''}">
      <span>${esc(label)}</span><b>${value ?? '—'}${unit ? `<small>${esc(unit)}</small>` : ''}</b></div>`;
    const blur = disl.blur_px_per_m || UV_BLUR_PX_PER_M;
    const ample = disl.ample_px_per_m || UV_AMPLE_PX_PER_M;
    const over = disl.over_px_per_m || UV_OVER_PX_PER_M;
    const bandColor = v => v == null ? '#8aa0b8' : v < blur ? '#e24b4a'
      : v < ample ? '#ba7517' : v < over ? '#378add' : '#7bd88f';
    const bandTone = v => v == null ? '' : v < blur ? 'bad' : v < ample ? 'warn' : 'ok';
    const densityGauge = (() => {
      const med = disl.median, worst = disl.worst_major;
      const lo = Math.max(1, blur / 2);
      const hi = Math.max(over * 1.2, med || 0, worst || 0, lo * 2);
      const pos = v => v == null || v <= 0 ? 0
        : Math.max(0, Math.min(100, (Math.log10(Math.max(v, lo)) - Math.log10(lo)) / (Math.log10(hi) - Math.log10(lo)) * 100));
      const seg = (a, b, color, label) => `<i style="left:${pos(a)}%;width:${Math.max(0, pos(b) - pos(a))}%;background:${color}" title="${esc(label)}"></i>`;
      return `<div class="uv-gauge" data-testid="vw-uv-density-gauge" role="img"
          aria-label="UV 密度尺：中位 ${fmt(med, 1)} px/m，大岛最糊 ${fmt(worst, 1)} px/m">
        <div class="uv-gauge-track">
          ${seg(lo, blur, '#e24b4a', '会糊')}${seg(blur, ample, '#ba7517', '临界')}
          ${seg(ample, over, '#378add', '富余')}${seg(over, hi, '#7bd88f', '过密')}
          <span class="uv-gauge-dot med" style="left:${pos(med)}%;background:${bandColor(med)}" title="岛级中位 ${fmt(med, 1)} px/m"></span>
          <span class="uv-gauge-dot worst" style="left:${pos(worst)}%;background:${bandColor(worst)}" title="大岛最糊 ${fmt(worst, 1)} px/m"></span>
        </div>
        <div class="uv-gauge-meta">
          <span class="med" style="color:${bandColor(med)}">岛级中位 <b style="color:${bandColor(med)}">${fmt(med, 1)}</b> px/m</span>
          <span class="worst" style="color:${bandColor(worst)}">大岛 <b style="color:${bandColor(worst)}">${fmt(worst, 1)}</b> px/m</span>
          <span>会糊 &lt;${blur} · 临界 ${blur}–${ample} · 富余 ${ample}–${over} · 过密 ≥${over}</span>
        </div>
        <div class="uv-gauge-note">过密只说明像素有富余，不代表糊；成本看 ③。</div>
      </div>`;
    })();

    const blocks = UV_Q.map(q => {
      const c = r[q.code] || {};
      const muted = q.key === 'method' && c.code === 'SAMPLE_FORBIDDEN';
      const pbrNoTex = q.key === 'quality' && c.code === 'NO_TEX' && !!pbrTwin;
      const cls = muted || pbrNoTex ? 'info' : (UV_CODE_CLASS[c.code] || 'warn');
      const metricHtml = {
        method: [
          tile('UV 顶点', fmt(r.vt), ''),
          tile('UV 岛 / 采样上限 ' + UV_ISLAND_GATE, fmt(r.uv_islands), '',
            r.uv_islands > UV_ISLAND_GATE ? 'warn' : 'ok'),
          tile('材质数', r.materials ?? '—', '个'),
        ],
        quality: [
          tile('岛级密度中位', fmt(disl.median, 1), 'px/m', bandTone(disl.median)),
          tile('大岛最糊', fmt(disl.worst_major, 1), 'px/m', bandTone(disl.worst_major)),
          tile('低密度岛', fmt(disl.blurred_lt500), `个 / ${disl.blur_area_pct ?? '—'}%`,
            (disl.blurred_lt500 || 0) === 0 ? 'ok' : 'warn'),
          tile('最密/最疏差', fmt(dtd.spread_x, 1), '倍'),
        ],
        cost: [
          tile('贴图', costRes, `${costR.textures ?? 1} 张`),
          tile('贴图像素', costR.total_texels == null ? '—' : (costR.total_texels / 1e4).toLocaleString(undefined, { maximumFractionDigits: 0 }), '万'),
          tile('显存', fmt(costR.vram_mb, 1), 'MB'),
          tile('贴图尺寸', costR.pot_ok == null ? (costR.unknown_size_textures ? '未验证' : '—') : (costR.pot_ok ? '合规' : '不合规'), '',
            costR.pot_ok === false ? 'warn' : ''),
          tile('零面积三角', fmt(costR.degenerate_tri), '个'),
        ],
      }[q.key].join('');
      const showMetrics = !(q.key === 'quality' && disl.median == null)
        && !(q.key === 'cost' && (costR.total_texels == null || !costR.textures));
      const uvmapCmd = '<code class="uv-map-cmd">python _rigcheck/glb_uv_peek.py &lt;件&gt;.glb --uvmap &lt;件&gt;_uvmap.png</code>';
      const pic = q.key !== 'quality' ? '' : (r.uvmap
        ? `<img class="uv-map" data-testid="vw-uv-map" src="/${r.uvmap}" width="420" height="420"
           alt="UV 岛分色图：逐岛按密度档平涂（红=低于会糊线，橙=临界，蓝=富余，绿=过密）">
         <div class="uv-map-note uv-map-missing" hidden>岛分色图不在盘，密度数字仍可读。重出：${uvmapCmd}</div>
         <div class="uv-map-note">${r.uvmap_note ? '⚠ ' + esc(r.uvmap_note) + '。' : ''}
           这张图按<b>岛级密度</b>上色，不是贴图内容；颜色越暖，贴上去越容易糊。</div>`
        : (uvStageOf(r) === 'source' ? ''
          : `<div class="uv-map-note uv-map-missing" data-testid="vw-uv-map-absent">这版没有岛分色图，密度数字仍可读。重出：${uvmapCmd}</div>`));
      const actionable = !['PASS', 'OK', 'SAMPLE_OK', 'SAMPLE_FORBIDDEN'].includes(c.code);
      return `<section class="uv-q ${cls}" data-testid="${q.testid}">
      <div class="uv-q-head">
        <h4>${q.title}</h4>
        <span class="uv-q-code code ${cls}" title="判据码 ${esc(c.code || '—')}">${esc(pbrNoTex ? `${pbrRes} PBR 读数` : codeLabel(c.code))}</span>
      </div>
      <p class="uv-q-ans">${esc(plain[q.key](c))}</p>
      ${showMetrics ? `<div class="uv-metrics ${q.key}">${metricHtml}</div>` : ''}
      ${q.key === 'quality' && disl.median != null ? densityGauge : ''}
      <details class="uv-q-why"><summary>依据与原始读数</summary><p>${esc(c.text || '—')}</p><p>${esc(q.ask)}</p></details>
      ${pic}
      ${actionable ? `<p class="uv-q-do">下一步：${esc(pbrNoTex ? `密度读数取 ${pbrRes} PBR；3D 已显示该版贴图，源 GLB 仍无贴图。` : uvDispose(c.code))}</p>` : ''}
    </section>`;
    }).join('');

    const guide = `<section class="uv-guide" data-testid="vw-uv-guide">
      <div class="uv-guide-head"><b>UV 检查 4 步</b><span>先看整件，再看岛/密度，最后记接缝；读数只作证据。</span></div>
      <ol class="uv-guide-steps">
        <li><b>① 整件</b><span>在下方 3D 卡拖动旋转，看 UV 壳有没有跨到不该去的面。</span></li>
        <li><b>② 岛</b><span>看 2D 岛图：岛碎不碎、有没有跨部件。</span></li>
        <li><b>③ 密度</b><span>点「开 3D 密度」切热力，看红/橙岛；密度尺在同页 ②。</span></li>
        <li><b>④ 接缝</b><span>领口/袖口接缝是否落在不可见区；有嫌疑去阶段概览记。</span></li>
      </ol>
      <div class="uv-guide-acts">
        <button type="button" data-uv-guide-3d>看 3D 整件</button>
        <button type="button" data-uv-guide-map>看 2D 岛图</button>
        <button type="button" data-uv-guide-density>开 3D 密度</button>
        <button type="button" data-uv-guide-gate>去阶段概览</button>
      </div>
    </section>`;
    body.innerHTML =
      `${resourceBar(g2, uv, outfit)}
     ${guide}
     ${skipNote}
     <div class="uv-read-current" data-testid="vw-uv-current">
       <span class="uv-rc-l">正在检查</span><b>${esc(stemOf(r))}.glb</b>
       <span class="uv-stage-tag ${uvStageOf(r) === 'source' ? 'st-src' : 'st-tex'}">${esc(uvStageLabel(r) || '读数件')}</span>
       ${isPtr(r) ? '<span class="bg">默认件</span>' : ''}
       <span class="dim">本服装 ${rs.length} 版 · 换版去「选版」</span>
       <button type="button" data-testid="vw-uv-goto-source">换版 →</button>
     </div>
     <div class="uv-verdict" data-testid="vw-uv-verdict">
       <span class="uv-chip ${noDensityPass ? 'warn' : (UV_CODE_CLASS[r.verdict_code] || 'warn')}" title="${noDensityPass ? '判据码 PASS 只覆盖 UV 布局/方法；无贴图，密度未测' : `判据码 ${esc(r.verdict_code || '—')}`}">${esc(noDensityPass ? '布局可查 · 密度未测' : codeLabel(r.verdict_code))}</span>
       <span class="uv-verdict-text">${esc(!r.textures
         ? (pbrTwin
           ? `生成源 GLB 无贴图；同源 ${pbrRes} PBR 已生成（${pbrTwin.textures} 张），3D 显示这版贴图；密度/成本看该版读数`
           : '生成源无贴图；UV 布局可查，密度和成本看 2K/4K 对照')
         : (r.verdict_code === 'PASS' ? '清晰度和成本都没问题' : (r.verdict || '—')))}</span>
       <span class="uv-stage-tag st-s5" data-testid="vw-uv-stage-s5">S5 本地判据</span>
       ${revBad ? '<span class="uv-rev bad">判据版本过旧，建议重跑</span>' : ''}
     </div>
       ${switched ? `<div class="uv-ptrnote" data-testid="vw-uv-ptrnote">默认件 <b>${esc(want)}.glb</b> 不是生成源，
       已自动切到 <b>${esc(stemOf(r))}.glb</b>。贴图后件只作密度/成本对照。</div>` : ''}
     <div class="uv-read-split">
     <section class="uv-3d-card" data-testid="vw-uv-3d-card">
       <div class="uv-3d-head"><b>UV 双视图</b><span class="dim">2D UV · 3D 角色</span>
         <span class="uv-3d-src" id="uv3dSrc" data-testid="vw-uv-3d-src">3D 白模</span>
         <span class="uv-2d-modes" data-testid="vw-uv-2d-modes" role="group" aria-label="2D 图层">
           <button type="button" data-uv2d-mode="uv" data-testid="vw-uv-2d-mode-uv"
             aria-pressed="${_uv2dMode === 'uv' ? 'true' : 'false'}">UV</button>
           <button type="button" data-uv2d-mode="tex" data-testid="vw-uv-2d-mode-tex"
             aria-pressed="${_uv2dMode === 'tex' ? 'true' : 'false'}">贴图</button>
           <button type="button" data-uv2d-mode="mix" data-testid="vw-uv-2d-mode-mix"
             aria-pressed="${_uv2dMode === 'mix' ? 'true' : 'false'}">叠加</button>
         </span>
         <span id="uvFaceSelection" role="status" hidden></span>
         <span class="uv-3d-tip">点 2D 岛或右侧角色，两边同步高亮</span>
         <span class="uv-3d-jumps" data-testid="vw-uv-3d-jumps" role="group" aria-label="热区岛跳定位">
           ${(r.worst_islands_world || []).map((h, i) =>
             `<button type="button" data-testid="vw-uv-3d-jump" data-i="${i}" title="第 ${i + 1} 岛 ${h.px_per_m ?? '—'} px/m">#${i + 1}</button>`).join('')}
         </span></div>
       <div class="uv-trunc-note" id="uvTruncNote" role="status" hidden></div>
       <div class="uv-3d-wrap uv-3d-pair">
         <div class="uv-2d-pane" data-testid="vw-uv-2d-pane">
           <canvas id="uv2dPairCanvas" data-testid="vw-uv-2d-canvas" role="img"
             aria-label="2D UV 岛图：点击岛，右侧 3D 同步高亮"></canvas>
           <span class="uv-2d-hint">2D UV · 点岛</span>
           <div class="uv-2d-note" id="uv2dPairNote" data-testid="vw-uv-2d-note">几何读取中…</div>
         </div>
         <div class="uv-3d-pane" data-testid="vw-uv-3d-pane">
           <canvas id="uv3dCanvas" data-testid="vw-uv-3d-canvas" role="img"
             aria-label="当前读数件的 three 渲染：点击角色，左侧 2D UV 同步高亮"></canvas>
           <div class="uv-3d-note" id="uv3dNote" data-testid="vw-uv-3d-note" hidden></div>
           <span class="uv-2d-hint right">3D · 点角色</span>
         </div>
       </div>
       <div class="uv-3d-foot">左：UV 线框；右：同源模型。黄色为当前岛；点岛/点角色互选。UV 岛口径见 （共享 UV 顶点并查集，整件只认 glb_uv_peek.uv_islands）。</div>
     </section>
     <div class="uv-read-data">${blocks}</div>
     </div>
     `;
    body.querySelectorAll('[data-uv2d-mode]').forEach(b => {
      b.onclick = () => setUv2dMode(b.dataset.uv2dMode);
    });
    syncUv2dModes(body);
    body.querySelectorAll('[data-uv-guide-3d]').forEach(b => {
      b.onclick = () => body.querySelector('[data-testid="vw-uv-3d-card"]')
        ?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    body.querySelectorAll('[data-uv-guide-density]').forEach(b => {
      b.onclick = () => ctx.openUVDensityPreview?.();
    });
    body.querySelectorAll('[data-uv-guide-map]').forEach(b => {
      b.onclick = () => body.querySelector('[data-testid="vw-uv-2d-pane"]')
        ?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    body.querySelectorAll('[data-uv-guide-gate]').forEach(b => {
      b.onclick = () => ctx.setUvTab?.('bridge');
    });
    const locateNote = (() => {
      if (!ctx.DATA()) return '';
      const m = (ctx.metas() || []).find(x => x.file === ctx.DATA());
      const own = !ctx.DATA() ? 'no-data' : (!m || !m.asset) ? 'unknown'
                  : (m.asset !== (ctx.curAsset() || {}).dir) ? 'foreign' : 'own';
      const tag = own === 'foreign'
        ? `⛔ 这份数据属于 <b>${esc(m.asset)}</b>，不是当前资产`
        : own === 'unknown' ? `归属未知（${esc((ctx.DATA() || '').split('/').pop())}）`
        : own === 'own' ? `本资产 ${esc((ctx.DATA() || '').split('/').pop())}`
        : '还没有载入 defect 数据，去「台账」选一件';
      return `<div class="uv-srcnote ${own === 'foreign' ? 'bad' : ''}" data-testid="vw-uv-srcnote">
        <b>分块预览</b>读的是 defect 数据：${tag}。它只回答“网格分几块”，UV 岛看上面的分色图。</div>`;
    })();
    const locateHost = $('uvLocateNote');
    if (locateHost) locateHost.innerHTML = locateNote;
    bridge.querySelectorAll('[data-testid="vw-g2-goto"]').forEach(b => {
      b.onclick = () => {
        const i = rs.findIndex(x => stemOf(x) === b.dataset.stem);
        if (i >= 0) {
          _uvSel = i; _uvManual = { dir, stem: b.dataset.stem }; renderUVPane();
          ctx.setUvTab?.('read');
        }
        else vlog('G2 贴图（G2 网页 UV/网页贴图）权威源读数不在表里：' + b.dataset.stem, false);
      };
    });
    bridge.querySelectorAll('[data-testid="vw-g2-verdict"]').forEach(b => {
      b.onclick = async () => {
        const id = b.dataset.id, state = b.dataset.state;
        const row = b.closest('.g2-row');
        const obsNote = row?.dataset.obsNote || '';
        let note = '';
        if (state !== 'complete') {
          note = (window.prompt(`记录「${b.textContent}」说明：部位/现象（可留空）`, obsNote) || '').trim();
        }
        const grp = b.closest('.g2-votes');
        if (grp) grp.querySelectorAll('button').forEach(x => { x.disabled = true; });
        try {
          const j = await fetchJson('/api/verdict', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ dir, outfit: ctx.curOutfit() || '', id, state, note }), timeout: 15000
          });
          if (!j.ok) throw new Error(j.error || '写回失败');
          vlog(`G2 贴图（G2 网页 UV/网页贴图）${id} → ${j.verdict_label || state}（${j.passed}/${j.total} 通过）`, true);
          cacheDel('g2', dir);
          renderUVPane();
        } catch (e) {
          vlog('G2 贴图（G2 网页 UV/网页贴图）判定写回失败：' + (e?.message || e), false);
          if (grp) grp.querySelectorAll('button').forEach(x => { x.disabled = false; });
        }
      };
    });
    bridge.querySelectorAll('[data-testid="vw-g2-decision"]').forEach(b => {
      b.onclick = async () => {
        const id = b.dataset.id, state = b.dataset.state;
        const grp = b.closest('.g2-votes');
        if (grp) grp.querySelectorAll('button').forEach(x => { x.disabled = true; });
        try {
          const j = await fetchJson('/api/verdict', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ dir, outfit: ctx.curOutfit() || '', id, state }), timeout: 15000
          });
          if (!j.ok) throw new Error(j.error || '写回失败');
          vlog(`G2 贴图（G2 网页 UV/网页贴图）${j.decision_label || state}（${j.passed}/${j.total} 已确认）`, true);
          cacheDel('g2', dir);
          renderUVPane();
        } catch (e) {
          vlog('G2 贴图（G2 网页 UV/网页贴图）决策写回失败：' + (e?.message || e), false);
          if (grp) grp.querySelectorAll('button').forEach(x => { x.disabled = false; });
        }
      };
    });
    bridge.querySelectorAll('[data-g2-util-save]').forEach(b => {
      b.onclick = async () => {
        const row = b.closest('.g2-row');
        const input = row?.querySelector('[data-g2-util-input]');
        const value = String(input?.value || '').trim();
        if (!value) { vlog('Utilization 先填 0–100 的百分数', false); input?.focus(); return; }
        b.disabled = true;
        try {
          const j = await fetchJson('/api/g2-utilization', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ dir, outfit: ctx.curOutfit() || '', value }), timeout: 15000
          });
          if (!j.ok) throw new Error(j.error || '写回失败');
          vlog(`Utilization ${j.value}% 已记录（${j.passed}/${j.total} 已确认）`, true);
          cacheDel('g2', dir);
          renderUVPane();
        } catch (e) {
          vlog('Utilization 写回失败：' + (e?.message || e), false);
          b.disabled = false;
        }
      };
    });
    bridge.querySelectorAll('[data-g2-pbr-scan]').forEach(b => {
      b.onclick = async () => {
        const box = b.closest('.g2-input')?.querySelector('[data-g2-pbr-result]');
        b.disabled = true;
        if (box) box.textContent = '查…';
        try {
          const j = await fetchJson('/api/g2-pbr-scan', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ dir, outfit: ctx.curOutfit() || '' }), timeout: 15000
          });
          if (!j.ok) throw new Error(j.error || '扫描失败');
          const c = j.counts || {};
          const short = { baseColor: '底', normal: '法', metallic: '金', roughness: '粗' };
          const txt = `散图 ${c.baseColor || 0}/${c.normal || 0}/${c.metallic || 0}/${c.roughness || 0}`;
          const miss = (j.missing || []).map(k => short[k] || k).join('/');
          if (box) { box.textContent = miss ? `${txt} · 缺${miss}` : `${txt} · GLB 另验`; box.title = '底色/法线/金属/粗糙 的散图文件数；GLB 槽位另验'; }
          vlog('PBR 散图扫描完成：' + txt, true);
        } catch (e) {
          if (box) box.textContent = '查失败';
          vlog('PBR 散图扫描失败：' + (e?.message || e), false);
        } finally {
          b.disabled = false;
        }
      };
    });
    bridge.querySelectorAll('[data-obs-note]').forEach(b => {
      b.onclick = () => {
        const item = b.closest('.g2-obs-item');
        const check = item?.dataset.check || '';
        const row = Array.from(bridge.querySelectorAll('.g2-row'))
          .find(x => x.dataset.check === check);
        if (!row) { vlog('观察没有对应检查项：' + check, false); return; }
        row.dataset.obsNote = item.dataset.note || '';
        row.classList.add('obs-note-on');
        vlog(`已预填观察备注：${check}`, true);
      };
    });
    const pickReadRow = tr => {
      _uvSel = +tr.dataset.i;
      _uvManual = { dir, stem: stemOf(rs[_uvSel]) };
      renderUVPane();
      ctx.setUvTab?.('read');
    };
    area.querySelectorAll('[data-testid="vw-uv-row"]').forEach(tr => {
      tr.onclick = () => pickReadRow(tr);
      tr.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pickReadRow(tr); } };
      const b = tr.querySelector('[data-pick]');
      if (b) b.onclick = e => { e.stopPropagation(); pickReadRow(tr); };
    });
    body.querySelectorAll('[data-testid="vw-uv-goto-source"]').forEach(b => {
      b.onclick = () => ctx.setUvTab?.('area');
    });
    body.querySelectorAll('[data-testid="vw-uv-3d-jump"]').forEach(b => {
      b.onclick = () => {
        _uvHotSrc = _uvSel; _uvHotDir = dir; _uvHotIdx = +b.dataset.i;
        ctx.setUvTab?.('locate');
        renderUVHot(rs, dir);
      };
    });
    bindUvExtras(body);
    bindResourceBar(body);
    drawUV();
    renderUVHot(rs, dir);
    const c3 = $('uv3dCanvas');
    if (c3) {
      if (_uv3dCanvas !== c3) {
        _uv3d?.dispose();
        _uv3dCtx = null;
        _uv3d = createUv3d(c3, $('uv3dNote'), i => {
          if (!_uv3dCtx) return;
          _uvHotSrc = _uv3dCtx.i; _uvHotDir = _uv3dCtx.dir; _uvHotIdx = i;
          ctx.setUvTab?.('locate');
          renderUVHot(_uv3dCtx.rs, _uv3dCtx.dir);
        }, id => selectUvIsland(id), d => {
          if (c3 === $('uv3dCanvas') && _uv3dCtx?.seq === _uvRenderSeq) buildUv2D(d);
        });
        _uv3dCanvas = c3;
        _uvIslandTri = null; _uv2dData = null; _uv2dCanvas = null;
      }
      _uv3dCtx = { rs, dir, i: _uvSel, seq };
      const idn = r.island_density || {};
      const hotColors = (r.worst_islands_world || []).map(h => {
        const px = h.px_per_m || 0;
        if (px < (idn.blur_px_per_m || UV_BLUR_PX_PER_M)) return UV_HOT_COLORS.blur;
        if (px < (idn.ample_px_per_m || UV_AMPLE_PX_PER_M)) return UV_HOT_COLORS.ample;
        if (px < (idn.over_px_per_m || UV_OVER_PX_PER_M)) return UV_HOT_COLORS.rich;
        return UV_HOT_COLORS.over;
      });
      _uv3d.setData('/api/uvmesh?dir=' + encodeURIComponent(dir) + '&stem=' + encodeURIComponent(stemOf(r)) + '&compact=1',
                    r.uvmap ? '/' + r.uvmap : '', r.worst_islands_world || [], hotColors);
    }
  }

/* UV 热区按身高带定位到 3D 上。 */
  function renderUVHot(rs, dir) {
    const box = $('uvHot'); if (!box) return;
    if (_uvHotDir !== dir) { _uvHotSrc = -1; _uvHotIdx = 0; _uvHotDir = dir; }
    const withHot = rs.map((r, i) => ({ i, r, hot: r.worst_islands_world || [] }))
      .filter(x => x.hot.length && ((x.r.island_density || {}).blurred_lt500 || 0) > 0);
    if (!withHot.length) {
      box.hidden = true; return;
    }
    box.hidden = false;
    if (!withHot.some(x => x.i === _uvHotSrc)) _uvHotSrc = withHot[0].i;
    const cur = withHot.find(x => x.i === _uvHotSrc);
    if (_uvHotIdx >= cur.hot.length) _uvHotIdx = 0;
    const td = cur.r.texel_density_px_per_m || {};
    const idn = cur.r.island_density || {};
    const med = td.median || 0;
    const blurLine = idn.blur_px_per_m || UV_BLUR_PX_PER_M;
    const ampleLine = idn.ample_px_per_m || UV_AMPLE_PX_PER_M;
    const overLine = idn.over_px_per_m || UV_OVER_PX_PER_M;
    const file = (cur.r.file || '').split('/').pop().replace(/_uv\.json$/, '') || cur.r.file || '?';
    const nBelow = cur.hot.filter(h => (h.px_per_m || 0) < blurLine).length;
    $('uvHotSrc').textContent = `${file} · 会糊岛 ${nBelow}/${cur.hot.length}（<${blurLine}px/m，全件共 ${idn.blurred_lt500} 个）`
      + ` · 中位 ${med || '—'} px/m · 极差 ${td.spread_x || '—'}×`;
    $('uvHotPick').innerHTML = withHot.map(x => {
      const f = (x.r.file || '').split('/').pop().replace(/_uv\.json$/, '') || '?';
      return `<button data-testid="vw-uv-hot-srcbtn" data-i="${x.i}" class="${x.i === _uvHotSrc ? 'on' : ''}" title="${esc(f)}">${esc(f.length > 18 ? f.slice(0, 17) + '…' : f)}</button>`;
    }).join('');
    $('uvHotPick').querySelectorAll('button').forEach(b => b.onclick = () => {
      _uvHotSrc = +b.dataset.i; _uvHotIdx = 0; renderUVHot(rs, dir);
    });
    const uvBand = px => {                       // 与 glb_uv_peek --uvmap 的 band 同档同色
      if (px < blurLine) return { c: UV_HOT_COLORS.blur, t: '会糊' };
      if (px < ampleLine) return { c: UV_HOT_COLORS.ample, t: '临界' };
      if (px < overLine) return { c: UV_HOT_COLORS.rich, t: '富余' };
      return { c: UV_HOT_COLORS.over, t: '过密' };
    };
    const pts = cur.hot.map((h, i) => {
      const xyz = h.center_xyz_m || [0, 0, 0];
      const x = Math.max(-1, Math.min(1, xyz[0] / 0.4));    // x 范围 ±0.4m → 左右半幅
      const y = Math.max(0, Math.min(1, xyz[1]));           // y 已是归一化身高
      const ratio = med ? (h.px_per_m || 0) / med : 0;
      const b = uvBand(h.px_per_m || 0);
      return { i, x, y, px: h.px_per_m, xyz, area: h.area_pct, band: bandLabel(y),
               color: b.c, tag: b.t, ratio, below: b.t === '会糊' };
    });
    const hv = cur.r.hot_view;
    const view = hv && hv.points && hv.points.length
      ? `<div class="uv-hot-view" data-testid="vw-uv-hot-view">
         <div class="uv-hot-view-cap">标准正视图 · 热区示意叠点 <span class="dim">同一岛与左侧身高带同色</span></div>
         <div class="uv-hot-view-canvas" role="img" aria-label="正视图叠加热区点：点击圆点看该岛详情">
           <img src="${esc(hv.front)}" alt="交付 GLB 标准正视图" loading="lazy">
           ${hv.points.map((q, i) => {
             const b = uvBand(q.px_per_m || 0);
             const below = b.t === '会糊';
             return `<button type="button" class="hot ${i === _uvHotIdx ? 'on' : ''} ${below ? '' : 'above'}"
               data-testid="vw-uv-hot-vpt" data-i="${i}" title="#${i} ${bandLabel((q.xyz || [])[1] || 0)} ${q.px_per_m}px/m ${b.t}"
               style="left:${q.px}%; top:${q.py}%; background:${b.c}"><span>${i + 1}</span></button>`;
           }).join('')}
         </div>
         <div class="uv-hot-view-note">${esc(hv.scale_note || '')}</div>
       </div>` : '';
    $('uvHotBody').innerHTML =
      `${view}
     <div class="uv-band" data-testid="vw-uv-hot-band" role="img" aria-label="热区身高带投影">
       <div class="axis"></div>
       ${BAND5.map((b, k) => `<span class="lbl" style="bottom:${(BAND_EDGES[k] + BAND_EDGES[k + 1]) / 2 * 100}%">${b}</span>`).join('')}
       ${pts.map(p => `<div class="hot ${p.i === _uvHotIdx ? 'on' : ''} ${p.below ? '' : 'above'}" data-testid="vw-uv-hot-pt" data-i="${p.i}"
          title="#${p.i} ${p.band} ${p.px}px/m ${p.tag}" style="left:${50 + p.x * 46}%; bottom:${p.y * 100}%; background:${p.color}"></div>`).join('')}
     </div>
     <div class="uv-hot-legend">${Object.entries(UV_HOT_LEGEND).map(([k, v]) =>
        `<span><i style="background:${UV_HOT_COLORS[k]}"></i>${v}</span>`).join('')}
        <span class="dim">空心 = 不在会糊线上（仅登记）</span></div>
     <div class="uv-hot-detail" id="uvHotDetail"></div>`;
    _uv3d?.setHot(cur.i === _uvSel ? _uvHotIdx : -1);
    $('uvHotBody').querySelectorAll('.hot').forEach(el => el.onclick = () => {
      _uvHotIdx = +el.dataset.i; renderUVHot(rs, dir);
    });
    const p = pts[_uvHotIdx] || pts[0];
    const cq = cur.r.check_quality || {};
    const area = (cur.r.island_density || {}).blur_area_pct;
    const vsBlur = blurLine ? (p.px / blurLine) : 0;         // 认绝对线：会糊线的几倍/几成
    const strategy = UV_DISPOSE[cq.code]
      ? `【${esc(cq.code)}】低密度岛合计占表面 ${area ?? '—'}%，选中岛在<b>${p.band}</b>`
        + `（${p.px} px/m = 会糊线 ${blurLine} 的 ${vsBlur < 1 ? vsBlur.toFixed(2) + ' 倍（低于线）' : vsBlur.toFixed(1) + ' 倍（高于线，属' + p.tag + '）'}）`
        + `。${esc(UV_DISPOSE[cq.code])}`
      : `选中岛在<b>${p.band}</b>，${p.px} px/m；旧版读数没有三问字段，重跑 \`glb_uv_peek --json\` 后这里会给处置。`;
    $('uvHotDetail').innerHTML =
      `<div><span class="k">选中热区</span> <span class="v">#${p.i} · ${p.band} · ${p.xyz.map(v => +v.toFixed(3)).join(', ')}m · <b>${p.tag}</b></span></div>
      <div><span class="k">岛密度</span> <span class="v" style="color:${p.color}">${p.px} px/m</span>（会糊线 ${blurLine} 的 ${vsBlur.toFixed(2)}×｜中位 ${med || '—'} 的 ${(p.ratio * 100).toFixed(0)}%）
        · <span class="k">占表面</span> <span class="v">${p.area ?? '—'}%</span></div>
      <div><span class="k">退化三角</span> <span class="v">${cur.r.degenerate_tri ?? '—'}</span> · <span class="k">&lt;${blurLine} 岛</span> <span class="v">${cur.r.island_density?.blurred_lt500 ?? '—'}</span></div>
      <div class="uv-hot-tip">${strategy}</div>`;
  }

  return { renderUVPane, renderUVHot };
}
