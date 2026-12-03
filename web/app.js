import "./offline.js";
import {openWorkspace} from "./workspace.js";
import {setupLayout} from "./layout.js";
import {setupDebugPanel} from "./debug-panel.js";
import {DebugSession} from "./debug-session.js";
import {createDebugMailbox} from "./debug-transport.js";
import {registerDebugAdapter} from "./debug-adapter.js";
import {setupEglot} from "./eglot-client.js";
import {setupTy} from "./ty-client.js";

import {sendEditorMessage} from "./editor-bridge.js";

const $ = id => document.getElementById(id);
const frame = $("editor");
const output = $("output");
const code = $("code");
const layout = setupLayout(frame);
const ty = setupTy(frame);
setupEglot(frame);
const history = [];
let historyIndex = 0, draft = "";
let worker, interrupt, busy = false, ready = false, editorReady = false;
let generation = 0, seq = 0, latestImage, starting = false;
const editorQueue = [];
let activeOrg = null, editorGeneration = 0;

function editorMessage(message) {
  return editorReady && sendEditorMessage(frame, message);
}
const debug = new DebugSession({
  update(state) {
    panel.update(state);
    if (busy && state.phase === "paused") status("Python · paused");
    else if (busy && state.phase === "running") status("Python · debugging");
  },
  editor: editorMessage,
  interrupt: () => {
    if (interrupt) Atomics.store(interrupt, 0, 2);
    worker?.postMessage({type: "debug-cancel", id: debug.state.runId});
  }
});
const panel = setupDebugPanel({
  request: (command, args) => debug.request(command, args),
  start: action => editorMessage({type: "debug-action", action}),
  openSource: selected => { layout.revealEditor(); debug.select(selected); },
  stop: () => { clearEditorQueue(); return debug.stop(); },
  renderFigure: render
});
function debugFailure(message) {
  $("notice").textContent = message;
  $("debug-notice").textContent = message;
  line(message, "error");
}
function launchDebug(msg, org = null) {
  if (!ready || busy || (!msg.postMortem && typeof msg.code !== "string") ||
      (msg.postMortem && !debug.state.hasTraceback)) {
    const reason = busy ? "Python is busy" : msg.postMortem ? "No retained Python traceback" : "Python is unavailable";
    editorMessage({type: "debug-state", state: "rejected", editorId: msg.editorId, reason});
    replyOrg(org, {cancelled: reason});
    throw Error(reason);
  }
  const label = msg.postMortem ? "Inspect last exception" : (msg.file || "<debug>") + ":" + (msg.line || 1);
  let mailbox;
  try {
    mailbox = createDebugMailbox();
  } catch {
    const reason = "Shared memory is unavailable. Reload Soma in a cross-origin isolated tab.";
    editorMessage({type: "debug-state", state: "rejected", editorId: msg.editorId, reason});
    replyOrg(org, {cancelled: reason});
    throw Error(reason);
  }
  const accepted = submit({...msg, type: "debug", mailbox}, label, org);
  if (!accepted) editorMessage({type: "debug-state", state: "rejected", editorId: msg.editorId,
    reason: "Could not send the debug run to Python"});
  return accepted;
}
registerDebugAdapter(debug, launchDebug);

async function editorDebug(msg) {
  try {
    if (msg.type === "debug-launch" || msg.type === "debug-post-mortem") {
      const org = Number.isSafeInteger(msg.orgId) ? {id: msg.orgId, mode: msg.orgMode, editor: editorGeneration} : null;
      launchDebug({...msg, postMortem: msg.type === "debug-post-mortem"}, org);
    } else if (msg.type === "debug-command") {
      if ((msg.runId != null && msg.runId !== debug.state.runId) ||
          (msg.stopId != null && msg.stopId !== debug.state.stopId)) throw Error("That debugger stop has ended");
      if (msg.command === "inspect") {
        if (debug.state.phase !== "paused") throw Error("Pause Python before inspecting an expression");
        panel.show();
        await panel.inspect(msg.expression);
      } else if (msg.command === "terminate") {
        clearEditorQueue();
        await debug.stop();
      } else if (msg.command === "setBreakpoints") {
        const {file, revision, breakpoints} = msg;
        const result = await debug.request("setBreakpoints", {file, revision, breakpoints});
        debug.tellBreakpoints(result);
      } else await debug.request(msg.command);
    }
  } catch (error) {
    debugFailure(error.message);
  }
}

function replyOrg(ticket, data) {
  if (ticket && ticket.editor === editorGeneration && editorReady) {
    sendEditorMessage(frame, {type: "org-result", id: ticket.id, ...data});
  }
}

function finishOrg(result) {
  if (!activeOrg) return;
  const parts = [activeOrg.mode === "output" ? result.stdout : result.result, result.stderr, result.error];
  for (const figure of result.figures || []) {
    parts.push("Figure: " + (figure.layout?.title?.text || "Untitled"));
  }
  const content = parts.filter(s => s != null && s !== "").map(s => s.replace(/\r\n?/g, "\n").replace(/\n$/, "")).join("\n");
  // Bound terminal traffic. The REPL keeps the full kernel response.
  const chars = Array.from(content);
  const text = chars.length > 2400 ? chars.slice(0, 2400).join("") + "\n[… see Python for full output]" : content;
  replyOrg(activeOrg, {text});
  activeOrg = null;
}

function drainEditorQueue() {
  if (!ready || busy || !editorQueue.length) return;
  const {message, label, org} = editorQueue.shift();
  submit(message, label, org);
}

function clearEditorQueue() {
  if (editorQueue.length) line("Cancelled " + editorQueue.length + " queued editor evaluation(s).");
  for (const job of editorQueue) replyOrg(job.org, {cancelled: "Queued evaluation cancelled"});
  editorQueue.length = 0;
}

function line(text, className = "muted") {
  const entry = document.createElement("div");
  entry.className = className;
  entry.textContent = text;
  output.append(entry);
  output.scrollTop = output.scrollHeight;
}

function status(label) {
  if (busy && debug.mailbox) label = debug.state.phase === "paused" ? "Python · paused" : "Python · debugging";
  $("status").textContent = label + (editorQueue.length ? " · " + editorQueue.length + " queued" : "");
  $("run").disabled = !ready || busy;
  $("interrupt").disabled = !busy || !interrupt;
  $("prompt").textContent = "In [" + (seq + 1) + "]";
}

function start() {
  debug.reset();
  replyOrg(activeOrg, {cancelled: "Python restarted"});
  activeOrg = null;
  worker?.terminate();
  const current = ++generation;
  ready = false;
  starting = true;
  clearEditorQueue();
  busy = false;
  interrupt = crossOriginIsolated ? new Uint8Array(new SharedArrayBuffer(1)) : null;
  status("Python starting");
  worker = new Worker("kernel-worker.js", {type:"module"});
  worker.onmessage = ({data: m}) => {
    if (current !== generation) return;
    if (m.type === "ready") {
      starting = false;
      ready = true;
      status("NumPy " + m.version + " · ready");
      line("CPython " + m.python + "  ·  NumPy " + m.version);
      debug.availability(editorReady && !busy);
      drainEditorQueue();
    } else if (m.type === "debug-event" || m.type === "debug-response") {
      debug.receive(m);
    } else if (m.type === "fatal") {
      starting = ready = busy = false;
      replyOrg(activeOrg, {cancelled: m.error});
      activeOrg = null;
      clearEditorQueue();
      debug.end("error", m.error);
      debug.availability(false, false);
      line(m.error, "error");
      status("Kernel failed");
    } else if (m.type === "result" && m.id === seq) {
      if (m.stdout) line(m.stdout, "result");
      if (m.stderr) line(m.stderr, "error");
      if (m.result != null) line(m.result, "result");
      if (m.error) line(m.error, "error");
      for (const figure of m.figures || []) render(figure);
      if (m.debugOutcome === "aborted") {
        replyOrg(activeOrg, {cancelled: "Debugger stopped"});
        activeOrg = null;
      } else finishOrg(m);
      debug.end(m.debugOutcome || (m.error ? "error" : "completed"), m.error || "", !!m.hasTraceback);
      busy = false;
      debug.availability(editorReady, m.hasTraceback ?? debug.state.hasTraceback);
      status("Python · ready");
      drainEditorQueue();
    }
  };
  worker.onerror = e => {
    if (current !== generation) return;
    starting = ready = busy = false;
    replyOrg(activeOrg, {cancelled: "Python worker failed"});
    activeOrg = null;
    clearEditorQueue();
    debug.end("error", e.message);
    debug.availability(false, false);
    line(e.message, "error");
    status("Kernel failed");
  };
  worker.postMessage({type: "init", interrupt: interrupt?.buffer});
}

function submit(message, label, org = null) {
  if (!ready || busy) {
    const reason = busy ? "Python is running. Interrupt or wait for the result." : "Python is starting or unavailable.";
    $("notice").textContent = reason;
    line(reason, "error");
    replyOrg(org, {cancelled: reason});
    return false;
  }
  if (interrupt) Atomics.store(interrupt, 0, 0);
  // Posting can throw synchronously while cloning response data. A job is
  // running only after the worker accepts it, so a failed handoff can retry.
  try {
    worker.postMessage({...message, id: seq + 1});
  } catch (error) {
    const reason = "Could not send " + label + " to Python: " + error.message;
    $("notice").textContent = reason;
    line(reason, "error");
    replyOrg(org, {cancelled: reason});
    status("Python · ready");
    queueMicrotask(drainEditorQueue);
    return false;
  }
  busy = true;
  activeOrg = org;
  seq++;
  if (message.type === "debug") {
    debug.begin(seq, message.mailbox, message);
    layout.revealResults();
    panel.show();
  } else {
    debug.availability(false, message.type === "eval" ? false : debug.state.hasTraceback);
    showScience();
  }
  line("In [" + seq + "]  " + label, "entry input");
  status("Python · running");
  return true;
}

function showScience() {
  document.querySelector('[data-view="science"]').click();
}

function render(figure) {
  $("empty").hidden = true;
  const card = document.createElement("article");
  card.className = "figure-card";
  const div = document.createElement("div");
  div.className = "figure";
  const remove = document.createElement("button");
  remove.type = "button";
  remove.textContent = "Remove";
  remove.setAttribute("aria-label", "Remove " + (figure.layout.title?.text || "figure"));
  const count = () => {
    const n = $("figures").querySelectorAll(".figure-card").length;
    $("plot-count").textContent = n ? n + (n === 1 ? " figure" : " figures") : "No figures";
    $("empty").hidden = n !== 0;
  };
  const observer = new ResizeObserver(() => {
    if (div.isConnected && div.clientWidth > 0 && div._fullLayout) Plotly.Plots.resize(div).catch(() => {});
  });
  remove.onclick = () => {
    observer.disconnect();
    Plotly.purge(div);
    card.remove();
    count();
  };
  card.append(div, remove);
  $("figures").prepend(card);
  $("figures").scrollTop = 0;
  const axis = {gridcolor: "#36404c", zerolinecolor: "#55616f"};
  const layout = {paper_bgcolor: "#1b222b", plot_bgcolor: "#171d25", font: {color: "#dce5ee"},
    margin: {l: 48, r: 18, t: 48, b: 40}, autosize: true,
    xaxis: axis, yaxis: axis, scene: {xaxis: axis, yaxis: axis, zaxis: axis}, ...figure.layout};
  Plotly.newPlot(div, figure.data, layout, {displaylogo: false, scrollZoom: true, responsive: true})
    .then(() => { if (div.isConnected) observer.observe(div); })
    .catch(err => { line("Could not draw figure: " + err, "error"); remove.click(); });
  count();
}

$("repl").onsubmit = event => {
  event.preventDefault();
  const source = code.value;
  if (!source.trim()) return;
  if (!submit({type: "eval", code: source, file: "<In [" + (seq + 1) + "]>", line: 1}, source)) return;
  if (history.at(-1) !== source) history.push(source);
  historyIndex = history.length;
  draft = "";
  code.value = "";
  code.focus();
};

function focusEditor() {
  layout.revealEditor();
  if (editorReady) frame.contentDocument?.querySelector(".xterm-helper-textarea")?.focus();
}

code.addEventListener("keydown", event => {
  if (event.key === "Enter" && event.shiftKey) {
    event.preventDefault();
    $("repl").requestSubmit();
  } else if (event.key === "Escape") {
    event.preventDefault();
    focusEditor();
  } else if (event.altKey && ["ArrowUp", "ArrowDown"].includes(event.key) && history.length) {
    event.preventDefault();
    if (historyIndex === history.length) draft = code.value;
    const delta = event.key === "ArrowUp" ? -1 : 1;
    historyIndex = Math.max(0, Math.min(history.length, historyIndex + delta));
    code.value = history[historyIndex] ?? draft;
    code.setSelectionRange(code.value.length, code.value.length);
  }
});
$("try-surface").onclick = () => {
  if (!code.value.trim()) code.value = "u = np.linspace(-3, 3, 80)\nx, y = np.meshgrid(u, u)\nsurface(np.cos(x*x + y*y) / (1 + x*x + y*y), x=u, y=u, title='Wave field')";
  code.focus();
};
$("interrupt").onclick = () => {
  if (busy && interrupt) {
    clearEditorQueue();
    if (debug.mailbox) debug.stop().catch(e => debugFailure(e.message));
    else Atomics.store(interrupt, 0, 2);
    line("Interrupt requested.");
  }
};
$("restart").onclick = () => {
  if (confirm("Restart Python and clear its variables? Saved editor files are kept.")) start();
};
$("export").onclick = () => {
  if (!latestImage) return;
  const url = URL.createObjectURL(new Blob([latestImage]));
  const a = document.createElement("a");
  a.href = url;
  a.download = "soma-workspace.wasifs";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
window.addEventListener("message", async event => {
  if (event.origin !== location.origin || event.source !== frame.contentWindow) return;
  const m = event.data;
  if (m?.type === "wasmacs:options-request") {
    frame.contentWindow.postMessage({type: "wasmacs:options", extraEvals: ["(soma-open-workbench)"], fontSize: layout.fontSize()}, location.origin);
  } else if (m?.type === "wasmacs:user-image") {
    latestImage = m.bytes;
    $("export").disabled = !latestImage;
  } else if (m?.type === "wasmacs:message") {
    try {
      // The Wasmacs terminal has already decoded the UTF-8 OSC payload.
      const msg = JSON.parse(m.text);
      if (msg.type === "ready") {
        editorReady = true;
        debug.availability(ready && !busy);
        layout.applyFont();
        const qualified = msg.doom && msg.module && msg.profile && !msg.evil && msg.forward === "forward-char";
        const label = qualified ? "Doom " + msg.doom : msg.theme;
        $("editor-status").textContent = "Emacs " + msg.emacs + " · " + label;
        $("editor-status").title = "Theme: " + msg.theme + " · C-f: " + msg.forward;
        $("editor-status").dataset.theme = msg.theme;
        $("editor-status").dataset.doom = qualified ? msg.doom : "";
      } else if (editorReady && msg.type === "debug-editor-error") {
        debugFailure(msg.reason || "Emacs could not start the debugger");
      } else if (editorReady && ["debug-launch","debug-command","debug-post-mortem"].includes(msg.type)) {
        await editorDebug(msg);
      } else if (msg.type === "ty-request" && editorReady) {
        ty.request(msg);
      } else if (msg.type === "eval" && editorReady && typeof msg.code === "string") {
        const label = msg.file.split("/").pop() + ":" + msg.line + "  ·  " + msg.kind;
        const message = {type: "eval", code: msg.code, file: msg.file, line: msg.line, revision: msg.revision};
        const org = Number.isSafeInteger(msg.orgId)
          ? {id: msg.orgId, mode: msg.orgMode, editor: editorGeneration} : null;
        if (starting || busy) {
          editorQueue.push({message, label, org});
          status(starting ? "Python starting" : "Python · running");
        } else {
          submit(message, label, org);
        }
      } else if (msg.type === "focus-repl") {
        layout.revealResults();
        showScience();
        code.focus();
      }
    } catch (err) {
      line("Editor message error: " + err, "error");
    }
  }
});
openWorkspace(frame, () => {
  editorGeneration++;
  if (debug.mailbox) debug.stop().catch(e => debugFailure(e.message));
  debug.availability(false);
  clearEditorQueue();
  ty.reset();
  editorReady = false;
  latestImage = null;
  $("export").disabled = true;
  $("editor-status").textContent = "Emacs starting";
  delete $("editor-status").dataset.doom;
}).catch(error => { $("notice").textContent = error.message; });

window.addEventListener("soma:response", event => {
  submit({type: "response", response: event.detail}, "HTTP " + event.detail.status + " → response");
});
start();
