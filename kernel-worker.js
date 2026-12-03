import { loadPyodide } from "./pyodide/pyodide.mjs";
import {consumeDebugPause, readDebugCommand} from "./debug-transport.js";

let py, run, debug, cancelDebug, interrupts, active = false, debugId = null;
async function loadSource(name) {
  const response = await fetch(new URL(name, self.location.href));
  if (!response.ok) throw Error("Could not load " + name + " (HTTP " + response.status + ")");
  return response.text();
}
self.onmessage = async ({data: m}) => {
  if (m.type === "init") {
    try {
      py = await loadPyodide({indexURL: new URL("pyodide/", self.location.href).href});
      if (m.interrupt) { interrupts = new Uint8Array(m.interrupt); py.setInterruptBuffer(interrupts); }
      const [, engine, arrays, kernel] = await Promise.all([
        py.loadPackage("numpy"), loadSource("soma_debugger.py"), loadSource("debug_arrays.py"), loadSource("kernel.py")
      ]);
      py.FS.writeFile("soma_debugger.py", engine);
      py.FS.writeFile("debug_arrays.py", arrays);
      py.runPython(kernel);
      run = py.globals.get("run_json");
      debug = py.globals.get("debug_json");
      cancelDebug = py.globals.get("cancel_debug");
      self.postMessage({type: "ready", version: py.runPython("np.__version__"),
        python: py.runPython("__import__('platform').python_version()")});
    } catch (e) {
      self.postMessage({type: "fatal", error: String(e)});
    }
    return;
  }
  if (m.type === "debug-cancel") {
    if (debugId === m.id && active) {
      // This event can only run while the debug execution yields to JS.
      // Cancel its awaitable even if Python will see no more trace events.
      if (interrupts) Atomics.store(interrupts, 0, 0);
      cancelDebug();
    }
    return;
  }
  if (active) {
    self.postMessage({type: "result", id: m.id, error: "Python is already executing"});
    return;
  }
  active = true;
  try {
    if (m.type === "response") {
      const setResponse = py.globals.get("set_http_response");
      try { setResponse(JSON.stringify(m.response)); } finally { setResponse.destroy(); }
      self.postMessage({type: "result", id: m.id, result: "Available as response (HTTP " + m.response.status + ")"});
    } else if (m.type === "eval") {
      const result = JSON.parse(await run(m.code, m.file, m.line, m.revision || ""));
      self.postMessage({type: "result", id: m.id, ...result});
    } else if (m.type === "debug") {
      debugId = m.id;
      const options = {breakpoints: m.breakpoints || [], stopOnEntry: m.stopOnEntry !== false,
        postMortem: !!m.postMortem, ...(m.backend ? {backend: m.backend} : {})};
      const emit = json => self.postMessage({...JSON.parse(json), id: m.id});
      const receive = () => JSON.stringify(readDebugCommand(m.mailbox, () => py.checkInterrupt()));
      const pause = () => consumeDebugPause(m.mailbox);
      const result = JSON.parse(await debug(m.code || "", m.file || "<debug>", m.line || 1,
        m.revision || "", JSON.stringify(options), emit, receive, pause));
      self.postMessage({type: "result", id: m.id, ...result});
    }
  } catch (e) {
    self.postMessage({type: "result", id: m.id, error: String(e),
      ...(m.type === "debug" ? {debugOutcome: "error"} : {})});
  } finally {
    if (debugId !== null && interrupts) Atomics.store(interrupts, 0, 0);
    debugId = null;
    active = false;
  }
};
