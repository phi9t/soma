import "./offline.js";
import {openWorkspace} from "./workspace.js";

const $ = id => document.getElementById(id);
const frame = $("editor");
const output = $("output");
const code = $("code");
const history = [];
let historyIndex = 0, draft = "";
let worker, interrupt, busy = false, ready = false, editorReady = false;
let generation = 0, seq = 0, latestImage, starting = false;
const editorQueue = [];

function drainEditorQueue() {
  if (!ready || busy || !editorQueue.length) return;
  const {message, label} = editorQueue.shift();
  submit(message, label);
}

function clearEditorQueue() {
  if (editorQueue.length) line("Cancelled " + editorQueue.length + " queued editor evaluation(s).");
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
  $("status").textContent = label + (editorQueue.length ? " · " + editorQueue.length + " queued" : "");
  $("run").disabled = !ready || busy;
  $("interrupt").disabled = !busy || !interrupt;
  $("prompt").textContent = "In [" + (seq + 1) + "]";
}

function start() {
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
      drainEditorQueue();
    } else if (m.type === "fatal") {
      starting = ready = busy = false;
      clearEditorQueue();
      line(m.error, "error");
      status("Kernel failed");
    } else if (m.type === "result" && m.id === seq) {
      if (m.stdout) line(m.stdout, "result");
      if (m.stderr) line(m.stderr, "error");
      if (m.result != null) line(m.result, "result");
      if (m.error) line(m.error, "error");
      for (const figure of m.figures || []) render(figure);
      busy = false;
      status("Python · ready");
      drainEditorQueue();
    }
  };
  worker.onerror = e => {
    if (current !== generation) return;
    starting = ready = busy = false;
    clearEditorQueue();
    line(e.message, "error");
    status("Kernel failed");
  };
  worker.postMessage({type: "init", interrupt: interrupt?.buffer});
}

function submit(message, label) {
  if (!ready || busy) {
    const reason = busy ? "Python is running. Interrupt or wait for the result." : "Python is starting or unavailable.";
    $("notice").textContent = reason;
    line(reason, "error");
    return false;
  }
  if (interrupt) Atomics.store(interrupt, 0, 0);
  busy = true;
  seq++;
  showScience();
  line("In [" + seq + "]  " + label, "entry input");
  status("Python · running");
  worker.postMessage({...message, id: seq});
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
    margin: {l: 48, r: 18, t: 48, b: 40}, autosize: true, height: 305,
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
    Atomics.store(interrupt, 0, 2);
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
    frame.contentWindow.postMessage({type: "wasmacs:options", extraEvals: ["(soma-open-workbench)"]}, location.origin);
  } else if (m?.type === "wasmacs:user-image") {
    latestImage = m.bytes;
    $("export").disabled = !latestImage;
  } else if (m?.type === "wasmacs:message") {
    try {
      // The Wasmacs terminal has already decoded the UTF-8 OSC payload.
      const msg = JSON.parse(m.text);
      if (msg.type === "ready") {
        editorReady = true;
        const qualified = msg.doom && msg.module && msg.profile && !msg.evil && msg.forward === "forward-char";
        const label = qualified ? "Doom " + msg.doom : msg.theme;
        $("editor-status").textContent = "Emacs " + msg.emacs + " · " + label;
        $("editor-status").title = "Theme: " + msg.theme + " · C-f: " + msg.forward;
        $("editor-status").dataset.theme = msg.theme;
        $("editor-status").dataset.doom = qualified ? msg.doom : "";
      } else if (msg.type === "eval" && editorReady && typeof msg.code === "string") {
        const label = msg.file.split("/").pop() + ":" + msg.line + "  ·  " + msg.kind;
        const message = {type: "eval", code: msg.code, file: msg.file, line: msg.line};
        if (starting || busy) {
          editorQueue.push({message, label});
          status(starting ? "Python starting" : "Python · running");
        } else {
          submit(message, label);
        }
      } else if (msg.type === "focus-repl") {
        showScience();
        code.focus();
      }
    } catch (err) {
      line("Editor message error: " + err, "error");
    }
  }
});
openWorkspace(frame, () => {
  editorReady = false;
  latestImage = null;
  $("export").disabled = true;
  $("editor-status").textContent = "Emacs starting";
  delete $("editor-status").dataset.doom;
}).catch(error => { $("notice").textContent = error.message; });

const divider = $("divider");
function sizeEditor(percent) {
  const size = Math.round(Math.max(25, Math.min(78, percent)));
  document.querySelector(".editor").style.flexBasis = size + "%";
  divider.setAttribute("aria-valuenow", size);
}
divider.onpointerdown = event => {
  divider.setPointerCapture(event.pointerId);
  document.body.classList.add("resizing");
};
divider.onpointermove = event => {
  if (divider.hasPointerCapture(event.pointerId)) sizeEditor(100 * event.clientX / window.innerWidth);
};
divider.onlostpointercapture = () => document.body.classList.remove("resizing");
divider.onkeydown = event => {
  if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
    event.preventDefault();
    sizeEditor(Number(divider.getAttribute("aria-valuenow")) + (event.key === "ArrowLeft" ? -3 : 3));
  }
};
window.addEventListener("soma:response", event => {
  submit({type: "response", response: event.detail}, "HTTP " + event.detail.status + " → response");
});
start();
