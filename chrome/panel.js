const secret=/authorization|cookie|token|secret|api.?key|password|signature/i;
function sanitizeURL(raw){
  const u=new URL(raw);u.username="";u.password="";u.hash="";
  // Deliberately omit all query values in this conservative export.
  u.search="";
  return u.href;
}
function sanitize(har){
  const entries=[];
  const source = har.entries ?? har.log?.entries;
  if (!Array.isArray(source)) throw Error("Chrome returned an invalid network log.");
  for(const x of source.slice(0,1000)){
    try{
      const req=x.request||{},res=x.response||{};
      entries.push({startedDateTime:x.startedDateTime,time:x.time,
        request:{method:req.method,url:sanitizeURL(req.url),
          headers:(req.headers||[]).filter(h=>!secret.test(h.name)).map(({name,value})=>({name,value})),
          cookies:[],queryString:[],headersSize:-1,bodySize:-1,httpVersion:req.httpVersion||""},
        response:{status:res.status,statusText:res.statusText,httpVersion:res.httpVersion||"",
          headers:[],cookies:[],content:{size:0,mimeType:""},redirectURL:"",headersSize:-1,bodySize:-1},
        cache:{},timings:x.timings||{}});
    }catch{}
  }
  return {log:{version:"1.2",creator:{name:"Soma metadata exporter",version:"0.1.0"},entries}};
}
document.getElementById("export").onclick=()=>{
  chrome.devtools.network.getHAR(har=>{
    try{
      const safe=sanitize(har),url=URL.createObjectURL(new Blob([JSON.stringify(safe,null,2)],{type:"application/json"}));
      const a=document.createElement("a");a.href=url;a.download="soma-network.har";a.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
      document.getElementById("status").textContent="Exported "+safe.log.entries.length+" requests. Query strings and bodies omitted. Import the file in Soma.";
    }catch(e){document.getElementById("status").textContent=String(e);}
  });
};
