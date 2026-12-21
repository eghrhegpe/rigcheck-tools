/* 姿态证据三层展示：正式判词 / 影子观察 / 定位证据。纯 DOM 文本，不拼 innerHTML。 */
const LAYERS = ["formal", "shadow", "localization", "shadow_localization"];

const POSE_EVIDENCE_NEXT_TESTID = "vw-pose-next";

export function poseEvidenceModel(ev) {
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
  return {
    ok: true,
    state: complete ? "complete" : "partial",
    title: `${(ev.asset && (ev.asset.label || ev.asset.id)) || "未命名资产"} · 姿态证据`,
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
    localization: loc.map(x => ({
      part: String(x.part || "—"), cls: String(x.class || "—"),
      p999: x.p999, bone: String(x.bone || "—"), deg: x.deg,
      spike: x.spike_rate,
    })),
    shadowLocalization: sh.enabled ? shLoc.map(x => ({
      part: String(x.part || "—"), cls: String(x.class || "—"),
      p999: x.p999, bone: String(x.bone || "—"), x: x.x, z: x.z,
    })) : [],
    samples: "保留样本：未提供（未知）",
    nextAction: /^FAIL/i.test(verdict)
      ? "下一步：查看定位证据并复测修复" : "下一步：抽查定位读数并复验",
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

export function renderPoseEvidence(root, ev) {
  if (!root) return null;
  const doc = root.ownerDocument || (typeof document !== "undefined" ? document : null);
  if (!doc) return null;
  const m = poseEvidenceModel(ev);
  const card = el(doc, "section", null, "pose-evidence evidence-card");
  card.dataset.testid = "vw-pose-evidence";
  card.setAttribute("role", "region");
  card.setAttribute("aria-label", "姿态证据三层视图");
  root.replaceChildren(card);
  if (!m.ok) {
    card.append(el(doc, "p", m.error, "pose-evidence-error"));
    const nx = el(doc, "p", m.nextAction, "pose-evidence-next");
    nx.dataset.testid = POSE_EVIDENCE_NEXT_TESTID;
    card.append(nx);
    return {ok: false, state: m.state, error: m.error};
  }
  card.append(el(doc, "h3", m.title, "pose-evidence-title"));
  const formal = el(doc, "div", null, "pose-evidence-layer");
  formal.dataset.testid = "vw-pose-formal";
  formal.dataset.layer = "formal";
  formal.append(el(doc, "h4", m.formal.label || "正式判词（门禁权威）"));
  formal.append(el(doc, "p", `正式判词：${m.formal.verdict}`, "pose-evidence-verdict"));
  appendWorst(doc, formal, m.formal.worst);
  card.append(formal);

  const sh = el(doc, "div", null, "pose-evidence-layer");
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
  card.append(sh);

  const loc = el(doc, "div", null, "pose-evidence-layer");
  loc.dataset.testid = "vw-pose-localization";
  loc.dataset.layer = "localization";
  loc.append(el(doc, "h4", "定位证据（最坏部位）"));
  const ul = el(doc, "ul", null, "pose-evidence-list");
  for (const r of m.localization) {
    ul.append(el(doc, "li", `${r.cls} · ${r.part} · p99.9 ${r.p999 ?? "—"}x · ${r.bone} ${r.deg ?? "—"}°`));
  }
  if (!m.localization.length) ul.append(el(doc, "li", "未知（证据缺失：无定位读数）"));
  loc.append(ul);
  loc.append(el(doc, "p", m.samples, "pose-evidence-note"));
  if (m.shadowLocalization.length) {
    loc.append(el(doc, "p", "影子定位（仅观察）："));
    const ul2 = el(doc, "ul", null, "pose-evidence-list");
    for (const r of m.shadowLocalization) {
      ul2.append(el(doc, "li", `${r.cls} · ${r.part} · p99.9 ${r.p999 ?? "—"}x · ${r.bone} x=${r.x} z=${r.z}`));
    }
    loc.append(ul2);
  }
  card.append(loc);
  const nx = el(doc, "p", m.nextAction, "pose-evidence-next");
  nx.dataset.testid = POSE_EVIDENCE_NEXT_TESTID;
  card.append(nx);
  return {ok: true, state: m.state, model: m};
}
