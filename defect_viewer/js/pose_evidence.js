/* 姿态证据四区展示：检测结果 / 保留样本 / 可定位证据 / 下一步操作。纯 DOM 文本，不拼 innerHTML。 */
const LAYERS = ["formal", "shadow", "samples", "localization", "shadow_localization"];

const POSE_EVIDENCE_NEXT_TESTID = "vw-pose-next";
const POSE_EVIDENCE_LOC_TESTID = "vw-pose-loc-btn";

function versionKind(ver) {
  const k = String((ver && ver.source_kind) || "").toLowerCase();
  if (k === "blend" || k === "glb") return k;
  const f = String((ver && ver.source_file) || "").toLowerCase();
  if (f.endsWith(".blend")) return "blend";
  if (f.endsWith(".glb")) return "glb";
  return "";
}

function shaProblem(sha) {
  if (!sha) return "missing";
  if (sha.length !== 64) return "bad_length";
  if (/[A-F]/.test(sha)) return "uppercase_not_allowed";
  if (!/^[0-9a-f]{64}$/.test(sha)) return "non_hex";
  return "";
}

export function evidenceIdentity(ev, opts = {}) {
  const a = (ev && ev.asset) || {};
  const ver = a.version || {};
  const ctxDir = opts.assetDir || "";
  const ctxId = opts.assetId || "";
  let sameAsset = null;
  if (a.dir && ctxDir) sameAsset = a.dir === ctxDir;
  else if (a.id && ctxId) sameAsset = a.id === ctxId;
  else if (a.id && ctxDir) sameAsset = a.id === ctxDir;
  const sourceSha = typeof ver.source_sha256 === "string" ? ver.source_sha256 : "";
  const kind = versionKind(ver);
  const versions = opts.versions || (opts.blendSha ? {blend: opts.blendSha} : {});
  const regSha = kind ? String(versions[kind] || "") : "";
  const prob = shaProblem(sourceSha);
  let versionMatch = null;
  let versionReason = "";
  if (prob) {
    versionReason = prob === "missing" ? "证据未绑定来源版本" : `证据来源 SHA256 无效（${prob}）`;
  } else if (!kind) {
    versionReason = "证据来源类型未知";
  } else if (!regSha) {
    versionReason = `缺少同类型登记文件（${kind}）`;
  } else {
    versionMatch = sourceSha === regSha;
    versionReason = versionMatch ? "" : `证据源 ${kind} 登记指纹不一致`;
  }
  const geoHash = typeof ver.geo_hash === "string" ? ver.geo_hash : "";
  const regGeo = typeof opts.geoHash === "string" ? opts.geoHash : "";
  let geoMatch = null;
  if (geoHash && regGeo) geoMatch = geoHash === regGeo;

  const dirText = sameAsset === true ? `资产目录：✓ ${a.dir || a.id}`
    : sameAsset === false ? `资产目录：✗ 证据属于 ${a.dir || a.id || "未知"}，当前为 ${ctxDir || ctxId || "未知"}`
    : "资产目录：未知（证据或当前资产未绑定目录 ID）";
  const sha8 = v => (v ? String(v).slice(0, 8) : "");
  const kindLabel = kind ? `（${kind}）` : "";
  const versionText = versionMatch === true ? `文件 SHA256${kindLabel}：✓ ${sha8(sourceSha)}`
    : versionMatch === false ? `文件 SHA256${kindLabel}：✗ 证据源 ${sha8(sourceSha)} ≠ 当前登记 ${sha8(regSha)}`
    : `文件 SHA256${kindLabel}：未知（${versionReason}）`;
  const geoText = geoHash
    ? (geoMatch === true ? `几何指纹：✓ ${geoHash}` : geoMatch === false
      ? `几何指纹：✗ 证据 ${geoHash} ≠ 当前 ${regGeo}`
      : `几何指纹：${geoHash}（当前未登记，无法比对）`)
    : "几何指纹：未知（证据未绑定）";
  return {
    sameAsset, versionMatch, geoMatch, kind, sourceFile: ver.source_file || "",
    sourceSha, geoHash, versionReason, dirText, versionText, geoText, assetText: dirText,
    versionTextCombined: versionText,
    ok: sameAsset === true && versionMatch === true && geoMatch !== false,
  };
}

function sampleModel(ev) {
  const list = Array.isArray(ev.samples) ? ev.samples : [];
  if (!list.length) return {state: "missing", items: [], text: "保留样本：未提供（未知）", note: "样本缺失不等于没有定位证据"};
  const items = list.map(x => typeof x === "string" ? x : JSON.stringify(x));
  return {state: "present", items, text: `保留样本：${items.length} 份`, note: "保留样本仅作复核材料，不改正式判词"};
}

function rowModel(x, i) {
  const r = {
    index: i,
    part: String(x.part || "—"), cls: String(x.class || "—"),
    p999: x.p999, bone: String(x.bone || "—"),
    deg: x.deg, deg_z: x.deg_z, spike: x.spike_rate,
    target: x.target && typeof x.target === "object" ? x.target : null,
    label: `${x.class || "—"} · ${x.part || "—"} · p99.9 ${x.p999 ?? "—"}x · ${x.bone || "—"} ${x.deg ?? "—"}°`,
  };
  r.actionLabel = `查看候选姿态 · ${r.bone} ${r.deg ?? "—"}°`;
  return r;
}

export function poseEvidenceModel(ev, opts = {}) {
  if (!ev || ev.schema !== "pose_evidence_v1") {
    return {ok: false, state: "missing", error: "未知（证据缺失或格式不支持）",
      nextAction: "下一步：补录或重新导出姿态证据", layers: []};
  }
  const formal = ev.formal || {};
  if (!formal.verdict) {
    return {ok: false, state: "partial", error: "未知（证据不完整：缺正式判词）",
      nextAction: "下一步：补跑正式门禁并重新导出证据", layers: []};
  }
  const sh = ev.shadow || {};
  const loc = Array.isArray(ev.localization) ? ev.localization : [];
  const shLoc = Array.isArray(ev.shadow_localization) ? ev.shadow_localization : [];
  const complete = !!sh.observation_only && loc.length > 0;
  const verdict = String(formal.verdict);
  const localization = loc.map(rowModel);
  const first = localization[0] || null;
  const failing = /^FAIL/i.test(verdict);
  const nextAction = first
    ? (failing ? `下一步操作：查看候选姿态并复核最坏部位（${first.part} · ${first.bone}）`
      : `下一步操作：抽查候选姿态（${first.part} · ${first.bone}）`)
    : `下一步：补跑定位证据后再${failing ? "复测修复" : "复验"}`;
  return {
    ok: true,
    state: complete ? "complete" : "partial",
    title: `${(ev.asset && (ev.asset.label || ev.asset.id)) || "未命名资产"} · 姿态证据`,
    identity: evidenceIdentity(ev, opts),
    formal: {verdict, worst: formal.worst || {}, isFormal: true, label: "检测结果（正式判词）"},
    shadow: {
      enabled: !!sh.enabled,
      observationOnly: true,
      verdict: sh.verdict_shadow ? String(sh.verdict_shadow) : null,
      mode: sh.mode ? String(sh.mode) : null,
      extraPoses: Number(sh.extra_poses || 0),
      newClassFail: Array.isArray(sh.new_class_fail) ? sh.new_class_fail.map(String) : [],
      delta: sh.delta_p999 || {},
      note: "仅观察项，不改正式判词或退出码",
    },
    samples: sampleModel(ev),
    localization,
    shadowLocalization: sh.enabled ? shLoc.map((x, i) => {
      const r = rowModel(x, i);
      r.x = x.x; r.z = x.z;
      r.label = `${r.cls} · ${r.part} · p99.9 ${r.p999 ?? "—"}x · ${r.bone} x=${x.x} z=${x.z}`;
      return r;
    }) : [],
    nextAction,
    nextTarget: first,
    layers: LAYERS,
  };
}

function el(doc, tag, text, cls) {
  const n = doc.createElement(tag);
  if (text != null) n.textContent = String(text);
  if (cls) n.className = cls;
  return n;
}

function appendWorst(doc, parent, obj) {
  const ul = el(doc, "ul", null, "pose-evidence-list");
  for (const cls of ["skin", "hair", "cloth"]) {
    const w = obj && obj[cls];
    if (!w) continue;
    const bits = [`${cls} p99.9 ${w.p999 ?? "—"}x`, `件 ${w.part || "—"}`];
    if (w.max != null) bits.push(`max ${w.max}`);
    ul.append(el(doc, "li", bits.join(" · ")));
  }
  if (!ul.children || !ul.children.length) ul.append(el(doc, "li", "无超线读数"));
  parent.append(ul);
}

function appendNext(doc, card, m, opts) {
  const canJump = !!(m.nextTarget && typeof opts.onLocate === "function");
  const nx = el(doc, canJump ? "button" : "p", m.nextAction, "pose-evidence-next");
  nx.dataset.testid = POSE_EVIDENCE_NEXT_TESTID;
  if (canJump) {
    nx.type = "button";
    nx.onclick = () => opts.onLocate(m.nextTarget, 0);
  }
  card.append(nx);
}

export function renderPoseEvidence(root, ev, opts = {}) {
  if (!root) return null;
  const doc = root.ownerDocument || (typeof document !== "undefined" ? document : null);
  if (!doc) return null;
  const m = poseEvidenceModel(ev, opts);
  const card = el(doc, "section", null, "pose-evidence evidence-card");
  card.dataset.testid = "vw-pose-evidence";
  card.setAttribute("role", "region");
  card.setAttribute("aria-label", "姿态证据四区视图");
  root.replaceChildren(card);
  if (!m.ok) {
    card.append(el(doc, "p", m.error, "pose-evidence-error"));
    appendNext(doc, card, m, {});
    return {ok: false, state: m.state, error: m.error};
  }
  card.append(el(doc, "h3", m.title, "pose-evidence-title"));
  const id = el(doc, "p", `${m.identity.dirText} ｜ ${m.identity.versionText} ｜ ${m.identity.geoText}`,
    "pose-evidence-identity" + (m.identity.ok ? "" : " warn"));
  id.dataset.testid = "vw-pose-identity";
  id.dataset.sameAsset = m.identity.sameAsset === null ? "unknown" : String(m.identity.sameAsset);
  id.dataset.versionMatch = m.identity.versionMatch === null ? "unknown" : String(m.identity.versionMatch);
  card.append(id);

  /* ① 检测结果：正式判词 + 影子观察（权威性分开） */
  const formal = el(doc, "div", null, "pose-evidence-layer");
  formal.dataset.testid = "vw-pose-formal";
  formal.dataset.layer = "detection";
  formal.append(el(doc, "h4", m.formal.label || "检测结果（正式判词）"));
  formal.append(el(doc, "p", `正式判词：${m.formal.verdict}`, "pose-evidence-verdict"));
  appendWorst(doc, formal, m.formal.worst);
  const sh = el(doc, "div", null, "pose-evidence-shadow");
  sh.dataset.testid = "vw-pose-shadow";
  sh.dataset.layer = "shadow";
  sh.append(el(doc, "h4", "影子观察（不参与判词）"));
  if (m.shadow.enabled) {
    sh.append(el(doc, "p", `影子判词：${m.shadow.verdict || "—"} · 策略 ${m.shadow.mode || "—"} · 额外姿态 ${m.shadow.extraPoses}`));
    sh.append(el(doc, "p", `新增失败类别（仅观察）：${m.shadow.newClassFail.length ? m.shadow.newClassFail.join("、") : "无"}`));
    sh.append(el(doc, "p", m.shadow.note, "pose-evidence-note"));
  } else {
    sh.append(el(doc, "p", "影子模式未开启（默认关闭）", "pose-evidence-note"));
  }
  formal.append(sh);
  card.append(formal);

  /* ② 保留样本：独立区域，缺样本明确未知，不与定位证据混在一起 */
  const samples = el(doc, "div", null, "pose-evidence-layer");
  samples.dataset.testid = "vw-pose-samples";
  samples.dataset.layer = "samples";
  samples.append(el(doc, "h4", "保留样本"));
  samples.append(el(doc, "p", m.samples.text, "pose-evidence-note"));
  if (m.samples.items.length) {
    const sul = el(doc, "ul", null, "pose-evidence-list");
    for (const s of m.samples.items) sul.append(el(doc, "li", s));
    samples.append(sul);
  } else {
    samples.append(el(doc, "p", m.samples.note, "pose-evidence-note"));
  }
  card.append(samples);

  /* ③ 报告定位读数保持可读，3D 候选不是原报告证据。 */
  const loc = el(doc, "div", null, "pose-evidence-layer");
  loc.dataset.testid = "vw-pose-localization";
  loc.dataset.layer = "localization";
  loc.append(el(doc, "h4", "报告定位读数（可在 3D 查看候选，不是同版定位）"));
  const ul = el(doc, "ul", null, "pose-evidence-list");
  m.localization.forEach((r, i) => {
    const li = el(doc, "li");
    const btn = el(doc, "button", r.actionLabel, "pose-evidence-loc");
    btn.type = "button";
    btn.dataset.testid = POSE_EVIDENCE_LOC_TESTID;
    btn.dataset.index = String(i);
    btn.dataset.part = r.part;
    btn.dataset.bone = r.bone;
    btn.setAttribute("aria-label", `${r.actionLabel}，读数 ${r.label}`);
    btn.onclick = () => opts.onLocate?.(r, i);
    li.append(btn);
    ul.append(li);
  });
  if (!m.localization.length) ul.append(el(doc, "li", "未知（证据缺失：无定位读数）"));
  loc.append(ul);
  if (m.shadowLocalization.length) {
    loc.append(el(doc, "p", "影子定位（仅观察）："));
    const ul2 = el(doc, "ul", null, "pose-evidence-list");
    for (const r of m.shadowLocalization) ul2.append(el(doc, "li", r.label));
    loc.append(ul2);
  }
  card.append(loc);

  /* ④ 下一步操作：可直接进入定位流程 */
  appendNext(doc, card, m, opts);
  return {ok: true, state: m.state, identity: m.identity, model: m};
}
