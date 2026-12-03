// DAP requests, events and responses over an in-page MessagePort.
// An import by page-local code opens the port; there is no network listener.
let runtime;
export function registerDebugAdapter(session, launch) {
  runtime = {session, launch};
}
export function connectDebugAdapter() {
  if (!runtime) throw Error("Soma is still starting");
  const {session, launch} = runtime;
  const {port1: port, port2: client} = new MessageChannel();
  let seq = 0, attached = false, owned = false, configured = false, pendingLaunch;
  let previous = null, nextHandle = 1, boundRun = null, finished = false;
  const fileBreakpoints = new Map(), revisions = new Map();
  let initialized = false, zeroLines = false, zeroCols = false;
  const handles = new Map(), reverse = new Map();
  const send = data => port.postMessage({...data, seq: ++seq});
  const event = (event, body = {}) => send({type: "event", event, body});
  const response = (m, body = {}) => send({type: "response", success: true, request_seq: m.seq, command: m.command, body});
  const error = (m, reason) => send({type: "response", success: false, request_seq: m.seq, command: m.command, message: reason});
  const lineOut = n => zeroLines ? n - 1 : n;
  const lineIn = n => zeroLines ? n + 1 : n;
  function token(kind, id) {
    if (!id) return 0;
    const key = kind + "/" + id;
    if (reverse.has(key)) return reverse.get(key);
    const handle = nextHandle++;
    handles.set(handle, {kind, id});
    reverse.set(key, handle);
    return handle;
  }
  function resolve(kind, handle) {
    const value = handles.get(handle);
    if (!value || value.kind !== kind || session.state.phase !== "paused")
      throw Error("Debugger reference expired");
    return value.id;
  }
  function variable(item) {
    return {...item, variablesReference: token("var", item.variablesReference)};
  }
  function applyBreakpoints(file, entries, revision) {
    return session.request("setBreakpoints", {file, revision, breakpoints: entries});
  }
  function sendBreakpoints(body) {
    for (const bp of body.breakpoints || []) {
      event("breakpoint", {reason: "changed", breakpoint: {...bp, line: lineOut(bp.line),
        source: {path: body.file, adapterData: {revision: body.revision}}}});
    }
  }
  function applyDeferred() {
    for (const [file, entries] of fileBreakpoints) {
      fileBreakpoints.delete(file);
      const revision = entries.revision ?? revisions.get(file);
      Promise.resolve().then(() => applyBreakpoints(file, entries.breakpoints, revision))
        .then(body => { if (!finished) sendBreakpoints(body); })
        .catch(e => { if (!finished) sendBreakpoints({file, revision, breakpoints: entries.breakpoints.map(
          bp => ({line: bp.line, verified: false, message: e.message}))}); });
    }
  }
  function observe(state) {
    if (!attached || !configured || finished || state.runId === null) return;
    if (boundRun === null && owned) boundRun = state.runId;
    if (state.runId !== boundRun) return;
    const old = previous;
    previous = state;
    if (old && old.phase === state.phase && old.runId === state.runId && old.stopId === state.stopId) return;
    if (state.phase === "resuming") return;
    handles.clear(); reverse.clear();
    if (state.phase === "paused") {
      for (const frame of state.frames) revisions.set(frame.file, frame.revision);
      applyDeferred();
      event("stopped", {reason: state.reason, description: state.message || undefined, threadId: 1, allThreadsStopped: true});
    }
    if (state.phase === "running" && old && ["paused","resuming"].includes(old.phase))
      event("continued", {threadId: 1, allThreadsContinued: true});
    if (["aborted","completed","error"].includes(state.phase)) {
      event("terminated");
      owned = false;
      finished = true;
      unobserve();
    }
  }
  function onBreakpoints(body) {
    if (attached && configured && !finished && session.state.runId === boundRun) {
      revisions.set(body.file, body.revision);
      sendBreakpoints(body);
    }
  }
  function unobserve() {
    session.listeners.delete(observe);
    session.breakpointListeners.delete(onBreakpoints);
  }
  port.addEventListener("close", unobserve);
  session.listeners.add(observe);
  session.breakpointListeners.add(onBreakpoints);
  port.onmessage = async ({data: m}) => {
    if (m?.type !== "request" || !Number.isSafeInteger(m.seq)) return;
    const args = m.arguments ?? {};
    try {
      if (m.command === "initialize") {
        if (initialized) throw Error("Adapter already initialized");
        if (args.pathFormat && args.pathFormat !== "path") throw Error("Use DAP pathFormat 'path'");
        initialized = true;
        zeroLines = args.linesStartAt1 === false;
        zeroCols = args.columnsStartAt1 === false;
        response(m, {supportsConfigurationDoneRequest: true, supportsConditionalBreakpoints: true,
          supportsTerminateRequest: true, supportsEvaluateForHovers: false});
        return;
      }
      if (!initialized) throw Error("Initialize the debugger first");
      if (m.command === "disconnect") {
        if (pendingLaunch) { error(pendingLaunch, "Disconnected"); pendingLaunch = null; }
        if (!finished && boundRun !== null && session.state.runId === boundRun &&
            (args.terminateDebuggee || (owned && args.terminateDebuggee !== false))) await session.stop();
        response(m); unobserve(); port.close(); return;
      }
      if (finished) throw Error("This debug session has ended");
      if (m.command === "launch" || m.command === "attach") {
        if (attached) throw Error("Already connected");
        if (m.command === "launch" && (typeof args.code !== "string" || !session.state.available))
          throw Error("Launch requires an idle Python kernel and Python source in arguments.code");
        if (m.command === "attach" && !session.mailbox) throw Error("No active debug run");
        if (m.command === "attach") boundRun = session.state.runId;
        attached = true; pendingLaunch = m;
        event("initialized"); return;
      }
      if (!attached) throw Error("Launch or attach first");
      if (m.command === "configurationDone") {
        if (!pendingLaunch) throw Error("Session is already configured");
        const start = pendingLaunch; pendingLaunch = null;
        configured = true;
        try {
          if (start.command === "launch") {
            const {source, code, line, revision, stopOnEntry} = start.arguments;
            const file = source?.path || "<debug>";
            const breakpoints = [...fileBreakpoints.values()].flatMap(group => group.breakpoints);
            fileBreakpoints.clear();
            owned = true;
            if (!launch({file, code, line: lineIn(line ?? lineOut(1)), revision,
              stopOnEntry: stopOnEntry ?? true, kind: "buffer", breakpoints}))
              throw Error("Python rejected the debug launch");
          } else {
            if (boundRun !== session.state.runId || !session.mailbox) throw Error("That debug run has ended");
            observe(session.state);
          }
          response(start); response(m); return;
        } catch (e) { configured = false; owned = false; attached = false; error(start, e.message); throw e; }
      }
      if (m.command === "setBreakpoints") {
        const file = args.source?.path;
        if (typeof file !== "string") throw Error("A source path is required");
        const revision = args.source.adapterData?.revision ?? revisions.get(file) ??
          (pendingLaunch?.arguments?.source?.path === file ? pendingLaunch.arguments.revision : undefined);
        const entries = (args.breakpoints || []).map(b => ({file, revision, line: lineIn(b.line), condition: b.condition}));
        if (!configured || session.state.phase !== "paused") {
          fileBreakpoints.set(file, {revision, breakpoints: entries});
          response(m, {breakpoints: entries.map(b => ({line: lineOut(b.line), verified: false,
            message: configured ? "Applies at the next pause" : "Awaiting executable source"}))});
        } else {
          const body = await applyBreakpoints(file, entries, revision);
          response(m, {breakpoints: body.breakpoints.map(b => ({...b, line: lineOut(b.line)}))});
        }
        return;
      }
      if (!configured) throw Error("Send configurationDone first");
      if (m.command === "threads") { response(m, {threads: [{id: 1, name: "Soma Python"}]}); return; }
      if (m.command === "stackTrace") {
        if (session.state.phase !== "paused") throw Error("Python must be paused");
        const stack = session.state.frames;
        const first = Math.max(0, args.startFrame || 0);
        response(m, {totalFrames: stack.length, stackFrames: stack.slice(first, args.levels ? first + args.levels : undefined)
          .map(f => ({id: token("frame", f.id), name: f.name, line: lineOut(f.line), column: zeroCols ? 0 : 1,
            source: {name: f.file.split("/").pop(), path: f.file, sourceReference: token("source", f.id),
              adapterData: {revision: f.revision}}}))});
        return;
      }
      if (m.command === "scopes") {
        const body = await session.request("scopes", {frameId: resolve("frame", args.frameId)});
        response(m, {scopes: body.scopes.map(s => ({expensive: false, ...variable(s)}))}); return;
      }
      if (m.command === "variables") {
        const body = await session.request("variables", {...args, variablesReference: resolve("var", args.variablesReference)});
        response(m, {variables: body.variables.map(variable)}); return;
      }
      if (m.command === "source") {
        response(m, await session.request("source", {frameId: resolve("source", args.sourceReference || args.source?.sourceReference)}));
        return;
      }
      if (m.command === "evaluate") {
        const body = await session.request("evaluate", {...args,
          frameId: args.frameId ? resolve("frame", args.frameId) : session.selectedFrame});
        response(m, variable(body)); return;
      }
      if (m.command === "terminate") { await session.stop(); response(m); return; }
      if (["next","stepOut","stepIn","pause","continue"].includes(m.command)) {
        await session.request(m.command);
        response(m, m.command === "continue" ? {allThreadsContinued: true} : {}); return;
      }
      throw Error("Unsupported debugger request: " + m.command);
    } catch (e) { error(m, e.message); }
  };
  return client;
}
