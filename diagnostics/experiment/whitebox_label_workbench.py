# -*- coding: utf-8 -*-
"""whitebox_label_workbench.py — 白模候选人工标注工作台（本地只读证据 + 标注导出）。

    python diagnostics/experiment/whitebox_label_workbench.py \
        --sheet out/白模候选证据标注表.json \
        --manifest out/shots/manifest.json \
        --out out/annotations.json [--port 8765]

在 http://127.0.0.1:<port>/ 打开单页工作台：
- 左侧候选列表（按规则/状态筛选）；中间 A+B/A/B/CONTEXT 截图与几何读数；
- 右侧 T/A/?、标注依据、标注人、复核人、复核状态；保存即写 `--out` JSON；
- 导出 JSON 与 `whitebox_label_sheet.py --labels` 直接兼容，保留 candidate_ref、
  candidate_id、source_mesh_sha256、evidence_grade，旧资产/旧面序的旧标注不会被误计分。
- 独立复核：首轮 pending 的判读保存为 `annotator_label`；复核人判读不同时禁止直接
  `reviewed`（返回 409），必须记 `needs_recheck` 保留双方标签，供 P2 一致性与仲裁使用。

只读标注表、manifest 与截图；只写 --out；不修改资产、生产规则与阈值。
"""

from __future__ import annotations

import argparse
import json
import os as _boot_os
import sys as _boot_sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _ROOT)

from proc_io import ensure_utf8_stdio, read_json, write_json  # noqa: E402
from diagnostics.experiment.whitebox_label_sheet import (  # noqa: E402
    BURIAL_SCAN_GAP_NOTE, buried_readout, buried_scan_gaps, candidate_annotation_state,
    target_shell_review_issue)

VALID_LABELS = ("T", "A", "?")
REVIEW_STATUSES = ("pending", "reviewed", "needs_recheck")
IMAGE_KEYS = ("local_png", "local_a_png", "local_b_png", "context_png",
              "zoom_a_png", "zoom_b_png")


def _now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load_workbench(sheet_path, manifest_path, out_path):
    """合并标注表身份字段与 manifest 截图，返回工作台状态。"""
    sheet = read_json(sheet_path, default={})
    manifest = read_json(manifest_path, default={})
    items = {}
    asset_sha = {}
    for a in sheet.get("assets") or []:
        sha = a.get("source_mesh_sha256") or (a.get("face_order") or {}).get("source_sha256")
        for it in a.get("items") or []:
            items[it.get("id")] = it
            asset_sha[it.get("id")] = sha
    base_dir = Path(manifest_path).resolve().parent
    candidates, images = [], {}
    for c in manifest.get("candidates") or []:
        cid = c.get("id")
        src = items.get(cid) or {}
        manifest_sha = (c.get("source_mesh_sha256")
                        or (c.get("face_order") or {}).get("source_sha256"))
        sheet_sha = src.get("source_mesh_sha256") or asset_sha.get(cid)
        manifest_ref = c.get("candidate_ref")
        sheet_ref = src.get("candidate_ref")
        reasons = []
        if manifest_ref and sheet_ref and manifest_ref != sheet_ref:
            reasons.append("candidate_ref_mismatch")
        if manifest_sha and sheet_sha and manifest_sha != sheet_sha:
            reasons.append("source_mesh_sha256_mismatch")
        order_sha = (c.get("face_order") or {}).get("source_sha256")
        if order_sha and manifest_sha and order_sha != manifest_sha:
            reasons.append("face_order_source_mismatch")
        sha = manifest_sha or sheet_sha
        cref = manifest_ref or sheet_ref
        if reasons:
            identity_state = "IDENTITY_REJECTED"
        elif (not c.get("identity_verified") or not manifest_ref or not sheet_ref
              or not manifest_sha or not sheet_sha):
            identity_state = "UNVERIFIED"
        else:
            identity_state = "VERIFIED"
        views = {}
        for key in IMAGE_KEYS:
            rel = c.get(key)
            if not rel:
                continue
            path = (base_dir / rel).resolve()
            try:
                path.relative_to(base_dir)
            except ValueError:
                continue
            if not path.is_file():
                continue
            images[rel] = path
            views[key] = "shots/" + rel
        description = list(c.get("description") or [])
        if c.get("rule") == "BURIED_SHEET":
            reading = buried_readout({**src, "rule": "BURIED_SHEET"})
            if reading not in description:
                description.insert(0, reading)
        candidates.append({
            "id": cid, "rule": c.get("rule"), "asset": c.get("asset"),
            "candidate_ref": cref, "source_mesh_sha256": sha,
            "evidence_grade": c.get("evidence_grade") or src.get("evidence_grade"),
            "evidence_grade_detail": c.get("evidence_grade_detail") or "",
            "anchor": c.get("anchor"), "local_radius": c.get("local_radius"),
            "face_a": c.get("face_a"), "face_b": c.get("face_b"),
            "part_a": c.get("part_a"), "part_b": c.get("part_b"),
            "part": c.get("part"), "source_part": c.get("source_part"),
            "target_shell": c.get("target_shell"), "parts": c.get("parts"),
            "pen_mm": c.get("pen_mm"), "out_mm": c.get("out_mm"),
            "gap_mm": c.get("gap_mm"), "fraction": c.get("fraction"),
            "target_shell_audit": src.get("target_shell_audit"),
            "description": description,
            "views": views, "identity_verified": bool(c.get("identity_verified")),
            "identity_state": identity_state, "identity_reasons": reasons,
        })
    annotations = read_json(out_path, default={}) if Path(out_path).is_file() else {}
    return {
        "sheet": str(sheet_path), "manifest": str(manifest_path),
        "out": str(out_path), "triangulation_rev": sheet.get("triangulation_rev"),
        "candidates": candidates, "annotations": annotations,
        "buried_scan_gaps": buried_scan_gaps(sheet), "buried_scan_gap_note": BURIAL_SCAN_GAP_NOTE,
    }, images


def _annotation_state(cand, rec):
    if rec is None:
        return "UNLABELED"
    if (cand.get("identity_state") != "VERIFIED" or not isinstance(rec, dict)
            or rec.get("candidate_ref") != cand.get("candidate_ref")
            or rec.get("source_mesh_sha256") not in (None, cand.get("source_mesh_sha256"))):
        return "UNVERIFIED"
    return candidate_annotation_state(cand, rec)


def _summary(state):
    ann = state["annotations"]
    counts = {"total": len(state["candidates"]),
              "verified": 0, "pending": 0, "needs_recheck": 0, "unverified": 0,
              "unlabeled": 0, "T": 0, "A": 0, "?": 0}
    for c in state["candidates"]:
        rec = ann.get(c["id"])
        if rec is None:
            counts["unlabeled"] += 1
            continue
        state_name = _annotation_state(c, rec)
        key = {"VERIFIED": "verified", "PENDING": "pending",
               "NEEDS_RECHECK": "needs_recheck"}.get(state_name, "unverified")
        counts[key] += 1
        if state_name == "VERIFIED":
            lbl = rec.get("label")
            if lbl in VALID_LABELS:
                counts[lbl] += 1
    return counts


def state_payload(state):
    """GET /api/state：给每条候选带上当前标注与生命周期分类，便于筛选/进度统计。"""
    ann = state["annotations"]
    candidates = []
    for c in state["candidates"]:
        rec = ann.get(c["id"])
        cls = _annotation_state(c, rec)
        candidates.append(dict(c, classification=cls, annotation=rec))
    return dict(state, candidates=candidates, counts=_summary(state))


def apply_annotation(state, payload, images):
    """校验并写入单条标注；返回 (status_code, response_dict)。"""
    if not isinstance(payload, dict):
        return 400, {"ok": False, "error": "body must be object"}
    cid = payload.get("id")
    cand = next((c for c in state["candidates"] if c["id"] == cid), None)
    if cand is None:
        return 404, {"ok": False, "error": "unknown candidate id"}
    label = payload.get("label")
    if label not in VALID_LABELS:
        return 400, {"ok": False, "error": "label must be T, A or ?"}
    if cand.get("identity_state") != "VERIFIED":
        return 409, {"ok": False, "error": "candidate identity not verified: %s %s" % (
            cand.get("identity_state"), ",".join(cand.get("identity_reasons") or []))}
    status = payload.get("review_status") or "pending"
    if status not in REVIEW_STATUSES:
        return 400, {"ok": False, "error": "invalid review_status"}
    annotator = str(payload.get("annotator") or "").strip()
    reviewer = str(payload.get("reviewer") or "").strip()
    if not annotator:
        return 400, {"ok": False, "error": "annotator required"}
    if status == "reviewed":
        issue = target_shell_review_issue(cand)
        if issue:
            return 409, {"ok": False, "error": "参考壳未核验；请保存为待复核：" + issue}
        if not reviewer:
            return 400, {"ok": False, "error": "reviewed requires independent reviewer"}
        if annotator.casefold() == reviewer.casefold():
            return 400, {"ok": False, "error": "reviewer must differ from annotator"}
    prev = state["annotations"].get(cid)
    prev = prev if (isinstance(prev, dict) and prev.get("candidate_ref") == cand["candidate_ref"]) else {}
    prev_same_annotator = (str(prev.get("annotator") or "").strip().casefold()
                           == annotator.casefold())
    annotator_label = ""
    if prev_same_annotator:
        if prev.get("annotator_label") in VALID_LABELS:
            annotator_label = prev["annotator_label"]
        elif (prev.get("label") in VALID_LABELS
              and prev.get("review_status") in ("pending", "needs_recheck")):
            annotator_label = prev["label"]
    if status == "pending" and not reviewer:
        annotator_label = label
    reviewer_label = label if reviewer and status in ("reviewed", "needs_recheck") else ""
    if status == "reviewed" and annotator_label and annotator_label != label:
        return 409, {"ok": False,
                     "error": "annotator_label 与 reviewer 判读不一致；请保存为 needs_recheck 或走仲裁"}
    evidence = payload.get("evidence")
    if evidence is None:
        evidence = list(cand["views"].values())
    if not isinstance(evidence, list) or any(not isinstance(x, str) for x in evidence):
        return 400, {"ok": False, "error": "evidence must be list of strings"}
    rec = {
        "label": label,
        "candidate_ref": cand["candidate_ref"],
        "candidate_id": cid,
        "source_mesh_sha256": cand["source_mesh_sha256"],
        "evidence_grade": cand.get("evidence_grade"),
        "annotator": annotator,
        "reviewer": reviewer,
        "review_status": status,
        "annotator_label": annotator_label,
        "reviewer_label": reviewer_label,
        "reviewed_at": _now(),
        "evidence": evidence,
        "basis": str(payload.get("basis") or ""),
    }
    state["annotations"][cid] = rec
    write_json(state["out"], state["annotations"], indent=1)
    return 200, {"ok": True, "annotation": rec, "classification": candidate_annotation_state(cand, rec),
                 "counts": _summary(state)}


PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>白模候选人工标注工作台</title>
<style>
*{box-sizing:border-box}body{margin:0;font-family:"Noto Sans SC","Microsoft YaHei",sans-serif;background:#f4f6f8;color:#1d232b}
header{position:sticky;top:0;z-index:5;display:flex;gap:16px;align-items:center;justify-content:space-between;padding:10px 16px;background:#fff;border-bottom:1px solid #dce1e7}
h1{font-size:17px;margin:0}.meta{font-size:12px;color:#5b6573}.pill{display:inline-block;padding:2px 8px;border-radius:10px;background:#eef2f6;font-size:12px;margin-left:6px}
main{display:grid;grid-template-columns:310px minmax(0,1fr) 320px;gap:12px;padding:12px;height:calc(100vh - 52px)}
.panel{background:#fff;border:1px solid #dce1e7;border-radius:8px;overflow:auto}
.list{padding:8px}.filters{display:flex;flex-wrap:wrap;gap:6px;padding:8px;border-bottom:1px solid #eef1f4}
.filters button,.tabs button{border:1px solid #cbd3dc;background:#fff;border-radius:6px;padding:4px 8px;cursor:pointer;font-size:12px}
.filters button.on,.tabs button.on{background:#1f6feb;border-color:#1f6feb;color:#fff}
.cand{padding:8px;border:1px solid #e4e8ee;border-radius:6px;margin-bottom:6px;cursor:pointer;font-size:12px}
.cand.sel{border-color:#1f6feb;background:#f0f6ff}.cand .rid{font-weight:600;word-break:break-all}
.tag{display:inline-block;font-size:11px;padding:1px 6px;border-radius:4px;background:#eef2f6;margin-right:4px}
.tag.T{background:#e6f6ea;color:#18794e}.tag.A{background:#fff0e6;color:#b54708}.tag.q{background:#eef2f6;color:#475467}
.tag.VERIFIED{background:#e6f6ea;color:#18794e}.tag.PENDING{background:#fff7d6;color:#8a6100}.tag.NEEDS_RECHECK{background:#fee4e2;color:#b42318}.tag.UNVERIFIED,.tag.UNLABELED{background:#eef2f6;color:#475467}.tag.IDENTITY_REJECTED{background:#fee4e2;color:#b42318}
.filters .grp{font-size:11px;color:#667085;width:100%;margin-top:4px}.filters button{font-size:11px;padding:3px 6px}
.save:disabled{background:#98a2b3;cursor:not-allowed}
.center{display:flex;flex-direction:column;gap:8px;padding:10px}.reading{font-size:12px;line-height:1.55;color:#344054;background:#f8fafc;border:1px solid #e4e8ee;border-radius:6px;padding:8px;white-space:pre-wrap}
.tabs{display:flex;gap:6px;flex-wrap:wrap}.shotbox{flex:1;min-height:240px;display:flex;align-items:center;justify-content:center;background:#eef1f4;border-radius:6px;overflow:hidden}
.shotbox img{max-width:100%;max-height:100%;object-fit:contain}
.side{padding:10px}.side h2{font-size:14px;margin:0 0 8px}.labels{display:flex;gap:8px;margin:8px 0}
.labels button{flex:1;padding:8px;border:1px solid #cbd3dc;border-radius:6px;background:#fff;font-weight:700;cursor:pointer}
.labels button.on[data-l="T"]{background:#18794e;color:#fff;border-color:#18794e}
.labels button.on[data-l="A"]{background:#b54708;color:#fff;border-color:#b54708}
.labels button.on[data-l="?"]{background:#475467;color:#fff;border-color:#475467}
label{display:block;font-size:12px;color:#475467;margin:8px 0 3px}
input,textarea,select{width:100%;padding:6px 8px;border:1px solid #cbd3dc;border-radius:5px;font-size:13px;font-family:inherit}
textarea{min-height:72px;resize:vertical}.row{display:flex;gap:8px}.row>div{flex:1}
.save{margin-top:10px;width:100%;padding:9px;border:0;border-radius:6px;background:#1f6feb;color:#fff;font-weight:700;cursor:pointer}
.export{display:block;text-align:center;margin-top:8px;font-size:12px;color:#1f6feb}
.msg{font-size:12px;margin-top:6px;color:#18794e;min-height:18px}.msg.err{color:#b42318}
@media(max-width:1000px){main{grid-template-columns:1fr;height:auto}}
</style></head><body>
<header><div><h1>白模候选人工标注工作台</h1><div class="meta" id="headmeta"></div><details id="buriedscan" hidden><summary id="buriedscan-label"></summary><pre class="meta" id="buriedscan-detail" style="white-space:pre-wrap"></pre></details></div><div class="meta" id="counts"></div></header>
<main>
  <aside class="panel"><div class="filters" id="filters"></div><div class="list" id="list"></div></aside>
  <section class="panel center"><div class="reading" id="reading">请选择左侧候选</div><div class="tabs" id="tabs"></div><div class="shotbox"><img id="shot" alt="candidate shot"></div></section>
  <aside class="panel side"><h2>人工判读</h2>
    <div class="labels" id="labels"><button data-l="T">T 真缺陷</button><button data-l="A">A 合理结构</button><button data-l="?">? 证据不足</button></div>
    <label>标注依据</label><textarea id="basis" placeholder="为什么判 T / A / ?"></textarea>
    <div class="row"><div><label>标注人</label><input id="annotator"></div><div><label>复核人</label><input id="reviewer"></div></div>
    <label>复核状态（仅 reviewed 且有独立复核人时进入正式统计）</label><select id="status"><option value="pending">pending（未复核）</option><option value="reviewed">reviewed（已复核）</option><option value="needs_recheck">needs_recheck（待复核）</option></select>
    <button class="save" id="save">保存标注</button><a class="export" href="/api/export" download="whitebox_annotations.json">导出标注 JSON（兼容 --labels）</a>
    <div class="msg" id="msg"></div>
  </aside>
</main>
<script>
const S={state:null,sel:null,rule:"ALL",cls:"ALL",view:"local_png",label:null};
const $=id=>document.getElementById(id);
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
async function load(){const r=await fetch("/api/state");S.state=await r.json();render();}
function cands(){const a=S.state?.candidates||[];return a.filter(c=>{if(S.rule!=="ALL"&&c.rule!==S.rule)return false;const cls=c.classification||"UNLABELED";return S.cls==="ALL"||cls===S.cls;});}
function render(){
 const st=S.state;if(!st)return;
 $("headmeta").textContent=`${st.sheet} · 三角化 ${st.triangulation_rev||"-"} · 输出 ${st.out}`;
 const gaps=st.buried_scan_gaps||[];
 $("buriedscan").hidden=!gaps.length;
 $("buriedscan-label").textContent=`埋入扫描未验证或未记录：${gaps.length} 个资产（0 条候选不代表无埋入）`;
 $("buriedscan-detail").textContent=[st.buried_scan_gap_note,...gaps.map(g=>`${g.asset}：${g.details.join("；")}`)].join("\n");
 const cnt=st.counts||{};
 $("counts").innerHTML=`<span class="pill">总 ${cnt.total??st.candidates.length}</span><span class="pill">已复核 ${cnt.verified??0}</span><span class="pill">pending ${cnt.pending??0}</span><span class="pill">待复核 ${cnt.needs_recheck??0}</span><span class="pill">未核验 ${cnt.unverified??0}</span><span class="pill">未标 ${cnt.unlabeled??0}</span><br><span class="pill">已复核 T ${cnt.T??0}</span><span class="pill">A ${cnt.A??0}</span><span class="pill">? ${cnt["?"]??0}</span>`;
 const rules=["ALL",...Array.from(new Set(st.candidates.map(x=>x.rule)))];
 const classDefs=[["ALL","全部状态"],["UNLABELED","未标"],["PENDING","pending"],["NEEDS_RECHECK","待复核"],["VERIFIED","已复核"],["UNVERIFIED","未核验"]];
 $("filters").innerHTML=`<div class="grp">规则筛选</div>`+rules.map(r=>`<button class="${S.rule===r?"on":""}" data-r="${esc(r)}">${r==="ALL"?"全部":esc(r)}</button>`).join("")+`<div class="grp">复核状态筛选</div>`+classDefs.map(([k,t])=>`<button class="${S.cls===k?"on":""}" data-c="${k}">${t}</button>`).join("");
 document.querySelectorAll("#filters button[data-r]").forEach(b=>b.onclick=()=>{S.rule=b.dataset.r;render();});
 document.querySelectorAll("#filters button[data-c]").forEach(b=>b.onclick=()=>{S.cls=b.dataset.c;render();});
 $("list").innerHTML=cands().map(x=>{const rec=st.annotations[x.id]||{};const l=rec.label||"";const cls=x.classification||"UNLABELED";const lt=l==="?"?"q":l;const itag=x.identity_state==="VERIFIED"?"":`<span class="tag ${esc(x.identity_state)}">${esc(x.identity_state)}</span>`;return `<div class="cand ${S.sel===x.id?"sel":""}" data-id="${esc(x.id)}"><div class="rid">${esc(x.id.split("#").slice(-2).join("#"))}</div><div>${esc(x.rule)} <span class="tag">${esc(x.evidence_grade||"UNLOCATED")}</span>${l?`<span class="tag ${esc(lt)}">${esc(l)}</span>`:'<span class="tag">未标</span>'}<span class="tag ${esc(cls)}">${esc(cls)}</span>${itag}</div></div>`}).join("")||'<div class="meta">没有匹配候选</div>';
 document.querySelectorAll("#list .cand").forEach(d=>d.onclick=()=>{S.sel=d.dataset.id;render();});
 const cur=st.candidates.find(x=>x.id===S.sel);
 if(cur){
  const views=cur.views||{};const tabs=[["local_png","A+B"],["local_a_png","A 单显"],["local_b_png","B 单显"],["zoom_a_png","A 放大"],["zoom_b_png","B 放大"],["context_png","上下文"]].filter(([k])=>views[k]);
  if(!views[S.view])S.view=tabs[0]?.[0];
  $("tabs").innerHTML=tabs.map(([k,t])=>`<button class="${S.view===k?"on":""}" data-v="${k}">${t}</button>`).join("");
  document.querySelectorAll("#tabs button").forEach(b=>b.onclick=()=>{S.view=b.dataset.v;render();});
  if(views[S.view])$("shot").src=views[S.view];
  const reasons=(cur.identity_reasons||[]).join(",");
  $("reading").textContent=`候选：${cur.id}\n规则：${cur.rule}  证据等级：${cur.evidence_grade||"-"}  ${cur.evidence_grade_detail||""}\n身份：${cur.identity_state}${reasons?"（"+reasons+"）":""}  标注状态：${cur.classification}\n资产 SHA256：${cur.source_mesh_sha256||"-"}\ncandidate_ref：${cur.candidate_ref||"-"}\n读数：${(cur.description||[]).join("；")}`;
  const rec=st.annotations[cur.id]||{};S.label=rec.label||null;
  document.querySelectorAll("#labels button").forEach(b=>b.classList.toggle("on",b.dataset.l===S.label));
  if(document.activeElement?.id!=="basis")$("basis").value=rec.basis||"";
  if(document.activeElement?.id!=="annotator")$("annotator").value=rec.annotator||$("annotator").value;
  if(document.activeElement?.id!=="reviewer")$("reviewer").value=rec.reviewer||$("reviewer").value;
  $("status").value=rec.review_status||"pending";
  const ok=cur.identity_state==="VERIFIED";
  $("save").disabled=!ok;
  $("save").textContent=ok?"保存标注":"身份未通过：仅可查看，不可提交标注";
 }else{$("tabs").innerHTML="";$("shot").removeAttribute("src");$("reading").textContent="请选择左侧候选";$("save").disabled=false;$("save").textContent="保存标注";}
}
document.querySelectorAll("#labels button").forEach(b=>b.onclick=()=>{S.label=b.dataset.l;render();});
$("save").onclick=async()=>{
 if(!S.sel)return; const msg=$("msg");
 if(!S.label){msg.className="msg err";msg.textContent="请先选择 T / A / ?";return;}
 const body={id:S.sel,label:S.label,basis:$("basis").value,annotator:$("annotator").value,reviewer:$("reviewer").value,review_status:$("status").value};
 const r=await fetch("/api/annotate",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
 const j=await r.json();if(j.ok){msg.className="msg";msg.textContent=`已保存（${j.classification}）；${j.classification==="VERIFIED"?"进入正式统计":"尚未进入正式统计"}`;await load();}else{msg.className="msg err";msg.textContent=j.error||"保存失败";}
};
load();
</script></body></html>"""


def make_handler(state, images, lock):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # noqa: A003
            return

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            path = urlparse(self.path).path
            if path == "/":
                return self._send(200, PAGE, "text/html; charset=utf-8")
            if path == "/api/state":
                with lock:
                    body = json.dumps(state_payload(state), ensure_ascii=False)
                return self._send(200, body)
            if path == "/api/export":
                with lock:
                    body = json.dumps(state["annotations"], ensure_ascii=False, indent=1)
                return self._send(200, body)
            if path.startswith("/shots/"):
                rel = unquote(path[len("/shots/"):])
                p = images.get(rel)
                if p is not None:
                    return self._send(200, p.read_bytes(), "image/png")
                return self._send(404, "not found", "text/plain; charset=utf-8")
            return self._send(404, "not found", "text/plain; charset=utf-8")

        def do_POST(self):  # noqa: N802
            if urlparse(self.path).path != "/api/annotate":
                return self._send(404, json.dumps({"ok": False, "error": "not found"}))
            try:
                n = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(n).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return self._send(400, json.dumps({"ok": False, "error": "invalid json"}))
            with lock:
                code, resp = apply_annotation(state, payload, images)
            return self._send(code, json.dumps(resp, ensure_ascii=False))

    return Handler


def create_server(sheet_path, manifest_path, out_path, host="127.0.0.1", port=8765):
    state, images = load_workbench(sheet_path, manifest_path, out_path)
    lock = threading.Lock()
    server = ThreadingHTTPServer((host, int(port)), make_handler(state, images, lock))
    server.workbench_state = state
    return server


def main(argv=None):
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="白模候选人工标注工作台（本地服务）")
    ap.add_argument("--sheet", required=True, help="whitebox_label_sheet.py 输出的 JSON")
    ap.add_argument("--manifest", required=True, help="whitebox_candidate_shots.py 输出的 manifest.json")
    ap.add_argument("--out", required=True, help="标注输出 JSON（兼容 label_sheet --labels）")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args(argv)
    server = create_server(a.sheet, a.manifest, a.out, a.host, a.port)
    print("标注工作台：http://%s:%d/  （Ctrl+C 结束）" % (a.host, server.server_address[1]))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())