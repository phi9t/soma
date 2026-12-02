// User-initiated HTTP only. No proxies, ambient credentials, or secret persistence.
const $=id=>document.getElementById(id);
const log=$("http-result"), form=$("http-form");
let active=null, lastResponse=null, captures=[];
const sensitive=/^(authorization|proxy-authorization|cookie|set-cookie|x-api-key|x-auth-token|api-key)$/i;
const secretQuery=/^(token|access_token|api_key|apikey|key|password|secret|signature|sig|auth)$/i;
function redactedURL(raw){
 const u=new URL(raw);
 u.username="";u.password="";
 for(const k of Array.from(u.searchParams.keys()))if(secretQuery.test(k))u.searchParams.delete(k);
 return u.href;
}
function parseHeaders(raw){
 const pairs=raw.split("\n").filter(x=>x.trim()).map(x=>{
   const i=x.indexOf(":");if(i<=0)throw Error("Header must have Name: value format");
   return [x.slice(0,i).trim(),x.slice(i+1).trim()];
 });
 return new Headers(pairs);
}
async function request(){
 if(active)return;
 const controller=new AbortController();active=controller;
 $("http-send").disabled=true;$("http-cancel").disabled=false;
 log.textContent="Sending…";lastResponse=null;$("http-python").disabled=true;
 try{
  const url=new URL($("http-url").value);
  if(!["https:","http:"].includes(url.protocol)||url.username||url.password)throw Error("Use HTTP(S) URL without embedded credentials");
  const method=$("http-method").value, headers=parseHeaders($("http-headers").value);
  const body=["GET","HEAD"].includes(method)?undefined:$("http-body").value;
  const t=performance.now();
  const r=await fetch(url,{method,headers,body,credentials:"omit",signal:controller.signal,redirect:"error",cache:"no-store"});
  const reader=r.body?.getReader();let chunks=[],size=0,truncated=false;
  if(reader)while(true){const {done,value}=await reader.read();if(done)break;size+=value.length;if(size>2_000_000){truncated=true;await reader.cancel();break;}chunks.push(value);}
  const bytes=new Uint8Array(chunks.reduce((n,b)=>n+b.length,0));let offset=0;for(const b of chunks){bytes.set(b,offset);offset+=b.length;}
  const text=new TextDecoder().decode(bytes);
  let json=null;try{json=JSON.parse(text);}catch{}
  const hdr=Array.from(r.headers).filter(([k])=>!sensitive.test(k));
  lastResponse={status:r.status,url:redactedURL(r.url||url.href),headers:hdr,body:json===null?text:json,truncated};
  log.textContent=r.status+" "+r.statusText+"  ·  "+Math.round(performance.now()-t)+" ms\n"+hdr.map(x=>x.join(": ")).join("\n")+"\n\n"+(json===null?text:JSON.stringify(json,null,2))+(truncated?"\n[response truncated]":"");
  $("http-python").disabled=false;
 }catch(e){log.textContent=String(e)+"\nBrowser CORS, mixed-content rules, redirects and network errors can block requests. Soma has no bypass proxy.";}
 finally{active=null;$("http-send").disabled=false;$("http-cancel").disabled=true;}
}
form.onsubmit=e=>{e.preventDefault();request();};
$("http-cancel").onclick=()=>active?.abort();
$("http-python").onclick=()=>{if(lastResponse){
 document.querySelector('[data-view="science"]').click();
 const payload=JSON.stringify(lastResponse);
 window.dispatchEvent(new CustomEvent("soma:python",{detail:{code:"import json\nresponse = json.loads("+JSON.stringify(payload)+")\nresponse['status']",file:"<http>"}}));
}};
$("http-har").onchange=async e=>{
 const file=e.target.files[0];if(!file)return;
 try{
  if(file.size>20_000_000)throw Error("HAR exceeds 20 MB limit");
  const har=JSON.parse(await file.text());
  if(!Array.isArray(har.log?.entries))throw Error("Invalid HAR");
  captures=har.log.entries.slice(0,1000).map(x=>{
   const req=x.request||{},res=x.response||{};
   try{return {method:req.method,url:redactedURL(req.url),status:res.status,time:x.time,
      headers:(req.headers||[]).filter(h=>!sensitive.test(h.name)).map(h=>[h.name,h.value]),
      // No request body, cookie, or raw response capture is retained.
   };}catch{return null;}
  }).filter(Boolean);
  const list=$("http-captures");list.replaceChildren();
  for(const [i,x] of captures.entries()){const opt=document.createElement("option");opt.value=i;opt.textContent=x.method+" "+x.status+" "+x.url;list.append(opt);}
  log.textContent="Imported "+captures.length+" request metadata entries. Known secret headers and query parameters removed. Request and response bodies not retained. Review before replay.";
 }catch(err){log.textContent=String(err);}
 e.target.value="";
};
$("http-load").onclick=()=>{
 const x=captures[Number($("http-captures").value)];if(!x)return;
 if(!["GET","HEAD","POST","PUT","PATCH","DELETE","OPTIONS"].includes(x.method))return;
 $("http-url").value=x.url;$("http-method").value=x.method;
 $("http-headers").value=x.headers.map(h=>h.join(": ")).join("\n");$("http-body").value="";
 log.textContent="Request loaded. Review fields before sending; no request was sent.";
};
document.querySelectorAll("[data-view]").forEach(b=>b.onclick=()=>{
 const web=b.dataset.view==="web";
 $("science-pane").hidden=web;$("web-pane").hidden=!web;
 document.querySelectorAll("[data-view]").forEach(x=>x.setAttribute("aria-pressed",String(x===b)));
});

