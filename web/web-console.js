// All sends begin in the request form. Selecting history or a HAR only edits the UI.
import {observedSchema, pointer, preview, responseDiff} from "./http-data.mjs";

const $ = id => document.getElementById(id);
const form = $("http-form"), result = $("http-result"), notice = $("http-notice");
const storageKey = "soma.http.history.v1:" + new URL(".", import.meta.url).pathname;
const sensitive = /^(authorization|proxy-authorization|cookie|set-cookie|x-api-key|x-auth-token|api-key)$/i;
const secretQuery = /(?:token|secret|passw(?:or)?d|signature|credential|api.?key|session)|^(?:key|sig|auth|code)$/i;
const allowedMethods = new Set(Array.from($("http-method").options, option => option.value));
const maxEntries = 20, maxBytes = 8_000_000, responseLimit = 2_000_000;
let records = [], captures = [], active = null, selected = "", view = "raw";
let baselines = {schema: "", diff: ""};

function publicURL(raw, dropQuery = false) {
  const url = new URL(raw);
  if (!["https:", "http:"].includes(url.protocol)) throw Error("Use an HTTP(S) URL.");
  url.username = ""; url.password = ""; url.hash = "";
  if (dropQuery) url.search = "";
  else for (const key of [...url.searchParams.keys()]) if (secretQuery.test(key)) url.searchParams.delete(key);
  return url.href;
}

function readArchive() {
  const raw = localStorage.getItem(storageKey);
  if (raw === null) return null;
  const saved = JSON.parse(raw);
  if (!Array.isArray(saved)) throw Error("Invalid saved HTTP history.");
  return saved.slice(0, maxEntries).filter(entry => entry && typeof entry.id === "string" &&
    entry.id.length <= 64 && typeof entry.url === "string" && entry.url.length <= 16384 &&
    Number.isFinite(entry.time) && allowedMethods.has(entry.method) &&
    (entry.status === null || Number.isInteger(entry.status))).flatMap(entry => {
      try {
        return [{id: entry.id, url: publicURL(entry.url, true), method: entry.method,
          status: entry.status, time: entry.time}];
      } catch { return []; }
    });
}

function saveAddresses(entries, enabling = false) {
  try {
    // Explicitly enabling persistence can also repair an older malformed archive.
    let saved;
    try { saved = readArchive(); } catch (error) { if (!enabling) throw error; }
    if (saved === null && !enabling) { $("http-remember").checked = false; return; }
    const merged = new Map((saved || []).map(entry => [entry.id, entry]));
    for (const {id, url, method, status, time} of entries) {
      const address = publicURL(url, true);
      if (address.length <= 16384) merged.set(id, {id, url: address, method, status, time});
    }
    const recent = [...merged.values()].sort((a,b) => b.time - a.time).slice(0, maxEntries);
    localStorage.setItem(storageKey, JSON.stringify(recent));
  } catch {
    $("http-remember").checked = false;
    notice.textContent = "Browser storage unavailable. New history stays in this tab.";
  }
}

try {
  const saved = readArchive();
  records = saved || [];
  $("http-remember").checked = saved !== null;
} catch { notice.textContent = "Saved HTTP history could not be loaded."; }
window.addEventListener("storage", event => {
  if (event.key === storageKey || event.key === null) {
    $("http-remember").checked = event.key === storageKey && event.newValue !== null;
  }
});

$("http-remember").onchange = event => {
  if (event.target.checked) saveAddresses(records, true);
  else {
    try { localStorage.removeItem(storageKey); }
    catch { notice.textContent = "The browser could not erase saved addresses."; }
  }
};

function summary(entry) {
  return new Date(entry.time).toLocaleTimeString() + " · " + entry.method + " " +
    (entry.status ?? (entry.cancelled ? "Cancelled" : "Failed")) + " · " + entry.url;
}

function renderHistory() {
  const history = $("http-history");
  history.replaceChildren(...records.map(entry => new Option(summary(entry), entry.id)));
  if (!records.length) history.add(new Option("No requests yet", ""));
  history.value = selected;
  history.disabled = !records.length;
  $("http-clear").disabled = !records.length;
  $("http-reuse").disabled = !records.length;
}

function jsonNode(key, value, path, expand = false) {
  if (value === null || typeof value !== "object") {
    const line = document.createElement("div"), content = document.createElement("span");
    content.className = "json-value"; line.title = path || "JSON root";
    if (typeof value === "string" && value.length > 180) {
      const details = document.createElement("details"), summary = document.createElement("summary");
      summary.textContent = key + " · string (" + value.length + " characters)";
      summary.title = path || "JSON root"; details.append(summary, content);
      details.addEventListener("toggle", () => { if (details.open) content.textContent = JSON.stringify(value); }, {once:true});
      return details;
    }
    content.textContent = JSON.stringify(value);
    line.append(key + "  ", content);
    return line;
  }

  const details = document.createElement("details"), summary = document.createElement("summary");
  const list = document.createElement("div"), array = Array.isArray(value);
  const keys = array ? null : Object.keys(value);
  const count = array ? value.length : keys.length;
  summary.textContent = key + "  " + (array ? "[" + count + "]" : "{" + count + "}");
  summary.title = path || "JSON root";
  details.append(summary, list);
  let cursor = 0;
  function showMore() {
    const end = Math.min(cursor + 40, count);
    while (cursor < end) {
      const name = array ? cursor : keys[cursor];
      list.append(jsonNode(array ? String(name) : JSON.stringify(name), value[name], pointer(path, name)));
      cursor++;
    }
    if (cursor < count) {
      const more = document.createElement("button");
      more.textContent = "Show next " + Math.min(40, count - cursor);
      more.onclick = () => { more.remove(); showMore(); };
      list.append(more);
    }
  }
  if (expand) { showMore(); details.open = true; }
  else details.addEventListener("toggle", () => { if (details.open && !cursor) showMore(); });
  return details;
}

function renderResponse() {
  const entry = records.find(item => item.id === selected);
  const response = entry?.response, isJson = !!response && entry.isJson;
  const others = records.filter(item => item.id !== selected && item.response);
  const enabled = {raw: true, tree: isJson, schema: isJson, diff: !!response && !!others.length};
  if (!enabled[view]) view = "raw";
  for (const button of document.querySelectorAll("[data-http-view]")) {
    const name = button.dataset.httpView;
    button.disabled = !enabled[name]; button.setAttribute("aria-pressed", String(name === view));
  }
  $("http-python").disabled = !response;
  $("http-summary").textContent = entry ? (entry.status ?? (entry.cancelled ? "Cancelled" : "Failed")) +
    (entry.ms !== undefined ? " · " + entry.ms + " ms" : "") + (response?.truncated ? " · truncated" : "") : "";
  const choices = view === "schema" ? others.filter(item => item.isJson) : others;
  const picker = $("http-baseline");
  $("http-baseline-label").hidden = !(choices.length && ["schema", "diff"].includes(view));
  let baseline;
  if (!$("http-baseline-label").hidden) {
    $("http-baseline-caption").textContent = view === "schema" ? "Additional schema sample" : "Compare from";
    picker.replaceChildren(...choices.map(item => new Option(summary(item), item.id)));
    if (view === "schema") picker.add(new Option("Selected response only", ""), 0);
    if (view === "diff" && !choices.some(item => item.id === baselines.diff)) {
      baselines.diff = (choices.find(item => entry.url === item.url && entry.method === item.method) || choices[0]).id;
    }
    picker.value = baselines[view];
    baseline = choices.find(item => item.id === picker.value)?.response;
  }
  const tree = $("http-tree");
  tree.hidden = view !== "tree"; result.hidden = !tree.hidden; tree.replaceChildren();
  if (!entry) result.textContent = "Send a request to inspect its response.";
  else if (!response) result.textContent = entry.error || "Only the address and status are available. Load it in the composer to send a new request.";
  else if (view === "tree") {
    result.textContent = "";
    tree.append(jsonNode("$", response.body, "", true));
  } else if (view === "schema") {
    const samples = baseline ? [baseline.body, response.body] : [response.body];
    const {schema, partial} = observedSchema(samples);
    result.textContent = "Inferred from " + samples.length + (samples.length === 1 ? " response" : " responses") +
      (partial ? " · sampling limit reached" : "") + "\n\n" + JSON.stringify(schema, null, 2);
  } else if (view === "diff" && baseline) {
    const {changes, partial} = responseDiff(baseline, response);
    const warnings = (baseline.truncated || response.truncated ? "Comparing available response bytes.\n" : "") +
      (partial ? "Comparison limit reached.\n" : "");
    result.textContent = warnings + (changes.join("\n") || (partial ? "No differences in inspected data." : "Responses match."));
  } else {
    result.textContent = entry.status + " " + entry.statusText + " · " + entry.ms + " ms\n" +
      response.headers.map(pair => pair.join(": ")).join("\n") + "\n\n" + entry.raw +
      (response.truncated ? "\n[response truncated]" : "");
  }
}

function selectRecord(id) {
  selected = id;
  baselines = {schema: "", diff: ""};
  renderHistory(); renderResponse();
}

function record(entry) {
  records = [entry, ...records].slice(0, maxEntries);
  let bytes = 0;
  for (const item of records) {
    bytes += item.size || 0;
    if (bytes > maxBytes && item.response) {
      delete item.response; delete item.raw; delete item.size;
    }
  }
  if ($("http-remember").checked) saveAddresses([entry]);
  selectRecord(entry.id);
}

$("http-history").onchange = event => { selectRecord(event.target.value); notice.textContent = ""; };
$("http-baseline").onchange = event => { baselines[view] = event.target.value; renderResponse(); };
for (const button of document.querySelectorAll("[data-http-view]")) {
  button.onclick = () => { view = button.dataset.httpView; renderResponse(); };
}
$("http-clear").onclick = () => {
  if ($("http-remember").checked) {
    try { localStorage.setItem(storageKey, "[]"); }
    catch { notice.textContent = "The browser could not clear saved addresses."; return; }
  }
  records = []; selectRecord(""); notice.textContent = "History cleared.";
};

function loadRequest(entry) {
  if (!entry || !allowedMethods.has(entry.method)) return;
  $("http-url").value = entry.url; $("http-method").value = entry.method;
  $("http-headers").value = (entry.headers || []).map(pair => pair.join(": ")).join("\n");
  $("http-body").value = "";
  notice.textContent = "Request loaded. Review the URL, headers and body before sending.";
}
$("http-reuse").onclick = () => loadRequest(records.find(entry => entry.id === selected));

function parseHeaders(raw) {
  return new Headers(raw.split("\n").filter(line => line.trim()).map(line => {
    const split = line.indexOf(":");
    if (split <= 0) throw Error("Enter one header per line as Name: value.");
    return [line.slice(0, split).trim(), line.slice(split + 1).trim()];
  }));
}

async function request() {
  if (active) return;
  const controller = new AbortController();
  let entry;
  active = controller; $("http-send").disabled = true; $("http-cancel").disabled = false;
  notice.textContent = "Sending…";
  try {
    const url = new URL($("http-url").value), method = $("http-method").value;
    if (!["https:", "http:"].includes(url.protocol) || url.username || url.password)
      throw Error("Use an HTTP(S) URL without embedded credentials.");
    const headers = parseHeaders($("http-headers").value);
    const body = ["GET","HEAD"].includes(method) ? undefined : $("http-body").value;
    entry = {id: crypto.randomUUID(), method, url: publicURL(url), time: Date.now(), status: null};
    const start = performance.now();
    const r = await fetch(url, {method, headers, body, credentials: "omit", signal: controller.signal,
      redirect: "error", cache: "no-store", referrerPolicy: "no-referrer"});
    const reader = r.body?.getReader(), chunks = [];
    let size = 0, truncated = false;
    if (reader) while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      const remaining = responseLimit - size;
      chunks.push(value.subarray(0, remaining)); size += Math.min(value.length, remaining);
      if (value.length > remaining) { truncated = true; await reader.cancel(); break; }
    }
    const bytes = new Uint8Array(size);
    let offset = 0;
    for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
    entry.raw = new TextDecoder().decode(bytes); entry.size = size;
    entry.ms = Math.round(performance.now() - start);
    entry.status = r.status; entry.statusText = r.statusText;
    let parsed = entry.raw;
    if (!truncated) try { parsed = JSON.parse(entry.raw); entry.isJson = true; } catch {}
    entry.response = {status: r.status, url: publicURL(r.url || url),
      headers: Array.from(r.headers).filter(([name]) => !sensitive.test(name)), body: parsed, truncated};
    notice.textContent = "";
  } catch (error) {
    if (!entry) { notice.textContent = String(error); return; }
    entry.cancelled = controller.signal.aborted;
    entry.error = entry.cancelled ? "Request cancelled." :
      "Request failed. Check the address, network, CORS, mixed-content policy and redirects.";
    notice.textContent = "";
  } finally {
    active = null; $("http-send").disabled = false; $("http-cancel").disabled = true;
  }
  record(entry);
}

form.onsubmit = event => { event.preventDefault(); request(); };
$("http-cancel").onclick = () => active?.abort();
$("http-python").onclick = () => {
  const response = records.find(entry => entry.id === selected)?.response;
  if (response) window.dispatchEvent(new CustomEvent("soma:response", {detail: response}));
};
$("http-har").onchange = async event => {
  const file = event.target.files[0]; if (!file) return;
  try {
    if (file.size > 20_000_000) throw Error("HAR exceeds the 20 MB limit.");
    const har = JSON.parse(await file.text());
    if (!Array.isArray(har.log?.entries)) throw Error("Invalid HAR.");
    captures = har.log.entries.slice(0,1000).flatMap(item => {
      const req = item?.request;
      if (!req || !allowedMethods.has(req.method)) return [];
      try {
        return [{method:req.method, url:publicURL(req.url), status:item.response?.status ?? "",
          headers:(req.headers || []).filter(h => !sensitive.test(h.name)).map(h => [h.name,h.value])}];
      } catch { return []; }
    });
    $("http-captures").replaceChildren(...captures.map((item, i) => new Option(item.method + " " + item.status + " " + item.url, i)));
    notice.textContent = "Imported " + captures.length + " request addresses. Select one to review it in the composer.";
  } catch (error) { notice.textContent = String(error); }
  event.target.value = "";
};
$("http-load").onclick = () => loadRequest(captures[Number($("http-captures").value)]);
document.querySelectorAll("[data-view]").forEach(button => button.onclick = () => {
  const web = button.dataset.view === "web";
  $("science-pane").hidden = web; $("web-pane").hidden = !web;
  document.querySelectorAll("[data-view]").forEach(item => item.setAttribute("aria-pressed", String(item === button)));
});
selectRecord(records[0]?.id || "");
