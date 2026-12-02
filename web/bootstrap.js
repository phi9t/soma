// One service worker owns COI and offline caching for the entire Pages scope.
async function boot() {
  if (!crossOriginIsolated) {
    if (!navigator.serviceWorker) throw Error("Soma requires a secure context (HTTPS or localhost)");
    await navigator.serviceWorker.register("./sw.js");
    await navigator.serviceWorker.ready;
    if (sessionStorage.getItem("soma-coi-reload") === "1")
      throw Error("Cross-origin isolation unavailable after service-worker activation");
    sessionStorage.setItem("soma-coi-reload","1");
    if (!navigator.serviceWorker.controller) await new Promise(resolve=>{
      navigator.serviceWorker.addEventListener("controllerchange",resolve,{once:true});
    });
    location.reload();
    return;
  }
  sessionStorage.removeItem("soma-coi-reload");
  await import("./app.js");
  await import("./web-console.js");
}
boot().catch(e=>{document.getElementById("notice").textContent=String(e);});

