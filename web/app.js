const $=id=>document.getElementById(id);
const encoder=new TextEncoder(),decoder=new TextDecoder();
const frame=$("editor"), output=$("output"), code=$("code");
let worker, interrupt, ready=false, busy=false, generation=0, seq=0, latestImage, editorReady=false;
const line=(text,cls="muted")=>{const e=document.createElement("div");e.className=cls;e.textContent=text;output.append(e);output.scrollTop=output.scrollHeight;};
function controls(){ $("run").disabled=!ready||busy;$("interrupt").disabled=!busy||!interrupt; }
function status(s){$("status").textContent=s;controls();}
function start(){
  if(worker)worker.terminate();
  generation++; const g=generation;
  ready=false;busy=false;interrupt=crossOriginIsolated?new Uint8Array(new SharedArrayBuffer(1)):null;
  status("Python starting");
  worker=new Worker("kernel-worker.js",{type:"module"});
  worker.onmessage=({data:m})=>{
    if(g!==generation)return;
    if(m.type==="ready"){ready=true;status("NumPy "+m.version+" · ready");line("CPython / NumPy ready. Same namespace for REPL and Emacs.");}
    else if(m.type==="fatal"){ready=false;busy=false;line(m.error,"error");status("Kernel failed");}
    else if(m.type==="result"&&m.id===seq){
      if(m.stdout)line(m.stdout,"result");
      if(m.stderr)line(m.stderr,"error");
      if(m.result!==null&&m.result!==undefined)line(m.result,"result");
      if(m.error)line(m.error,"error");
      for(const figure of m.figures||[])render(figure);
      busy=false;status("Python · ready");
    }
  };
  worker.onerror=e=>{if(g===generation){ready=false;busy=false;line(e.message,"error");status("Kernel failed");}};
  worker.postMessage({type:"init",interrupt:interrupt?.buffer});
}
function evaluate(source,file){
  if(!ready||busy){line("Kernel is not ready or is already executing.","error");return false;}
  if(interrupt)Atomics.store(interrupt,0,0);
  busy=true;seq++;line("In ["+seq+"]: "+source,"entry input");status("Python · running");
  worker.postMessage({type:"eval",id:seq,code:source,file});
  return true;
}
function render(fig){
  $("empty")?.remove();
  const div=document.createElement("div");div.className="figure";$("figures").prepend(div);
  const layout={...fig.layout,paper_bgcolor:"#202632",plot_bgcolor:"#171c25",
    font:{color:"#d6dbe7"},margin:{l:45,r:25,t:45,b:40},autosize:true,height:360,
    xaxis:{gridcolor:"#343d4e"},yaxis:{gridcolor:"#343d4e"},scene:{xaxis:{gridcolor:"#343d4e"},yaxis:{gridcolor:"#343d4e"},zaxis:{gridcolor:"#343d4e"}}};
  Plotly.newPlot(div,fig.data,layout,{responsive:true,displaylogo:false,scrollZoom:true});
  $("plot-count").textContent=$("figures").children.length+" figures";
}
$("repl").onsubmit=e=>{e.preventDefault();if(code.value.trim()&&evaluate(code.value,"<repl>"))code.value="";};
code.addEventListener("keydown",e=>{if(e.key==="Enter"&&e.shiftKey){e.preventDefault();$("repl").requestSubmit();}});
$("interrupt").onclick=()=>{if(busy&&interrupt){Atomics.store(interrupt,0,2);line("Interrupt requested.");}};
$("restart").onclick=()=>{if(confirm("Restart Python? Current variables will be lost."))start();};
$("export").onclick=()=>{if(!latestImage){line("No editor snapshot yet.");return;}const url=URL.createObjectURL(new Blob([latestImage]));const a=document.createElement("a");a.href=url;a.download="workspace.wasifs";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
function elispString(s){return JSON.stringify(s).replace(/\u2028/g,"\\u2028").replace(/\u2029/g,"\\u2029");}
function lispFile(name,text){return "(progn (with-temp-file "+elispString(name)+" (insert "+elispString(text)+")) (load "+elispString(name)+" nil nil t))";}
const options=Promise.all(["doom/doom-themes-base.el","doom/doom-themes.el","doom/doom-one-theme.el","profile.el"].map(async p=>{
 const r=await fetch(p);if(!r.ok)throw Error("Missing "+p);return r.text();
})).then(([base,theme,one,profile])=>[
 "(make-directory \"/home/user/.emacs-lab\" t)",
 "(add-to-list 'load-path \"/home/user/.emacs-lab\")",
 lispFile("/home/user/.emacs-lab/doom-themes-base.el",base),
 lispFile("/home/user/.emacs-lab/doom-themes.el",theme),
 lispFile("/home/user/.emacs-lab/doom-one-theme.el",one),
 "(progn (add-to-list 'custom-theme-load-path \"/home/user/.emacs-lab\") (load-theme 'doom-one t))",
 lispFile("/home/user/.emacs-lab/profile.el",profile)
]);
window.addEventListener("message",async e=>{
 if(e.origin!==location.origin||e.source!==frame.contentWindow)return;
 const m=e.data;
 if(m?.type==="wasmacs:options-request"){
   try{frame.contentWindow.postMessage({type:"wasmacs:options",extraEvals:await options},location.origin);}
   catch(err){$("editor-status").textContent="Editor setup failed";line(String(err),"error");}
 }else if(m?.type==="wasmacs:user-image"){latestImage=m.bytes;}
 else if(m?.type==="wasmacs:message"){
   try{const msg=JSON.parse(decoder.decode(Uint8Array.from(atob(m.text),x=>x.charCodeAt(0))));
       if(msg.type==="ready"){editorReady=true;$("editor-status").textContent="Emacs · "+msg.theme;}
       if(msg.type==="eval"&&editorReady&&typeof msg.code==="string")evaluate(msg.code,msg.file);}
   catch(err){line("Editor message error: "+err,"error");}
 }
});
frame.src="wasmacs/app/xterm-atomics-pdump.html?embed=1&options=parent";
const divider=$("divider"); divider.onpointerdown=e=>{divider.setPointerCapture(e.pointerId);document.body.classList.add("resizing");};
divider.onpointermove=e=>{if(divider.hasPointerCapture(e.pointerId))document.querySelector(".editor").style.flexBasis=Math.max(25,Math.min(78,100*e.clientX/window.innerWidth))+"%";};
divider.onpointerup=e=>{document.body.classList.remove("resizing");divider.releasePointerCapture(e.pointerId);};
divider.onpointercancel=()=>document.body.classList.remove("resizing");
divider.onkeydown=e=>{if(e.key==="ArrowLeft"||e.key==="ArrowRight"){e.preventDefault();const ed=document.querySelector(".editor");ed.style.flexBasis=Math.max(25,Math.min(78,ed.offsetWidth/window.innerWidth*100+(e.key==="ArrowLeft"?-3:3)))+"%";}};
$("offline").onclick=async()=>{
 try{
  if(!navigator.serviceWorker)throw Error("Service workers unavailable");
  if(navigator.storage?.persist)await navigator.storage.persist();
  const reg=await navigator.serviceWorker.register("sw.js");
  const sw=await navigator.serviceWorker.ready;
  const channel=new MessageChannel();
  $("offline").disabled=true;
  channel.port1.onmessage=({data:m})=>{ $("notice").textContent=m.text;if(m.done){$("offline").disabled=false;if(m.ok)$("offline").textContent="Offline cached";}};
  sw.active.postMessage({type:"cache-all"},[channel.port2]);
 }catch(e){$("notice").textContent=String(e);}
};
window.addEventListener("soma:python",e=>{evaluate(e.detail.code,e.detail.file);});
start();

