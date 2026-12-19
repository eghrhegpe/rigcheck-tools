/* 贴图材质页：读 GLB 贴图读数、选版、按四问给判词。 */
import { esc } from './util.js';
import { scopeRows, scopeNote } from './outfit_scope.js';
import { cacheGet, cacheSet, cacheDel, cacheEpoch } from './cache.js';
import { fetchJson } from './fetch_json.js';
import { TEX_Q, TEX_CODE_CLASS, texDispose, TEX_REV, glbStemOf } from './configs.js';

export function createTexturePane(ctx) {
  const { $, noAsset, hdrAge, vlog } = ctx;
  let _texSel = 0, _texManual = null;   // _texManual={dir,stem}：手动选中后不被自动退档弹回（同 _uvManual，195 修过的坑）
  let _texScopeOutfit = null;
  let _texRenderSeq = 0;   // 防竞态：慢 A 的 texture 响应不能写进快 B 的贴图页
  const TEX_REV_EXPECT = TEX_REV;

  async function renderTexturePane() {
    const seq = ++_texRenderSeq;
    const curAsset = ctx.curAsset();
    const dir = curAsset?.dir;
    const isCurrent = () => seq === _texRenderSeq && dir === ctx.curAsset()?.dir;
    $('texAsset').textContent = dir ? '读数拉取中…' : '未选资产';
    const body = $('texBody');
    if (!dir) return noAsset(body, 'texAsset');
    if (!cacheGet('texture', dir)) {
      const epoch = cacheEpoch();
      cacheSet('texture', dir, fetchJson('/api/texture?dir=' + encodeURIComponent(dir), { timeout: 15000 })
        .catch(e => {
          if (epoch === cacheEpoch()) cacheDel('texture', dir);
          vlog('texture ' + dir, false, e);
          return { error: '接口不可达：' + (e?.message || e) };
        })
        .then(v => {
          if (epoch !== cacheEpoch()) return v;
          if (v && !v.error) cacheSet('texture', dir, v); else cacheDel('texture', dir);
          return v;
        }));
    }
    const tex = await cacheGet('texture', dir);
    if (!isCurrent()) return;
    hdrAge('texAsset', dir, 'texture', dir);
    if (!tex || tex.error) { body.innerHTML = `<div class="irep">⚠ ${tex?.error || '接口失败'}</div>`; return; }
    const outfit = ctx.curOutfit ? ctx.curOutfit() || '' : '';
    if (_texScopeOutfit !== outfit) { _texSel = 0; _texManual = null; _texScopeOutfit = outfit; }
    const sc = scopeRows(tex.reports || [], outfit);
    const rs = sc.rows;
    const hiddenNote = scopeNote(sc.hidden, '贴图读数', outfit, 'vw-tex-hidden');
    if (!rs.length) {
      body.innerHTML = `${hiddenNote}<div class="guide"><span class="uv-stage-tag st-g2" data-testid="vw-uv-stage-g2">G2 贴图 · 结构读数</span>
      当前服装「${esc(outfit || '未选')}」还没有贴图结构读数。
      <span style="color:var(--dim)">G2 贴图：整模先走网页 UV（G2 网页 UV）再网页贴图（G2 网页贴图）；拆分件走拆分补全（G2 拆分→补全）→网页贴图（G2 网页贴图），不展 UV。灰模件没有贴图是正常状态。</span></div>`;
      return;
    }
    const want = (glbStemOf(curAsset) || '').toLowerCase();
    const stemOf = x => (x.file || '').split('/').pop().replace(/\.glb$/i, '').toLowerCase();
    const isPtr = x => !!want && stemOf(x) === want;
    if (_texManual && _texManual.dir !== dir) _texManual = null;
    if (_texManual) {
      const mi = rs.findIndex(x => stemOf(x) === _texManual.stem);
      if (mi >= 0) _texSel = mi;
    } else if (_texSel >= rs.length || (want && !isPtr(rs[_texSel]))) {
      const i = want ? rs.findIndex(isPtr) : -1;
      _texSel = i >= 0 ? i : 0;
    }
    const r = rs[_texSel];
    const ptrRow = rs.find(isPtr);
    const switched = want && !isPtr(r) && !!ptrRow;
    const revBad = !!TEX_REV_EXPECT && (r.rev || '') !== TEX_REV_EXPECT;
    const num = (k, v, unit) => `<span class="k">${k}</span> <span class="v">${v ?? '—'}${unit || ''}</span>`;

    const slotRow = (label, s) => s?.present
      ? `<span class="tex-slot on" title="${esc(s.desc)}">${s.reference_issue ? '⚠' : '✓'} ${label}${s.reference_issue ? (s.reference_issue === 'extension_source' ? ' 扩展来源未验证' : ' 引用无效') : ''}${s.external ? ' ⚠外链' : ''}</span>`
      : `<span class="tex-slot off" title="${esc(s?.desc || '')}">— ${label}</span>`;
    const blocks = TEX_Q.map(q => {
      const nums = q.key === 'slots'
        ? num('材质', r.n_materials) + num('贴图', r.n_textures) + num('外链未 pack', r.external_images)
        : num('材质数(≈draw call)', r.n_materials)
          + num('尺寸', (r.unique_sizes || []).map(u => `${u.w}×${u.h}${u.pot ? '✓' : '⚠'}`).join(' ') || '无')
          + num('总 texel', r.total_texels == null ? '—' : (r.total_texels / 1e6).toFixed(1), r.total_texels == null ? '' : 'M')
          + num('内嵌图基础层(RGBA8)', r.vram_mb, ' MiB')
          + (r.unknown_size_images ? num('尺寸未验证（成本为部分值）', r.unknown_size_images) : '')
          + num('2 的幂', r.pot_ok == null ? '—' : (r.pot_ok ? '✓' : '⚠'));
      const detail = q.key === 'slots'
        ? (r.materials || []).map(m => `<div class="tex-mat"><b>${esc(m.name)}</b> `
            + ['baseColor', 'metalRough', 'normal', 'emissive', 'occlusion'].map(k => slotRow(k, m.slots[k])).join(' ')
            + `</div>`).join('')
        : '';
      const cls = TEX_CODE_CLASS[r.verdict] || 'warn';
      return `<section class="uv-q ${cls}" data-testid="${q.testid}">
      <h4>${q.title}<span class="uv-stage-tag st-g2"${q.key === 'slots' ? ' data-testid="vw-uv-stage-g2"' : ''}>G2 贴图生成 · 结构读数</span></h4>
      <p class="uv-q-ask">${q.ask}</p>
      <p class="uv-q-ans"><b class="code ${cls}">${esc(r.verdict || '—')}</b></p>
      <p class="uv-q-num">${nums}</p>
      ${detail}
    </section>`;
    }).join('');

    body.innerHTML =
      `${hiddenNote}
    <div class="uv-verdict" data-testid="vw-tex-verdict">
      <b>贴图/材质结构</b>
      <span class="uv-chip ${TEX_CODE_CLASS[r.verdict] || 'warn'}">${esc(r.verdict || '—')}</span>
      <span class="uv-src">${esc(r.file || '')}${revBad ? ' <span class="warn">⚠ rev 不符（旧判据）</span>' : ''}</span>
    </div>
    ${switched ? `<div class="irep">指针件无贴图或无读数，已切到 <code>${esc(stemOf(r))}</code>；点下表可回指针件。</div>` : ''}
    <div class="uv-qs">${blocks}</div>
    <p class="uv-q-do">下一步：${esc(texDispose(r.verdict))}</p>
    <div class="uv-tbl-wrap"><table class="uv-tbl" data-testid="vw-tex-table"><tbody>` +
      rs.map((x, i) => {
        const cc = TEX_CODE_CLASS[x.verdict] || 'warn';
        return `<tr data-testid="vw-tex-row" data-i="${i}" class="${i === _texSel ? 'on' : ''}" tabindex="0"
                aria-label="切换到读数 ${esc(stemOf(x))}">
        <td><code>${esc(stemOf(x))}</code></td>
        <td>材质 ${x.n_materials} · 贴图 ${x.n_textures}${x.external_images ? ' · <span class="warn">外链 ' + x.external_images + '</span>' : ''}</td>
        <td class="code ${cc}">${esc(x.verdict || '—')}</td></tr>`;
      }).join('') +
      `</tbody></table></div>`;

    body.querySelectorAll('tr[data-testid="vw-tex-row"]').forEach(tr => {
      const pick = () => { _texSel = +tr.dataset.i; _texManual = { dir, stem: stemOf(rs[_texSel]) }; renderTexturePane(); };
      tr.onclick = pick;
      tr.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); pick(); } };
    });
  }

  return { renderTexturePane };
}
