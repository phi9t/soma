// On plain static hosting, the first controlled reload supplies isolation.
const root = new URL("./", self.location.href);
const prefix = "soma-assets-" + root.pathname + "-";
const metaName = prefix + "current";
const pointer = new URL(".soma-active-release", root).href;
const marker = new URL(".soma-cache-complete", root).href;
const manifestURL = new URL("assets.json", root).href;
const inScope = url => url.origin === root.origin && url.pathname.startsWith(root.pathname);
const releaseName = name => name.startsWith(prefix) && /^[a-f0-9]{64}-ready$/.test(name.slice(prefix.length));

function isolated(response) {
  if (response.status === 0) return response;
  const headers = new Headers(response.headers);
  headers.set("Cross-Origin-Opener-Policy", "same-origin");
  headers.set("Cross-Origin-Embedder-Policy", "require-corp");
  headers.set("Cross-Origin-Resource-Policy", "same-origin");
  return new Response(response.body, {
    status: response.status, statusText: response.statusText, headers,
  });
}

self.addEventListener("install", event => event.waitUntil(self.skipWaiting()));
self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));

let active;
async function lookupActive() {
  const metadata = await caches.open(metaName);
  const saved = await metadata.match(pointer);
  if (saved) {
    const name = await saved.text();
    if (releaseName(name) && await caches.match(marker, {cacheName: name})) return name;
  }
  // A previous Soma build kept completed releases without a pointer.
  for (const name of (await caches.keys()).reverse()) {
    if (releaseName(name) && await caches.match(marker, {cacheName: name})) return name;
  }
  return null;
}

function activeRelease() {
  return active ??= lookupActive().catch(error => {
    active = undefined;
    throw error;
  });
}

async function sha256(bytes) {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(digest, byte => byte.toString(16).padStart(2, "0")).join("");
}

const subscribers = new Set();
let installation;
function report(message) {
  for (const port of subscribers) port.postMessage(message);
}

async function provision() {
  const response = await fetch(manifestURL, {cache: "no-store"});
  if (!response.ok) throw Error("Cannot fetch asset list (HTTP " + response.status + ")");
  const manifest = await response.json();
  if (!Array.isArray(manifest) || !manifest.some(entry => entry.path === "index.html")) {
    throw Error("Invalid offline asset list");
  }
  const json = JSON.stringify(manifest);
  const name = prefix + await sha256(new TextEncoder().encode(json)) + "-ready";
  const previous = await activeRelease();
  if (name === previous) return;
  const cache = await caches.open(name);
  const total = manifest.reduce((sum, entry) => sum + entry.bytes, 0);
  let verified = 0;
  try {
    for (const entry of manifest) {
      const url = new URL(entry.path, root);
      if (!inScope(url) || url.href === marker || url.href === pointer) throw Error("Invalid asset path");
      const res = await fetch(url, {cache: "no-store"});
      if (!res.ok) throw Error(entry.path + " (HTTP " + res.status + ")");
      const bytes = await res.arrayBuffer();
      if (bytes.byteLength !== entry.bytes || await sha256(bytes) !== entry.sha256) {
        throw Error("Checksum mismatch for " + entry.path);
      }
      // Preserve MIME types for module workers and Wasm streaming. Fetch has
      // already undone the server's HTTP transport encoding.
      const headers = new Headers(res.headers);
      headers.delete("Content-Encoding");
      headers.delete("Content-Length");
      await cache.put(url, new Response(bytes, {headers}));
      verified += bytes.byteLength;
      report({text: "Saving offline · " + Math.floor(100 * verified / total) + "%"});
    }
    await cache.put(manifestURL, new Response(json, {headers: {"Content-Type": "application/json"}}));
    const meta = await caches.open(metaName);
    await cache.put(marker, new Response("complete"));
    await meta.put(pointer, new Response(name));
  } catch (error) {
    await caches.delete(name);
    throw error;
  }
  active = Promise.resolve(name);
  // Cleanup is best effort once the new snapshot is committed.
  for (const key of await caches.keys()) {
    if (releaseName(key) && key !== name) await caches.delete(key).catch(() => {});
  }
}

self.addEventListener("message", event => {
  const port = event.ports[0];
  if (!port) return;
  if (event.data?.type === "offline-status") {
    event.waitUntil(activeRelease().then(name => {
      port.postMessage({cached: Boolean(name)});
      port.close();
    }));
    return;
  }
  if (event.data?.type !== "cache-all") return;
  subscribers.add(port);
  installation ??= provision()
    .then(() => report({done: true, ok: true, text: "Offline assets verified and cached."}))
    .catch(error => report({done: true, ok: false, text: "Offline caching failed: " + error.message}))
    .finally(() => {
      for (const subscriber of subscribers) subscriber.close();
      subscribers.clear();
      installation = undefined;
    });
  event.waitUntil(installation);
});

self.addEventListener("fetch", event => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || !inScope(url)) return;
  event.respondWith((async () => {
    const current = await activeRelease();
    if (current) {
      // Wasmacs cache-busts its pdump, JS workers, and split payloads. The
      // snapshot's digest already versions these same-origin asset keys.
      url.search = "";
      if (url.pathname.endsWith("/")) url.pathname += "index.html";
      const hit = await caches.match(url.href, {cacheName: current});
      if (hit) return isolated(hit);
    }
    return isolated(await fetch(req));
  })());
});
