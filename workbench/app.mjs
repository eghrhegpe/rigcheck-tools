import {result, execution, strongest, primaryEvidence, hasFinding, workbenchViewerRef, finding as labelFinding, evidenceCardModel, renderEvidenceCard, g1CardReadout} from "./semantics.mjs";
const el=(id)=>document.getElementById(id);
const txt=(id,value)=>{el(id).textContent=value};
const modes=["summary","compare","uv","evidence"];
const routes=[["summaryLink","summary"],["compareLink","compare"],["uvLink","uv"]];
let data,groups;
const group=(r)=>r.asset+"｜"+r.name;
const machine=(r,code)=>r.checks[code]?.exec==="OK"?r.checks[code]:null;
const priority=strongest;
const depth=(r)=>{const c=machine(r,"SELF_INTERSECT");const v=c?.evidence?.[0]?.depth_mm;return typeof v==="number"&&Number.isFinite(v)?v.toFixed(2)+" mm": "未记录";};
const href=(r,mode="summary",finding)=>"#"+new URLSearchParams({case:r.key,...(mode==="summary"?{}:{view:mode}),...(finding?{finding}:{})});
function add(parent,tag,value,className){const n=document.createElement(tag);n.textContent=value;if(className)n.className=className;parent.append(n);return n;}
function link(parent,word,url){const n=add(parent,"a",word);n.href=url;return n;}
function opts(select,items,value){select.replaceChildren();for(const [key,label] of items){const o=new Option(label,key);select.add(o);}select.value=value;}
const route=()=>new URLSearchParams(location.hash.slice(1));
function fail(reason){el("case").hidden=true;el("error").hidden=false;txt("error",reason);}
function sourceNotes(body,r){add(body,"p","报告版本 "+(r.rev??"未记录")+" · 模型 "+r.model+" · 源件指纹 "+r.source_tag,"muted");}
function panel(r,mode,finding){
 const body=el("body");body.replaceChildren();el("panel").hidden=mode==="summary";if(mode==="summary")return;
 const desc=(title)=>txt("detailTitle",r.version+" · "+title);
 if(mode==="compare"){
  desc("同一服装的版本对比");add(body,"p","比较读数，不重新判定哪个版本通过。","muted");
  const ul=add(body,"ul","","list");
  for(const x of groups.get(group(r))){const li=add(ul,"li","","compare");
   link(li,x.version,href(x,"evidence",priority(x)));
   add(li,"span","穿模 "+depth(x));add(li,"span","焊后 "+(x.readout.after??"未记录")+" · "+result(x.verdict).text);}
 }else if(mode==="uv"){
  desc("UV 前置与核验状态");
  const u=r.checks.UV_ABSENT;
  add(body,"p",u?u.detail+"（"+(u.exec==="SKIPPED"?"报告标为跳过":u.exec??"验证状态未记录")+"）":"此 G1 报告未记录 UV 缺失项，不能据此断定已验证。");
  add(body,"p","此页没有该版本的 G2 判词；G1 与 G2 的结论不互相替代。");
  if(r.verdict==="BLOCKED")add(body,"p","先处理当前 G1 阻断；不从本页启动或写回 UV 实验。");
  link(body,"回到本版本的证据",href(r,"evidence",priority(r)));
 }else if(mode==="evidence"){
  desc(finding==="report"?"原始报告":labelFinding(finding).label+" · 报告分项");
  const c=r.checks[finding]; const nav=add(body,"div","","split");
  for(const code of Object.keys(r.checks))if(hasFinding(r,code))link(nav,labelFinding(code).label,href(r,"evidence",code));
  if(c){const badges=add(body,"div","","badges");badge(add(badges,"span","","status"),"报告分项",result(c.level));badge(add(badges,"span","","status"),"证据",execution(c.exec));
   add(body,"p",c.detail??"未记录详细读数");if(c.action)add(body,"p",c.action);
   if(c.level==="BLOCKED"&&c.exec!=="OK")add(body,"p","未取得可用的实测结论；原报告阻断仍有效。","muted");
   if(finding==="SELF_INTERSECT"&&c.exec==="OK"&&Array.isArray(c.evidence)&&c.evidence.length){const ul=add(body,"ul","","list");for(const e of c.evidence.slice(0,5)){
    add(ul,"li","面 "+e.face_a+" / "+e.face_b+" · "+e.depth_mm+" mm"+(Array.isArray(e.position)?" · "+e.position.join(", "):""));
   }add(body,"p","仅展示报告保留的证据样本，不代表全部发现。","muted");}
  }
  if(c&&!workbenchViewerRef(r,finding))
   add(body,"p","此分项没有可直达的同版定位凭证，请查阅原始报告。","muted");
 }
 sourceNotes(body,r);
}
function badge(node,label,item){
 node.textContent=label+"："+item.text;
 node.dataset.tone=item.tone;
}
function renderPreview(r){
 const previous=el("mesh");
 const img=previous.cloneNode(false);
 img.removeAttribute("src");img.alt="";img.hidden=true;previous.replaceWith(img);
 const empty=el("noMesh");
 empty.hidden=false;
 empty.textContent=r.preview?"正在加载同版本白模预览…":"无已核验的同版本预览，可直接查看报告。";
 const panel=el("previewPanel"), note=el("previewNote");
 panel.hidden=!r.preview; panel.parentNode.classList.toggle("no-preview",!r.preview);
 note.hidden=!!r.preview;note.textContent="无已核验的同版白模预览，报告仍可查看。";
 if(!r.preview)return;
 img.addEventListener("error",()=>{
  if(el("mesh")!==img)return;
  panel.hidden=true;panel.parentNode.classList.add("no-preview");note.hidden=false;
  note.textContent="同版白模预览加载失败，报告仍可查看。";
 },{once:true});
 img.addEventListener("load",()=>{
  if(el("mesh")!==img)return;
  img.hidden=false;empty.hidden=true;
 },{once:true});
 img.alt=r.name+" "+r.version+" 白模预览";
 img.src=new URL(r.preview,import.meta.url);
}
function render(){
 const q=route(),key=q.get("case"),mode=q.get("view")||"summary",finding=q.get("finding");
 const r=key?data.cases.find(x=>x.key===key):!location.hash?data.cases[0]:undefined;
 const valid=r&&modes.includes(mode)&&(mode==="evidence"?finding==="report"||hasFinding(r,finding):!finding);
 if(!valid){fail("没有找到这个版本或证据。请重新选择资产与版本；不会自动替换成其他报告。");return;}
 el("error").hidden=true;el("case").hidden=false;
 opts(el("group"),Array.from(groups,([k,v])=>[k,v[0].name]),group(r));
 opts(el("version"),groups.get(group(r)).map(x=>[x.key,x.version]),r.key);
 const next=priority(r), presentation=labelFinding(next);
 badge(el("verdict"),"G1 判词",result(r.verdict));
 const state=primaryEvidence(next,r.checks[next]?.exec);
 el("evidenceStatus").hidden=!state;
 if(state)badge(el("evidenceStatus"),"主项证据",state);
 txt("name",r.name+" · "+r.version);
 txt("next",presentation.title);
 txt("summary",r.checks[next]?.detail?.split("；")[0]??"总判词来自原报告；当前摘要没有定位到可直接处理的实测项。");
 txt("depth",depth(r));txt("weld",r.readout.after??"未记录");
 const markers = new Map();
 for(const c of r.structure){const state=execution(c.exec).text;markers.set(state,(markers.get(state)??0)+1);}
 txt("struct",markers.size?"结构分项："+Array.from(markers,([state,n])=>state+" "+n+" 项").join(" · "):"结构分项未记录");
 txt("primary",presentation.cta);el("primary").href=href(r,"evidence",next);el("source").href=r.source;
 const code=mode==="evidence"?finding:next;
 const check=r.checks[code], ref=workbenchViewerRef(r,code);
 const compact=!!check&&code===next;
 el("name").hidden=el("primaryFinding").hidden=compact;
 el("evidenceStatus").hidden=compact||!state;
 const card=el("evidenceCard");
 card.hidden=!check;
 el("primary").classList.toggle("primary",!(ref&&check?.exec==="OK"));
 if(check){
  const m=evidenceCardModel({asset:r.name+" · "+r.version,code,level:check.level,
   exec:check.exec,location:ref?"handoff":null});
  const a=ref&&m.action?document.createElement("a"):null;
  if(a){a.href=ref.href;a.textContent=m.action;a.target="_blank";a.rel="noopener noreferrer";}
  const g1=code==="SELF_INTERSECT"?g1CardReadout(check):null;
  renderEvidenceCard(card,m,a,g1?g1.report:check.detail?.split("；")[0],[g1?.samples]);
  if(a)a.title="需在运行本机 Viewer 的设备打开";
 }
 renderPreview(r);
 for(const [id,m] of routes){const a=el(id);a.href=href(r,m);if(m===mode)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current");}
 panel(r,mode,finding);
}
try{
 const response=await fetch(new URL("./snapshot.json",import.meta.url));
 if(!response.ok)throw Error("HTTP "+response.status);
 data=await response.json();
 if(data.schema!==1||!Array.isArray(data.cases)||!data.cases.length)throw Error("snapshot");
 groups=new Map();for(const r of data.cases){const g=group(r);if(!groups.has(g))groups.set(g,[]);groups.get(g).push(r);}
 txt("stamp","账仓 "+data.revision.slice(0,8)+" · 只读");
 opts(el("group"),Array.from(groups,([k,v])=>[k,v[0].name]),group(data.cases[0]));
 opts(el("version"),groups.get(group(data.cases[0])).map(x=>[x.key,x.version]),data.cases[0].key);
 el("group").addEventListener("change",()=>{const r=groups.get(el("group").value)?.[0];if(r)location.hash=href(r);});
 el("version").addEventListener("change",()=>{const r=data.cases.find(x=>x.key===el("version").value);if(r)location.hash=href(r);});
 window.addEventListener("hashchange",()=>{render();if(!el("panel").hidden&&!el("case").hidden)el("detailTitle").focus();});
 render();
}catch(e){
 el("group").disabled=el("version").disabled=true;
 fail("没有可读的报告快照。请先构建并用静态服务器打开网页；不会把缺数据当成通过。");
}
