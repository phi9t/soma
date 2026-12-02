const root=new URL("./",self.location.href);
const PREFIX="soma-assets-"+root.pathname+"-";
const marker=new URL(".soma-cache-complete",root);
const local=u=>u.origin===root.origin && u.pathname.startsWith(root.pathname);
function isolated(r){
  if(!r||r.type==="opaque"||r.status===0)return r;
  const h=new Headers(r.headers);
  h.set("Cross-Origin-Opener-Policy","same-origin");
  h.set("Cross-Origin-Embedder-Policy","require-corp");
  h.set("Cross-Origin-Resource-Policy","same-origin");
  return new Response(r.body,{status:r.status,statusText:r.statusText,headers:h});
}
self.addEventListener("install",e=>e.waitUntil(self.skipWaiting()));
self.addEventListener("activate",e=>e.waitUntil(self.clients.claim()));
async function activeCache(){
  const keys=(await caches.keys()).filter(x=>x.startsWith(PREFIX)&&x.endsWith("-ready"));
  for(const name of keys.reverse()){const cache=await caches.open(name);if(await cache.match(marker))return cache;}
  return null;
}
self.addEventListener("message",e=>{
 if(e.data?.type!=="cache-all")return;
 const port=e.ports[0];
 e.waitUntil((async()=>{
  let staging;
  try{
   const manifest=await (await fetch(new URL("assets.json",root),{cache:"no-store"})).json();
   const bytes=new TextEncoder().encode(JSON.stringify(manifest));
   const digest=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),x=>x.toString(16).padStart(2,"0")).join("");
   staging=PREFIX+digest+"-staging";
   const cache=await caches.open(staging);
   let i=0;
   for(const entry of manifest){
     const url=new URL(entry.path,root);
     if(!local(url))throw Error("Invalid asset path");
     const r=await fetch(url,{cache:"no-store"});
     if(!r.ok)throw Error(entry.path+": "+r.status);
     const hash=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",await r.clone().arrayBuffer())),x=>x.toString(16).padStart(2,"0")).join("");
     if(hash!==entry.sha256)throw Error("Asset checksum mismatch: "+entry.path);
     await cache.put(url,r);
     if(++i%20===0)port.postMessage({text:"Caching "+i+"/"+manifest.length});
   }
   await cache.put(new URL("assets.json",root),new Response(JSON.stringify(manifest)));
   const ready=PREFIX+digest+"-ready", dest=await caches.open(ready);
   for(const req of await cache.keys())await dest.put(req,await cache.match(req));
   await dest.put(marker,new Response("complete"));
   // Keep the old complete cache until the new cache is fully copied.
   for(const name of await caches.keys())if(name.startsWith(PREFIX)&&name!==ready)await caches.delete(name);
   port.postMessage({done:true,ok:true,text:"Offline assets verified and cached."});
  }catch(err){if(staging)await caches.delete(staging);port.postMessage({done:true,ok:false,text:"Offline caching failed: "+err});}
 })());
});
self.addEventListener("fetch",e=>{
 const url=new URL(e.request.url);
 if(e.request.method!=="GET"||!local(url))return;
 e.respondWith((async()=>{
  const cache=await activeCache();
  url.search="";if(url.pathname.endsWith("/"))url.pathname+="index.html";
  try {
    const r=await fetch(e.request);
    if(r.ok||!cache)return isolated(r);
  }catch(err){if(!cache)throw err;}
  const hit=await cache?.match(url.href);
  return hit?isolated(hit):new Response("Asset unavailable offline",{status:503});
 })());
});

