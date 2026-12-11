"use strict";
const $ = id => document.getElementById(id);
let catalog, state = {runs: [], active: null}, lastState = "", previousProvider;
let quantizations = new Map(), discoveryVersion = 0;
let modelEfforts={}, modelNames={};
const effortLabel=value=>({default:"Standard",none:"Off",xhigh:"XHigh"}[value] || value.charAt(0).toUpperCase()+value.slice(1));
const models = {}, states = {queued:"Wartet", running:"Läuft", stopping:"Stoppt", completed:"Fertig", partial:"Teilweise", error:"Fehler", unsupported:"Nicht verfügbar", skipped:"Übersprungen", cancelled:"Gestoppt", interrupted:"Unterbrochen"};
const number = (v, digits=1) => v == null ? "–" : v.toLocaleString("de-DE", {maximumFractionDigits:digits});
const pct = v => v == null ? "–" : number(v * 100) + " %";
const escape = text => String(text ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const chip = status => '<span class="chip ' + escape(status) + '">' + escape(states[status] || status) + '</span>';
const date = value => new Date(value).toLocaleString("de-DE");
function message(text=""){ $("alert").textContent=text; $("alert").hidden=!text; }
async function api(path, body){
  const res = await fetch(path, body === undefined ? {} : {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
  const data = await res.json();
  if(!res.ok) throw Error(data.error || "Serverfehler");
  return data;
}
function view(){
  const showResults=location.hash === "#ergebnisse";
  $("config").hidden=showResults; $("results").hidden=!showResults;
  $("navConfig").classList.toggle("current",!showResults); $("navResults").classList.toggle("current",showResults);
}
function options(select, pairs){select.replaceChildren(...pairs.map(([value,label])=>new Option(label,value)));}
function syncEffort(){
  const typed=$("model").value.trim().toLowerCase();
  const field=$("effort"), identity=$("provider").value+"/"+typed;
  const previous=field.dataset.identity===identity ? field.value : "";
  const id=Object.keys(modelEfforts).find(key=>key.toLowerCase()===typed || modelNames[key]?.toLowerCase()===typed);
  const supported=id ? modelEfforts[id] : null;
  const levels=supported ?? (catalog.efforts || []).filter(v=>v!=="ultra");
  options(field,["default",...levels].map(v=>[v,effortLabel(v)]));
  field.dataset.identity=identity;
  if(previous==="default" || levels.includes(previous)) field.value=previous;
  else if($("provider").value==="local" && supported?.includes("none")) field.value="none";
  $("effortHint").textContent=supported ? "Verfügbare Stufen laut Modellkatalog." : "Modellliste abrufen, um die unterstützten Stufen zu sehen. Feste Stufen werden beim Start geprüft.";
}
function syncQuantization(){
  const field=$("quantization"), local=$("provider").value==="local";
  const value=local ? quantizations.get($("model").value.trim()) || "" : "";
  field.value=value; field.readOnly=!!value; field.disabled=!local; field.required=local;
  $("quantField").hidden=!local;
  $("quantHint").textContent=value ? "Aus den Serverangaben übernommen. Nach einem Modellwechsel die Modellliste erneut abrufen." : "Modellliste abrufen oder die Gewichtsquantisierung der geladenen Datei eintragen.";
}
function clearModelList(){
  discoveryVersion++; quantizations.clear();
  modelEfforts={}; modelNames={}; syncEffort();
  $("modelsList").replaceChildren();
  $("models").textContent="Verfügbare Modelle abrufen";
  syncQuantization();
}
function setupProvider(){
  if(previousProvider) models[previousProvider]=$("model").value;
  const provider=$("provider").value, local=provider==="local";
  previousProvider=provider;
  $("model").value=models[provider] || "";
  $("model").placeholder=local ? "Modell-ID deines Servers" : "Modell-ID oder leer für CLI-Standard";
  $("model").required=local;
  $("account").hidden=local; $("localFields").hidden=!local; $("base").disabled=!local;
  clearModelList();
  $("accountHint").textContent=provider==="gemini" ? "Google-Abo über Antigravity CLI. Im Anmeldefenster das gewünschte Google-Konto wählen." : "Die Anmeldung öffnet die installierte CLI des Anbieters.";
  const box=$("check-speed");
  if(box.disabled !== !local){
    if(!local){ box.dataset.saved=String(box.checked); box.checked=false; }
    else box.checked=box.dataset.saved !== "false";
  }
  box.disabled=!local;
  $("speed-caption").textContent=local ? "16.384 · 102.400 · 204.800 Tokens" : "Abo-CLI liefert keine nativen Server-Timings";
  message(); syncForm();
}
function syncForm(){
  const boxes=document.querySelectorAll("#stages input:checked:not(:disabled)");
  $("selected").textContent=boxes.length+" ausgewählt";
  $("repeatField").hidden=!$("check-speed").checked;
  $("start").disabled=!boxes.length || !!state.active;
  $("startHint").textContent=state.active ? "Ein Testlauf ist aktiv. Den Fortschritt findest du unter Ergebnisse." : $("provider").value==="local" ? "Die ausgewählten Tests verwenden deinen lokalen Modellserver." : "Beim Start werden die Testaufgaben an den gewählten Anbieter gesendet und verbrauchen dein Kontingent.";
}
function variant(r){
  const name=r.model || r.config.model || "CLI-Standard";
  const label=r.config.provider==="local" ? name+" · "+(r.config.quantization || "Quantisierung unbekannt") : name;
  return r.config.effort ? label+" · Thinking "+effortLabel(r.config.effort) : label;
}
const label=r=>variant(r)+" · "+catalog.providers[r.config.provider]+" · "+date(r.started)+" · "+(r.config.limit ?? "alle")+" Fälle";
const archiveUrl=(run,file)=>"/archiv/"+encodeURIComponent(run.id)+"/"+file;
function stageCell(s,run,key){
  if(!s) return "–";
  const extra=[];
  if(s.trimmed) extra.push(s.trimmed+" Eingaben gekürzt");
  if(s.baseline!=null) extra.push("TF-IDF "+pct(s.baseline)+" · "+s.valid+"/"+s.count+" gültige Rankings");
  if(s.cloud_usage) extra.push(number(s.cloud_usage.output_tokens_per_second,2)+" Ausgabe-Tok/s Ende-zu-Ende · "+s.cloud_usage.measured+"/"+s.count+" Fälle");
  if(s.message) extra.push(s.message);
  return chip(s.status)+' <strong>'+pct(s.score)+'</strong><div class="note"><a href="'+archiveUrl(run,key+"-1.html")+'">'+s.count+' Fälle · Details</a></div>'+extra.map(x=>'<div class="note">'+escape(x)+'</div>').join("");
}
function speedTable(run){
  const stage=run.results.speed;
  if(!stage) return "";
  const cells=(stage.samples||[]).map(x=>'<tr><td class="num">'+number(x.depth)+'</td><td>'+number(x.repetition)+'</td><td class="num">'+number(x.prefill)+'</td><td class="num">'+number(x.decode)+'</td><td class="num">'+number(x.ttft_generated,3)+'</td><td class="num">'+number(x.ttft,3)+'</td><td class="num">'+number(x.cached)+'</td><td class="num">'+number(x.output_tokens)+'</td><td>'+escape(x.message || (x.status==="ok" ? "OK" : states[x.status]))+'</td></tr>').join("");
  return '<h3 class="section-title">Geschwindigkeit · '+escape(variant(run))+'</h3>'+chip(stage.status)+(stage.method ? ' <span class="note">'+escape(stage.method)+'</span>' : '')+(stage.message ? '<p class="note">'+escape(stage.message)+'</p>' : '')+'<div class="scroll"><table><thead><tr><th>Kontextziel (Tokens)</th><th>Messung</th><th>Prefill (Tok/s)</th><th>Decode (Tok/s)</th><th>Erstes Token inkl. Thinking (s)</th><th>Text-TTFT (s)</th><th>Cache (Tok.)</th><th>Ausgabe (Tok.)</th><th>Status</th></tr></thead><tbody>'+cells+'</tbody></table></div>';
}
function renderReport(){
  const r=state.runs.find(x=>x.id===$("run").value), other=state.runs.find(x=>x.id===$("compare").value);
  if(!r) return;
  const keys=Object.keys(catalog.stages).filter(k=>k!=="speed" && (r.results[k] || other?.results[k]));
  const artifacts=['<a class="linkbtn" href="'+archiveUrl(r,"index.html?download=1")+'">Übersicht (HTML)</a>',
    '<a class="linkbtn" href="/export/'+r.id+'/run.json">Laufbericht (JSON)</a>'];
  if(state.active!==r.id) artifacts.push('<a class="linkbtn" href="'+archiveUrl(r,"lauf.zip")+'">Vollständiger Lauf (ZIP)</a>');
  Object.entries(r.results).forEach(([k,s])=>{if(s.count)artifacts.push('<a class="linkbtn" href="/export/'+r.id+'/'+k+'.jsonl">'+escape(catalog.stages[k][0])+' (JSONL)</a>');});
  const name=run=>escape(variant(run));
  const table=keys.length ? '<h3 class="section-title">Antwortqualität</h3><div class="scroll"><table><thead><tr><th>Benchmark / Metrik</th><th>'+name(r)+'</th>'+(other?'<th>'+name(other)+'</th>':'')+'</tr></thead><tbody>'+keys.map(k=>'<tr><td><strong>'+escape(catalog.stages[k][0])+'</strong><div class="note">'+escape(catalog.stages[k][1])+'</div></td><td>'+stageCell(r.results[k],r,k)+'</td>'+(other?'<td>'+stageCell(other.results[k],other,k)+'</td>':'')+'</tr>').join("")+'</tbody></table></div>' : '';
  const issues=Object.entries(r.results).filter(([,s])=>["error","partial","unsupported"].includes(s.status)).map(([key,s])=>{
    const depths=(s.samples||[]).filter(x=>x.status!=="ok").map(x=>number(x.depth)+" Tokens");
    return '<a href="'+archiveUrl(r,key+"-1.html")+'">'+escape([catalog.stages[key][0],...new Set(depths)].join(" · "))+'</a>';
  });
  const archived='<p class="note"><a href="'+archiveUrl(r,"index.html")+'">Lauf im Archiv öffnen</a></p>';
  const why=issues.length && ["partial","error","unsupported"].includes(r.status) ? '<p class="note">Unvollständige Benchmarks · '+issues.join(", ")+'</p>' : "";
  const meta=run=>catalog.providers[run.config.provider]+" · "+(run.config.limit ?? "alle")+" Fälle je Test · "+date(run.started)+(run.context_limit ? " · Kontextlimit "+number(run.context_limit) : "");
  $("report").innerHTML='<section class="panel report"><div class="report-head"><div><h2>'+name(r)+'</h2><p class="muted">'+escape(meta(r))+'</p></div>'+chip(r.status)+'</div>'+why+archived+(r.message?'<p class="error-text">'+escape(r.message)+'</p>':'')+(state.active===r.id?'<button id="stop" class="secondary" '+(r.status==="stopping"?'disabled':'')+'>Nach aktuellem Fall stoppen</button>':'')+(other?'<p class="note">Vergleich mit '+name(other)+' · '+escape(meta(other))+'</p>':'')+table+speedTable(r)+(other?speedTable(other):'')+'<details><summary>Ergebnisse exportieren</summary><div class="exports">'+artifacts.join("")+'</div></details></section>';
  if($("stop")) $("stop").onclick=()=>guard(async()=>{await api("/api/cancel",{id:r.id});await refresh();});
}
function selection(preferred){
  const current=preferred || $("run").value, old=$("compare").value;
  const pairs=state.runs.map(r=>[r.id,label(r)]);
  options($("run"),pairs);
  if(pairs.some(p=>p[0]===current)) $("run").value=current;
  const others=pairs.filter(p=>p[0]!==$("run").value);
  options($("compare"),[["","Kein Vergleich"],...others]);
  if(others.some(p=>p[0]===old)) $("compare").value=old;
  renderReport();
}
async function refresh(preferred){
  const fresh=await api("/api/state"), hash=JSON.stringify(fresh);
  if(hash===lastState && !preferred)return;
  state=fresh;lastState=hash;
  $("activity").textContent=state.active?"Testlauf aktiv":"Bereit";$("activity").classList.toggle("busy",!!state.active);
  $("empty").hidden=!!state.runs.length; $("history").hidden=!state.runs.length;
  selection(preferred); syncForm();
}
async function guard(fn){try{message();await fn();}catch(e){message(e.message);}}
async function init(){
  catalog=await api("/api/catalog");
  options($("provider"),Object.entries(catalog.providers));
  $("stages").innerHTML=Object.entries(catalog.stages).map(([k,[name,metric]])=>'<label class="stage"><input id="check-'+k+'" type="checkbox" value="'+k+'" checked><span><strong>'+escape(name)+'</strong><small '+(k==="speed"?'id="speed-caption"':'')+'>'+escape(metric)+'</small></span></label>').join("");
  $("stages").onchange=syncForm; $("provider").onchange=setupProvider;
  $("model").oninput=()=>{syncQuantization();syncEffort();};
  $("base").oninput=clearModelList;
  $("models").onclick=()=>guard(async()=>{
    const btn=$("models"), version=++discoveryVersion, provider=$("provider").value;
    btn.disabled=true;
    try{
      const {models:ids,quantizations:byId,display_names:names,efforts}=await api("/api/models",{provider,base:$("base").value});
      if(version!==discoveryVersion)return;
      quantizations=new Map(Object.entries(byId || {}));
      modelEfforts=efforts || {}; modelNames=names || {};
      $("modelsList").replaceChildren(...ids.map(id=>new Option(names?.[id] || [id,quantizations.get(id)].filter(Boolean).join(" · "),id)));
      if(provider==="local" && !ids.includes($("model").value))$("model").value=ids[0]||"";
      syncQuantization(); syncEffort();
      if(provider!=="local") $("model").focus();
      btn.textContent=ids.length+(ids.length===1?" Modell gefunden":" Modelle gefunden")+" · Erneut abrufen";
    }finally{btn.disabled=false;}
  });
  for(const id of ["login","status"]) $(id).onclick=()=>guard(async()=>{const provider=$("provider").value;$(id).disabled=true;try{const data=await api("/api/"+id,{provider});if(provider===$("provider").value)$("accountHint").textContent=data.detail;}finally{$(id).disabled=false;}});
  $("form").onsubmit=e=>{e.preventDefault();guard(async()=>{ $("start").disabled=true;
    try{const data={provider:$("provider").value,model:$("model").value.trim(),quantization:$("quantization").value.trim(),base:$("base").value,tokenizer:$("tokenizer").value.trim(),limit:$("limit").value==="all"?null:Number($("limit").value),repetitions:Number($("reps").value),stages:[...document.querySelectorAll("#stages input:checked:not(:disabled)")].map(x=>x.value)};
    data.effort=$("effort").value;
    const {id}=await api("/api/start",data);location.hash="ergebnisse";await refresh(id);}finally{syncForm();}
  });};
  $("run").onchange=()=>selection(); $("compare").onchange=renderReport;
  setupProvider(); view(); await refresh(); window.addEventListener("hashchange",view);
  setInterval(()=>refresh().catch(()=>{$("activity").textContent="Verbindung unterbrochen";lastState="";}),2000);
}
guard(init);

