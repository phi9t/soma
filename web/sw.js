const CACHE="emacs-lab-v0";
self.addEventListener("install",e=>e.waitUntil(self.skipWaiting()));
self.addEventListener("activate",e=>e.waitUntil(self.clients.claim()));
self.addEventListener("message",e=>{
 if(e.data?.type!=="cache-all")return;
 const port=e.ports[0];
 e.waitUntil((async()=>{
  try{
   const manifest=await (await fetch("assets.json",{cache:"no-store"})).json();
   const cache=await caches.open(CACHE);
   let i=0;
   for(const entry of manifest){
     const r=await fetch(entry.path,{cache:"no-store"});
     if(!r.ok)throw Error(entry.path+": "+r.status);
     await cache.put(entry.path,r);
     if(++i%20===0)port.postMessage({text:"Caching "+i+"/"+manifest.length});
   }
   await cache.put("assets.json",new Response(JSON.stringify(manifest)));
   port.postMessage({done:true,ok:true,text:"Offline assets cached. Workspace files stay in browser storage."});
  }catch(err){port.postMessage({done:true,ok:false,text:"Offline caching failed: "+err});}
 })());
});
self.addEventListener("fetch",e=>{
 if(e.request.method!=="GET"||new URL(e.request.url).origin!==self.location.origin)return;
 e.respondWith((async()=>{
  const cache=await caches.open(CACHE), url=new URL(e.request.url);
  url.search="";if(url.pathname.endsWith("/"))url.pathname+="index.html";
  const hit=await cache.match(url.href);
  return hit||fetch(e.request);
 })());
});

