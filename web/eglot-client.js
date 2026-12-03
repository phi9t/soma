// The editor worker runs Emacs's blocking event loop. Launch the analysis
// worker here so browser events, failure reporting and cleanup stay live.
export function setupEglot(frame) {
  const sessions = new Map();
  function fail({message, shared}, reason) {
    const signal = new Int32Array(shared, 0, 1);
    if (Atomics.load(signal, 0)) return;
    const error = {code: -32603, message: reason};
    const response = message.id == null ? [] : [{jsonrpc: "2.0", id: message.id, error}];
    const bytes = new TextEncoder().encode(JSON.stringify(response));
    new Uint8Array(shared, 4).set(bytes);
    Atomics.store(signal, 0, bytes.length);
  }
  function close(id) {
    const session = sessions.get(id);
    if (session) { session.worker.terminate(); sessions.delete(id); }
  }
  frame.addEventListener("load", () => { for (const id of sessions.keys()) close(id); });
  window.addEventListener("message", event => {
    const m = event.data;
    if (event.origin !== location.origin || event.source !== frame.contentWindow || m?.type !== "soma-eglot") return;
    if (m.close) { close(m.session); return; }
    if (!(m.shared instanceof SharedArrayBuffer) || !Number.isInteger(m.session)) return;
    if (m.message?.method === "initialize") {
      close(m.session);
      const worker = new Worker(new URL("./ty-lsp-worker.js", import.meta.url), {type: "module", name: "Soma Eglot"});
      const pending = new Map();
      worker.onmessage = ({data}) => { if (data.type === "ack") pending.delete(data.ticket); };
      worker.onerror = event => {
        if (sessions.get(m.session)?.worker !== worker) return;
        for (const item of pending.values()) fail(item, event.message || "Local Eglot worker failed");
        close(m.session);
      };
      sessions.set(m.session, {worker, pending, sequence: 0});
    }
    const session = sessions.get(m.session);
    if (!session) { fail(m, "Local ty worker stopped. Reconnect with M-x eglot-reconnect."); return; }
    const ticket = ++session.sequence;
    session.pending.set(ticket, m);
    try {
      session.worker.postMessage({message: m.message, files: m.files, shared: m.shared, ticket});
    } catch (error) {
      session.pending.delete(ticket);
      fail(m, error.message);
    }
  });
}
