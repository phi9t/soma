import {requestDebugPause, wakeDebugger, writeDebugCommand} from "./debug-transport.js";

const controls = new Set(["next", "stepIn", "stepOut", "continue", "terminate"]);
const initial = () => ({phase: "idle", available: false, hasTraceback: false, frames: [],
  stopId: null, runId: null, reason: "", message: "", postMortem: false});

// Own exactly one kernel invocation. Inspection and execution control share a
// single command slot. All callbacks are invalidated at a stop or kernel boundary.
export class DebugSession {
  constructor({update, editor, interrupt}) {
    this.update = update;
    this.editor = editor;
    this.interrupt = interrupt;
    this.state = initial();
    this.queue = [];
    this.nextSeq = 0;
    this.listeners = new Set();
    this.breakpointListeners = new Set();
  }
  publish(changes) {
    this.state = {...this.state, ...changes};
    this.update(this.state);
    for (const listener of this.listeners) listener(this.state);
  }
  availability(available, hasTraceback = this.state.hasTraceback) {
    if (available !== this.state.available || hasTraceback !== this.state.hasTraceback)
      this.publish({available, hasTraceback});
  }
  begin(id, mailbox, options) {
    this.mailbox = mailbox;
    this.editorId = options.editorId;
    this.publish({...initial(), phase: "running", runId: id, postMortem: !!options.postMortem});
    this.tellEditor("running");
  }
  tellEditor(state, frame = null, reason = "") {
    this.editor({type: "debug-state", editorId: this.editorId, state, runId: this.state.runId,
      stopId: this.state.stopId, ...(frame ? {file: frame.file, line: frame.line, revision: frame.revision,
        sourceLine: frame.sourceLine?.slice(0, 1600)} : {}), reason: String(reason).slice(0, 1200)});
  }
  tellBreakpoints(body) {
    // The Emacs reply mailbox is 18 kB. Long verification lists must also
    // arrive when most lines are invalid and each carries diagnostic text.
    const rows = body.breakpoints ?? [];
    for (let i = 0; i < rows.length; i += 16) {
      this.editor({type: "debug-breakpoints", editorId: this.editorId, runId: this.state.runId,
        file: body.file, revision: body.revision, breakpoints: rows.slice(i, i + 16).map(bp =>
          bp.message ? {...bp, message: bp.message.slice(0, 180)} : bp)});
    }
  }
  select(frame) {
    const found = this.state.frames.find(f => f.id === frame?.id);
    if (this.state.phase === "paused" && found) {
      this.selectedFrame = found.id;
      this.tellEditor("paused", found, this.state.reason);
    }
  }
  rejectQueued(reason) {
    for (const item of this.queue.splice(0)) item.reject(Error(reason));
  }
  invalidate(reason) {
    this.rejectQueued(reason);
    this.inFlight?.reject(Error(reason));
    this.inFlight = null;
  }
  end(outcome, message = "", hasTraceback = false) {
    if (!this.mailbox) return;
    this.invalidate("Debug session ended");
    this.tellEditor("ended", null, message);
    this.mailbox = null;
    this.editorId = null;
    this.selectedFrame = null;
    this.publish({phase: outcome, message, hasTraceback, stopId: null, frames: [], reason: ""});
  }
  reset() {
    this.end("aborted", "Kernel restarted");
    this.publish(initial());
  }
  request(command, args = {}) {
    const {phase, stopId} = this.state;
    if (command === "pause") {
      if (!this.mailbox || phase !== "running") return Promise.reject(Error("Python is not running a debug session"));
      requestDebugPause(this.mailbox);
      this.publish({message: "Pause requested at the next Python line"});
      return Promise.resolve({});
    }
    if (!this.mailbox || phase !== "paused") return Promise.reject(Error("Python must be paused"));
    if (this.state.postMortem && ["next", "stepIn", "stepOut"].includes(command))
      return Promise.reject(Error("This exception frame has finished executing"));
    if (this.queue.length >= 48 && !controls.has(command)) return Promise.reject(Error("Debug inspection queue is full"));
    if (controls.has(command)) {
      this.rejectQueued("Execution is resuming");
      this.publish({phase: "resuming"});
    }
    return new Promise((resolve, reject) => {
      this.queue.push({command, args, seq: ++this.nextSeq, stopId, resolve, reject});
      this.pump();
    });
  }
  pump() {
    if (!this.mailbox || this.inFlight || !this.queue.length) return;
    const item = this.queue.shift();
    this.inFlight = item;
    try {
      writeDebugCommand(this.mailbox, {command: item.command, arguments: item.args,
        seq: item.seq, stopId: item.stopId});
    } catch (e) {
      this.inFlight = null;
      if (controls.has(item.command)) this.publish({phase: "paused"});
      item.reject(e);
      this.pump();
    }
  }
  stop() {
    if (!this.mailbox) return Promise.resolve({});
    if (this.state.phase === "paused" && !this.inFlight) return this.request("terminate");
    // This also interrupts an expensive expression evaluated in a paused frame.
    this.interrupt();
    wakeDebugger(this.mailbox);
    if (this.state.phase === "paused") return this.request("terminate").catch(() => ({}));
    return Promise.resolve({});
  }
  receive(m) {
    if (!this.mailbox || m.id !== this.state.runId) return;
    if (m.type === "debug-response") {
      const item = this.inFlight;
      if (!item || m.request_seq !== item.seq) return;
      this.inFlight = null;
      if (m.success) item.resolve(m.body ?? {});
      else {
        if (controls.has(item.command)) this.publish({phase: "paused"});
        item.reject(Error(m.message || "Debug request failed"));
      }
      this.pump();
    } else if (m.event === "stopped") {
      const {frames, reason, stopId} = m.body;
      this.invalidate("New debugger stop");
      this.selectedFrame = frames[0]?.id;
      this.publish({phase: "paused", frames, stopId, reason, message: m.body.description || "",
        postMortem: m.body.postMortem ?? this.state.postMortem});
      this.tellEditor("paused", frames[0], reason);
    } else if (m.event === "continued") {
      this.invalidate("Execution resumed");
      this.selectedFrame = null;
      this.publish({phase: "running", stopId: null, frames: [], reason: "", message: ""});
      this.tellEditor("running");
    } else if (m.event === "breakpoints") {
      for (const listener of this.breakpointListeners) listener(m.body);
      this.tellBreakpoints(m.body);
    }
  }
}
