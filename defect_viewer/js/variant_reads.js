/* 变体读数、局部重绘候选的呈现。 */
import { esc, stemOf } from './util.js';
import { cachedJson } from './cache.js';
import { diffWorse } from './diff_rev.js';
import { BAND5, BAND_EDGES, FLAG_NAME, flagCodeOf, partActionOf, PART_ACTION_LABELS, partActionWeight } from './configs.js';

const FRESH_MARK = { stale: '旧件读数', missing: '源件丢失', unpinned: '无指纹', rev_skew: '旧判据读数', rev_retyped: '判据换义·不可比' };

const MX_BANDS = BAND5.map((n, i) => [BAND_EDGES[i], BAND_EDGES[i + 1], n]);

const partPriority = p => partActionWeight(partActionOf(p)) * Math.max(1, p?.verts || 1);

export function createVariantReads(ctx) {
  const { $, curAsset, setVariantTab, focus, pickVariant } = ctx;

  function renderVariantSelection(pm, names) {
    const title = $('variantSelectionTitle'), chart = $('variantSelectionChart');
    if (!title || !chart) return;
    const sel = pm?.selection;
    if (!sel?.variants?.length && pm?.selection_error) {
      title.textContent = '📊 同批选版线索';
      chart.innerHTML = `<div class="irep" data-testid="vw-selection-broken">⚠ ${esc(pm.selection_error)}——不是「没跑选版」，修好或删掉重跑，别当成无读数</div>`;
      return;
    }
    if (!sel?.variants?.length) {
      title.textContent = '📊 同批选版线索';
      chart.innerHTML = `<div class="irep">无选版读数——先跑 <code>python _rigcheck\\variant_scan.py --asset "${esc(pm?.asset || '')}"</code></div>`;
      return;
    }
    const vs = sel.variants.filter(v => names.includes(v.name)).sort((a, b) => a.rank - b.rank);
    if (!vs.length) {
      title.textContent = '📊 同批选版线索';
      chart.innerHTML = '<div class="irep">当前生成源无逐件读数，切到有变体的生成源再看。</div>';
      return;
    }
    const base = vs.find(v => v.is_baseline) || vs[0];
    // R49-F1：候选基准版非 fresh（源件丢失/旧件读数）时不许画绿——假绿比没数更坏（docs/119 §五.2 红线⑦）。
    const baseUntrusted = base.freshness && base.freshness !== 'fresh';
    const noFresh = vs.every(v => v.freshness && v.freshness !== 'fresh');
    const note = base.registered_baseline
      ? (base.pointer_matches
          ? '✓ 与 asset.json 已登记基准版一致'
          : `⚠ 已登记基准版 ${esc(base.registered_baseline)}，与读数候选分叉——未改指针（docs/717）`)
      : '尚无 asset.json 基准版指针';
    title.innerHTML = `📊 同批选版线索<span class="sel-note">${esc(sel.level || 'topology')} · 同批互比 · #名次=基准版候选序（非单项排名） · 展示映射非判据 · ⏳=读数新鲜度存疑、✱=同批内读数全等的派生件（docs/720）</span>`;
    // R51-F2：同批 5 版不再 ×6 指标块重复六遍（旧结构 26 行 ≈910px，版名/名次/⏳ 标记全列重复）。
    // 改「每版一行、指标为列」一张表：条长按本批最大值归一画细条，值仍逐格可见，版名只占首列一次。
    const metrics = sel.metrics || [];
    const maxOf = {};
    for (const m of metrics) maxOf[m.key] = Math.max(1, ...vs.map(v => Number(v.metrics?.[m.key] || 0)));
    const metricHead = metrics.map(m => `<th scope="col" title="${esc(m.label)}（越低越好 · 同批互比）">${esc(m.label)}</th>`).join('');
    const metricRows = `<table class="pt sel-mx"><thead><tr>
        <th scope="col">版本（#名次=基准版候选序）</th>${metricHead}
        <th scope="col">UV 岛数</th></tr></thead><tbody>
      ${vs.map(v => {
        const cur = focus() && v.name === focus();
        const cells = metrics.map(m => {
          const val = Number(v.metrics?.[m.key] || 0);
          const pct = Math.max(0, Math.min(100, val / maxOf[m.key] * 100)).toFixed(1);
          return `<td class="sel-mc" title="${esc(v.name)}：${esc(m.label)} ${val}（越低越好，同批互比）">
            <span class="sel-track" aria-hidden="true"><i class="sel-bar${v.is_baseline ? ' base' : ''}${noFresh ? ' dim' : ''}" style="width:${pct}%"></i></span>
            <span class="sel-val">${val.toLocaleString()}</span></td>`;
        }).join('');
        const uv = v.uv_islands != null
          ? `<td class="sel-mc"><span class="sel-val" title="UV 岛数（OBJ 优先焊后口径；只随读数展示，不参与排序；判别力=同源内，跨源是不同量纲）">${Number(v.uv_islands).toLocaleString()}${v.uv_islands_basis === 'welded' ? '（焊后）' : v.uv_islands_basis === 'raw' ? '（原始）' : ''}${v.uv_freshness === 'unpinned' ? '（无指纹）' : v.uv_freshness && v.uv_freshness !== 'fresh' ? ' ⏳' + (FRESH_MARK[v.uv_freshness] || v.uv_freshness) : ''}</span></td>`
          : `<td class="sel-mc"><span class="sel-val" title="无 UV 读数">—</span></td>`;
        return `<tr class="sel-row${v.is_baseline ? ' top' : ''}${cur ? ' cur' : ''}" data-testid="vw-variant-selection-row"
            data-name="${esc(v.name)}" role="button" tabindex="0"
            title="${esc(v.name)}${v.freshness_note ? ' · ' + esc(v.freshness_note) : ''} · 点：切到这一版看 3D">
          <th scope="row" class="sel-name">#${v.rank}${v.rank_trusted ? '·可信#' + v.rank_trusted : ''} ${esc(stemOf(v.name))}${v.freshness && v.freshness !== 'fresh' ? ' ⏳' + (FRESH_MARK[v.freshness] || v.freshness) : ''}${v.dup_n > 1 ? ' ✱同读数×' + v.dup_n : ''}</th>
          ${cells}${uv}</tr>`;
      }).join('')}</tbody></table>`;
    const warns = (sel.warn || []).map(w => `⏳ ${esc(w)}`).join('<br>');
    chart.innerHTML = `<div class="sel-baseline${(base.registered_baseline && !base.pointer_matches) || baseUntrusted ? ' warn' : ''}">
        🧭 候选基准版：<b>${esc(stemOf(base.name))}</b>${baseUntrusted ? `（⏳${FRESH_MARK[base.freshness] || base.freshness} · 名次不可信）` : ''} · ${esc(base.basis || '按落盘排序')}<br>${note}${warns ? '<br>' + warns : ''}</div>
      ${metricRows}
      <div class="sel-foot">${esc(sel.caveat || '')}<br>
        可复核：<code>python _rigcheck\\variant_select.py --asset "${esc(sel.asset || '')}"</code>
        · 重算逐件：<code>python _rigcheck\\variant_scan.py --asset "${esc(sel.asset || '')}" --force</code></div>`;
    // R49-F5：点行 = 切到那一版进 3D（选版线索与当前查看对象接上，不再靠人肉对名字）。
    chart.querySelectorAll('.sel-row[data-name]').forEach(row => {
      const go = () => pickVariant?.(row.dataset.name);
      row.onclick = go;
      row.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } };
    });
  }

  async function renderVariantDiff(pm, dbox, isCurrent = () => true) {
    const vs = (pm.variants || []).filter(v => v.registered && v.json);
    if (!vs.length) { if (isCurrent()) dbox.innerHTML = ''; return; }
    const loaded = await Promise.all(vs.map(async v => {
      const j = await cachedJson('partjson', v.json, v.json);
      return { v, j };
    }));
    if (!isCurrent()) return;
    // R51-F3：列头挂 data-v，syncVariantFocus 依此标 .cur；点列头=第四切版入口。
    const head = loaded.map(({ v }) => `<th scope="col" class="mx-vh" data-v="${esc(v.name)}" title="${esc(v.name)} · 点：切到这一版看 3D">${esc(stemOf(v.name))}</th>`).join('');
    const rows = MX_BANDS.map(([lo, hi, band]) => {
      const cells = loaded.map(({ v, j }) => {
        if (!j?.parts) return `<td class="mx-cell na" title="parts.json 不可用">—</td>`;
        const ps = j.parts.filter(p => p.y_band >= lo && p.y_band < hi);
        if (!ps.length) return `<td class="mx-cell na" title="该部位带无件">·</td>`;
        const sus = ps.filter(p => p.suspect);
        const ratio = sus.length / ps.length;
        const cls = ratio === 0 ? 'ok' : ratio >= .5 ? 'bad' : 'warn';
        const tags = [...new Set(sus.map(p => FLAG_NAME[flagCodeOf(p.suspect)]))].slice(0, 3).join(' / ');
        const tip = `${stemOf(v.name)} @${band}：可疑 ${sus.length}/${ps.length}${tags ? ' ｜ ' + tags : ''}（判据 part_peek，标签=主类别，本页只画不判）`;
        return `<td class="mx-cell ${cls}" title="${esc(tip)}"><b>${sus.length}/${ps.length}</b><small>${esc(tags || '健康')}</small></td>`;
      }).join('');
      return `<tr><th scope="row">${band}</th>${cells}</tr>`;
    }).join('');
    const diffs = await Promise.all((pm.diffs || []).slice(0, 6).map(async d => {
      const dd = await cachedJson('partjson', d.file, d.file);
      if (!dd) return `<div class="irep">⚠ Δ JSON 打不开：${esc(d.file)}</div>`;
      const staleSet = new Set(diffWorse(dd).stale);
      const trs = (dd.metrics || []).map(m =>
        `<tr><td>${esc(m.label)}${staleSet.has(m.key) ? ' <small style="color:var(--dim)">（口径已换，勿比）</small>' : ''}</td>
         <td>${m.a ?? '—'}</td><td>${m.b ?? '—'}</td>
         <td style="color:${m.worse && !staleSet.has(m.key) ? '#ff8c42' : 'var(--dim)'}">${m.delta > 0 ? '+' : ''}${m.delta ?? ''}</td></tr>`).join('');
      return `<details><summary style="cursor:pointer;font-size:11px;color:var(--muted)">${esc(stemOf(d.a))} ↔ ${esc(stemOf(d.b))}
          ${dd.same_topology ? '<span class="bg" style="color:#7bd88f">同拓扑</span>' : ''}
          ${dd.axes_swapped ? '<span class="bg warn">⚠ 轴互换嫌疑</span>' : ''}</summary>
        <table class="pt"><tr><th scope="col">指标</th><th scope="col">A</th><th scope="col">B</th><th scope="col">Δ(B−A)</th></tr>${trs}</table>
        <div style="color:var(--dim);font-size:10px">${dd.mode === 'variant' ? '变体对照只列差异，不判恶化。' : 'Δ 仅呈现；判优看 docs/119 §五。'}</div></details>`;
    }));
    if (!isCurrent()) return;
    // R51-F1：信息流按「结论在前、过程在后」重排——旧结构把建议拼在矩阵之后（实测 y≈1505），
    // 首屏 1804px 全是过程读数，行动结论要滚两屏半才见到。现在建议紧跟选版卡，矩阵/Δ 退作依据。
    const adviceHtml = await renderRedrawCandidates(pm, vs.map(v => v.name), isCurrent)
      + await renderVariantAdvice(pm, vs.map(v => v.name), null);
    if (!isCurrent()) return;
    dbox.innerHTML = `<div class="advice-first" style="margin-bottom:12px">${adviceHtml}</div>
      <div style="font-size:13px;color:#fff;margin-bottom:6px">🧭 全版体检矩阵
        <span style="color:var(--dim);font-size:10px;font-weight:400">行=部位带 · 列=变体 · 格=可疑件占比（part_peek 现成读数，不新算）</span></div>
      <div class="mx-scroll"><table class="mx"><thead><tr><th scope="col">部位</th>${head}</tr></thead><tbody>${rows}</tbody></table></div>
      <div class="mx-legend"><span class="mx-cell ok">✓ 0</span> 全部健康
        <span class="mx-cell warn">△ &lt;50%</span> 局部可疑
        <span class="mx-cell bad">▲ ≥50%</span> 过半可疑
        <span class="mx-cell na">—</span> 无读数/无件</div>
      <details style="margin-top:8px"><summary style="cursor:pointer;font-size:11px;color:var(--muted)">版间 objdiff Δ（${diffs.length} 组现成读数，折叠）</summary>
        ${diffs.join('') || '<div style="color:var(--dim);font-size:10px">无现成 Δ 读数。</div>'}</details>`;
    const toParts = $('btnAdviceToParts');
    if (toParts) toParts.onclick = () => setVariantTab('parts');
    // R51-F3：矩阵列头点击切版，与选版表 .sel-row 同语义；当前列高亮由 syncVariantFocus 统一刷。
    dbox.querySelectorAll('.mx-vh[data-v]').forEach(th => {
      th.onclick = () => pickVariant?.(th.dataset.v);
    });
  }

  async function renderRedrawCandidates(pm, picks, isCurrent = () => true) {
    const dir = ctx.curAsset()?.dir;
    if (!dir || !isCurrent()) return '';
    // R51-F4：这是数据侧格式问题不是资产判据，不该常驻橙色告警抢结论注意力——降 info 灰档，
    // 并给修复指向（redraw_candidates.py 校验登记规范，docs/119 §五.3）。
    const diag = msg => `<div data-testid="vw-redraw-diag" style="border:1px dashed #3a4656;background:#141b25;color:var(--muted);border-radius:8px;padding:7px 10px;font-size:11px;margin-bottom:8px">局部重绘候选：${esc(msg)}<br><span style="color:var(--dim)">属登记数据问题，不是资产判据，不影响选版读数。体检/修好后重跑 <code style="color:var(--accent)">python _rigcheck\\redraw_candidates.py --asset "${esc(ctx.curAsset()?.dir || '')}"</code></span></div>`;
    let cj = null;
    try {
      const url = '/api/auxjson?dir=' + encodeURIComponent(dir) + '&name=' + encodeURIComponent('局部重绘候选.json');
      cj = await cachedJson('redraw', dir, url);
    } catch (e) { return isCurrent() ? diag('候选 JSON 读取失败：' + String(e)) : ''; }
    if (!isCurrent()) return '';
    if (!cj || !Array.isArray(cj.candidates)) return diag('候选 JSON 结构不符（缺 candidates 数组）');
    const scope = [pm.asset || '', ...(picks || [])].join(' ');
    const list = cj.candidates.filter(c => !c.outfit || scope.includes(c.outfit));
    if (!list.length) return diag(`JSON 有 ${cj.candidates.length} 条候选，但当前范围未命中（当前变体：${esc(String(picks?.[0] || '无'))}）`);
    const assetUrl = p => '/' + String(p).split('/').map(encodeURIComponent).join('/');
    const cards = [];
    for (const c of list) {
      const [iw, ih] = c.render_size || [800, 1000];
      const panels = ['baseline', 'source'].map(role => {
        const src = c.renders?.[role];
        if (!src) return '';
        const boxes = (c.boxes || []).filter(b => b.panel === role).map(b =>
          `<div title="${esc(b.label || '')}" style="position:absolute;left:${(b.x / iw * 100).toFixed(2)}%;top:${(b.y / ih * 100).toFixed(2)}%;width:${(b.w / iw * 100).toFixed(2)}%;height:${(b.h / ih * 100).toFixed(2)}%;border:3px solid ${esc(b.color || '#ff5d5d')};box-shadow:0 0 0 1px rgba(0,0,0,.65);border-radius:3px"></div>`).join('');
        const cap = role === 'baseline'
          ? `基准版 ${esc(c.baseline || '')} · 红框 = 这里缺`
          : `来源版 ${esc(c.source || '')} · 绿框 = 能搬这块`;
        return `<div style="flex:1;min-width:0;position:relative">
          <img src="${assetUrl(src)}" alt="${cap}" style="width:100%;display:block;border-radius:6px">
          ${boxes}
          <div style="font-size:11px;color:var(--dim);margin-top:4px">${cap}</div>
        </div>`;
      }).join('');
      cards.push(`<div class="redraw-card" data-testid="vw-redraw-candidate" style="border:1px solid #49495a;background:#23232d;border-radius:10px;padding:10px;margin-bottom:8px">
        <div style="font-size:13px;color:#fff;font-weight:600">局部重绘候选（人工确认 · 不是自动判据）</div>
        <div style="font-size:12px;color:#e8e8ee;margin:4px 0"><b>${esc(c.title || '')}</b> · ${esc(c.baseline || '')} ← ${esc(c.source || '')}</div>
        <div style="font-size:12px;color:var(--dim);margin-bottom:6px">${esc(c.plain || '')}</div>
        <div style="display:flex;gap:8px;align-items:flex-start">${panels}</div>
        ${(c.steps || []).length ? `<div style="font-size:11px;color:var(--dim);margin-top:6px">${c.steps.map((s, i) => `${i + 1}. ${esc(s)}`).join('<br>')}</div>` : ''}
        ${c.hint_image ? `<div style="margin-top:6px"><a href="${assetUrl(c.hint_image)}" target="_blank" rel="noopener" style="font-size:11px;color:#7ec8e3">打开完整标注图 ↗</a></div>` : ''}
      </div>`);
    }
    const banner = $('vRedrawBanner');
    if (!isCurrent()) return '';
    if (banner) {
      banner.innerHTML = cards.length
        ? `<div data-testid="vw-redraw-entry" style="display:flex;align-items:center;gap:10px;border:1px solid #6b5a34;background:#2c2618;color:#ffd166;border-radius:8px;padding:7px 10px;font-size:12px;margin-bottom:8px">
             <span>本资产有 ${list.length} 条局部重绘候选（带图，人工确认）→ 想知道「哪里该局部重试」，点这里</span>
             <button id="btnRedrawGo" type="button" style="margin-left:auto;background:#3a3320;color:#ffd166;border:1px solid #6b5a34;border-radius:5px;padding:3px 9px;cursor:pointer">去数据表看 ↗</button>
           </div>`
        : '';
      const go = $('btnRedrawGo');
      if (go) go.onclick = () => setVariantTab('data');
    }
    return cards.join('');
  }

  async function renderVariantAdvice(pm, picks, dd) {
    const dir = pm.asset;
    const stems = picks.map(stemOf);
    const per = [];
    for (const name of stems) {
      const v = (pm.variants || []).find(x => stemOf(x.name) === name);
      if (!v?.json) { per.push({ name, error: '未登记' }); continue; }
      const full = await cachedJson('partjson', v.json, v.json);
      if (!full) { per.push({ name, error: 'parts.json 打不开' }); continue; }
      per.push({ name, full });
    }
    const items = [];
    for (const p of per) {
      if (p.error) { items.push(`<div class="irep">⚠ ${esc(p.name)}：${p.error}</div>`); continue; }
      const sus = (p.full.parts || []).map((pt, i) => ({ pt, i, act: partActionOf(pt) }))
        .filter(({ pt }) => pt.suspect)
        .sort((a, b) => partPriority(b.pt) - partPriority(a.pt) || b.pt.verts - a.pt.verts);
      if (sus.length) {
        const counts = {};
        for (const { act } of sus) counts[act.label] = (counts[act.label] || 0) + 1;
        const countText = PART_ACTION_LABELS
          .filter(k => counts[k]).map(k => `${k} ${counts[k]}`).join(' · ');
        const regenLabel = PART_ACTION_LABELS[0];   // 处置序第一位 = 回生成端（rank 最高），别在此写死标签
        const regen = counts[regenLabel] || 0;
        items.push(`<div style="margin-bottom:6px"><b style="color:#ffb347">${esc(p.name)}</b>
          可疑 ${sus.length}/${p.full.parts.length} 件：${countText}<br>
          ${regen ? `<b>「${esc(regenLabel)}」判据命中 ${regen} 件</b>——判据候选，不等于必须重生成；先看 3D/渲染是否真缺件。`
                  : `<b>没有命中${esc(regenLabel)}的件</b>（负体积/非流形本地修，薄壳属正常）。`}</div>`);
      } else {
        items.push(`<div style="margin-bottom:6px"><b style="color:#7bd88f">${esc(p.name)}</b>：无可疑件（拓扑健康）。
          下一步按形态分流：单网格零 UV 走 S4a 网页展 UV（Save 后导出），拆分件走 S4b→S5a 贴图（119/s3.5-uv）。</div>`);
      }
    }
    if (per.some(p => p.full?.parts?.some(pt => pt.suspect))) {
      items.push(`<div style="color:var(--dim);font-size:11px;margin:2px 0 6px">
        逐件处置清单（件号 / 顶点 / 拓扑 / 判据 / 处置）已按「处置×规模」排序，在「分件预期」tab 的完整表格里；件号与 3D 点选同号。</div>
        <button type="button" id="btnAdviceToParts" class="chipbtn" style="background:#2b3948;color:#9fc0e8;
          border:1px solid #3a4656;border-radius:5px;padding:4px 10px;cursor:pointer;font-size:11px">📋 去分件预期看逐件处置清单 ↗</button>`);
    }
    if (dd) {
      const [va, vb] = per.map(p => p.full).filter(Boolean);
      if (va && vb && va.parts && vb.parts && va.parts.length !== vb.parts.length) {
        items.push(`<div class="guide" style="margin-top:4px">⚖ 件数 ${va.parts.length} vs ${vb.parts.length}：
          <b>设计级变体</b>（119 §五：缺件只在多变体对比里现形）——逐件页并排看件清单，确认是省件还是缺件。</div>`);
      }
      const { worse, stale } = diffWorse(dd);
      if (worse.length) {
        items.push(`<div style="color:var(--dim); font-size:11px; margin-top:4px">⚖ 拓扑级：${worse.map(m => esc(m.label) + ' ' + (m.delta > 0 ? '+' : '') + m.delta).join('、')}
          → ${dd.same_topology ? '同拓扑下比焊接健康，恶化侧优先淘汰' : '拓扑不同，别逐行硬比，看件清单趋势'}</div>`);
      }
      if (stale.length) {
        items.push(`<div style="color:var(--dim);font-size:11px">⚖ ${stale.length} 项换了口径（薄片块=按厚度重算），这份旧 Δ 不比它们。</div>`);
      }
      if (va && vb && va.parts && vb.parts) {
        const [pa, pb] = [va, vb].map(r => {
          const bb = r.parts.map(p => p.bbox);
          const lo = [0, 2, 4].map(k => Math.min(...bb.map(b => b[k])));
          const hi = [1, 3, 5].map(k => Math.max(...bb.map(b => b[k])));
          return { parts: r.parts, diag: Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) };
        });
        const cen = p => [(p.bbox[0] + p.bbox[1]) / 2, (p.bbox[2] + p.bbox[3]) / 2, (p.bbox[4] + p.bbox[5]) / 2];
        const matched = [];
        const usedB = new Set();
        for (const x of pa.parts) {
          const cx = cen(x);
          let best = null;
          let bd = Infinity;
          pb.parts.forEach((y, j) => {
            if (usedB.has(j)) return;
            const cy = cen(y);
            const d = Math.hypot(cx[0] - cy[0], cx[1] - cy[1], cx[2] - cy[2]);
            if (d < bd) { bd = d; best = j; }
          });
          // best 在 forEach 闭包里赋值，TS 的控制流 narrowing 跨不过回调；落成局部 const
          // 再判空，`pb.parts[best]` 才不会把 null 当索引（doctor/viewer_types）。
          const pick = best;
          if (pick !== null && bd <= pa.diag * 0.08) { usedB.add(pick); matched.push([x, pb.parts[pick]]); }
          else matched.push([x, null]);
        }
        const drows = matched.map(([x, y], i) => {
          if (!y) return `<tr><td>#${i}</td><td>${x.verts.toLocaleString()}</td><td>—</td><td colspan="2" style="color:#ffb347">B 侧无对齐件（疑似缺件/改造）</td></tr>`;
          const dh = +(y.hole_ratio - x.hole_ratio).toFixed(2);
          const bad = dh > 0.1;
          return `<tr><td>#${i}</td><td>${x.verts.toLocaleString()}</td><td>${y.verts.toLocaleString()}</td>
            <td style="color:${bad ? '#ff8c42' : 'var(--dim)'}">${dh > 0 ? '+' : ''}${dh}</td>
            <td>${esc([x.suspect, y.suspect, (x.vol_na || y.vol_na) ? '体积不适用' : ''].filter(Boolean).join(' ').trim() || '✓')}</td></tr>`;
        }).join('');
        const unB = pb.parts.length - usedB.size;
        items.push(`<details style="margin-top:4px"><summary style="cursor:pointer; font-size:12px">件级Δ（A→B 质心对齐，hole_ratio 增量）</summary>
          <table class="pt" style="margin-top:4px"><tr><th scope="col">件</th><th scope="col">A顶点</th><th scope="col">B顶点</th><th scope="col">Δ碎裂</th><th scope="col">标记</th></tr>${drows}</table>
          ${unB ? `<div style="color:#ffb347; font-size:11px">B 多出 ${unB} 件未对齐（新增件）</div>` : ''}
          <div style="color:var(--dim); font-size:10px; margin-top:2px">逐顶点位移不做：各版顶点序不对齐，比了是噪声（docs/152）。</div></details>`);
      }
    }
    items.push(`<div style="color:var(--dim); font-size:11px; margin-top:6px; border-top:1px solid var(--line); padding-top:4px">
      💡 进入绑骨前：贴图由生成端/S5a 提供；单网格零 UV 走 S4a 网页展 UV（Save 后导出），拆分件走 S4b→S5a（602/730）；贴图要单图集 + 三角面（docs/116）。
      本面板只组装探针现成读数，判据全文见 docs/119。</div>`);
    return `<div style="color:#fff; font-size:13px; margin-bottom:4px">🧭 下一步建议（119 口径）</div>${items.join('')}`;
  }

  return { renderVariantSelection, renderVariantDiff, renderRedrawCandidates, renderVariantAdvice };
}