// Static hosts can acquire COOP/COEP on a controlled navigation. Carry the
// one-retry marker on that navigation itself: Chromium can split storage
// between the initial document and the new isolated browsing context.
async function boot() {
  const marker = "__soma_isolate";
  const url = new URL(location.href);
  const retried = url.searchParams.get(marker) === "1";
  if (retried) {
    url.searchParams.delete(marker);
    history.replaceState(history.state, "", url);
  }
  if (!crossOriginIsolated) {
    if (retried) throw Error("Cross-origin isolation unavailable after service-worker activation");
    if (!navigator.serviceWorker) throw Error("Soma requires a secure context (HTTPS or localhost)");
    const script = new URL("./sw.js", import.meta.url).href;
    await navigator.serviceWorker.register(script);
    await new Promise(resolve => {
      const check = () => {
        if (navigator.serviceWorker.controller?.scriptURL === script) {
          navigator.serviceWorker.removeEventListener("controllerchange", check);
          resolve();
        }
      };
      navigator.serviceWorker.addEventListener("controllerchange", check);
      check();
    });
    url.searchParams.set(marker, "1");
    location.replace(url);
    return;
  }
  await import("./app.js");
  await import("./web-console.js");
}
boot().catch(error => { document.getElementById("notice").textContent = String(error); });
