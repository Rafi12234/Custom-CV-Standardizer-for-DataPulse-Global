"use strict";
const $ = id => document.getElementById(id);
const state = {files:[], id:null, busy:false, ready:false, config:{max_files:20,max_file_mb:10,max_batch_mb:60}, timer:null, lastLog:""};
const icon = name => {const s=document.createElementNS("http://www.w3.org/2000/svg","svg"); const u=document.createElementNS(s.namespaceURI,"use");u.setAttribute("href","#i-"+name);s.append(u);return s;};
const el = (tag, cls, text) => {const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=text;return node;};
const size = bytes => bytes<1024*1024 ? Math.max(1,Math.round(bytes/1024))+" KB" : (bytes/1024/1024).toFixed(1)+" MB";
function notice(text=""){ $("notice").textContent=text; }
async function request(url, options={}) {
  const response=await fetch(url,{...options,cache:"no-store"});
  if(!response.ok){let text="Request failed ("+response.status+").";try{const body=await response.json();if(typeof body.detail==="string")text=body.detail;}catch{}throw Error(text);}
  return response.status===204?null:response.json();
}
function setLink(id, url){
  const node=$(id);
  if(url){node.href=url;node.classList.remove("disabled");node.removeAttribute("aria-disabled");}
  else{node.removeAttribute("href");node.classList.add("disabled");node.setAttribute("aria-disabled","true");}
}
function updateControls(){
  const locked=state.busy||Boolean(state.id);
  $("start").disabled=locked||!state.ready||!state.files.length||!$("consent").checked;
  $("clear-files").disabled=locked||!state.files.length;
  $("dropzone").disabled=locked;
  $("file-input").disabled=locked;
  $("consent").disabled=locked;
  $("reset").disabled=state.busy||!state.id;
}
function stats(total,done,failed){
  $("total-count").textContent=total;
  $("pending-count").textContent=Math.max(0,total-done-failed);
  $("success-count").textContent=done;
  $("failed-count").textContent=failed;
  const percent=total?Math.round((done+failed)/total*100):0;
  $("progress-value").replaceChildren(document.createTextNode(String(percent)),el("span","","%"));
  $("progress-bar").style.width=percent+"%";
  $("progress-track").setAttribute("aria-valuenow",String(percent));
  $("progress-label").textContent=total?(done+failed)+" of "+total+" processed":"Waiting for uploads";
}
function stage(name){
  const node=$("batch-state");node.className="status-pill "+(name==="done"?"finished":name==="processing"||name==="queued"?"running":"");
  node.replaceChildren(el("span"),document.createTextNode(({done:"Finished",processing:"Processing",queued:"Queued",idle:"Ready"})[name]||"Ready"));
}
function renderFiles(){
  $("selection-count").textContent=state.files.length?state.files.length+" selected · "+size(state.files.reduce((n,f)=>n+f.size,0)):"No files selected";
  const list=$("file-list");list.replaceChildren();
  state.files.forEach((file,index)=>{
    const row=el("div","file-row"),glyph=el("div","file-glyph"),details=el("div");
    glyph.append(icon("file"));details.append(el("strong","",file.name),el("small","",size(file.size)));
    const remove=el("button","icon-btn");remove.type="button";remove.disabled=state.busy||Boolean(state.id);remove.setAttribute("aria-label","Remove "+file.name);remove.append(icon("x"));
    remove.addEventListener("click",()=>{state.files.splice(index,1);renderFiles();});
    row.append(glyph,details,remove);list.append(row);
  });
  if(!state.id)stats(state.files.length,0,0);
  updateControls();
}
function addFiles(list){
  if(state.busy||state.id)return;
  let errors=[],limit=state.config.max_file_mb*1024*1024,batch=state.config.max_batch_mb*1024*1024;
  for(const file of list){
    if(!file.name.toLowerCase().endsWith(".pdf")){errors.push("Only PDF files are accepted.");continue;}
    if(file.size>limit||file.size===0){errors.push(file.name+" exceeds the limit or is empty.");continue;}
    if(state.files.some(x=>x.name===file.name&&x.size===file.size&&x.lastModified===file.lastModified))continue;
    if(state.files.length>=state.config.max_files){errors.push("Maximum batch count reached.");break;}
    if(state.files.reduce((n,f)=>n+f.size,0)+file.size>batch){errors.push("Maximum batch size reached.");break;}
    state.files.push(file);
  }
  notice([...new Set(errors)].join(" "));renderFiles();
}
function rowAction(label, glyph, href, previewTitle){
  const node=previewTitle?el("button","icon-btn"):el("a","icon-btn");
  node.title=label;node.setAttribute("aria-label",label);node.append(icon(glyph));
  if(previewTitle){node.type="button";node.addEventListener("click",()=>{$("preview-title").textContent=previewTitle;$("preview-frame").src=href+"?preview=true";$("preview-dialog").showModal();});}
  else node.href=href;
  return node;
}
function renderResults(data){
  const items=data.items,done=items.filter(i=>i.state==="done").length,failed=items.filter(i=>i.state==="failed").length;
  stats(items.length,done,failed);stage(data.state);
  const current=items.find(i=>i.state==="processing");
  $("current-task").textContent=data.state==="done"?(failed?done+" completed · "+failed+" need attention":"All "+done+" CVs are ready."):(current?"Processing: "+current.name:"Waiting for processing…");
  $("empty-results").hidden=items.length>0;$("table-wrap").hidden=!items.length;
  const body=$("results-body");
  const signature=JSON.stringify(items);
  if(body.dataset.signature!==signature){
    body.dataset.signature=signature;body.replaceChildren();
    items.forEach((item,index)=>{
      const tr=el("tr"),name=el("td"),status=el("td"),output=el("td"),actions=el("td"),buttons=el("div","row-actions");
      name.append(el("strong","",item.candidate||item.name));if(item.candidate)name.append(el("small","",item.name));
      status.append(el("span","table-status "+item.state,({done:"Completed",failed:"Failed",processing:"Processing",pending:"Queued"})[item.state]||item.state));
      output.textContent=item.error|| (item.output?"Branded PDF":"—");
      if(item.state==="done"){const url="/api/jobs/"+state.id+"/pdf/"+index;buttons.append(rowAction("Preview "+item.name,"eye",url,item.candidate||item.name),rowAction("Download "+item.name,"download",url));}
      actions.append(buttons);tr.append(name,status,output,actions);body.append(tr);
    });
  }
  const logSignature=data.logs.join("\n");
  if(state.lastLog!==logSignature){
    state.lastLog=logSignature;const log=$("log");log.replaceChildren();
    data.logs.forEach(line=>{const p=el("p",line.startsWith("Failed")?"err":line.startsWith("Completed")?"ok":"");p.append(el("span","","·"),document.createTextNode(" "+line));log.append(p);});log.scrollTop=log.scrollHeight;
  }
  if(data.state==="done"){
    state.busy=false;setLink("zip-download",done?"/api/jobs/"+state.id+"/zip":null);setLink("json-download",done?"/api/jobs/"+state.id+"/json":null);
    notice(failed?failed+" document(s) failed. Check the results for details.":"Batch complete. Your standardized PDFs are ready.");
    $("start").querySelector("span").textContent="Analyze & standardize";renderFiles();
  }
}
async function poll(){
  if(!state.id)return;
  try{
    const data=await request("/api/jobs/"+state.id);
    renderResults(data);
    if(data.state!=="done")state.timer=setTimeout(poll,1000);
  }catch(error){
    if(/not found|expired/i.test(error.message)){state.busy=false;state.id=null;await reset();$("start").querySelector("span").textContent="Analyze & standardize";notice(error.message);}
    else{notice("Connection interrupted. Reconnecting…");state.timer=setTimeout(poll,3000);}
  }
}
async function start(){
  if(state.busy||state.id||!state.files.length||!state.ready||!$("consent").checked)return;
  state.busy=true;notice("");updateControls();renderFiles();$("start").querySelector("span").textContent="Submitting batch…";
  const data=new FormData();data.append("consent","true");state.files.forEach(file=>data.append("files",file,file.name));
  try{
    const job=await request("/api/jobs",{method:"POST",headers:{"X-CV-Workspace":"1"},body:data});
    clearTimeout(state.timer);state.id=job.id;sessionStorage.setItem("cvBatch",state.id);state.lastLog="";setLink("zip-download",null);setLink("json-download",null);
    $("start").querySelector("span").textContent="Processing documents…";stage("queued");stats(state.files.length,0,0);poll();
  }catch(error){state.busy=false;notice(error.message);$("start").querySelector("span").textContent="Analyze & standardize";renderFiles();}
}
async function reset(){
  if(state.busy)return;
  try{if(state.id)await request("/api/jobs/"+state.id,{method:"DELETE",headers:{"X-CV-Workspace":"1"}});}
  catch(error){if(!/not found|expired/i.test(error.message)){notice(error.message);return;}}
  clearTimeout(state.timer);state.id=null;sessionStorage.removeItem("cvBatch");state.files=[];state.lastLog="";
  $("consent").checked=false;setLink("zip-download",null);setLink("json-download",null);
  $("results-body").replaceChildren();delete $("results-body").dataset.signature;$("table-wrap").hidden=true;$("empty-results").hidden=false;
  $("log").replaceChildren(el("p","","· Workspace ready. Upload PDFs to begin."));notice("");stage("idle");$("current-task").textContent="Select PDFs to get started.";renderFiles();$("upload").scrollIntoView({behavior:"smooth"});
}
$("dropzone").addEventListener("click",()=>$("file-input").click());
$("file-input").addEventListener("change",event=>{addFiles(event.target.files);event.target.value="";});
["dragenter","dragover"].forEach(type=>$("dropzone").addEventListener(type,event=>{event.preventDefault();if(!state.busy&&!state.id)$("dropzone").classList.add("dragging");}));
["dragleave","drop"].forEach(type=>$("dropzone").addEventListener(type,event=>{event.preventDefault();$("dropzone").classList.remove("dragging");if(type==="drop")addFiles(event.dataTransfer.files);}));
window.addEventListener("dragover",event=>event.preventDefault());
window.addEventListener("drop",event=>event.preventDefault());
$("clear-files").addEventListener("click",()=>{state.files=[];notice("");renderFiles();});
$("consent").addEventListener("change",updateControls);
$("start").addEventListener("click",start);$("reset").addEventListener("click",reset);
$("close-preview").addEventListener("click",()=>$("preview-dialog").close());
$("preview-dialog").addEventListener("close",()=>$("preview-frame").removeAttribute("src"));
document.querySelectorAll(".nav-link").forEach(node=>node.addEventListener("click",()=>{document.querySelectorAll(".nav-link").forEach(n=>n.classList.remove("active"));node.classList.add("active");}));
(async()=>{
  setLink("zip-download",null);setLink("json-download",null);
  try{
    const config=await request("/api/config");state.config=config;state.ready=config.key_count>0;
    $("engine-state").textContent=state.ready?"AI configured":"API key required";$("engine-dot").className="dot "+(state.ready?"ok":"bad");
    $("engine-model").textContent=config.model;$("engine-keys").textContent=config.key_count+" configured API key(s)";
    $("limits").textContent="PDF only · "+config.max_files+" files · "+config.max_file_mb+" MB each · "+config.max_batch_mb+" MB total";
    if(!state.ready)notice("Add GEMINI_API_KEY to .env and restart the local server.");
    const saved=sessionStorage.getItem("cvBatch");if(saved){state.id=saved;state.busy=true;poll();}
  }catch(error){$("engine-state").textContent="Server unavailable";$("engine-dot").className="dot bad";notice(error.message);}
  renderFiles();
})();
